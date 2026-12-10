"""
ask_advisor - MCP server that lets a small, fast model consult a large model.

The small model (Qwen3.5-4B) calls the `ask_advisor` tool with a question and any
context it has gathered. This server forwards it to the large model (Qwen3.8-27B)
through LocalAI's OpenAI-compatible API and returns only the final answer, without
the advisor's reasoning, so the small model's context stays small.

Transport: streamable HTTP at http://<host>:8000/mcp

Environment variables (all optional except where noted):
    LOCALAI_URL           Base URL of LocalAI            (default http://localai:8080)
    LOCALAI_API_KEY       API key, if LocalAI uses one   (default: none)
    ADVISOR_MODEL         Model name of the large model  (default Huihui-Qwen3.8-27B-abliterated-UD-DW-Q4_K_M)
    ADVISOR_EFFORT        Default reasoning effort       (default medium; Qwen3.8: low | medium | xhigh)
    ADVISOR_MAX_TOKENS    Max tokens per answer          (default 8192, reasoning included)
    ADVISOR_TIMEOUT       Seconds before giving up       (default 600)
    ADVISOR_CONCURRENCY   Parallel advisor calls         (default 1; the 27B has one slot)
    MCP_HOST / MCP_PORT   Where this server listens      (default 0.0.0.0:8000)
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from typing import Literal

import httpx
from mcp.server.fastmcp import FastMCP

LOCALAI_URL = os.getenv("LOCALAI_URL", "http://localai:8080").rstrip("/")
LOCALAI_API_KEY = os.getenv("LOCALAI_API_KEY", "")
ADVISOR_MODEL = os.getenv("ADVISOR_MODEL", "Huihui-Qwen3.8-27B-abliterated-UD-DW-Q4_K_M")
ADVISOR_EFFORT = os.getenv("ADVISOR_EFFORT", "medium")
ADVISOR_MAX_TOKENS = int(os.getenv("ADVISOR_MAX_TOKENS", "8192"))
ADVISOR_TIMEOUT = float(os.getenv("ADVISOR_TIMEOUT", "600"))
ADVISOR_CONCURRENCY = int(os.getenv("ADVISOR_CONCURRENCY", "1"))
MCP_HOST = os.getenv("MCP_HOST", "0.0.0.0")
MCP_PORT = int(os.getenv("MCP_PORT", "8000"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("advisor")

ADVISOR_SYSTEM_PROMPT = """You are a senior advisor consulted by a smaller assistant model.
The assistant handles everyday requests itself and asks you only when a task needs deeper
reasoning: code, maths, engineering, multi-step planning, or anything it is unsure of.

Rules:
- Answer the question fully and correctly. Think as carefully as the task needs.
- Your reply goes back to the assistant, not straight to the user. Be dense and
  precise: give the answer, the key reasoning or steps, and any caveats that matter.
- If code is needed, give complete, working code.
- If the question is ambiguous, state the assumption you made and answer it.
- If the provided context is insufficient, say exactly what is missing.
- Reply in the language of the question."""

# Matches <think>...</think> blocks in case the server returns reasoning inline
THINK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL)

mcp = FastMCP("advisor", host=MCP_HOST, port=MCP_PORT, stateless_http=True)
_semaphore = asyncio.Semaphore(ADVISOR_CONCURRENCY)
_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        headers = {"Content-Type": "application/json"}
        if LOCALAI_API_KEY:
            headers["Authorization"] = f"Bearer {LOCALAI_API_KEY}"
        _client = httpx.AsyncClient(
            base_url=LOCALAI_URL,
            headers=headers,
            timeout=httpx.Timeout(ADVISOR_TIMEOUT, connect=10.0),
        )
    return _client


@mcp.tool()
async def ask_advisor(
    question: str,
    context: str = "",
    effort: Literal["low", "medium", "xhigh"] | None = None,
) -> str:
    """Ask a much larger, smarter model for help with a hard task.

    Use it for: non-trivial code or debugging, maths and calculations with several steps,
    engineering or technical questions, planning, comparing options, long documents, or
    whenever you are not confident in your own answer. Do not use it for greetings,
    simple facts, or home-control commands you can handle yourself.

    The advisor cannot see this conversation. Put everything it needs into `question`
    and `context`: the user's actual request, relevant facts, file contents, tool results,
    and what you have already tried. It is slower than you (seconds to a minute), so ask
    once with full context rather than several small questions.

    Args:
        question: The complete, self-contained question or task.
        context: Supporting material: conversation details, data, code, search results.
        effort: How hard the advisor should think. "low" for quick checks, "medium"
            (default) for most tasks, "xhigh" for very hard problems.

    Returns:
        The advisor's final answer (its reasoning is not included).
    """
    question = (question or "").strip()
    if not question:
        return "Error: question is empty. Ask a complete, self-contained question."

    user_content = question if not context.strip() else (
        f"{question}\n\n--- Context provided by the assistant ---\n{context.strip()}"
    )

    payload = {
        "model": ADVISOR_MODEL,
        "messages": [
            {"role": "system", "content": ADVISOR_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        "max_tokens": ADVISOR_MAX_TOKENS,
        "reasoning_effort": effort or ADVISOR_EFFORT,
        "stream": False,
    }

    async with _semaphore:
        started = time.monotonic()
        try:
            resp = await _http().post("/v1/chat/completions", json=payload)
            resp.raise_for_status()
            data = resp.json()
        except httpx.TimeoutException:
            log.warning("advisor timed out after %.0fs", ADVISOR_TIMEOUT)
            return (f"Error: the advisor did not answer within {ADVISOR_TIMEOUT:.0f} seconds. "
                    "Answer as well as you can yourself and tell the user it may be incomplete.")
        except httpx.HTTPStatusError as e:
            log.error("advisor HTTP %s: %s", e.response.status_code, e.response.text[:500])
            return (f"Error: the advisor returned HTTP {e.response.status_code}. "
                    "Answer yourself and mention that the advisor was unavailable.")
        except httpx.HTTPError as e:
            log.error("advisor connection error: %s", e)
            return "Error: could not reach the advisor. Answer yourself and mention it was unavailable."

    elapsed = time.monotonic() - started

    try:
        choice = data["choices"][0]
        answer = choice["message"].get("content") or ""
    except (KeyError, IndexError, TypeError):
        log.error("unexpected response: %s", str(data)[:500])
        return "Error: the advisor returned an unexpected response. Answer yourself."

    answer = THINK_RE.sub("", answer).strip()
    usage = data.get("usage") or {}
    log.info(
        "advisor answered in %.1fs (effort=%s, prompt=%s, completion=%s, finish=%s)",
        elapsed, effort or ADVISOR_EFFORT,
        usage.get("prompt_tokens"), usage.get("completion_tokens"), choice.get("finish_reason"),
    )

    if not answer:
        if choice.get("finish_reason") == "length":
            return ("Error: the advisor used its whole token budget thinking and gave no answer. "
                    "Ask again with effort='low' or a narrower question.")
        return "Error: the advisor returned an empty answer. Answer yourself."

    if choice.get("finish_reason") == "length":
        answer += "\n\n[Note: the advisor's answer was cut off at the token limit.]"

    return answer


if __name__ == "__main__":
    log.info("advisor MCP on %s:%s -> %s (%s, effort=%s)",
             MCP_HOST, MCP_PORT, LOCALAI_URL, ADVISOR_MODEL, ADVISOR_EFFORT)
    mcp.run(transport="streamable-http")

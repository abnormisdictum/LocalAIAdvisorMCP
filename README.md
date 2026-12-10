# LocalAIAdvisorMCP

An [MCP](https://modelcontextprotocol.io) server that exposes one tool, `ask_advisor`, so a small, fast
model (for example Qwen3.5-4B on a spare GPU) can hand hard questions to a larger model (for example
Qwen3.8-27B on a 3090 Ti), both served by [LocalAI](https://localai.io). Only the advisor's final answer is
returned; its reasoning is stripped so the small model's context stays small.

```
ask_advisor(question, context="", effort="low" | "medium" | "xhigh")
```

## Run

```yaml
services:
  advisor-mcp:
    image: ghcr.io/abnormisdictum/localaiadvisormcp:latest
    environment:
      LOCALAI_URL: http://localai:8080
      ADVISOR_MODEL: Huihui-Qwen3.8-27B-abliterated-UD-DW-Q4_K_M
```

Put it on the same Docker network as LocalAI. The MCP endpoint is `http://advisor-mcp:8000/mcp`
(streamable HTTP). See `docker-compose.yml` and `examples/qwen3.5-4b-dflash.yaml` for the `mcp:` block to add
to the small model's LocalAI config.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `LOCALAI_URL` | `http://localai:8080` | LocalAI base URL |
| `LOCALAI_API_KEY` | – | API key, if LocalAI requires one |
| `ADVISOR_MODEL` | `Huihui-Qwen3.8-27B-abliterated-UD-DW-Q4_K_M` | Model that answers |
| `ADVISOR_EFFORT` | `medium` | Default `reasoning_effort` |
| `ADVISOR_MAX_TOKENS` | `8192` | Max tokens per answer |
| `ADVISOR_TIMEOUT` | `600` | Seconds before giving up |
| `ADVISOR_CONCURRENCY` | `1` | Simultaneous advisor calls |
| `MCP_HOST` / `MCP_PORT` | `0.0.0.0` / `8000` | Listen address |

## Releases

Pushing a tag like `v0.1.0` builds a multi-arch (amd64, arm64) image, pushes it to
`ghcr.io/abnormisdictum/localaiadvisormcp` (tags `0.1.0`, `0.1`, `latest`) and creates a GitHub release.

```
git tag v0.1.0 && git push origin v0.1.0
```

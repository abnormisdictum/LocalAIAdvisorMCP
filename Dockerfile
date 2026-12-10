FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY advisor_server.py .

RUN useradd --create-home advisor
USER advisor

EXPOSE 8000
CMD ["python", "advisor_server.py"]

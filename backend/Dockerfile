FROM python:3.12-slim

WORKDIR /app

# Copy requirements first (Docker will caches this layer separately)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the backend code
COPY . .

EXPOSE 8000

# --host 0.0.0.0 listen all interface (required inside Docker)
# --workers 1: a single worker so the in-memory live-generation registry
#   (services/live.py) is reachable when a refreshed/returning client reconnects
#   to resume a streaming answer. This app is I/O-bound — the LLM call runs in a
#   background thread and FastAPI's async loop handles concurrent requests — so
#   one worker serves many users fine. To scale to multiple workers later, move
#   the registry's fan-out onto a shared bus (e.g. Redis pub/sub).
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]

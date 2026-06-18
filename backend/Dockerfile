FROM python:3.12-slim

WORKDIR /app

# Copy requirements first (Docker will caches this layer separately)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the backend code
COPY . .

EXPOSE 8000

# --host 0.0.0.0 listen all interface (required inside Docker)
# --workers 2: two worker processes
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]

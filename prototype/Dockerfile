# syntax=docker/dockerfile:1
FROM python:3.12.3-slim-bookworm
WORKDIR /srv
COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY app ./app
ENV AI_FLEET_HOST=0.0.0.0 AI_FLEET_PORT=8000
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-keep-alive", "75"]

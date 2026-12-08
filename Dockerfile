FROM python:3.12-slim

LABEL org.opencontainers.image.title="Planner" \
      org.opencontainers.image.description="An account-free planner for self-hosted personal servers" \
      org.opencontainers.image.version="0.4.1"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLANNER_HOST=0.0.0.0 \
    PLANNER_PORT=8000 \
    PLANNER_DB_PATH=/data/planner.db

WORKDIR /app
COPY app.py /app/app.py
COPY static /app/static
RUN mkdir -p /data \
    && useradd --system --uid 10001 --home-dir /app planner \
    && chown -R planner:planner /app /data

USER planner
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2).read()" || exit 1
CMD ["python", "/app/app.py"]

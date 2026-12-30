FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY packages/core /app/packages/core
COPY services/enricher /app/services/enricher

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -e /app/packages/core \
    && pip install --no-cache-dir -e /app/services/enricher

ENV PYTHONUNBUFFERED=1
EXPOSE 8001

CMD ["uvicorn", "enricher.app:app", "--host", "0.0.0.0", "--port", "8001"]

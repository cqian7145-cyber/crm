FROM python:3.12-slim

WORKDIR /app
COPY requirements-phase0.lock /app/requirements-phase0.lock
ENV PIP_CONSTRAINT=/app/requirements-phase0.lock

COPY packages/core /app/packages/core
COPY services/knowledge /app/services/knowledge
COPY services/enricher /app/services/enricher
COPY services/mailer /app/services/mailer
COPY services/whatsapp /app/services/whatsapp
COPY services/intent /app/services/intent
COPY services/api /app/services/api

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -e /app/packages/core \
    && pip install --no-cache-dir -e /app/services/knowledge \
    && pip install --no-cache-dir -e /app/services/enricher \
    && pip install --no-cache-dir -e /app/services/mailer \
    && pip install --no-cache-dir -e /app/services/whatsapp \
    && pip install --no-cache-dir -e /app/services/intent \
    && pip install --no-cache-dir -e /app/services/api

ENV PYTHONUNBUFFERED=1
EXPOSE 8000

CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM python:3.12-slim

WORKDIR /app
COPY requirements-phase0.lock /app/requirements-phase0.lock
ENV PIP_CONSTRAINT=/app/requirements-phase0.lock

COPY packages/core /app/packages/core
COPY services/knowledge /app/services/knowledge
COPY services/mailer /app/services/mailer
COPY services/whatsapp /app/services/whatsapp

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -e /app/packages/core \
    && pip install --no-cache-dir -e /app/services/knowledge \
    && pip install --no-cache-dir -e /app/services/mailer \
    && pip install --no-cache-dir -e /app/services/whatsapp

ENV PYTHONUNBUFFERED=1

CMD ["python", "-m", "wa_channel.worker"]

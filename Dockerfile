FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    EXPORT_DIR=/data/exports \
    SOAP_READ_TIMEOUT=900 \
    SOAP_MAIN_RETRIES=2 \
    SOAP_DETAIL_READ_TIMEOUT=2400 \
    SOAP_DETAIL_RETRIES=2 \
    SOAP_RETRY_SLEEP=3

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir -r requirements.txt

COPY app ./app
RUN mkdir -p /data/exports /data/certs

EXPOSE 8080
CMD ["sh", "-c", "python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}"]

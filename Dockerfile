# FormRelay を試す・動かすための Docker イメージ
#   docker compose up --build    （docker-compose.yml を参照）
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FORMRELAY_DATA_DIR=/data \
    FORMRELAY_UPLOAD_DIR=/data/uploads

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt gunicorn==23.0.0

COPY . .

RUN useradd --system --uid 10001 --home /app formrelay \
    && mkdir -p /data \
    && chown formrelay /data
USER formrelay

VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3).status == 200 else 1)"

CMD ["gunicorn", "--preload", "--bind", "0.0.0.0:8080", "--workers", "2", "--access-logfile", "-", "wsgi:application"]

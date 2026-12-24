# Backend API (FastAPI + SQLAlchemy/GeoAlchemy2 + OpenCV). Python version matches the tested runtime.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    AAIP_STORAGE_DIR=/data/storage

RUN apt-get update \
 && apt-get upgrade -y \
 && apt-get install -y --no-install-recommends libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
# pip is only needed while building; leaving it out means fewer packages to keep patched.
RUN pip install -r requirements.txt && pip uninstall -y pip

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY docker-entrypoint.sh ./

RUN useradd --create-home --uid 10001 aaip \
 && mkdir -p /data/storage \
 && chown -R aaip /data /app \
 && chmod +x docker-entrypoint.sh
USER aaip

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]

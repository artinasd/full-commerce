FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml constraints.txt ./
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./

RUN pip install -c constraints.txt .
RUN install -d -m 0700 -o 10001 -g 10001 /app/private-digital

USER 10001:10001

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD sh -c 'curl -fsS "http://127.0.0.1:${PORT:-8000}/readyz" || exit 1'

CMD ["sh", "-c", "python -c \"from app.core.config import get_settings; get_settings().validate_startup()\" && alembic upgrade head && python -m app.cli import-photos && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 2 --proxy-headers --forwarded-allow-ips=${FORWARDED_ALLOW_IPS:-127.0.0.1} --no-access-log"]

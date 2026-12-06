# syntax=docker/dockerfile:1
# Build from the repo root: docker build -f services/core_api/Dockerfile .
FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv

COPY requirements/base.txt /tmp/requirements.txt
RUN pip install --require-hashes -r /tmp/requirements.txt && rm /tmp/requirements.txt

COPY libs/oas_common /tmp/oas_common
RUN pip install --no-deps /tmp/oas_common && rm -rf /tmp/oas_common

COPY services/core_api/alembic.ini ./
COPY services/core_api/alembic ./alembic
COPY services/core_api/app ./app

RUN useradd --system --uid 10001 --no-create-home oas
USER 10001

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=2).status != 200)"]

# Proxy headers are trusted only from FORWARDED_ALLOW_IPS (set per deployment).
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--no-access-log"]

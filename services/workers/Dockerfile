# syntax=docker/dockerfile:1
# Build from the repo root: docker build -f services/workers/Dockerfile .
# One image, two roles: `celery ... worker` (scoring, sweeps) and `celery ... beat` (schedule).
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

COPY services/workers/app ./app

RUN useradd --system --uid 10001 --no-create-home oas
USER 10001

CMD ["celery", "-A", "app.celery_app", "worker", "--loglevel", "INFO", "--concurrency", "4"]

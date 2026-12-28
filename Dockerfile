FROM nginx/nginx-unprivileged:1.31.10-alpine AS local-gateway
USER root
RUN apk add --no-cache nftables

FROM ghcr.io/astral-sh/uv:0.14.0 AS uv
FROM python:3.14.11-slim-trixie AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/opt/venv/bin:$PATH"
WORKDIR /app

FROM base AS dependencies
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project

FROM dependencies AS development-dependencies
RUN uv sync --locked --no-install-project

FROM base AS runtime
COPY --from=dependencies /opt/venv /opt/venv
COPY manage.py ./
COPY config/ config/
COPY sandbox/ sandbox/
RUN install -d -o 10001 -g 10001 /app/files
USER 10001:10001
HEALTHCHECK --interval=10s --timeout=5s --retries=6 CMD ["python", "-m", "config.readiness"]
CMD ["sh", "-ec", "python manage.py migrate --check && exec gunicorn --preload --bind 0.0.0.0:8000 config.wsgi:application"]

FROM runtime AS dev
ARG DEV_REVISION
ENV DEV_REVISION=${DEV_REVISION}

FROM runtime AS local
COPY --from=development-dependencies /opt/venv /opt/venv
COPY pyproject.toml ./
COPY app_tests/ app_tests/
ENV HOME=/tmp COVERAGE_FILE=/tmp/.coverage MYPY_CACHE_DIR=/tmp/mypy
CMD ["sh", "-ec", "python manage.py migrate --noinput && python manage.py seed_local && exec python manage.py runserver 0.0.0.0:8000"]

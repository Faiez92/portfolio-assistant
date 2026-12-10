# syntax=docker/dockerfile:1
# Portfolio assistant API. Secrets (MISTRAL_API_KEY, IP_HASH_SALT) are supplied only at
# runtime via environment variables; nothing secret is copied or set at build time.
# Base image pinned by digest (python:3.12-slim); Dependabot keeps the digest current.

# --- build: install locked, hash-verified dependencies into a venv -------------------------
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

RUN python -m venv /opt/venv
COPY requirements.txt /tmp/requirements.txt
RUN /opt/venv/bin/pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt

# --- runtime ---------------------------------------------------------------------------------
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    ENVIRONMENT=production

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home \
       --home-dir /nonexistent --shell /usr/sbin/nologin app

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY app/ ./app/
COPY data/ ./data/
COPY --chmod=0755 docker/entrypoint.sh /usr/local/bin/entrypoint.sh

# Code stays root-owned and read-only for the app user, whatever the host permissions were;
# only the index directory is writable.
RUN chmod -R a+rX,go-w /app/app /app/data \
    && mkdir -p /app/chroma && chown 10001:10001 /app/chroma

USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"]

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]

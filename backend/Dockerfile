FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# Optional extra CA certificate (PEM text) for builds behind a TLS-intercepting proxy.
ARG EXTRA_CA_CERT=""
RUN if [ -n "$EXTRA_CA_CERT" ]; then \
      printf '%s\n' "$EXTRA_CA_CERT" > /usr/local/share/ca-certificates/extra.crt \
      && update-ca-certificates; \
    fi
ENV REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt

RUN useradd --create-home --uid 10001 argus
WORKDIR /app

COPY pyproject.toml ./
COPY argus ./argus
RUN pip install .

COPY alembic.ini ./
COPY migrations ./migrations

RUN mkdir -p /data && chown argus:argus /data
USER argus
ENV ARGUS_STORAGE_ROOT=/data

EXPOSE 8000
CMD ["uvicorn", "argus.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

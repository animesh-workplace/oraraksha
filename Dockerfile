# syntax=docker/dockerfile:1

# ==============================================================================
# Stage 1: Lightweight Web UI & API (Flask + Gunicorn + Celery client)
# ==============================================================================
FROM python:3.11.11-slim-bookworm AS web

ARG APP_UID=1000
ARG APP_GID=1000

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/app \
    PORTAL_HOME=/app

RUN groupadd -g "${APP_GID}" appuser \
    && useradd -m -u "${APP_UID}" -g "${APP_GID}" -s /usr/sbin/nologin appuser

WORKDIR /app/app

COPY app/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r /tmp/requirements.txt \
    && rm -f /tmp/requirements.txt

COPY --chown=${APP_UID}:${APP_GID} app /app/app

RUN mkdir -p /app/data/db /app/data/projects /app/data/.tmp /app/resources \
    && chown -R "${APP_UID}:${APP_GID}" /app

USER ${APP_UID}:${APP_GID}

EXPOSE 5000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/oraraksha/api/health', timeout=4)" || exit 1

CMD ["sh", "-c", "exec gunicorn -b 0.0.0.0:5000 -w ${GUNICORN_WORKERS:-2} --threads ${GUNICORN_THREADS:-8} --timeout ${GUNICORN_TIMEOUT:-120} --forwarded-allow-ips='*' app:wsgi_app"]

# ==============================================================================
# Stage 2: Bioinformatics Celery Worker (micromamba main + multiqc + rplots)
# ==============================================================================
FROM mambaorg/micromamba:2.0.5-bookworm-slim AS worker

ARG APP_UID=1000
ARG APP_GID=1000
ARG GATK_SPEC=gatk4
ARG INSTALL_R=1

USER root

ENV DEBIAN_FRONTEND=noninteractive \
    MAMBA_ROOT_PREFIX=/opt/oraraksha/mamba-root \
    PORTAL_HOME=/app \
    ORARAKSHA_ENV_DIR=/opt/oraraksha/env \
    ORARAKSHA_DATA_DIR=/app/data \
    ORARAKSHA_RES_DIR=/app/resources \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/app

RUN apt-get update && apt-get install -y --no-install-recommends \
        bzip2 ca-certificates procps \
    && rm -rf /var/lib/apt/lists/*

RUN mkdir -p /opt/oraraksha/env /opt/oraraksha/mamba-root /app/app /app/data/db /app/data/projects /app/data/.tmp /app/resources

RUN micromamba create -y -p /opt/oraraksha/env/main \
        -c conda-forge -c bioconda --override-channels \
        python=3.11 flask flask-sqlalchemy flask-migrate celery redis-py \
        pandas reportlab gunicorn bwa samtools bcftools "${GATK_SPEC}" \
        bioconda::fastqc trimmomatic perl \
    && micromamba create -y -p /opt/oraraksha/env/multiqc \
        -c conda-forge -c bioconda --override-channels \
        python=3.11 multiqc \
    && if [ "${INSTALL_R}" = "1" ]; then \
        micromamba create -y -p /opt/oraraksha/env/rplots \
            -c conda-forge -c bioconda --override-channels \
            r-base r-ggplot2 r-ggdendro r-gridextra; \
    fi \
    && micromamba clean --all --yes

RUN if ! getent group "${APP_GID}" >/dev/null; then groupadd -g "${APP_GID}" appuser; fi \
    && if ! id -u "${APP_UID}" >/dev/null 2>&1; then useradd -m -u "${APP_UID}" -g "${APP_GID}" -s /usr/sbin/nologin appuser; fi

COPY --chown=${APP_UID}:${APP_GID} app /app/app
RUN chown -R "${APP_UID}:${APP_GID}" /app /opt/oraraksha

ENV PATH="/opt/oraraksha/env/main/bin:/app/resources/annovar:${PATH}"

WORKDIR /app/app
USER ${APP_UID}:${APP_GID}

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD /opt/oraraksha/env/main/bin/python -c "import os, glob, redis; r = redis.Redis.from_url(os.environ['CELERY_BROKER_URL'], socket_timeout=3); assert r.ping(); cmds = [open(p).read() for p in glob.glob('/proc/[0-9]*/cmdline')]; assert any('celery' in c and 'worker' in c for c in cmds)" || exit 1

CMD ["sh", "-c", "exec /opt/oraraksha/env/main/bin/celery -A tasks worker --loglevel=INFO --concurrency=${CELERY_CONCURRENCY:-1}"]

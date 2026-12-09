FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV APP_ENV=docker

WORKDIR /app

RUN apt-get update && apt-get install -y ca-certificates iputils-ping iproute2 procps curl openssh-client && \
    rm -rf /var/lib/apt/lists/*

COPY sentinel_hl ./sentinel_hl
COPY README.md LICENSE requirements.txt pyproject.toml ./
COPY docker/entrypoint.sh /usr/local/bin/
COPY docker/ssh_config /root/.ssh/config

RUN pip install --no-cache-dir . && \
    ln -s /usr/local/bin/sentinel-hl /usr/local/bin/run && \
    chmod +x /usr/local/bin/entrypoint.sh

VOLUME ["/config", "/ssh_keys", "/data"]

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]

CMD ["daemon"]
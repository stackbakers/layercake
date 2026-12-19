FROM base
USER root
RUN set -eu; \
    if command -v apk >/dev/null 2>&1; then \
        apk add --no-cache jq; \
    else \
        apt-get update; \
        apt-get install -y --no-install-recommends jq; \
        rm -rf /var/lib/apt/lists/*; \
    fi

# This image is separate from the interactive development environment.
FROM docker:29-cli AS docker-cli
FROM python:3.12-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       git openssh-client xvfb xauth x11-utils make bash bubblewrap util-linux procps ca-certificates libnss-wrapper \
    && rm -rf /var/lib/apt/lists/*
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker-cli /usr/local/libexec/docker/cli-plugins/docker-buildx /usr/local/libexec/docker/cli-plugins/docker-buildx
COPY --from=docker-cli /usr/local/libexec/docker/cli-plugins/docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose
COPY requirements-dev.txt /opt/toolchain/requirements-dev.txt
RUN pip install --no-cache-dir -r /opt/toolchain/requirements-dev.txt \
    && python -c 'from importlib.metadata import version; assert version("copier") == "9.19.1"'
COPY tools/toolchain-entrypoint.sh /usr/local/bin/toolchain-entrypoint
ENV HOME=/tmp/toolchain-home TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["sh", "/usr/local/bin/toolchain-entrypoint"]

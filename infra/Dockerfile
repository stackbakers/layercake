# vim: set ft=dockerfile

ARG CORE_IMAGE=devenv/core:latest
FROM node:24-bookworm-slim AS node
FROM ${CORE_IMAGE}

# Must match the user in the core image.
ARG USER_NAME=vscode

USER root
RUN set -eu; \
    . /etc/os-release; \
    test "$ID" = debian; \
    id "$USER_NAME"; \
    test "$(id -u "$USER_NAME")" != 0; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates curl sudo socat util-linux python3; \
    install -m 0755 -d /etc/apt/keyrings; \
    curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc; \
    chmod a+r /etc/apt/keyrings/docker.asc; \
    printf 'Types: deb\nURIs: https://download.docker.com/linux/debian\nSuites: %s\nComponents: stable\nArchitectures: %s\nSigned-By: /etc/apt/keyrings/docker.asc\n' \
        "$VERSION_CODENAME" "$(dpkg --print-architecture)" > /etc/apt/sources.list.d/docker.sources; \
    apt-get update; \
    apt-get install -y --no-install-recommends docker-ce-cli docker-buildx-plugin docker-compose-plugin; \
    getent group docker >/dev/null || groupadd --system docker; \
    rm -rf /var/lib/apt/lists/*

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

RUN npm install -g \
    @openai/codex \
    opencode-ai \
    @fission-ai/openspec

RUN set -eu; \
    usermod -aG docker "$USER_NAME"; \
    printf '%s ALL=(ALL:ALL) NOPASSWD: ALL\n' "$USER_NAME" > /etc/sudoers.d/dev-user; \
    chmod 0440 /etc/sudoers.d/dev-user; \
    visudo -cf /etc/sudoers; \
    printf '%s\n' "$USER_NAME" > /etc/dev-user

COPY --chmod=0755 infra/entrypoint.sh /usr/local/bin/dev-entrypoint
COPY --chmod=0755 infra/docker-session.sh /usr/local/libexec/docker-session

USER ${USER_NAME}
WORKDIR /workspace
ENTRYPOINT ["/usr/local/bin/dev-entrypoint"]

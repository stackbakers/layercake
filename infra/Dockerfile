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
    apt-get install -y --no-install-recommends ca-certificates curl sudo socat util-linux python3 python3-jsonschema bubblewrap; \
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

# Coding tools are installed only during the image build.
RUN npm install -g \
    opencode-ai \
    @fission-ai/openspec

# Codex CLI, Claude Code and DeepSeek Harness: exact versions in the adjacent
# tool manifest/lockfile. Keep this with the OpenCode/OpenSpec installation.
# Project dependencies and persistent HOME are not overwritten.
COPY infra/agent-tools/package.json infra/agent-tools/package-lock.json /opt/agent-tools/
RUN chown -R ${USER_NAME}:${USER_NAME} /opt/agent-tools
USER ${USER_NAME}
RUN cd /opt/agent-tools && npm ci --cache /tmp/agent-tools-npm-cache
USER root
COPY infra/agent-tools/smoke.py infra/agent-tools/sandbox-smoke.py /opt/agent-tools/
COPY infra/security/runtime-check.py /opt/agent-tools/runtime-check.py
COPY .agents/skills/delegate-change /opt/agent-delivery/skill
RUN ln -s /opt/agent-delivery/skill/scripts/agent-delivery /usr/local/bin/agent-delivery
ENV PATH="/opt/agent-tools/node_modules/.bin:${PATH}" \
    DISABLE_AUTOUPDATER=1 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
USER ${USER_NAME}
RUN python3 /opt/agent-tools/smoke.py
USER root

RUN set -eu; \
    usermod -aG docker "$USER_NAME"; \
    printf '%s ALL=(ALL:ALL) NOPASSWD: ALL\n' "$USER_NAME" > /etc/sudoers.d/dev-user; \
    chmod 0440 /etc/sudoers.d/dev-user; \
    visudo -cf /etc/sudoers; \
    printf '%s\n' "$USER_NAME" > /etc/dev-user

# Development tooling required by the integration test environments change:
# - OpenSSH client/server for real localhost SSH fixtures (no root needed).
# - bash/zsh and the GNU utilities as remote account shells.
# - D-Bus session tooling for private-bus fixtures.
# - python3-gi/gir1.2-glib-2.0 (Gio) and GJS for desktop-related checks.
# - zip/unzip for archive helpers.

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
    build-essential \
    python3-pip \
    python3-venv \
    libimage-exiftool-perl \
    openssh-client \
    openssh-server \
    bash \
    zsh \
    coreutils \
    findutils \
    dbus \
    dbus-user-session \
    dbus-x11 \
    python3-gi \
    libglib2.0-bin \
    gir1.2-glib-2.0 \
    gjs \
    zip \
    unzip \
    && rm -rf /var/lib/apt/lists/*

# Runtime prerequisites for sshd: the privilege separation directory must
# exist for the non-root localhost SSH fixture. /run is an ordinary image
# directory under docker compose (no tmpfs mount), so building it here is
# sufficient; the smoke test recreates it defensively when it is missing.
RUN mkdir -p /run/sshd \
    && chmod 0755 /run/sshd

COPY --chmod=0755 infra/entrypoint.sh /usr/local/bin/dev-entrypoint
COPY --chmod=0755 infra/docker-session.sh /usr/local/libexec/docker-session

USER ${USER_NAME}
WORKDIR /workspace
ENTRYPOINT ["/usr/local/bin/dev-entrypoint"]

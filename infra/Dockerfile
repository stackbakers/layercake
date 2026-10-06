# vim: set ft=dockerfile

ARG BASE_IMAGE=env/base:latest
FROM ${BASE_IMAGE}

# Must match the user in the base image.
ARG USER_NAME=vscode

# Install project-specific system packages here, for example:
# USER root
# RUN apt-get update \
#     && apt-get install -y --no-install-recommends build-essential \
#     && rm -rf /var/lib/apt/lists/*

USER ${USER_NAME}
WORKDIR /workspace

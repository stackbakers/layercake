# Proposal

## Why

Docker assigns the development container a hostname that looks like a container ID. Developers who display the hostname in tmux have to identify the project by some other means.

## What Changes

- Give the generated development service a default hostname derived from the Copier project name.
- Allow a project or profile to supply its own hostname through Compose.

## Capabilities

### New Capabilities

- `development-session` gains a project hostname requirement alongside the terminal and editor requirements already proposed under that capability in `simplify-development-template`.

### Modified Capabilities

## Impact

The base template supplies the default when composing the development service. Existing projects pick it up after updating the template and recreating the container. Hostname-aware tools such as tmux then display the project name using their existing configuration.

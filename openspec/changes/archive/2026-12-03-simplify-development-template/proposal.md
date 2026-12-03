# Proposal

## Why

A fresh Debian project currently installs preselected agents and requires extra setup for host SSH and clipboard access. Settings spread across several formats make this environment difficult to understand, customize and update.

## What Changes

- **BREAKING** Compose and Dockerfile replace component imports, the tool selection list and project-specific JSON configuration as the interface for generated projects.
- Debian and Alpine provide a ready-to-use tmux environment with SSH, X11 and optional VS Code entry.
- Projects choose their own agents, packages and additional Dockerfiles. OpenSpec generates the corresponding workflows.
- The template supplies skills for VM provisioning and template updates. Commit and delegation, including Telegram, remain available separately.
- The update skill also considers new stable major releases.

## Capabilities

### New Capabilities

- `development-session` covers terminal, desktop and host integration.
- `project-tooling` covers extensible images, agents and skills.
- `template-updates` covers release selection and preservation of local customizations.

### Modified Capabilities

## Impact

This change affects the generator, generated project, release checks and adoption of the VM skill with its history. Implementation takes place in `/devenv/template`. Generating a new maintainer environment follows acceptance as a separate step.

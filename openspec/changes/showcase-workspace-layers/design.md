# Design

## Context

The repository has two audiences. Contributors work in the template checkout. Users work in a separate Git checkout generated from a release tag. The existing guides cover both, but a first demonstration should make the boundary explicit.

## Goals / Non-Goals

Keep the README useful on its own and let a reader reproduce one example end to end. Preserve the generated project's own onboarding, the release tooling and existing license and disclaimer information.

## Decisions

- Use Layercake as the display name. Keep the existing source URL and technical identifiers so that existing automation and links keep working.
- Keep examples alongside the existing tmux and locale layers. This avoids separate releases and lets a reader try samples from the same checkout without publishing a profile.
- Demonstrate two independent contributions that solve one problem together. For example, install a JSON tool in a Dockerfile layer and supply a small synthetic data set through a second layer. Show the manifest, a check with a recognizable result, and how to reuse layers from Git. Keep detailed variations in the examples guide.
- Limit inspiration from personal setups to the separation of tools, configuration and runtime contributions. Write the examples from scratch using generic data.

## Risks / Trade-offs

- A copied snippet can drop project contributions or resolve paths from the wrong checkout. Identify the working directory and exactly which manifest section to edit, then check resolution on a fresh project.
- A local source path can be machine-specific. Explain portability and when an update refreshes a lock. Preserve the direct link to the bulk upgrade instructions required by the release tests.

# Proposal

## Why

The current introduction tells readers how to generate a workspace but leaves them to piece together why they would share one and how to extend it. A developer evaluating the template should be able to try a small stack and reuse it across repositories.

## What Changes

- Present the template as **Layercake** with a linked contents list at the top, a short pitch grounded in everyday work, a quickstart and a path from core features to optional integrations.
- Show how to generate a project and use its committed profile as a starting point for another project.
- Give layers their own chapter and add original, runnable examples to this repository. Connect them to the existing examples and guides.
- Complete the three empty purpose statements for VM provisioning, workspace acceptance and sandboxing that fail the repository's documentation check. Preserve all requirements and scenarios.

## Capabilities

### New Capabilities

None. The examples demonstrate existing functionality.

### Modified Capabilities

None. Generation, profile resolution and runtime behavior stay unchanged.

## Impact

English repository documentation and opt-in sample files under `examples/`. The Git remote, generated project files and tooling stay unchanged. No separate repositories, publication or personal configuration are needed.

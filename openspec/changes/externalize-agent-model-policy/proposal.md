# Proposal

## Why

Generated agent guidelines assume a specific messaging integration and a fixed model lineup. Teams need guidance that works with their available tools and allows them to share or replace model choices independently of template updates.

## What Changes

- Remove chat binding and receiver instructions from the generated guidelines.
- Use provider-neutral selection and recommendation rules with an optional project or workspace policy.
- Preserve the previous catalog as an opt-in example layer and document how to substitute another policy.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `agent-change-workflow` covers model selection for assignments and recommendations with or without a configured policy.

## Impact

Affects the generated English `AGENTS.md`, the worked examples and their verification. Uses existing read-only mounts without changes to profile resolution, installed tools or external skills.

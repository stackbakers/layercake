# Proposal

## Why

Maintainers updating several generated checkouts currently repeat the single-project workflow by hand. An ordered batch should preserve each project's update evidence and decisions even when another checkout needs intervention.

## What Changes

- Ship a bulk skill through the base template that accepts an ordered list of checkout paths.
- Run the target's template-update skill in a fresh session per independent repository, one at a time.
- Preserve blocked updates for recovery and summarize every input in order.

## Capabilities

### New Capabilities

- `bulk-template-update` covers repository selection, serial execution and per-target outcomes.

### Modified Capabilities

## Impact

Generated projects acquire the skill through Copier generation and template updates. The coordinator uses Python's standard library, Git and the Codex CLI. The existing single-project skill owns the update workflow.

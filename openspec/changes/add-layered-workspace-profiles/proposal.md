# Proposal

## Why

Teams need a workspace they can review together. Developers need their own tools and dotfiles. Each project can already customize its Dockerfile and Compose configuration, but anyone maintaining a customization across projects has to coordinate its source, order and updates.

## What Changes

- Introduce profiles with one parent and any number of ordered, independently versioned layers. Any profile can serve as the starting point for more profiles and projects.
- Select the active profile per checkout. Personal profiles can have any number of children and descendants. Each profile can track its manifest and lock file in its own Git repository.
- **BREAKING** Make the multiplexer selectable. Each profile updates its direct dependencies independently of its descendants. Migration of older project formats is outside this change.
- Automate end-to-end acceptance in two developer checkouts and an independent CI checkout. Also test a shared build and release from a checkout with personal settings.

## Capabilities

### New Capabilities

- `workspace-profiles` defines inheritance, contributions, entry points and automated acceptance.
- `workspace-profile-updates` defines provenance, private profile selection and independent updates.

### Modified Capabilities

No archived capability is affected.

## Impact

This change affects the standalone template, Copier generation, the update tool and skill, Make, Compose and editor entry points, tests and documentation. The product supplies the interfaces and public test examples. Their respective operators manage personal profiles, company shares and changes to other repositories.

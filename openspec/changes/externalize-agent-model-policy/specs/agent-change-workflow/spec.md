# Spec Delta

## ADDED Requirements

### Requirement: Provider-neutral agent guidelines

The generated guidelines SHALL support model selection for implementation, review, repair and recommendations without requiring a specific provider, effort scale or messaging integration. Section 7 SHALL define the available choices through an optional policy and a default for projects without one.

#### Scenario: No policy configured

- **WHEN** a project uses the generated guidelines unchanged without a model policy
- **THEN** the agent selects from available models using task needs and verified capabilities, using effort controls only where supported
- **AND** the agent can finish without inventing a model name if no suitable recommendation can be verified

#### Scenario: Shared model policy

- **WHEN** a workspace supplies a trusted model policy through a layer
- **THEN** the agent applies its model selection rules within the available choices without treating catalog entries as evidence of availability or tool support

#### Scenario: Project override

- **WHEN** the project provides its own model policy alongside a shared policy
- **THEN** the project policy takes precedence for model selection and recommendations
- **AND** neither policy authorizes unrelated actions or overrides higher-priority instructions

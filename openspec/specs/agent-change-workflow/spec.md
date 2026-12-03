# agent-change-workflow Specification

## Purpose

The generated agent guidelines establish how agents agree on the scope of a repository change and verify the completed work through independent review.

## Requirements

### Requirement: Plan repository changes before implementation

The guidelines SHALL require a plan before implementing any repository change. When OpenSpec is available for the project, the agent MUST ensure the matching change and its current planning artifacts are committed before implementation starts.

#### Scenario: New task with no prior planning

- **WHEN** an agent receives a repository edit in an OpenSpec project, even a small one, without a corresponding plan
- **THEN** the agent prepares an OpenSpec change and commits its planning artifacts before the first implementation edit

#### Scenario: A plan exists outside OpenSpec

- **WHEN** an implementation request has a written plan and the project has OpenSpec but no matching change
- **THEN** the agent carries the existing decisions into a new OpenSpec change and commits the planning artifacts before implementation

#### Scenario: The project already has a matching change

- **WHEN** the current planning artifacts for the request are already committed
- **THEN** the agent uses that change and proceeds from the existing commit

### Requirement: Choose an implementation workflow

The guidelines SHALL direct the agent to use `delegate-change` for an OpenSpec change when available. Otherwise the agent MUST choose an implementer from section 7 using the selection guidance in section 6 and assign the applicable plan to that implementer.

#### Scenario: Delegation skill is available for an OpenSpec change

- **WHEN** planning is committed and `delegate-change` is available
- **THEN** the agent invokes that skill with the change and follows its implementation and independent review workflow

#### Scenario: OpenSpec is available without the delegation skill

- **WHEN** planning is committed and `delegate-change` is unavailable
- **THEN** the selected implementer executes the change using `openspec-apply-change` and submits the implementation commit for independent review

#### Scenario: OpenSpec is unavailable

- **WHEN** OpenSpec is unavailable for the project
- **THEN** the agent reuses a suitable written plan or creates one, and assigns it directly to the selected implementer
- **AND** work proceeds to the same independent review and repair cycle as for `openspec-apply-change`

### Requirement: Review fixes until the complete change passes

For the OpenSpec apply and written-plan paths, the guidelines SHALL require an independent reviewer using `review-agent` to review the entire implementation against the plan. The coordinating agent MUST choose suitable reviewer and repair models from section 7 for their respective assignments.

#### Scenario: A reviewer identifies a defect

- **WHEN** a review reports actionable findings
- **THEN** a suitable repair agent fixes them, runs the affected checks and commits the corrections
- **AND** an independent reviewer uses `review-agent` to review the complete updated change, including the repairs
- **AND** the cycle repeats for each round that has findings

#### Scenario: The reviewed commit is ready for release

- **WHEN** all required checks pass and a complete independent review finds no open defects on the final commit
- **THEN** the agent follows the local release procedure, with exactly one annotated local version tag on that commit
- **AND** a later edit requires the affected checks and another complete review before tagging

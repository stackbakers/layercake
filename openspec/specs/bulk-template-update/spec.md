# bulk-template-update Specification

## Purpose

Coordinate updates of multiple generated repositories while preserving each checkout's decisions, evidence and recovery state.

## Requirements

### Requirement: Base template distribution
The base template SHALL deliver bulk-template-update alongside template-update through generation and regular template updates.

#### Scenario: Skill reaches generated projects
- **WHEN** a project is generated from the new release or updated from a baseline without the bulk skill
- **THEN** both skills are available in that project.

### Requirement: Independent targets
The coordinator SHALL validate the ordered path list before starting any update, resolving relative paths from the invocation directory and following symlinks. Each eligible Git worktree root SHALL run at most once.

#### Scenario: Ambiguous ownership
- **WHEN** distinct listed roots overlap or share a Git common directory
- **THEN** every affected root is blocked and independent roots remain eligible.

#### Scenario: Invalid and repeated paths
- **WHEN** the list includes missing paths, subdirectories or aliases of an eligible root
- **THEN** invalid entries are blocked with reasons and aliases after the first occurrence are reported as skipped.

### Requirement: Serial repository-local sessions
Each eligible root SHALL receive a fresh session using its own template-update skill, rules, approvals and private external update state. The coordinator SHALL wait for process termination and record its outcome before starting the next eligible entry in input order.

#### Scenario: First project needs intervention
- **WHEN** the first project needs approval or conflict resolution
- **THEN** its worker returns a blocker with recovery information and the next project runs in its own session without inheriting the first project's conversation, state or approval.

### Requirement: Per-entry evidence
The coordinator SHALL report each input in order as updated, already current, blocked or skipped. An updated result SHALL identify the target, release, verified integration commit and check results.

#### Scenario: Unusable worker result
- **WHEN** a worker fails, lacks the target skill or returns missing, invalid or mismatched evidence
- **THEN** its entry is blocked with the reason and recovery location, partial changes are preserved and independent targets continue.

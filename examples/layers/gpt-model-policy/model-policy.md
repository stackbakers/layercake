# GPT model policy

Use the following catalog for assignments and recommendations, applying the selection criteria in `AGENTS.md`. These profiles are working heuristics for local allocation of tasks. Verify model availability, supported effort settings and tool capabilities independently.

For each assignment or recommendation, resolve `${latest}` to the newest verified available version of the selected model family that supports the selected effort and required tools and meets applicable restrictions. Compare version components numerically. Use the concrete model identifier and effort supported by the relevant tool. If no compatible version can be verified, report the limitation and apply the fallback rules in `AGENTS.md`.

- Use `Low` for bounded routine tasks, `Medium` for several related steps, `High` for substantial uncertainty or complex dependencies, `Extra High` for particularly difficult, consequential analysis, and `Max` when the task requires the deepest review within the selected model’s role.

| Model | Intended use |
| --- | --- |
| `GPT ${latest} Astra Low` | Bounded analysis and review with clear context. |
| `GPT ${latest} Astra Medium` | Planning and analysis of multistep tasks with manageable dependencies. |
| `GPT ${latest} Astra High` | Architecture decisions, difficult debugging and trade-offs under substantial uncertainty. |
| `GPT ${latest} Astra Extra High` | Particularly difficult systems analysis and consequential decisions with many interactions. |
| `GPT ${latest} Astra Max` | Deepest analysis of consequential architecture decisions with interacting uncertainties. |
| `GPT ${latest} Sol Low` | Small implementations and local fixes with a clear cause. |
| `GPT ${latest} Sol Medium` | Implementation across multiple files, integration and related tests with an established approach. |
| `GPT ${latest} Sol High` | Complex implementations, migrations and troubleshooting across components. |
| `GPT ${latest} Sol Extra High` | Far-reaching technical changes with difficult compatibility and correctness questions. |
| `GPT ${latest} Sol Max` | Deepest implementation work across tightly coupled systems with demanding correctness requirements. |
| `GPT ${latest} Terra Low` | Bounded code changes and local checks with a clear goal. |
| `GPT ${latest} Terra Medium` | Related changes across multiple files with integration and targeted verification. |
| `GPT ${latest} Terra High` | Difficult changes and troubleshooting involving complex component dependencies. |
| `GPT ${latest} Terra Extra High` | Extensive technical changes with high uncertainty and difficult correctness or compatibility questions. |
| `GPT ${latest} Terra Max` | Deepest investigation of cross-component failures with uncertain causes and complex interactions. |
| `GPT ${latest} Luna Low` | Short documentation, formatting and simple language or structure checks. |
| `GPT ${latest} Luna Medium` | Bounded routine tasks with several steps and readily verifiable outcomes. |
| `GPT ${latest} Luna High` | Bounded tasks needing more analysis, such as a review of related changes. |
| `GPT ${latest} Luna Extra High` | In-depth review of a bounded problem when lower levels leave important questions open. |
| `GPT ${latest} Luna Max` | Exhaustive review of a bounded problem with unresolved findings after Extra High review. |

# GPT model policy

Use the following catalog for assignments and recommendations, applying the selection criteria in `AGENTS.md`. These profiles are working heuristics for local allocation of tasks. Verify model availability, supported effort settings and tool capabilities independently.

- Use `Low` for bounded routine tasks, `Medium` for several related steps, `High` for substantial uncertainty or complex dependencies, `Extra High` for particularly difficult, consequential analysis, and `Max` when the task requires the deepest review within the selected model’s role.

| Model | Intended use |
| --- | --- |
| `GPT-6.2 Astra Low` | Bounded analysis and review with clear context. |
| `GPT-6.2 Astra Medium` | Planning and analysis of multistep tasks with manageable dependencies. |
| `GPT-6.2 Astra High` | Architecture decisions, difficult debugging and trade-offs under substantial uncertainty. |
| `GPT-6.2 Astra Extra High` | Particularly difficult systems analysis and consequential decisions with many interactions. |
| `GPT-6.2 Astra Max` | Deepest analysis of consequential architecture decisions with interacting uncertainties. |
| `GPT-6.2 Sol Low` | Small implementations and local fixes with a clear cause. |
| `GPT-6.2 Sol Medium` | Implementation across multiple files, integration and related tests with an established approach. |
| `GPT-6.2 Sol High` | Complex implementations, migrations and troubleshooting across components. |
| `GPT-6.2 Sol Extra High` | Far-reaching technical changes with difficult compatibility and correctness questions. |
| `GPT-6.2 Sol Max` | Deepest implementation work across tightly coupled systems with demanding correctness requirements. |
| `GPT-6.1 Terra Low` | Bounded code changes and local checks with a clear goal. |
| `GPT-6.1 Terra Medium` | Related changes across multiple files with integration and targeted verification. |
| `GPT-6.1 Terra High` | Difficult changes and troubleshooting involving complex component dependencies. |
| `GPT-6.1 Terra Extra High` | Extensive technical changes with high uncertainty and difficult correctness or compatibility questions. |
| `GPT-6.1 Terra Max` | Deepest investigation of cross-component failures with uncertain causes and complex interactions. |
| `GPT-6 Luna Low` | Short documentation, formatting and simple language or structure checks. |
| `GPT-6 Luna Medium` | Bounded routine tasks with several steps and readily verifiable outcomes. |
| `GPT-6 Luna High` | Bounded tasks needing more analysis, such as a review of related changes. |
| `GPT-6 Luna Extra High` | In-depth review of a bounded problem when lower levels leave important questions open. |
| `GPT-6 Luna Max` | Exhaustive review of a bounded problem with unresolved findings after Extra High review. |

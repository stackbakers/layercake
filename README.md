# agent-skills

Independent, optional complete packages: commit, delegate-change, provision-vm.
`template-update` belongs to devenv-template and is never distributed here.
Run `make check`; no credentials or running bridge are needed for local tests.

Runtime integrations target the prepared Debian/Alpine variants. Custom images
remain usable independently and must supply their own integration prerequisites.

Each `packages/NAME.json` permits explicit files and integration interface 1.
The template materializes a fixed Git revision, scripts and provider adapters
into `.agents/skills` / `.claude/skills`; no source-checkout links survive.
Update with `python3 infra/components.py update --kind skill --name NAME
--source PATH_OR_URL --ref FULL_COMMIT` in a generated project. Local edits,
collisions and incompatible interfaces stop before any write.

provision-vm requires Python 3.10+, Docker CLI/Compose and explicitly selected
Docker host access. Selection supplies the socket mount and group mapping;
KVM/TUN and NET_ADMIN stay exclusively in the skill-generated VM service.
Use `.agents/skills/provision-vm/scripts/provision-vm.py ubuntu --dry-run`.
Actual VM start requires suitable Linux x86_64 host and concrete authorization;
keep existing VM storage and use status/logs/stop without deleting volumes.

Delegate's connector, examples and Telegram rules share one package revision.
See `skills/delegate-change/references/telegram.md` for token variables, durable
state, claims, receiver locking, adoption and local continuation. State remains
in project `.local/`; updates never touch it. No container startup launches a
receiver or invents authorization. Runtime values belong in optional secrets.env.

Support matrix: Codex native agent tools + native queue + resolvable commit and
platform review-agent: prerequisite-checked, client live acceptance required.
Claude/other providers: CLI usable, delegated workflow unsupported until equivalent
native review/queue is demonstrated; the adapter fails closed. Evidence is the
actual session tool inventory and skill resolution, not a `codex` binary name.

Source provenance and inherited notices: PROVENANCE.json. No private state copied.
Compatible template integration interface: 1 (initial template v0.1.0 family).

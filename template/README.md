# Development workspace

Compose is the versioned runtime source; Make works without an editor. Host
requirements: Linux Docker Engine, Compose >=2.30 (raw optional env files and
additional build contexts), Make, Python >=3.10. Public image/package downloads
are needed for the first build. The validated host family is Linux x86_64.

```sh
make init       # creates local .env and empty secrets.env (0600), preserves existing
make build      # tools -> optional personal -> project, without replacing sessions
make up         # builds changed inputs and starts without replacing an old container
make shell
python3 infra/dev-container.py exec -- python3 --version
python3 infra/dev-container.py --directory project --no-tty exec -- git status
make tmux
make stop       # preserves Home and workspace
make recreate   # deliberately adopts new image/config; first stop a running session
make down       # preserves volumes; never adds -v
make config     # validates quietly, never prints expanded runtime values
```

The controller takes its project name from this project's .env or .devenv.json,
so a parent development shell cannot redirect it to another project Home.
Inherited COMPOSE_PROFILES and DOCKER_DEFAULT_PLATFORM are ignored; select
profiles explicitly in .devenv.json and platform in the project-owned Compose.
COMPOSE_FILE remains an explicit file selection; nonexistent files fail before
any Docker mutation. Host HOME is for Docker's client only; dev uses its configured
Home and never mounts it automatically.

Host UID/GID are initialized in `.env`; standard variants run non-root with this
identity. Keep UID/GID stable for an existing Home. Each Compose project owns its
Home volume and tool logins; the host Home is not mounted. Workspace maps to
`/workspace`. Arguments after `--` are passed directly; quoting, exit status and
streams survive. Noninteractive stdin/stdout disables TTY; shell/tmux require the
configured executable and report a missing image prerequisite.

Build/up never silently replace a running session. If inputs/image changed,
follow `make stop; make recreate`. A key-only change needs recreate, no build.
Custom images can omit Python, package management, bash and tmux entirely; define
image/build, user, home, shell and command deliberately in `compose.yaml` and
`.devenv.json`. The starter never installs target-image packages at runtime.
If running this controller inside another container, set explicit
`WORKSPACE_SOURCE=/actual/daemon/host/path` in `.env`; bind sources belong to the
Docker daemon host. Normal host use needs no override. External worktree gitdirs
and common metadata must be listed in `.devenv.json` `git_metadata`, mounted at
their original absolute paths; unresolved external pointers fail before exec.

Project ownership and updates:

| Area | Owner / update |
| --- | --- |
| infra/, Makefile, template-update | template; controlled Copier update branch |
| compose.yaml, Dockerfile, project/, project.mk, .devenv.json | project seeds; protected after generation |
| .vendor/, imported skills/adapters, .components.lock.json | fixed component revision; explicit component update |
| .env, secrets.env, compose.override.yaml, .local/, Home | local state; never distributed or overwritten |

The lock records source, resolved commit, explicit paths, SHA256, executable modes
and interface 1. `python3 infra/components.py verify` checks ownership. To update
one component explicitly:

```sh
python3 infra/components.py update --kind skill --name provision-vm --source /path/to/agent-skills --ref FULL_COMMIT --variant debian
make config
make build
make stop
make recreate
```

Own skill collisions, changed imports, symlinks, unsafe files and incompatible
interfaces fail before replacing files. Component updates leave template-update
and project-owned files alone. Template updates preserve selected component
revisions. Read `.agents/skills/template-update/SKILL.md`; old-layout migration
requires the explicit mapping in its references/migration.md, no automatic switch.

Optional selected skill packages provide their own build/Compose fragments,
commands, configuration and tests. The generic interface supports per-variant
package lists, dev-service environment fragments, command entries and explicit
`docker-host` capability. Unknown fragments fail closed. Docker host selection
adds only the local socket and its group, never KVM/TUN or NET_ADMIN to dev.
The host controller reads DOCKER_SOCKET_PATH and optional numeric DOCKER_SOCKET_GID
from its process environment; the latter is useful only for an explicitly mapped
daemon socket whose group differs inside a nested controller.
Full host Docker access is deliberate and visible in the selected package/lock;
VM-specific rights remain with the skill-generated VM service. No connector
receiver or authorization starts as a side effect of `make up`.

Optional runtime credentials use `secrets.env` only on dev, with Compose **raw**
env-file syntax: `KEY=literal value`. Everything after `=` is literal, including
spaces, dollar signs and quotes (quotes remain part of the value). One assignment
per line; no shell `source`, export syntax, interpolation or command substitution.
The generic example has no service schema; consult the selected tool/skill docs
for variable names. Never put runtime secrets in `.env`, Docker ARG or packages.
Build, tools, personal and VM services do not receive this file. Change a value
and deliberately stop/recreate; do not print Compose/inspect environments in
reports. Docker administrators can inspect process environments; this is no vault.

For a deliberate legacy-file merge, run `python3 infra/migrate-secrets.py --from
/path/to/old.env --to secrets.env`. It preserves every source file, writes 0600,
and rejects duplicate keys without printing values. Review conflicts explicitly;
legacy quoted dotenv conventions require deliberate conversion to raw values.

Special Linux Engine/AppArmor/seccomp compatibility mode is opt-in: set `mode`
to `sandbox` in .devenv.json only after reviewing docs/security.md and host
prerequisites. The mode retains fail-closed checks and recovery; failure never
falls back to ordinary Compose. Before switching an existing normal-mode service,
stop and down that project (without -v) so its Compose-generated name can be
replaced by the explicit sandbox container name. Standard Debian/Alpine require no special host
profile, X11, SSH agent, private core image or personal repository.

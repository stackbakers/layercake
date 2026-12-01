## Context

The normal starter prepares `.local/compose.json` and delegates container creation, dependencies, networks, mounts and lifecycle management to Docker Compose. VS Code invokes the same starter through `make editor`. Compose supports AppArmor and seccomp through `security_opt`. With Compose 5.7.1, individual entries in `HostConfig.MaskedPaths` and `HostConfig.ReadonlyPaths` can only be configured through the Docker Engine API.

## Decisions

- The policies come from the tested historical template at `template/infra/security`, revision `94978827985510354490f20baa215b5a707481e8`. The Moby profiles' license and upstream revision are stored alongside the policies.
- In automatic mode, normal startup checks for the named profile in enforce mode or an identical locally installed profile file. When the host status is unavailable, the user can select the sandbox per checkout in `.local/sandbox`. Selection checks Docker prerequisites.
- A temporary Unix socket forwards Engine requests at Compose startup. It adds the filtered path lists to Compose's otherwise unchanged create request for the selected `dev` service. Passing the socket as a Docker CLI parameter preserves the calling environment for Compose interpolation, including `DOCKER_HOST`, `DOCKER_CONTEXT` and TLS variables. A temporary container created without starting supplies the actual daemon defaults, including dynamic `/sys` masks. Compose owns the development container and its resources.
- The Compose configuration includes AppArmor and seccomp selection. A policy fingerprint contributes to configuration identity. In the running container the starter checks the AppArmor mode and runs Bubblewrap as user `dev`. Dev Container startup and attach hooks check the container VS Code actually uses.
- Live acceptance installs Codex only in the test image. It checks a permitted command and a denied write.

## Risks / Trade-offs

The exceptions change access to parts of procfs in the outer development container. The AppArmor profile continues to protect paths including `/proc/kcore` and `/proc/sysrq-trigger`. Additional PID namespace privileges or `SYS_ADMIN` are incompatible with this mode. The workspace keeps its existing mounts and devices. From inside a calling container the host profile status may first become verifiable at Docker startup.

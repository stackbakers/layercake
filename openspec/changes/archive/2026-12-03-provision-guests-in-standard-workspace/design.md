## Context

`template.orig` runs `make check` in the toolchain image. VM unit tests simulate Docker. In the newer base template, `tools/workspace-acceptance.py` also tests real profile checkouts, containers, SSH and an X11 display. Verifying an installed guest requires a separate check.

## Decisions

- Normal Compose preparation uses the host's Unix socket, KVM and group IDs. The files and devices exist only at runtime. The project still requires approval for an actual privileged VM start.
- The skill uses known preferences and first asks for the operating system if missing. If the version or edition is open, it suggests one appropriate to the intended use. Keep suitable hardware defaults. Specific distributions in a request are examples handled by the same dialogue.
- The existing QEMU container handles boot. The agent checks that the backend identifier suits the request or chooses appropriate boot media. The starter can pass an HTTPS URL to QEMU, including a URL for a bootable disk image. The agent sets up access for the selected guest and verifies the requested mode inside the guest.
- Operator VMs retain a stable name and persistent volume. Test mode creates a separate, randomly named Compose project per invocation and passes connection details to the test process. The test can wait for guest-specific readiness. When the test ends or startup fails, remove that project and its volume. Preserve the Compose file if cleanup fails so the operation can be retried.
- The acceptance container runs Xvfb and its clients in its own test directory. A named Docker volume makes those paths accessible to the host daemon. Live VM acceptance uses the same user entry points and reports failures as errors.
- The already tagged v7.0.1 selects the highest stable release when generating without `REF`, forwards `TERM` and `COLORTERM`, compares running services before starting a session and installs Bubblewrap. Copier delivers those base files to existing child checkouts. A profile update moves only the lock. The outer container and host also determine whether the Bubblewrap sandbox can create namespaces.

## Risks / Trade-offs

The default socket expands host privileges for every process in the development container. Runtime and resource use depend on the selected media. Abrupt process termination or daemon failure can interrupt cleanup. The configuration saved for that run lets the operator resume targeted cleanup. The graphical console binds to host loopback. Acceptance on real hardware requires Docker and KVM runs.

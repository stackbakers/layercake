---
name: provision-vm
description: Provision a guest VM in a QEMU container. Clarify the guest operating system and use case, verify access, and clean up VMs created for automated tests.
---

# Provision a VM

## Choose the guest

Use the details already provided in the request and conversation. For a bare
`$provision-vm` invocation, ask which operating system the VM should run. If
the user says “Ubuntu” and leaves the version open, offer a concrete choice,
such as the current LTS release. Ask about server or desktop when either is
plausible and the answer changes how the user will access the VM. A request
to test a graphical application may already imply a desktop. Ask only about
remaining decisions. With a complete request, proceed to the preview.

Choose CPU, RAM, disk size and port based on the workload and available
resources. Defaults are 2 vCPUs, 4 GiB RAM, a growing 64 GiB disk and port
8006 on host loopback. Assign an additional VM its own name and a free port.
State relevant assumptions. An operator-requested VM persists, including when
the operator wants to test software in it. A VM created as an automated test
fixture belongs only to that test run.

## Preview the VM

Run the supplied [launcher](scripts/provision-vm.py) from the development
workspace. It starts a sibling QEMU container on a local Linux x86_64 Docker
host with KVM and TUN.

Use the QEMU image's boot shorthand when its contents match the requested
version and edition. For a more specific guest, find official boot media and
pass `--boot-url URL`. A bootable disk image can save an installation step.
QEMU supports QCOW2, raw images and installer ISOs, among other formats.
`--iso URL` also works. Follow the publisher's first-login and initialization
instructions. [Supported boot media](https://github.com/qemus/qemu/blob/v7.50/readme.md#how-can-i-use-my-own-image)

Use `--dry-run` to preview the configuration. State the exact start command,
QEMU image, downloads, resources, devices, network privileges and ports.
An explicit request to use this skill authorizes the required provisioning
operations. Otherwise follow the project's approval rules.

## Start and verify the guest

Execute the chosen command. Wait for boot, initialize the
guest as required by the media and verify the requested access. For installer
media use the guest OS's unattended installation method or its graphical
console. Agents can use the QEMU monitor in the container for screenshots
and keyboard input. The supplied image exposes it at `/run/shm/monitor.sock`.

For a server, verify login and OS identity. For a desktop, verify graphical
login or the desktop session. Report the access actually tested. If only
the installer is running, report the guest installation as pending.

## VM lifetime

- **Operator VM.** Use a stable name. Configuration is stored in
  `.local/vms/<name>/compose.json`. Repeating the same invocation can restart
  the VM. Both `stop` and `down` preserve the disk. Changing or deleting an
  existing disk requires an appropriate request.
- **Automated test.** Pass `--test-command PROGRAM ARGS…` last. The program
  runs in the caller's environment with `PROVISION_VM_CONTAINER`,
  `PROVISION_VM_CONSOLE` (host loopback) and `PROVISION_VM_COMPOSE_FILE`.
  Its setup must wait for the guest signal required by the test. The launcher
  creates a separate Compose project and uses a dynamic local port by default.
  It removes the container, network, disk and local configuration after success,
  a test failure or normal interruption. If Docker becomes unavailable during
  cleanup, use the saved configuration and the cleanup command printed at the
  beginning of that run.

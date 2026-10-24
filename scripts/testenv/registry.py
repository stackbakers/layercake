"""Explicit suite registry.

A suite declares its pytest selection, required tools/features and
controller capabilities. The runner turns skipped mandatory scenarios,
missing prerequisites and empty selections into distinct, nonzero
outcomes; ``readiness`` runs are read-only and never count as acceptance.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Suite:
    id: str
    title: str
    description: str
    pytest_selection: tuple[str, ...] = ()
    required_tools: tuple[str, ...] = ()
    required_features: tuple[str, ...] = ()
    #: Capabilities needed when TEST_CONTROLLER=container (docker/kvm).
    container_capabilities: tuple[str, ...] = ()
    #: Extra check ids applied when TEST_CONTROLLER=host.
    host_requirements: tuple[str, ...] = ()
    #: Skipped (class-level or scenario) cases fail the suite when False.
    allow_skips: bool = False
    #: Interactive checklist file evaluated instead of (or in addition to)
    #: pytest scenarios.
    manual_checklist: str | None = None
    #: Named, optional exclusions; excluded cases can never claim acceptance.
    optional_excluded: tuple[str, ...] = ()
    #: Run the isolated session/system-test-bus readiness probes (dbus suite).
    dbus_probes: bool = False
    #: Versioned evidence kinds required to support external acceptance claims.
    required_evidence: tuple[str, ...] = ()


SUITES: dict[str, Suite] = {
    "core": Suite(
        id="core",
        title="Deterministic core and synthetic regression suite",
        description=(
            "Full deterministic test selection including the synthetic NFS "
            "regression suite. Environment-dependent tests skip with explicit "
            "reasons; skips are reported but allowed in this general run."
        ),
        pytest_selection=("tests",),
        allow_skips=True,
        optional_excluded=(
            "tests/test_real_exiftool.py (skips without ExifTool)",
            "tests/private_fixtures.py runs (opt-in via MDMA_PRIVATE_FIXTURES)",
        ),
    ),
    "ssh": Suite(
        id="ssh",
        title="Required real localhost SSH acceptance",
        description=(
            "SSH target/protocol/quoting coverage against a real localhost "
            "sshd. A missing or hidden sshd fails acceptance instead of "
            "passing through fixture skips."
        ),
        pytest_selection=(
            "tests/test_ssh_target.py",
            "tests/test_ssh_protocol.py",
            "tests/test_ssh_quoting.py",
        ),
        required_tools=("ssh", "ssh-keygen", "sshd"),
    ),
    "ssh-remote": Suite(
        id="ssh-remote",
        title="Helper-free remote SSH acceptance",
        description=(
            "Shared import/index/verify/eligible flows plus account-shell, "
            "host-key and real disconnection coverage against the minimal "
            "ssh-test service (no mdma/Python/rsync on the server)."
        ),
        pytest_selection=("tests/test_ssh_remote_flows.py",),
        required_tools=("ssh", "ssh-keygen"),
        container_capabilities=("docker",),
        host_requirements=("external_ssh_service",),
    ),
    "nfs": Suite(
        id="nfs",
        title="Real NFS acceptance",
        description=(
            "Genuine hard-mounted NFS between disposable server/client VMs "
            "with authenticated SSH to the same archive, including outage "
            "and mount-manipulation scenarios."
        ),
        pytest_selection=("tests/test_nfs_remote_scenarios.py",),
        required_tools=("ssh", "ssh-keygen", "qemu", "kvm", "kvm_vm"),
        container_capabilities=("docker", "kvm"),
        host_requirements=("external_nfs_environment",),
        required_evidence=(
            "nfs.mount-identity",
            "nfs.mount-replaced",
            "nfs.hard-outage",
            "nfs.ssh-loss",
        ),
    ),
    "powerloss": Suite(
        id="powerloss",
        title="Abrupt-restart storage acceptance",
        description=(
            "Abrupt guest stop/restart on persistent test disks across the "
            "publication, target-receipt and local-commit boundaries."
        ),
        pytest_selection=("tests/test_powerloss_scenarios.py",),
        required_tools=("ssh", "ssh-keygen", "qemu", "kvm", "kvm_vm"),
        container_capabilities=("kvm",),
        host_requirements=("external_vm_environment",),
        required_evidence=(
            "powerloss.publication",
            "powerloss.target-receipt",
            "powerloss.local-commit",
            "powerloss.cleanup",
        ),
    ),
    "dbus": Suite(
        id="dbus",
        title="Private D-Bus readiness and feature contracts",
        description=(
            "Isolated session/system test-bus readiness using the Gio venv "
            "without host bus passthrough, plus the D-Bus feature contract "
            "tests. Missing feature contracts fail explicitly."
        ),
        pytest_selection=("tests/test_dbus_contracts.py",),
        required_tools=("dbus-run-session", "gio"),
        required_features=("dbus_contracts",),
        dbus_probes=True,
    ),
    "desktop": Suite(
        id="desktop",
        title="Supported desktop acceptance (Ubuntu 26.04.1 / GNOME 50 / Wayland)",
        description=(
            "Session readiness plus the feature-indexed manual checklist for "
            "UDisks, user-service and extension acceptance. Environment "
            "readiness never counts as functional acceptance."
        ),
        required_tools=(
            "os_release", "desktop_session", "gio", "desktop_session_bus",
            "desktop_system_bus", "desktop_udisks", "desktop_polkit",
            "desktop_user_systemd", "desktop_notifications", "desktop_media",
        ),
        required_features=("udisks_service", "user_service", "gnome_extension"),
        manual_checklist="infra/desktop/checklist.json",
    ),
}

#: Operator actions for host-mode requirements that no local check can prove.
HOST_REQUIREMENT_HINTS: dict[str, str] = {
    "external_ssh_service": (
        "provision the minimal ssh-test service (see docs/test-environments.md) "
        "and point MDMA_SSH_TEST_MANIFEST at its run manifest"
    ),
    "external_nfs_environment": (
        "provision the disposable NFS server/client VMs per "
        "docs/test-environments.md and point MDMA_NFS_ENVIRONMENT at the run manifest"
    ),
    "external_vm_environment": (
        "provide the disposable client VM with persistent test disks per "
        "docs/test-environments.md and point MDMA_VM_ENVIRONMENT at the run manifest"
    ),
}


def get_suite(suite_id: str) -> Suite:
    try:
        return SUITES[suite_id]
    except KeyError:
        known = ", ".join(sorted(SUITES))
        raise KeyError(f"unknown suite {suite_id!r}; available: {known}") from None

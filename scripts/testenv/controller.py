"""Explicit controller selection (host vs. container developer-container).

``TEST_CONTROLLER=host`` (default) runs suites on the operator's host or a
manually provisioned external environment. ``TEST_CONTROLLER=container``
lets the developer container orchestrate its own labelled test resources
through a supplied Docker daemon and QEMU/KVM access.

A selected but unavailable controller fails explicitly; the runner never
silently switches execution location or falls back to emulation.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

MODES = ("host", "container")


@dataclass(frozen=True)
class Controller:
    mode: str

    def as_dict(self) -> dict:
        return {"mode": self.mode}

    def requirements_for(
        self, container_capabilities: tuple[str, ...], host_requirements: tuple[str, ...]
    ) -> list[str]:
        if self.mode == "container":
            # Docker is needed to orchestrate containers; KVM for VMs
            # (including the VM-creation proof; qemu is declared per suite
            # in required_tools).
            ids: list[str] = []
            if "docker" in container_capabilities:
                ids.append("docker_daemon")
            if "kvm" in container_capabilities:
                ids += ["kvm", "kvm_vm"]
            return ids
        return list(host_requirements)


def select_controller(explicit: str | None = None) -> Controller:
    mode = explicit or os.environ.get("TEST_CONTROLLER", "host")
    if mode not in MODES:
        raise ValueError(
            f"invalid TEST_CONTROLLER {mode!r}; expected one of {', '.join(MODES)}"
        )
    return Controller(mode)

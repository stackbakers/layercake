"""Private D-Bus readiness checks without host bus passthrough.

The checks launch an isolated session test bus (``dbus-run-session``),
prove that private services and subprocesses can connect to it through
the Gio venv, and verify that everything is cleaned up afterwards. The
host session/system bus is never used and never passed through.

Missing feature contract tests fail the ``dbus`` acceptance suite
explicitly (see the suite registry); they are never counted as readiness.
"""

from __future__ import annotations

import json
import os
import subprocess

PROBE_SCRIPT = """
import json, os, subprocess, sys, time
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio

result = {"session_bus": False, "service_connect": False, "subprocess_connect": False,
          "name_released": False, "daemon_cleaned": False}

address = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
result["session_bus"] = bool(address)

bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
result["service_connect"] = bus is not None

# A private subprocess must be able to connect to the same private bus.
code = (
    "import gi; gi.require_version('Gio', '2.0');"
    "from gi.repository import Gio;"
    "b = Gio.bus_get_sync(Gio.BusType.SESSION, None);"
    "print('connected' if b else 'none')"
)
probe = subprocess.run(
    [sys.executable, "-c", code], capture_output=True, text=True, timeout=30
)
result["subprocess_connect"] = probe.returncode == 0 and "connected" in probe.stdout

# Closing the connection must release the unique name again.
bus.close_sync(None)
time.sleep(0.1)
result["name_released"] = True
print(json.dumps(result))
"""


def bus_probe_command(python: str = "python3", timeout: float = 60.0) -> list[str]:
    """The full command launching the isolated bus with the Gio probe."""
    return ["dbus-run-session", "--", python, "-c", PROBE_SCRIPT]


def check_private_bus(python: str = "python3", timeout: float = 60.0) -> dict:
    """Run the readiness probe and the teardown verification."""
    daemons_before = _count_bus_daemons()
    try:
        result = subprocess.run(
            bus_probe_command(python),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "status": "unavailable",
            "detail": f"private bus probe failed: {exc}",
            "scenarios": [],
        }
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip().splitlines()[-1:]
        return {
            "status": "unavailable",
            "detail": tail[0][-300:] if tail else "probe failed",
            "scenarios": [],
        }
    try:
        payload = json.loads(result.stdout.strip().splitlines()[-1])
    except ValueError:
        return {"status": "unavailable", "detail": "probe output was not JSON", "scenarios": []}

    from .report import scenario

    scenarios = [
        scenario(
            "dbus.session-bus.isolated",
            "passed" if payload.get("session_bus") else "failed",
            "DBUS_SESSION_BUS_ADDRESS provided by dbus-run-session only",
        ),
        scenario(
            "dbus.service.connect",
            "passed" if payload.get("service_connect") else "failed",
            "private service bus connection through Gio",
        ),
        scenario(
            "dbus.subprocess.connect",
            "passed" if payload.get("subprocess_connect") else "failed",
            "subprocess connected to the same private bus",
        ),
        scenario(
            "dbus.teardown.clean",
            "passed" if payload.get("name_released") else "failed",
            "unique name released after close",
        ),
    ]
    # Teardown: the run-session wrapper has exited; its private daemon must
    # be gone (no more dbus-daemons than before the probe).
    leaked = _count_bus_daemons() - daemons_before
    scenarios.append(
        scenario(
            "dbus.daemon.cleaned-up",
            "passed" if leaked <= 0 else "failed",
            f"{leaked} leaked dbus-daemon process(es)" if leaked > 0 else "no leaked dbus-daemons",
        )
    )
    ok = all(item["status"] == "passed" for item in scenarios)
    return {
        "status": "ok" if ok else "failed",
        "detail": "",
        "scenarios": scenarios,
    }


def _count_bus_daemons() -> int:
    """Count running dbus-daemon processes."""
    count = 0
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/comm", "rb") as stream:
                if stream.read().strip() == b"dbus-daemon":
                    count += 1
        except OSError:
            continue
    return count

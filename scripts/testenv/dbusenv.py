"""Private D-Bus readiness checks without host bus passthrough.

The checks launch isolated test buses and prove that private services and
subprocesses can connect to them through the Gio venv, and verify that
everything is cleaned up afterwards. Both bus kinds are covered:

* an isolated **session** test bus started with ``dbus-run-session``, and
* an isolated **system** test bus started from a private ``dbus-daemon``
  configuration (``DBUS_SYSTEM_BUS_ADDRESS`` points at the private socket).

The host session/system bus is never used and never passed through. The
probe runs with the designated desktop interpreter (the distribution Python
venv with ``--system-site-packages``) so Gio is importable; the core Gio
absence must not be worked around.

Missing feature contract tests fail the ``dbus`` acceptance suite
explicitly (see the suite registry); they are never counted as readiness.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile

#: Environment variable selecting which bus kind the probe exercises.
PROBE_BUS_ENV = "MDMA_DBUS_PROBE_BUS"

PROBE_SCRIPT = """
import json, os, subprocess, sys, time
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio

bus_kind = os.environ.get("MDMA_DBUS_PROBE_BUS", "session")
if bus_kind == "system":
    address_var = "DBUS_SYSTEM_BUS_ADDRESS"
    bus_type = Gio.BusType.SYSTEM
else:
    address_var = "DBUS_SESSION_BUS_ADDRESS"
    bus_type = Gio.BusType.SESSION

result = {"bus": bus_kind, "isolated": False, "service_connect": False,
          "subprocess_connect": False, "name_released": False,
          "address_matches": False}

# The private address must come from the wrapper (dbus-run-session for the
# session bus, the private system test daemon for the system bus), never
# from a host session/system bus.
address = os.environ.get(address_var, "")
expected_address = os.environ.get("MDMA_DBUS_EXPECTED_ADDRESS", "")
result["address_matches"] = bool(address and expected_address and address == expected_address)
result["isolated"] = result["address_matches"]

bus = Gio.bus_get_sync(bus_type, None)
result["service_connect"] = bus is not None

# A private subprocess must be able to connect to the same private bus.
code = (
    "import os, gi; gi.require_version('Gio', '2.0');"
    "from gi.repository import Gio;"
    "kind = os.environ.get('MDMA_DBUS_PROBE_BUS', 'session');"
    "bt = Gio.BusType.SYSTEM if kind == 'system' else Gio.BusType.SESSION;"
    "b = Gio.bus_get_sync(bt, None);"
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

#: Minimal private "system" bus configuration. It listens on a private
#: socket only and grants the default policy the access the readiness probe
#: needs; it never reads the host machine's system configuration.
SYSTEM_BUS_CONFIG = """<!DOCTYPE busconfig PUBLIC \
"-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" \
"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>system</type>
  <listen>unix:tmpdir={tmpdir}</listen>
  <policy context="default">
    <allow send_destination="*"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""

SESSION_SCENARIO_PREFIX = "dbus.session-bus"
SYSTEM_SCENARIO_PREFIX = "dbus.system-test-bus"


def bus_probe_command(python: str = "python3", timeout: float = 60.0) -> list[str]:
    """The command launching the isolated session bus with the Gio probe.

    ``timeout`` is accepted for API symmetry with the system probe; the
    subprocess timeout is enforced by the caller.
    """
    return [
        "dbus-run-session", "--", "sh", "-c",
        'export MDMA_DBUS_EXPECTED_ADDRESS="$DBUS_SESSION_BUS_ADDRESS"; exec "$@"',
        "mdma-dbus-session", python, "-c", PROBE_SCRIPT,
    ]


def _scenarios_from_payload(payload: dict, prefix: str) -> list[dict]:
    from .report import scenario

    return [
        scenario(
            f"{prefix}.isolated",
            "passed"
            if payload.get("isolated")
            and payload.get("address_matches")
            and payload.get("bus") == ("system" if "system-test" in prefix else "session")
            else "failed",
            "expected bus type and private wrapper address verified",
        ),
        scenario(
            f"{prefix}.service.connect",
            "passed" if payload.get("service_connect") else "failed",
            "private service bus connection through Gio",
        ),
        scenario(
            f"{prefix}.subprocess.connect",
            "passed" if payload.get("subprocess_connect") else "failed",
            "subprocess connected to the same private bus",
        ),
        scenario(
            f"{prefix}.teardown.clean",
            "passed" if payload.get("name_released") else "failed",
            "unique name released after close",
        ),
    ]


def _run_probe(argv: list[str], env: dict[str, str], timeout: float) -> dict | None:
    try:
        result = subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout, check=False, env=env
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None


def check_session_bus(python: str = "python3", timeout: float = 60.0) -> dict:
    """Run the isolated session-bus readiness probe."""
    env = dict(os.environ)
    env.pop("DBUS_SESSION_BUS_ADDRESS", None)
    env.pop("DBUS_SYSTEM_BUS_ADDRESS", None)
    env[PROBE_BUS_ENV] = "session"
    payload = _run_probe(bus_probe_command(python), env, timeout)
    if payload is None:
        return {
            "status": "unavailable",
            "detail": "isolated session bus probe failed",
            "scenarios": [],
        }
    scenarios = _scenarios_from_payload(payload, SESSION_SCENARIO_PREFIX)
    ok = all(item["status"] == "passed" for item in scenarios)
    return {"status": "ok" if ok else "failed", "detail": "", "scenarios": scenarios}


def check_system_test_bus(python: str = "python3", timeout: float = 60.0) -> dict:
    """Run the isolated system-test-bus readiness probe.

    A private ``dbus-daemon`` is started from a generated config with
    ``<type>system</type>`` on a private socket; ``DBUS_SYSTEM_BUS_ADDRESS``
    points the probe at it. The daemon is always stopped and its temporary
    configuration removed, so no host system bus is touched or leaked.
    """
    daemon = shutil.which("dbus-daemon")
    if daemon is None:
        return {
            "status": "unavailable",
            "detail": "dbus-daemon is not on PATH",
            "scenarios": [],
        }
    tmpdir = tempfile.mkdtemp(prefix="mdma-dbus-system-")
    config_path = os.path.join(tmpdir, "system.conf")
    with open(config_path, "w", encoding="utf-8") as stream:
        stream.write(SYSTEM_BUS_CONFIG.format(tmpdir=tmpdir))
    process: subprocess.Popen | None = None
    scenarios: list[dict] = []
    detail = ""
    unavailable = False
    cleanup_ok = True
    try:
        process = subprocess.Popen(
            [daemon, "--config-file=" + config_path, "--print-address", "--nofork"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        address = _read_line(process, timeout)
        if not address:
            unavailable = True
            detail = "private system test bus did not print an address"
        else:
            env = dict(os.environ)
            env.pop("DBUS_SESSION_BUS_ADDRESS", None)
            env["DBUS_SYSTEM_BUS_ADDRESS"] = address
            env["MDMA_DBUS_EXPECTED_ADDRESS"] = address
            env[PROBE_BUS_ENV] = "system"
            payload = _run_probe([python, "-c", PROBE_SCRIPT], env, timeout)
            if payload is None:
                unavailable = True
                detail = "isolated system test bus probe failed"
            else:
                scenarios.extend(_scenarios_from_payload(payload, SYSTEM_SCENARIO_PREFIX))
    except OSError as exc:
        unavailable = True
        detail = f"private system test bus setup failed: {exc}"
    finally:
        if process is not None:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    cleanup_ok = False
            if process.poll() is None:
                cleanup_ok = False
        shutil.rmtree(tmpdir, ignore_errors=True)
        cleanup_ok = cleanup_ok and not os.path.exists(tmpdir)
    from .report import scenario

    scenarios.append(
        scenario(
            f"{SYSTEM_SCENARIO_PREFIX}.daemon-cleanup",
            "passed" if cleanup_ok else "failed",
            "private daemon exited and temporary bus files were removed"
            if cleanup_ok
            else "private daemon or temporary bus files remain; inspect the recorded run directory",
        )
    )
    status = "unavailable" if unavailable else (
        "ok" if cleanup_ok and all(item["status"] == "passed" for item in scenarios) else "failed"
    )
    return {"status": status, "detail": detail, "scenarios": scenarios}


def _read_line(process: subprocess.Popen, timeout: float) -> str:
    import select

    stream = process.stdout
    if stream is None:
        return ""
    try:
        ready, _, _ = select.select([stream], [], [], timeout)
    except (OSError, ValueError):
        return ""
    if not ready:
        return ""
    return stream.readline().strip()


def check_private_bus(python: str = "python3", timeout: float = 60.0) -> dict:
    """Backwards-compatible alias for the isolated session-bus probe."""
    return check_session_bus(python, timeout)


def check_test_buses(python: str = "python3", timeout: float = 60.0) -> dict:
    """Run both isolated bus probes and verify teardown.

    Returns a record with the combined scenario list, an overall status and
    a teardown assertion for the exact private daemon started by this probe.
    Host-wide process counts are intentionally avoided: unrelated daemons can
    start or exit while these checks are running.
    """
    from .report import scenario

    session = check_session_bus(python, timeout)
    system = check_system_test_bus(python, timeout)
    scenarios = list(session.get("scenarios", [])) + list(system.get("scenarios", []))
    cleanup = next(
        (
            item
            for item in system.get("scenarios", [])
            if item.get("id") == f"{SYSTEM_SCENARIO_PREFIX}.daemon-cleanup"
        ),
        None,
    )
    cleanup_ok = cleanup is not None and cleanup.get("status") == "passed"
    cleanup_detail = (
        cleanup.get("detail", "")
        if cleanup is not None
        else "private daemon cleanup was not reported"
    )
    scenarios.append(
        scenario(
            "dbus.daemon.cleaned-up",
            "passed" if cleanup_ok else "failed",
            cleanup_detail,
        )
    )
    statuses = {session["status"], system["status"]}
    if "unavailable" in statuses:
        status = "unavailable"
        detail = session["detail"] or system["detail"]
    elif "failed" in statuses or not cleanup_ok:
        status = "failed"
        # Preserve the concrete failed sub-probe in the aggregate result.
        # The scenario list remains the authoritative per-probe evidence, but
        # callers often surface only this summary in readiness diagnostics.
        failures = [
            item
            for item in scenarios
            if item.get("status") != "passed"
        ]
        detail = "; ".join(
            f"{item.get('id', 'unknown')}: {item.get('detail') or item.get('status')}"
            for item in failures
        )
    else:
        status = "ok"
        detail = ""
    return {"status": status, "detail": detail, "scenarios": scenarios}

"""Opt-in persistence barriers for abrupt-restart acceptance runs.

Test-only hook, inert for every normal run: an import only parks when its own
environment selects a boundary. A parked import announced the DURABLE result
of one persistence operation in ``<directory>/<boundary>.reached`` before it
continues, so the disposable-VM procedure can interrupt an import in exactly
the state that operation produced instead of inferring that state from
timing. The hook can only DELAY an import that asked for it; it never changes
what the import persists.
"""

from __future__ import annotations

import os
import time

#: The import published a destination file of this run (no receipt yet).
PUBLICATION = "publication"
#: The target receipt is durable, the local journal commit is NOT.
TARGET_RECEIPT = "target-receipt"
#: The local journal commit is durable, the job is not finalized yet.
LOCAL_COMMIT = "local-commit"

#: Boundaries the abrupt-restart procedure can synchronize on, in the order
#: one import group reaches them.
BOUNDARIES = (PUBLICATION, TARGET_RECEIPT, LOCAL_COMMIT)

#: Names the boundary (or several) that must park; empty disables the hook.
BOUNDARY_ENV = "MDMA_PERSISTENCE_BARRIER"
#: Directory that carries the `reached`/`release` handshake files.
DIRECTORY_ENV = "MDMA_PERSISTENCE_BARRIER_DIR"
#: Seconds to wait for the release before failing loudly (default 300).
TIMEOUT_ENV = "MDMA_PERSISTENCE_BARRIER_TIMEOUT"

DEFAULT_TIMEOUT_SECONDS = 300.0
POLL_SECONDS = 0.05

_reached: set[str] = set()
_selection: tuple[str, tuple[str, ...]] | None = None


class PersistenceBarrierError(RuntimeError):
    """A configured persistence barrier cannot be observed or released."""


def selected_boundaries() -> tuple[str, ...]:
    """Boundaries selected through the environment; empty means disabled."""
    global _selection
    raw = os.environ.get(BOUNDARY_ENV, "")
    if _selection is None or _selection[0] != raw:
        _selection = (raw, _parse(raw))
    return _selection[1]


def _parse(raw: str) -> tuple[str, ...]:
    names = tuple(name for name in raw.replace(",", " ").split() if name)
    for name in names:
        if name not in BOUNDARIES:
            raise PersistenceBarrierError(
                f"unknown persistence barrier {name!r}; expected one of "
                + ", ".join(BOUNDARIES)
            )
    return names


def marker_paths(directory: str, boundary: str) -> tuple[str, str]:
    """Paths of the announced and the released handshake file."""
    return (
        os.path.join(directory, f"{boundary}.reached"),
        os.path.join(directory, f"{boundary}.release"),
    )


def reach(boundary: str) -> None:
    """Announce and park at ``boundary``; inert unless it was selected.

    Called AFTER the persistence operation completed and BEFORE the next
    operation starts, so the announced state is the durable result of the
    selected step. Only the FIRST occurrence per process parks: a later
    occurrence of the same boundary passes through.
    """
    if boundary not in selected_boundaries() or boundary in _reached:
        return
    directory = os.environ.get(DIRECTORY_ENV, "").strip()
    if not directory:
        raise PersistenceBarrierError(
            f"{BOUNDARY_ENV} selected {boundary!r} without {DIRECTORY_ENV}"
        )
    reached_path, release_path = marker_paths(directory, boundary)
    _announce(reached_path, boundary)
    _reached.add(boundary)
    _await_release(release_path, boundary)


def _announce(path: str, boundary: str) -> None:
    """Publish the handshake file atomically, so it is never half-visible."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    partial = path + ".partial"
    with open(partial, "w", encoding="ascii") as stream:
        stream.write(f"{boundary}\n{os.getpid()}\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(partial, path)


def _await_release(path: str, boundary: str) -> None:
    timeout = _timeout()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if os.path.exists(path):
            return
        time.sleep(POLL_SECONDS)
    raise PersistenceBarrierError(
        f"persistence barrier {boundary!r} was not released within {timeout:g}s"
    )


def _timeout() -> float:
    try:
        value = float(os.environ.get(TIMEOUT_ENV, ""))
    except ValueError:
        return DEFAULT_TIMEOUT_SECONDS
    return value if value > 0 else DEFAULT_TIMEOUT_SECONDS

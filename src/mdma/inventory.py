"""Complete bounded inventory of a source tree.

Traversal never follows symlinks and never crosses into nested mounts.
Hidden entries are inventoried like any other entry; exclude rules mark
entries without hiding them. An unreadable directory marks the whole
inventory incomplete so whole-card coverage can never be claimed.
"""

from __future__ import annotations

import fnmatch
import os
import stat
from dataclasses import dataclass, field

from mdma.models import SEV_ERROR, SEV_WARNING, InventoryEntry, Issue


@dataclass
class InventoryResult:
    entries: list[InventoryEntry] = field(default_factory=list)
    complete: bool = True
    issues: list[Issue] = field(default_factory=list)


def _excluded(rel: bytes, patterns: list[str]) -> bool:
    import mdma.timepolicy as tp

    display = tp.os_fsdecode(rel)
    name = display.rsplit("/", 1)[-1]
    return any(
        fnmatch.fnmatch(display, pat) or fnmatch.fnmatch(name, pat) for pat in patterns
    )


def check_overlap(source: bytes, target: bytes) -> None:
    """Reject overlapping source/target roots.

    Both arguments are resolved absolute paths. Raises ``ValueError``.
    """
    src = source.rstrip(b"/") or b"/"
    tgt = target.rstrip(b"/") or b"/"
    if src == tgt or src.startswith(tgt + b"/") or tgt.startswith(src + b"/"):
        raise ValueError(
            "source and target roots overlap; planning would read and plan the same tree"
        )


def check_target_ancestors(target_root: bytes) -> list[Issue]:
    """Report symlinked target ancestors; an unsafe root must not be planned.

    A missing target root can be planned without creation, but every
    *existing* ancestor is still checked: a symlink anywhere on the path
    (for example ``.../symlink/missing``) makes the root unsafe.
    """
    issues: list[Issue] = []
    root = target_root.rstrip(b"/") or b"/"
    probe = root
    parts: list[bytes] = []
    while True:
        # Missing components are simply skipped; every existing component
        # on the path is checked (parents above a missing path still exist).
        if os.path.islink(probe):
            issues.append(
                Issue(
                    severity=SEV_ERROR,
                    code="unsafe-target-symlink",
                    message="target path component is a symlink; refusing to plan into it",
                    path=probe,
                )
            )
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        parts.append(os.path.basename(probe))
        probe = parent
    parts.reverse()
    if os.path.exists(root):
        import mdma.timepolicy as tp

        rebuilt = b"/" + b"/".join(parts)
        if rebuilt != root:
            issues.append(
                Issue(
                    severity=SEV_ERROR,
                    code="target-path-mismatch",
                    message=(
                        "target root does not match its resolved components "
                        f"({tp.os_fsdecode(root)})"
                    ),
                    path=root,
                )
            )
    return issues


def scan_tree(root: bytes, exclude_globs: list[str]) -> InventoryResult:
    """Recursively inventory ``root`` without following symlinks or mounts."""
    result = InventoryResult()

    def walk(dir_path: bytes, rel_prefix: bytes, parent_dev: int) -> None:
        try:
            names = sorted(os.listdir(dir_path))
        except OSError as exc:
            result.complete = False
            rel = rel_prefix.rstrip(b"/")
            result.entries.append(
                InventoryEntry(rel_path=rel, classification="unreadable", note=exc.strerror)
            )
            result.issues.append(
                Issue(
                    severity=SEV_ERROR,
                    code="unreadable-directory",
                    message=f"directory cannot be read: {exc.strerror}",
                    path=rel,
                )
            )
            return
        for name in names:
            if b"\x00" in name:  # pragma: no cover - impossible on POSIX
                continue
            full = dir_path + b"/" + name
            rel = rel_prefix + name
            if _excluded(rel, exclude_globs):
                result.entries.append(InventoryEntry(rel_path=rel, classification="excluded"))
                continue
            try:
                st = os.lstat(full)
            except OSError as exc:
                result.entries.append(
                    InventoryEntry(
                        rel_path=rel, classification="unreadable", note=exc.strerror
                    )
                )
                result.issues.append(
                    Issue(
                        severity=SEV_WARNING,
                        code="unreadable-entry",
                        message=f"entry cannot be inspected: {exc.strerror}",
                        path=rel,
                    )
                )
                continue
            if stat.S_ISLNK(st.st_mode):
                result.entries.append(
                    InventoryEntry(
                        rel_path=rel,
                        classification="symlink",
                        size=st.st_size,
                        mtime_ns=st.st_mtime_ns,
                        mode=st.st_mode,
                        note="not followed",
                    )
                )
                result.issues.append(
                    Issue(
                        severity=SEV_WARNING,
                        code="symlink-not-followed",
                        message="symlink reported and not traversed",
                        path=rel,
                    )
                )
                continue
            if stat.S_ISDIR(st.st_mode):
                if st.st_dev != parent_dev:
                    result.entries.append(
                        InventoryEntry(
                            rel_path=rel,
                            classification="mount",
                            mtime_ns=st.st_mtime_ns,
                            mode=st.st_mode,
                            note="nested mount not traversed",
                        )
                    )
                    result.issues.append(
                        Issue(
                            severity=SEV_WARNING,
                            code="mount-boundary",
                            message="nested filesystem reported and not traversed",
                            path=rel,
                        )
                    )
                    continue
                walk(full, rel + b"/", st.st_dev)
                continue
            if stat.S_ISREG(st.st_mode):
                result.entries.append(
                    InventoryEntry(
                        rel_path=rel,
                        classification="file",  # refined by the classifier
                        size=st.st_size,
                        mtime_ns=st.st_mtime_ns,
                        mode=st.st_mode,
                    )
                )
                continue
            # sockets, FIFOs, devices: visible but unsupported
            result.entries.append(
                InventoryEntry(
                    rel_path=rel,
                    classification="unsupported",
                    mode=st.st_mode,
                    note="special file",
                )
            )

    root = root.rstrip(b"/") or b"/"
    try:
        root_dev = os.lstat(root).st_dev
    except OSError as exc:
        raise ValueError(f"source root cannot be inspected: {exc}") from exc
    walk(root, b"", root_dev)
    result.entries.sort(key=lambda e: e.rel_path)
    return result

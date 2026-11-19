#!/usr/bin/env python3
"""Activate managed dotfiles as the current user, preserving local edits."""

import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import sys
import tempfile


DOTFILES = Path("/usr/local/share/devenv/dotfiles")


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def signature(path, previous):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return {"type": "other"}
    mode = stat.S_IMODE(info.st_mode)
    result = {"type": "file", "mode": mode}
    # An unrelated file or a file with changed permissions already conflicts.
    # Do not attempt to read it, including when the owner removed read access.
    if previous and previous.get("type") == "file" and previous.get("mode") == mode:
        try:
            result["sha256"] = checksum(path)
        except PermissionError:
            pass
    return result


def write_file(target, contents, mode):
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(contents)
        os.fchmod(stream.fileno(), mode)
    try:
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def contained_target(home, name, create=False):
    relative = PurePosixPath(name)
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ValueError(f"Ungültiges Dotfile-Ziel: {name}")
    parent = home
    for directory in relative.parts[:-1]:
        parent /= directory
        if parent.is_symlink() or parent.exists() and not parent.is_dir():
            return None
        if create:
            parent.mkdir(exist_ok=True)
    return home / relative


def activate(home, supplied):
    state_path = home / ".devenv-dotfiles.json"
    flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW
    with os.fdopen(os.open(home / ".devenv-dotfiles.lock", flags, 0o600), "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if state_path.is_symlink():
            raise ValueError(f"Symlink als Dotfile-Besitzmanifest unzulässig: {state_path}")
        previous = json.loads(state_path.read_text()) if state_path.is_file() else {}
        current = {}
        for name in previous.keys() | supplied.keys():
            desired = supplied.get(name)
            target = contained_target(home, name)
            if target is None:
                print(f"Dotfile-Konflikt: {home / name}", file=sys.stderr)
                continue
            old = previous.get(name)
            actual = signature(target, old)
            if desired is None:
                if actual == old and actual is not None:
                    target.unlink()
                elif actual is not None:
                    print(f"Dotfile-Konflikt: {target}", file=sys.stderr)
                continue
            expected = {"type": "file", "sha256": desired["sha256"], "mode": desired["mode"]}
            if actual != old:
                print(f"Dotfile-Konflikt: {target}", file=sys.stderr)
                if old is not None:
                    current[name] = old
                continue
            if actual != expected:
                target = contained_target(home, name, create=True)
                if target is None:
                    print(f"Dotfile-Konflikt: {home / name}", file=sys.stderr)
                    continue
                write_file(target, (DOTFILES / desired["file"]).read_bytes(), desired["mode"])
            current[name] = expected
        write_file(state_path, (json.dumps(current, sort_keys=True) + "\n").encode(), 0o600)


if __name__ == "__main__":
    if (DOTFILES / "manifest.json").is_file():
        activate(Path.home(), json.loads((DOTFILES / "manifest.json").read_text()))

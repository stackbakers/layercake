#!/usr/bin/env python3
"""Activate managed dotfiles as the current user, preserving local edits."""

import errno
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
        try:
            stream.write(contents)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def directory_signature(info):
    return {"device": info.st_dev, "inode": info.st_ino, "mode": stat.S_IMODE(info.st_mode)}


def contained_target(home, name, created=None):
    relative = PurePosixPath(name)
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ValueError(f"Ungültiges Dotfile-Ziel: {name}")
    parent = home
    for directory in relative.parts[:-1]:
        parent /= directory
        try:
            info = parent.lstat()
        except FileNotFoundError:
            if created is not None:
                parent.mkdir()
                created[parent.relative_to(home).as_posix()] = directory_signature(parent.lstat())
        else:
            if not stat.S_ISDIR(info.st_mode):
                return None
    return home / relative


def conflict(path):
    print(f"Dotfile-Konflikt: {path}", file=sys.stderr)


def remove_stale_files(home, previous, supplied):
    # A replacement may need to create a directory at the old file's path.
    for name in sorted(previous.keys() - supplied.keys()):
        try:
            target = contained_target(home, name)
            if target is None:
                conflict(home / name)
                continue
            actual = signature(target, previous[name])
            if actual == previous[name]:
                target.unlink()
            elif actual is not None:
                conflict(target)
        except (PermissionError, NotADirectoryError):
            conflict(home / name)


def reclaim_directories(home, directories, supplied):
    # Remove only unchanged directories created by the activator. Removing
    # deepest first lets a selected file replace the whole empty subtree.
    destinations = [PurePosixPath(name) for name in supplied]
    for name in sorted(directories, key=lambda value: (-len(PurePosixPath(value).parts), value)):
        if not any(PurePosixPath(name).is_relative_to(destination) for destination in destinations):
            continue
        try:
            target = contained_target(home, name)
            if target is None:
                continue
            info = target.lstat()
            if stat.S_ISDIR(info.st_mode) and directory_signature(info) == directories[name]:
                target.rmdir()
                del directories[name]
        except FileNotFoundError:
            del directories[name]
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EPERM, errno.ENOTEMPTY, errno.EEXIST, errno.ENOTDIR):
                raise


def install_file(home, name, desired, previous, directories):
    try:
        target = contained_target(home, name)
        if target is not None:
            actual = signature(target, previous)
            expected = {"type": "file", "sha256": desired["sha256"], "mode": desired["mode"]}
            if actual == previous:
                if actual != expected:
                    target = contained_target(home, name, directories)
                    if target is None:
                        conflict(home / name)
                        return previous
                    write_file(target, (DOTFILES / desired["file"]).read_bytes(), desired["mode"])
                return expected
    except (PermissionError, NotADirectoryError):
        pass
    conflict(home / name)
    return previous


def activate(home, supplied):
    state_path = home / ".devenv-dotfiles.json"
    flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW
    with os.fdopen(os.open(home / ".devenv-dotfiles.lock", flags, 0o600), "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if state_path.is_symlink():
            raise ValueError(f"Symlink als Dotfile-Besitzmanifest unzulässig: {state_path}")
        state = json.loads(state_path.read_text()) if state_path.is_file() else {}
        if state.get("version") == 2:
            previous, directories = state["files"], state["directories"]
        else:
            previous, directories = state, {}
        remove_stale_files(home, previous, supplied)
        reclaim_directories(home, directories, supplied)
        files = {}
        for name, desired in sorted(supplied.items()):
            result = install_file(home, name, desired, previous.get(name), directories)
            if result is not None:
                files[name] = result
        state = {"version": 2, "files": files, "directories": directories}
        write_file(state_path, (json.dumps(state, sort_keys=True) + "\n").encode(), 0o600)


if __name__ == "__main__":
    if (DOTFILES / "manifest.json").is_file():
        activate(Path.home(), json.loads((DOTFILES / "manifest.json").read_text()))

"""Repository lock, process identity, snapshots and durable run artifacts."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import time
from .config import DeliveryError, atomic_json, read_json, within
from .contracts import normalize_state

EXCLUDED = {'.git', '.local', 'node_modules', '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache'}


def identity(pid):
    try:
        data = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        return None if data[0] == 'Z' else data[19]
    except (OSError, IndexError):
        return None


def alive(owner):
    return bool(owner and identity(owner['pid']) == owner.get('start') and owner.get('start'))


class RepoLock:
    """Stable inode flock: stale metadata is diagnostic, never an unlock signal."""
    def __init__(self, repo, run_id):
        self.repo, self.run_id = repo, run_id
        self.stream = None

    def __enter__(self):
        self.repo.data.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.stream = open(self.repo.data / 'lock', 'a+')
        try:
            fcntl.flock(self.stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self.stream.close()
            raise DeliveryError('BLOCKED: ein Runner besitzt den Repository-Lock', 5) from exc
        self.stream.seek(0)
        old = self.stream.read()
        if old:
            previous = json.loads(old)
            run = self.repo.data / 'runs' / previous['run_id'] / 'state.json'
            if run.exists():
                child = read_json(run).get('active_process')
                if alive(child):
                    self.__exit__(None, None, None)
                    raise DeliveryError('BLOCKED: verwaister Agent läuft noch; gezielt cancel ausführen', 5)
        self.stream.seek(0)
        self.stream.truncate()
        json.dump({'pid': os.getpid(), 'start': identity(os.getpid()), 'run_id': self.run_id}, self.stream)
        self.stream.flush()
        return self

    def __exit__(self, *args):
        if self.stream and not self.stream.closed:
            fcntl.flock(self.stream, fcntl.LOCK_UN)
            self.stream.close()


def files(root):
    p = subprocess.run(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], cwd=root, capture_output=True, check=True)
    result = {}
    for raw in sorted(set(p.stdout.split(b'\0')) - {b''}):
        name = os.fsdecode(raw)
        if name == '.agent-delivery/config.local.json' or EXCLUDED.intersection(Path(name).parts):
            continue
        path = root / name
        if path.is_symlink():
            # Bindings and imports must not follow a symlink out of the checkout.
            within(root, name)
            result[name] = {'kind': 'symlink', 'value': os.readlink(path)}
        elif path.is_file():
            result[name] = {'kind': 'file', 'hash': hashlib.sha256(path.read_bytes()).hexdigest(), 'mode': stat.S_IMODE(path.stat().st_mode)}
        elif path.exists():
            raise DeliveryError('Submodule/Spezialdatei im Snapshot nicht unterstützt: ' + name)
    return result


def digest(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def snapshot(root):
    return digest(files(root))


class Journal:
    def __init__(self, repo, run_id):
        if not run_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in run_id):
            raise DeliveryError('Ungültige Run-ID')
        self.path = repo.data / 'runs' / run_id
        self.state_path = self.path / 'state.json'

    def load(self):
        return normalize_state(read_json(self.state_path))

    def save(self, state):
        normalized=normalize_state(state)
        if self.state_path.exists():
            original=read_json(self.state_path)
            normalize_state(original)  # Unknown versions must never be overwritten.
            if 'supervisor' in original.get('config', {}):
                attached_backup = self.path/'migration-backups'/'attached-config-state.json'
                if not attached_backup.exists():
                    atomic_json(attached_backup, original)
            backup=self.path/'migration-backups'/'state-v1.json'
            if original.get('state_version',1)==1 and not backup.exists():
                atomic_json(backup,original)
        atomic_json(self.state_path, normalized)

    def event(self, kind, **fields):
        self.path.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Only normalized metadata; never raw model streams or reasoning.
        with open(self.path / 'events.jsonl', 'a', opener=lambda p, f: os.open(p, f, 0o600)) as stream:
            stream.write(json.dumps({'time': time.time(), 'type': kind, **fields}, ensure_ascii=False) + '\n')
            stream.flush()
            os.fsync(stream.fileno())

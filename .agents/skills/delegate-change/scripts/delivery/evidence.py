"""Private bounded attempt evidence surviving disposable source cleanup."""
import hashlib
import os
from pathlib import Path
from .config import atomic_json, DeliveryError

STREAM_LIMIT = 64 * 1024 * 1024
RUN_LIMIT = 16 * 1024 * 1024 * 1024


def retained_bytes(evidence_root):
    evidence_root=Path(evidence_root)
    roots=[evidence_root]
    if evidence_root.name=='evidence': roots.append(evidence_root.parent/'homes')
    total=0
    for root in roots:
        if not root.exists(): continue
        for directory, dirs, names in os.walk(root, followlinks=False):
            folder=Path(directory)
            # Only the reproducible Codex catalog cache in a worker home is exempt.
            if root.name=='homes' and folder.relative_to(root).parts[1:]==('.codex','cache'):
                dirs[:]=[name for name in dirs if name!='remote_plugin_catalog']
            for name in names:
                path=folder/name
                if path.is_file() and not path.is_symlink(): total+=path.stat().st_size
    return total


def ensure_capacity(evidence_root):
    used=retained_bytes(evidence_root)
    if used>=RUN_LIMIT:
        raise DeliveryError(f'EVIDENCE_LIMIT: retained run evidence capacity exhausted ({used}/{RUN_LIMIT} bytes; evidence and homes excluding reproducible catalog caches)',5)
    return used



class Evidence:
    def __init__(self, directory, metadata=None, limit=STREAM_LIMIT, run_limit=RUN_LIMIT):
        self.path=Path(directory)
        self.path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.path.mkdir(mode=0o700)
        os.chmod(self.path,0o700)
        self.metadata=metadata or {}
        used=retained_bytes(self.path.parent)
        if used>=run_limit:
            raise DeliveryError('EVIDENCE_LIMIT: retained run evidence capacity exhausted',5)
        self.limit=max(0,min(limit,run_limit-used))
        self.size=0
        self.error=None
        self.streams={}
        self.hashes={name:hashlib.sha256() for name in ('stdout','stderr')}
        try:
            for name in self.hashes:
                fd=os.open(self.path/(name+'.log'),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                self.streams[name]=os.fdopen(fd,'wb',buffering=0)
        except BaseException:
            for stream in self.streams.values(): stream.close()
            raise

    def append(self,name,chunk):
        remaining=max(0,self.limit-self.size)
        retained=chunk[:remaining]
        try:
            written=self.streams[name].write(retained)
            self.hashes[name].update(retained[:written])
            self.size+=written
            if written!=len(retained):
                self.error='evidence-storage-error'
                return False
        except OSError:
            self.error='evidence-storage-error'
            return False
        if len(retained)!=len(chunk):
            self.error='evidence-limit'
            return False
        return True

    def finish(self,status,exit_code,seconds):
        for stream in self.streams.values():
            try:
                stream.flush()
                os.fsync(stream.fileno())
            except OSError:
                self.error='evidence-storage-error'
            finally:
                try: stream.close()
                except OSError: self.error='evidence-storage-error'
        manifest={'schema_version':1,**self.metadata,'status':status,'exit_code':exit_code,
                  'seconds':seconds,'bytes':self.size,'incomplete':bool(self.error) or status!='completed',
                  'error':self.error,'streams':{name:{'path':name+'.log','sha256':digest.hexdigest()} for name,digest in self.hashes.items()}}
        try:
            atomic_json(self.path/'manifest.json',manifest)
        except OSError as exc:
            raise DeliveryError('EVIDENCE_STORAGE_FAILED: private evidence manifest unavailable',7) from exc
        return manifest


def collect_reports(source, attempt, declared, limit=128*1024*1024):
    """Copy only declared non-link regular reports before source cleanup."""
    import stat
    source=Path(source)
    attempt=Path(attempt)
    destination=attempt/'reports'
    destination.mkdir(mode=0o700,exist_ok=True)
    entries=[]
    total=0
    errors=[]
    run_used=retained_bytes(attempt.parent)
    allowance=min(limit,max(0,RUN_LIMIT-run_used))
    for ordinal,relative in enumerate(declared):
        try:
            path=Path(relative)
            if path.is_absolute() or '..' in path.parts or not path.parts:
                raise ValueError('unsafe-report-path')
            current=source
            for part in path.parts:
                current=current/part
                if current.is_symlink(): raise ValueError('report-symlink')
            if not current.exists(): raise ValueError('missing-report')
            candidates=[current]
            if current.is_dir(): candidates.extend(current.rglob('*'))
            for item in candidates:
                if item.is_symlink(): raise ValueError('report-symlink')
                mode=item.stat().st_mode
                if stat.S_ISDIR(mode): continue
                if not stat.S_ISREG(mode): raise ValueError('special-report-file')
                size=item.stat().st_size
                if total+size>allowance: raise ValueError('report-capacity')
                target=destination/str(ordinal)/item.relative_to(source)
                target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                # Each path component beneath the private attempt must stay private.
                for parent in target.parents:
                    if parent==attempt: break
                    os.chmod(parent,0o700)
                digest=hashlib.sha256()
                with item.open('rb') as incoming, os.fdopen(os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as outgoing:
                    copied=0
                    while chunk:=incoming.read(65536):
                        copied+=len(chunk)
                        if total+copied>allowance: raise ValueError('report-capacity')
                        outgoing.write(chunk)
                        digest.update(chunk)
                total+=copied
                entries.append({'path':target.relative_to(attempt).as_posix(),'sha256':digest.hexdigest(),'bytes':copied})
        except (OSError,ValueError) as exc:
            errors.append({'report_index':ordinal,'reason':str(exc) if isinstance(exc,ValueError) else 'report-storage-error'})
            total=sum(p.stat().st_size for p in destination.rglob('*') if p.is_file() and not p.is_symlink())
    record={'files':entries,'bytes':total,'incomplete':bool(errors),'errors':errors}
    atomic_json(attempt/'reports.json',record)
    return record


def durable_artifacts(run_path, paths):
    """Seal run-local evidence before its metadata transaction; reject links/mutation."""
    from .sqlite_store import sync_directory
    run_path = Path(run_path)
    entries = []
    directories = {run_path, run_path.parent}
    for relative in paths:
        relative = Path(relative)
        if relative.is_absolute() or '..' in relative.parts:
            raise DeliveryError('EVIDENCE_INVALID: unsafe artifact path', 5)
        current = run_path
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                raise DeliveryError('EVIDENCE_INVALID: symlink artifact', 5)
        candidates = list(current.rglob('*')) if current.is_dir() else [current]
        for path in candidates:
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise DeliveryError('EVIDENCE_INVALID: missing or special artifact', 5)
            directories.update(path.parents)
            if path.is_dir():
                directories.add(path)
                continue
            with path.open('rb') as stream:
                digest = hashlib.sha256(stream.read()).hexdigest()
                os.fsync(stream.fileno())
            entries.append({'path': path.relative_to(run_path).as_posix(), 'sha256': digest})
        # Validate the executor's original stream/report hashes, not just current bytes.
        if current.is_dir() and (current/'manifest.json').exists():
            from .config import read_json
            manifest = read_json(current/'manifest.json')
            for entry in manifest['streams'].values():
                if hashlib.sha256((current/entry['path']).read_bytes()).hexdigest() != entry['sha256']:
                    raise DeliveryError('EVIDENCE_INVALID: stream hash mismatch', 5)
            if (current/'reports.json').exists():
                for entry in read_json(current/'reports.json')['files']:
                    if hashlib.sha256((current/entry['path']).read_bytes()).hexdigest() != entry['sha256']:
                        raise DeliveryError('EVIDENCE_INVALID: report hash mismatch', 5)
    for directory in sorted(directories, key=lambda p: len(p.parts), reverse=True):
        if directory == run_path.parent or directory.is_relative_to(run_path):
            sync_directory(directory)
    return sorted(entries, key=lambda entry: entry['path'])


def verify_artifacts(run_path, entries):
    run_path = Path(run_path)
    for entry in entries:
        relative = Path(entry['path'])
        if relative.is_absolute() or '..' in relative.parts:
            raise DeliveryError('EVIDENCE_INVALID: unsafe receipt path', 5)
        path = run_path
        for part in relative.parts:
            path = path/part
            if path.is_symlink():
                raise DeliveryError('EVIDENCE_INVALID: receipt symlink', 5)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
            raise DeliveryError('EVIDENCE_INVALID: missing or altered receipt artifact', 5)

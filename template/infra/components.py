#!/usr/bin/env python3
"""Materialize fixed Git components transactionally with explicit ownership."""
import argparse
import base64
import fcntl
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tempfile
import uuid
from urllib.parse import urlsplit

INTERFACE = 1
LOCK = '.components.lock.json'
FORBIDDEN = {'.git', '.local', '.agent-delivery', '.ssh', '.codex', 'node_modules', '__pycache__', 'secrets.env', '.env', '.cache', '.venv', '.DS_Store', 'auth.json', 'transport.sqlite3'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def safe_path(value):
    path = PurePosixPath(value)
    if (not value or path.is_absolute() or '..' in path.parts or '\\' in value
            or any(ord(c) < 32 for c in value)
            or any(p in FORBIDDEN or p.startswith('.env.') and p != '.env.example' for p in path.parts)):
        raise ValueError('Forbidden component path: ' + value)
    return path


def git(repo, *args):
    result = subprocess.run(['git', '-C', str(repo), *args], capture_output=True)
    if result.returncode:
        raise ValueError('Component Git operation failed: ' + args[0])
    return result.stdout


def files_at(source, ref, kind, name, variant):
    if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}|v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)', ref):
        raise ValueError('Component ref must be a full commit or explicit stable release')
    address = urlsplit(source)
    if source.startswith('-') or address.password or (address.scheme in ('http', 'https') and address.username) or any(ord(c) < 32 for c in source):
        raise ValueError('Unsafe component source; use credential management')
    if kind not in ('tools', 'personal', 'skill') or not re.fullmatch('[a-z][a-z0-9-]*', name):
        raise ValueError('Unknown component kind/name')
    if kind == 'skill' and name == 'template-update':
        raise ValueError('template-update belongs to the template release')
    with tempfile.TemporaryDirectory(prefix='component-source-') as temporary:
        repo = Path(temporary) / 'source'
        result = subprocess.run(['git', 'clone', '--quiet', '--no-checkout', '--', source, str(repo)], capture_output=True)
        if result.returncode:
            raise ValueError('Component source unavailable')
        commit = git(repo, 'rev-parse', '--verify', ref + '^{commit}').decode().strip()
        manifest = f'packages/{name}.json' if kind == 'skill' else 'component.json'
        document = json.loads(git(repo, 'show', commit + ':' + manifest))
        allowed = {'interface','kind','name','files','variants','capabilities','compose','build','commands'}
        if set(document) - allowed:
            raise ValueError('Unknown component manifest fields')
        if not isinstance(document.get('files'),list) or not document['files'] or not all(isinstance(p,str) for p in document['files']):
            raise ValueError('Component files must be an explicit nonempty list')
        for field in ('variants','capabilities','compose','build'):
            if field in document and (not isinstance(document[field],list) or not all(isinstance(item,str) for item in document[field])):
                raise ValueError('Invalid component manifest field: ' + field)
        if not isinstance(document.get('commands',{}),dict):
            raise ValueError('Component commands must be a mapping')
        if document.get('interface') != INTERFACE or document.get('kind') != kind:
            raise ValueError('Incompatible component; requires integration interface ' + str(document.get('interface')))
        if kind == 'skill' and document.get('name') != name:
            raise ValueError('Package name mismatch')
        if variant not in document.get('variants', ['debian', 'alpine', 'custom']):
            raise ValueError('Component does not support variant: ' + variant)
        if set(document.get('capabilities', [])) - {'docker-host'}:
            raise ValueError('Unknown component capability')
        result = {}
        for filename in document['files']:
            safe_path(filename)
            if kind == 'skill':
                if filename.startswith('skills/' + name + '/'):
                    target = '.agents/' + filename
                elif filename.startswith('.claude/skills/' + name + '/'):
                    target = filename
                else:
                    raise ValueError('File outside selected skill package')
            else:
                target = '.vendor/' + kind + '/' + filename
            entry = git(repo, 'ls-tree', commit, '--', filename).decode().split()
            if len(entry) < 3 or entry[0] not in ('100644', '100755'):
                raise ValueError('Only regular committed component files allowed: ' + filename)
            if target in result:
                raise ValueError('Duplicate component file')
            result[target] = (git(repo, 'show', commit + ':' + filename), entry[0])
        fragments = {'compose': [], 'packages': [], 'commands': {}}
        def materialized(filename):
            target = '.agents/' + filename if filename.startswith('skills/') else filename
            if target not in result:
                raise ValueError('Integration fragment is not an allowed package file')
            return target, json.loads(result[target][0])
        for filename in document.get('compose', []):
            target, fragment = materialized(filename)
            if set(fragment) != {'services'} or set(fragment['services']) != {'dev'} or set(fragment['services']['dev']) - {'environment'}:
                raise ValueError('Unknown compose fragment interface')
            if not isinstance(fragment['services']['dev'].get('environment', {}), dict):
                raise ValueError('Compose fragment environment must be a mapping')
            fragments['compose'].append(target)
        for filename in document.get('build', []):
            target, fragment = materialized(filename)
            if set(fragment) - {'debian', 'alpine'}:
                raise ValueError('Unknown build fragment variant')
            packages = fragment.get(variant, [])
            if not isinstance(packages, list) or not all(isinstance(p, str) and re.fullmatch('[a-z0-9][a-z0-9+.-]*', p) for p in packages):
                raise ValueError('Unsafe build package name')
            fragments['packages'].extend(packages)
        for command, filename in document.get('commands', {}).items():
            if not re.fullmatch('[a-z][a-z0-9-]*', command):
                raise ValueError('Unsafe integration command')
            target = '.agents/' + filename
            if target not in result or result[target][1] != '100755':
                raise ValueError('Integration command is not an allowed executable')
            fragments['commands'][command] = target
        return dict(source=source, revision=commit, interface=INTERFACE, kind=kind, name=name,
                    capabilities=document.get('capabilities', []), integration=fragments,
                    image_digests=sorted({image.decode() for filename,(data,mode) in result.items()
                        if Path(filename).name.startswith('Dockerfile')
                        for image in re.findall(rb'(?m)^FROM ([A-Za-z0-9][A-Za-z0-9/_.:-]*@sha256:[0-9a-f]{64})(?:\s|$)',data)})), result


def read_lock(root):
    path = root / LOCK
    if path.is_symlink():
        raise ValueError('Component lock may not be a symlink')
    if not path.exists():
        return dict(interface=INTERFACE, components={})
    lock = json.loads(path.read_text())
    if lock['interface'] != INTERFACE:
        raise ValueError('Unsupported installed component interface')
    for key,component in lock['components'].items():
        kind=component.get('kind');name=component.get('name')
        if kind not in ('tools','personal','skill') or not isinstance(name,str) or not re.fullmatch('[a-z][a-z0-9-]*',name) or key!=kind+':'+name or kind=='skill' and name=='template-update':
            raise ValueError('Invalid installed component ownership')
        prefixes = ('.agents/skills/'+name+'/', '.claude/skills/'+name+'/') if kind=='skill' else ('.vendor/'+kind+'/',)
        for path,entry in component['files'].items():
            if not path.startswith(prefixes) or entry.get('mode') not in ('100644','100755') or not re.fullmatch('[0-9a-f]{64}',entry.get('sha256','')):
                raise ValueError('Invalid installed component path/hash/mode')
            safe_path(path)
    return lock


def protected_path(root, name):
    safe_path(name)
    path = root / name
    check = path
    while check != root:
        if check.is_symlink():
            raise ValueError('Component path contains a symlink: ' + name)
        check = check.parent
    return path


def verify(root, lock=None):
    root = Path(root).resolve()
    lock = lock or read_lock(root)
    for component in lock['components'].values():
        for name, entry in component['files'].items():
            path = protected_path(root, name)
            if not path.is_file() or digest(path.read_bytes()) != entry['sha256'] or (path.stat().st_mode & 0o777) != int(entry['mode'][-3:],8):
                raise ValueError('Locally changed imported file: ' + name)
    return lock


def _install(root, selections, variant='debian'):
    """Resolve/check ALL selections and collisions before changing any managed file."""
    root = Path(root).resolve()
    legacy_temp = root / (LOCK + '.tmp')
    if legacy_temp.exists() or legacy_temp.is_symlink():
        raise ValueError('Component transaction temporary path exists; preserving it')
    old = verify(root)
    lock = json.loads(json.dumps(old))
    changes = {}
    old_paths = {}
    for selection in selections:
        component, files = files_at(selection['source'], selection['ref'], selection['kind'], selection['name'], variant)
        key = component['kind'] + ':' + component['name']
        if key in changes:
            raise ValueError('Duplicate selected component')
        previous = old['components'].get(key, {})
        old_paths[key] = set(previous.get('files', {}))
        owners = {path: owner for owner, item in old['components'].items() for path in item['files']}
        # Skill directory itself is owned; reject foreign files even if upstream
        # currently does not contain their names (prevents mixed ownership).
        if component['kind'] == 'skill':
            for prefix in ('.agents/skills/' + component['name'], '.claude/skills/' + component['name']):
                directory = protected_path(root, prefix)
                if directory.exists():
                    for path in directory.rglob('*'):
                        if path.is_file() or path.is_symlink():
                            relative = path.relative_to(root).as_posix()
                            if relative not in old_paths[key]:
                                raise ValueError('Own project skill collision: ' + prefix)
        for name in files:
            path = protected_path(root, name)
            if (path.exists() and name not in old_paths[key]) or name in owners and owners[name] != key:
                raise ValueError('Component ownership collision: ' + name)
        component['files'] = {name: dict(sha256=digest(data), mode=mode) for name, (data, mode) in files.items()}
        lock['components'][key] = component
        changes[key] = files
    command_owners = {}
    for key,component in lock['components'].items():
        for command in component.get('integration',{}).get('commands',{}):
            if command in command_owners:
                raise ValueError('Integration command collision: ' + command)
            command_owners[command] = key
    # Prepare complete transaction; keep recovery data until every replacement is
    # installed. A handled I/O failure restores previous files and lock verbatim.
    operations = {}
    for key, files in changes.items():
        for name in old_paths[key] - files.keys():
            operations[name] = None
        operations.update(files)
    for name in operations:
        protected_path(root, name)
    saved = {name: ((root / name).read_bytes(), stat.S_IMODE((root / name).stat().st_mode)) if (root / name).exists() else None for name in operations}
    lock_path = root / LOCK
    lock_before = lock_path.read_bytes() if lock_path.exists() else None
    journal = root / '.local/components-transaction.json'
    if journal.exists() or journal.is_symlink():
        raise ValueError('Pending component transaction must be recovered')
    serialized = {name: None if item is None else dict(data=base64.b64encode(item[0]).decode(), mode=item[1]) for name,item in saved.items()}
    intended = {name: None if item is None else dict(sha256=digest(item[0]), mode=0o755 if item[1] == '100755' else 0o644) for name,item in operations.items()}
    new_lock = (json.dumps(lock, indent=2, sort_keys=True) + '\n').encode()
    staging_name = 'components-staging-' + uuid.uuid4().hex
    staging = root / '.local' / staging_name
    # Publish only a complete journal, with no replacement of a foreign path.
    # A killed writer may leave private staging, but no pending transaction.
    staging.mkdir(mode=0o700)
    private_journal = staging / 'journal.json'
    fd = os.open(private_journal, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd,'w') as stream:
        json.dump(dict(files=serialized, intended=intended, staging=staging_name,
                       lock_before=None if lock_before is None else base64.b64encode(lock_before).decode(),
                       lock_before_mode=None if lock_before is None else stat.S_IMODE(lock_path.stat().st_mode),
                       lock_after=digest(new_lock), lock_after_mode=0o644),stream)
        stream.flush(); os.fsync(stream.fileno())
    os.link(private_journal, journal)
    directory = os.open(journal.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    try:
        for name, item in operations.items():
            path = root / name
            if item is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(path, item[0], 0o755 if item[1] == '100755' else 0o644, staging)
        atomic_write(lock_path, new_lock, 0o644, staging)
        journal.unlink()
        shutil.rmtree(staging)
    except BaseException:
        # The same durable recovery path handles exceptions and killed writers.
        _recover(root)
        raise
    return lock


def atomic_write(path, data, mode, staging):
    """Partial writes stay in private staging; published imports are old or new."""
    temporary = staging / uuid.uuid4().hex
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    temporary.write_bytes(data)
    temporary.chmod(mode)
    with temporary.open('rb') as stream:
        os.fsync(stream.fileno())
    temporary.replace(path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _recover(root):
    root = Path(root).resolve()
    journal = root / '.local/components-transaction.json'
    if not journal.exists():
        return
    if journal.is_symlink():
        raise ValueError('Transaction journal may not be a symlink')
    saved = json.loads(journal.read_text())
    previous = saved['lock_before']
    before = None if previous is None else base64.b64decode(previous)
    current_lock = protected_path(root, LOCK)
    allowed_locks = {(saved['lock_after'], saved['lock_after_mode']), None if before is None else (digest(before), saved['lock_before_mode'])}
    actual_lock = (digest(current_lock.read_bytes()), stat.S_IMODE(current_lock.stat().st_mode)) if current_lock.exists() else None
    if actual_lock not in allowed_locks:
        raise ValueError('Foreign changes after interrupted component transaction')
    # Validate ALL current files before restoring any interrupted write.
    for name,item in saved['files'].items():
        if not name.startswith(('.vendor/tools/', '.vendor/personal/', '.agents/skills/', '.claude/skills/')) or name.startswith(('.agents/skills/template-update/', '.claude/skills/template-update/')):
            raise ValueError('Recovery path outside imported ownership')
        path = protected_path(root,name)
        intended = saved['intended'][name]
        allowed = {None if intended is None else (intended['sha256'], intended['mode']),
                   None if item is None else (digest(base64.b64decode(item['data'])), item['mode'])}
        actual = (digest(path.read_bytes()), stat.S_IMODE(path.stat().st_mode)) if path.exists() else None
        if actual not in allowed:
            raise ValueError('Foreign file change blocks transaction recovery: ' + name)
    staging_name = saved.get('staging')
    if not isinstance(staging_name,str) or not re.fullmatch('components-staging-[0-9a-f]{32}',staging_name):
        raise ValueError('Invalid component recovery staging ownership')
    staging = root / '.local' / staging_name
    if staging.is_symlink():
        raise ValueError('Recovery staging may not be a symlink')
    staging.mkdir(mode=0o700,exist_ok=True)
    for name,item in saved['files'].items():
        path = root / name
        if item is None:
            path.unlink(missing_ok=True)
        else:
            data = base64.b64decode(item['data'])
            if not path.exists() or path.read_bytes()!=data or stat.S_IMODE(path.stat().st_mode) != item['mode']:
                path.parent.mkdir(parents=True,exist_ok=True)
                atomic_write(path,data,item['mode'],staging)
    if before is None:
        current_lock.unlink(missing_ok=True)
    elif not current_lock.exists() or current_lock.read_bytes()!=before or stat.S_IMODE(current_lock.stat().st_mode)!=saved['lock_before_mode']:
        atomic_write(current_lock,before,saved['lock_before_mode'],staging)
    journal.unlink()
    shutil.rmtree(staging)


@contextmanager
def operation_lock(root):
    root = Path(root).resolve()
    local = root / '.local'
    if local.is_symlink():
        raise ValueError('Local component state may not be a symlink')
    local.mkdir(mode=0o700,exist_ok=True)
    path = local / 'components-update.lock'
    if path.is_symlink():
        raise ValueError('Component lock may not be a symlink')
    with path.open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another component update is active')
        yield root


def recover(root):
    with operation_lock(root) as root:
        _recover(root)


def install(root, selections, variant='debian'):
    with operation_lock(root) as root:
        _recover(root)
        return _install(root,selections,variant)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('verify', 'update', 'recover'))
    parser.add_argument('--project', type=Path, default=Path.cwd())
    parser.add_argument('--kind', choices=('tools', 'personal', 'skill'))
    parser.add_argument('--name'); parser.add_argument('--source'); parser.add_argument('--ref')
    parser.add_argument('--variant', choices=('debian', 'alpine', 'custom'), default='debian')
    args = parser.parse_args()
    try:
        if args.action == 'recover':
            recover(args.project)
        elif args.action == 'verify':
            verify(args.project)
        else:
            if not all((args.kind, args.name, args.source, args.ref)):
                raise ValueError('update requires --kind --name --source --ref')
            install(args.project, [dict(kind=args.kind, name=args.name, source=args.source, ref=args.ref)], args.variant)
        print('Component provenance and ownership OK')
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, 'components: ' + str(exc) + '\n')


if __name__ == '__main__':
    main()

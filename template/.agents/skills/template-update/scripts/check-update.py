#!/usr/bin/env python3
"""Read-only guards for the template-update skill; never render or change Git refs."""
import argparse
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import re
import subprocess
import stat
import sys
import tempfile
from urllib.parse import urlsplit

import yaml


COPIER_VERSION = '9.19.1'
RELEASE = re.compile(r'v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)')
HASH = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})')
MARKER = re.compile(rb'(?m)^(?:<{7,}|={7,}|>{7,}|\|{7,})(?: |\r?$)')
PROJECT_REVIEW = '.agents/skills/project-review'
BULK_TEMPLATE_UPDATE = '.agents/skills/bulk-template-update'


def marker_conflict(data):
    # A separator alone is ordinary RST, Markdown or tabular data. Opening,
    # closing and diff3 ancestor markers remain suspicious, even if incomplete.
    return any(match.group().startswith((b'<', b'>', b'|'))
               for match in MARKER.finditer(data))


def read_blob(batch, oid):
    batch.stdin.write(oid + b'\n')
    batch.stdin.flush()
    header = batch.stdout.readline().split()
    if len(header) != 3 or header[:2] != [oid, b'blob']:
        raise ValueError('Git could not read a blob while checking for conflict markers.')
    content = batch.stdout.read(int(header[2]))
    if batch.stdout.read(1) != b'\n':
        raise ValueError('Git returned an incomplete blob while checking for conflict markers.')
    return content


def diff_check(root, *args):
    result = subprocess.run(['git', '-C', str(root), 'diff', *args, '--check'],
                            capture_output=True, env={**os.environ, 'LC_ALL': 'C'})
    # Git also calls an added RST underline a leftover conflict marker. Marker
    # safety is checked separately in BOTH index and worktree below; retain all
    # whitespace diagnostics and unknown failures, including command errors.
    diagnostics = result.stdout.splitlines()
    marker_only = diagnostics and all(re.fullmatch(
        rb'.*:[0-9]+: leftover conflict marker', line) for line in diagnostics)
    if result.returncode and not (result.returncode == 2 and marker_only and not result.stderr):
        raise ValueError('Git diff check failed. Check whitespace and Git diagnostics.')


def git_environment():
    configured = os.environ.get('GIT_ALLOW_PROTOCOL', 'file:git:http:https:ssh').split(':')
    protocols = ':'.join(name for name in ('file', 'git', 'http', 'https', 'ssh') if name in configured)
    return {**os.environ, 'GIT_ALLOW_PROTOCOL': protocols, 'GIT_TERMINAL_PROMPT': '0', 'GIT_NO_REPLACE_OBJECTS': '1'}


def git(root, *args):
    result = subprocess.run(['git', '-C', str(root), *args], text=True, capture_output=True,
                            env=git_environment())
    if result.returncode:
        # Git errors can echo a credential-bearing URL; do not relay stderr.
        raise ValueError(f'Git check failed: {args[0]}')
    return result.stdout.strip()


def tools():
    if sys.version_info < (3, 10):
        raise ValueError('Python >=3.10 is required.')
    try:
        installed = version('copier')
    except PackageNotFoundError as exc:
        raise ValueError(f'Copier {COPIER_VERSION} is missing.') from exc
    if installed != COPIER_VERSION:
        raise ValueError(f'Exactly Copier {COPIER_VERSION} is required.')
    numbers = re.search(r'(\d+)\.(\d+)', git(Path.cwd(), '--version'))
    if not numbers or tuple(map(int, numbers.groups())) < (2, 27):
        raise ValueError('Git >=2.27 is required.')


def repository(project):
    root = Path(git(project, 'rev-parse', '--show-toplevel')).resolve()
    if root != Path(project).resolve():
        raise ValueError('Specify the project root explicitly.')
    branch = git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD')
    for name in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD',
                 'rebase-merge', 'rebase-apply', 'sequencer', 'BISECT_START'):
        path = Path(git(root, 'rev-parse', '--git-path', name))
        if not path.is_absolute():
            path = root / path
        if path.exists():
            raise ValueError(f'Another Git operation is in progress: {name}. Leave it untouched.')
    return root, branch


def mapping(text):
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError('Invalid YAML. Check the contents before continuing.') from exc
    if not isinstance(data, dict):
        raise ValueError('No valid Copier baseline or configuration. Clarify the migration.')
    return data


def answers(text):
    data = mapping(text)
    source = data.get('_src_path')
    if not isinstance(source, str) or not source or source.startswith('-') or any(
            ord(char) < 32 for char in source):
        raise ValueError('No valid Copier source. Migration is required.')
    address = urlsplit(source)
    if address.password is not None or (address.scheme in ('http', 'https') and address.username):
        raise ValueError('Credentials are not allowed in the source address.')
    if any(not isinstance(data.get(key), str) for key in ('_commit', '_source_commit', 'project_name')):
        raise ValueError('Copier metadata must be strings. Clarify the migration.')
    if not RELEASE.fullmatch(data['_commit']) or not HASH.fullmatch(data['_source_commit']):
        raise ValueError('No verified release baseline. Migration is required.')
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', data['project_name']):
        raise ValueError('Missing or invalid project name.')
    return data


def read_answers(root):
    path = root / '.copier-answers.yml'
    if not path.is_file() or path.is_symlink():
        raise ValueError('Missing Copier metadata. Offer a separate migration.')
    return answers(path.read_text())


def compatible(source, commit):
    config = mapping(git(source, 'show', f'{commit}:copier.yml'))
    interface = config.get('_devenv_interface', 1)
    if interface not in (1, 2, 3):
        raise ValueError('Incompatible template interface. Explicit migration is required.')
    if config.get('_subdirectory') != 'template' or str(
            config.get('_min_copier_version')) != COPIER_VERSION:
        raise ValueError('Release is incompatible with the supported Copier or template interface.')
    if any(config.get(key) for key in ('_tasks', '_migrations', '_jinja_extensions')):
        raise ValueError('Release requires unapproved execution. Do not enable --trust.')
    git(source, 'cat-file', '-e', f'{commit}:template/.copier-answers.yml.jinja')
    return interface


def release_tuple(ref):
    match = RELEASE.fullmatch(ref)
    if not match:
        raise ValueError('A stable vMAJOR.MINOR.PATCH release is required.')
    return tuple(map(int, match.groups()))


def legacy_basis(project, old_commit):
    """Validate the Git part of an explicitly supplied legacy provenance proof."""
    tools()
    root, original = repository(project)
    if git(root, 'status', '--porcelain=v1', '--untracked-files=all'):
        raise ValueError('Dirty worktree or index. Do not start migration.')
    if not isinstance(old_commit, str) or not HASH.fullmatch(old_commit):
        raise ValueError('Missing verified old template commit. Clarify provenance with the user.')
    git(root, 'cat-file', '-e', f'{old_commit}^{{commit}}')
    git(root, 'merge-base', '--is-ancestor', old_commit, 'HEAD')
    return dict(project=str(root), original_branch=original,
                project_commit=git(root, 'rev-parse', 'HEAD'), legacy_commit=old_commit,
                legacy_tree=git(root, 'rev-parse', f'{old_commit}^{{tree}}'))



def protected(name, *, managed_bulk=True):
    if managed_bulk and name.startswith(BULK_TEMPLATE_UPDATE + '/'):
        return False
    return (name in ('compose.yaml', 'Dockerfile', 'workspace.yaml', 'project.mk', '.devenv.json', '.components.lock.json')
            or name.startswith(('project/', '.vendor/', '.claude/'))
            or name.startswith('.agents/skills/') and not name.startswith((
                '.agents/skills/template-update/', '.agents/skills/provision-vm/', PROJECT_REVIEW + '/')))


def has_skill(source, revision, package):
    return bool(git(source, 'ls-tree', '-r', revision, '--', f'template/{package}/SKILL.md'))


def recorded_baseline_has_skill(root, package):
    recorded = answers(git(root, 'show', 'HEAD:.copier-answers.yml'))
    if recorded != read_answers(root):
        raise ValueError('Copier answers differ from the committed baseline.')
    ref = f"refs/tags/{recorded['_commit']}"
    commit = recorded['_source_commit']
    with tempfile.TemporaryDirectory(prefix='template-skill-baseline-') as temporary:
        mirror = Path(temporary)
        hash_format = ['--object-format=sha256'] if len(commit) == 64 else []
        git(mirror, 'init', '--bare', *hash_format)
        # Static HTTP repositories can serve a pinned tag without shallow negotiation.
        git(mirror, 'fetch', '--no-tags', '--', recorded['_src_path'], f'{ref}:{ref}')
        if git(mirror, 'rev-parse', '--verify', f'{ref}^{{commit}}') != commit:
            raise ValueError('Base tag changed or provenance could not be verified. Stop the update.')
        return has_skill(mirror, commit, package)


def require_no_skill_collision(root, revision, package):
    recorded = git(root, 'ls-tree', '-z', revision, '--', '.agents', '.agents/skills', package)
    target = root / package
    ancestors = (target.parent, target.parent.parent)
    entries = dict((name, info.split()[0]) for info, name in
                   (entry.split('\t', 1) for entry in recorded.split('\0') if entry))
    if (package in entries or any(entries.get(name, '040000') != '040000'
                                        for name in ('.agents', '.agents/skills')) or os.path.lexists(target)
            or any(os.path.lexists(path) and (path.is_symlink() or not path.is_dir()) for path in ancestors)):
        raise ValueError(f'Project skill collision at {package}. Preserve the existing skill.')


def render_verified(source, revision, destination, data, *, environment=None):
    """Use isolated Copier with the same safe settings as the release tool."""
    command = (
        'import json, sys; from copier import Settings, run_copy; '
        'run_copy(sys.argv[1], sys.argv[3], vcs_ref=sys.argv[2], '
        'data=json.load(sys.stdin), defaults=True, quiet=True, settings=Settings(), unsafe=False)'
    )
    user_data = {key: value for key, value in data.items() if not key.startswith('_')}
    result = subprocess.run([sys.executable, '-I', '-c', command, str(source), revision, str(destination)],
                            input=json.dumps(user_data).encode(), cwd=destination.parent,
                            env=git_environment() if environment is None else environment, capture_output=True)
    if result.returncode or any(destination.rglob('.git')):
        raise ValueError(f'Copier could not safely render the verified release commit {revision}.')


def skill_adoption(state, package, *, revision=None, before=False, check_worktree=False):
    """Verify first delivery using even a state record written by the old checker."""
    tools()
    root = Path(state['project'])
    base = state['base_commit']
    if not all(isinstance(oid, str) and HASH.fullmatch(oid) for oid in (base, state['target_commit'])):
        raise ValueError('Adoption requires verified full project and source commits.')
    recorded = answers(git(root, 'show', f'{base}:.copier-answers.yml'))
    if (recorded['_src_path'], recorded['_commit'], recorded['_source_commit']) != (
            state['source'], state['source_ref'], state['source_commit']):
        raise ValueError('Adoption baseline does not match the saved update record.')
    release_tuple(state['target_ref'])
    with tempfile.TemporaryDirectory(prefix='template-skill-adoption-') as temporary:
        temporary = Path(temporary)
        mirror = temporary / 'source.git'
        git(root, 'clone', '--quiet', '--mirror', '--', recorded['_src_path'], str(mirror))
        for ref, oid in ((state['source_ref'], state['source_commit']), (state['target_ref'], state['target_commit'])):
            if git(mirror, 'rev-parse', '--verify', f'refs/tags/{ref}^{{commit}}') != oid:
                raise ValueError('A recorded release moved before skill adoption.')
            compatible(mirror, oid)
        if has_skill(mirror, state['source_commit'], package) or not has_skill(mirror, state['target_commit'], package):
            return False
        if before:
            require_no_skill_collision(root, base, package)
            return True
        if git(root, 'ls-tree', base, '--', package):
            raise ValueError(f'Project skill collision at {package}. Preserve the existing skill.')
        destination = temporary / 'rendered'
        render_verified(mirror, state['target_commit'], destination, recorded)
        expected = {}
        for path in (destination / package).rglob('*'):
            if path.is_symlink() or not (path.is_file() or path.is_dir()):
                raise ValueError('The verified skill package contains an unsupported entry.')
            if path.is_file():
                expected[path.relative_to(destination).as_posix()] = (
                    '100755' if path.stat().st_mode & stat.S_IXUSR else '100644', path.read_bytes())
        if not expected:
            raise ValueError('The verified release did not render the skill package.')
        verify_skill_package(root, package, expected, revision)
        if revision and check_worktree:
            verify_skill_package(root, package, expected, None)
    return True


def project_review_adoption(state, *, revision=None, before=False, check_worktree=False):
    return skill_adoption(state, PROJECT_REVIEW, revision=revision, before=before,
                          check_worktree=check_worktree)


def verify_skill_package(root, package, expected, revision):
    if revision:
        entries = git(root, 'ls-tree', '-r', '-z', revision, '--', package).split('\0')
    else:
        entries = git(root, 'ls-files', '--stage', '-z', '--', package).split('\0')
    for entry in filter(None, entries):
        info, name = entry.split('\t', 1)
        fields = info.split()
        mode, oid = (fields[0], fields[2] if revision else fields[1])
        if name not in expected or mode != expected[name][0] or (not revision and fields[2] != '0'):
            raise ValueError(f'Skill adoption did not deliver the verified package: {name}')
        result = subprocess.run(['git', '-C', str(root), 'cat-file', 'blob', oid],
                                env=git_environment(), capture_output=True)
        if result.returncode or result.stdout != expected[name][1]:
            raise ValueError(f'Skill adoption did not deliver the verified package: {name}')
    if revision:
        names = {entry.split('\t', 1)[1] for entry in filter(None, entries)}
        if names != expected.keys():
            raise ValueError(f'The committed {Path(package).name} package is incomplete.')
        return
    directory = root / package
    actual = {}
    if not any(path.is_symlink() for path in (directory, directory.parent, directory.parent.parent)):
        for path in directory.rglob('*'):
            if path.is_symlink() or (not path.is_file() and not path.is_dir()):
                raise ValueError('Skill adoption produced an unsupported entry.')
            if path.is_file():
                actual[path.relative_to(root).as_posix()] = (
                    '100755' if path.stat().st_mode & stat.S_IXUSR else '100644', path.read_bytes())
    if actual != expected:
        raise ValueError('Skill adoption did not deliver the verified package in the worktree.')


def ownership_tree(root, ref='HEAD', *, managed_bulk=False):
    entries = subprocess.run(['git', '-C', str(root), 'ls-tree', '-rz', ref],
                             check=True, capture_output=True).stdout.split(b'\0')
    result = {}
    for entry in filter(None, entries):
        info, filename = entry.split(b'\t', 1)
        name = filename.decode()
        if protected(name, managed_bulk=managed_bulk):
            result[name] = info.decode()
    return result



def verify_owned_worktree(root, snapshot, migration_paths=(), *, managed_bulk=False):
    index = {}
    entries = subprocess.run(['git','-C',str(root),'ls-files','--stage','-z'],check=True,capture_output=True).stdout.split(b'\0')
    for entry in filter(None,entries):
        info, raw_name = entry.split(b'\t',1)
        mode,oid,stage = info.decode().split();name=raw_name.decode()
        if protected(name, managed_bulk=managed_bulk) and name not in migration_paths and stage=='0':
            index[name]=mode+' '+('commit' if mode=='160000' else 'blob')+' '+oid
    if index != snapshot:
        raise ValueError('Template update changed project-owned/imported index entries')
    for name,info in snapshot.items():
        mode,kind,oid=info.split();path=root/name
        parent=path.parent
        while parent!=root:
            if parent.is_symlink():raise ValueError('Changed project-owned parent link: '+name)
            parent=parent.parent
        if mode=='160000':
            if path.is_symlink() or path.exists() and not path.is_dir():
                raise ValueError('Changed project-owned submodule type: '+name)
            if (path/'.git').exists():
                if Path(git(path,'rev-parse','--show-toplevel')).resolve()!=path.resolve() or git(path,'rev-parse','HEAD')!=oid:
                    raise ValueError('Changed project-owned submodule commit: '+name)
            elif path.exists() and any(path.iterdir()):
                raise ValueError('Changed project-owned submodule worktree: '+name)
            continue
        if mode=='120000':
            if not path.is_symlink():raise ValueError('Changed project-owned link type: '+name)
            result=subprocess.run(['git','-C',str(root),'hash-object','--stdin'],input=os.fsencode(os.readlink(path)),check=True,capture_output=True)
            actual=result.stdout.decode().strip()
        else:
            if path.is_symlink() or not path.is_file() or bool(path.stat().st_mode & 0o111)!=(mode=='100755'):
                raise ValueError('Changed project-owned file type/mode: '+name)
            actual=git(root,'hash-object','--',name)
        if actual!=oid:raise ValueError('Template update changed project-owned/imported file: '+name)

def check_imports(root):
    path = root / '.components.lock.json'
    if not path.exists():
        return
    if path.is_symlink():
        raise ValueError('Imported ownership lock may not be a symlink')
    lock = json.loads(path.read_text())
    if lock.get('interface') != 1:
        raise ValueError('Incompatible installed component interface')
    for component in lock['components'].values():
        if component.get('interface') != 1:
            raise ValueError('Incompatible imported component interface')
        for name, entry in component['files'].items():
            relative = Path(name)
            if relative.is_absolute() or '..' in relative.parts:
                raise ValueError('Unsafe imported ownership path')
            target = root / relative
            if any(parent.is_symlink() for parent in [target, *list(target.parents)[:len(relative.parts)-1]]) or not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != entry['sha256'] or (target.stat().st_mode & 0o777) != int(entry['mode'][-3:],8):
                raise ValueError('Locally modified import; template update cannot replace it: ' + name)

def plan(project, target_branch=None, ref=None):
    tools()
    root, original = repository(project)
    if git(root, 'status', '--porcelain=v1', '--untracked-files=all'):
        raise ValueError('Dirty worktree or index. Do not stash or overwrite changes.')
    check_imports(root)
    base_answers = read_answers(root)
    if target_branch is None:
        result = subprocess.run(['git', '-C', str(root), 'symbolic-ref', '--quiet',
                                 '--short', 'refs/remotes/origin/HEAD'],
                                text=True, capture_output=True)
        if result.returncode == 0:
            target_branch = result.stdout.strip().removeprefix('origin/')
        else:
            candidates = [name for name in ('main', 'master') if subprocess.run(
                ['git', '-C', str(root), 'show-ref', '--verify', '--quiet',
                 f'refs/heads/{name}']).returncode == 0]
            if len(candidates) != 1:
                raise ValueError('Main branch is ambiguous. Specify the target branch.')
            target_branch = candidates[0]
    git(root, 'check-ref-format', f'refs/heads/{target_branch}')
    git(root, 'show-ref', '--verify', f'refs/heads/{target_branch}')
    base = git(root, 'rev-parse', '--verify', f'refs/heads/{target_branch}^{{commit}}')
    recorded = answers(git(root, 'show', f'{base}:.copier-answers.yml'))
    if recorded != base_answers:
        raise ValueError('Metadata differs from the main branch. Do not incorporate the feature branch.')
    source = base_answers['_src_path']
    if Path(source).is_dir():
        if not Path(source).is_absolute():
            raise ValueError('Local source path must be absolute.')
        if Path(source).resolve() == root:
            raise ValueError('The template development repository cannot update itself.')
    with tempfile.TemporaryDirectory(prefix='template-update-source-') as temporary:
        mirror = Path(temporary) / 'source.git'
        git(root, 'clone', '--mirror', '--', source, str(mirror))
        old_ref = base_answers['_commit']
        old_hash = git(mirror, 'rev-parse', '--verify', f'refs/tags/{old_ref}^{{commit}}')
        if old_hash != base_answers['_source_commit']:
            raise ValueError('Base tag changed or provenance could not be verified. Stop the update.')
        source_interface = compatible(mirror, old_hash)
        if ref is None:
            candidates = (tag for tag in git(mirror, 'tag', '--list').splitlines()
                          if RELEASE.fullmatch(tag))
            ref = max(candidates, key=release_tuple)
        if release_tuple(ref) < release_tuple(old_ref):
            raise ValueError('Downgrade is not allowed.')
        target_hash = git(mirror, 'rev-parse', '--verify', f'refs/tags/{ref}^{{commit}}')
        target_interface = compatible(mirror, target_hash)
        if source_interface != target_interface and 3 in (source_interface, target_interface):
            raise ValueError('Template interface 3 requires a newly generated project.')
        adoption = has_skill(mirror, target_hash, PROJECT_REVIEW) and not has_skill(mirror, old_hash, PROJECT_REVIEW)
        if adoption:
            require_no_skill_collision(root, base, PROJECT_REVIEW)
        manages_bulk = has_skill(mirror, old_hash, BULK_TEMPLATE_UPDATE)
        adopts_bulk = not manages_bulk and has_skill(mirror, target_hash, BULK_TEMPLATE_UPDATE)
        if adopts_bulk:
            require_no_skill_collision(root, base, BULK_TEMPLATE_UPDATE)
    branches = git(root, 'for-each-ref', '--format=%(refname:short)', 'refs/heads').splitlines()
    stem = 'chore-template-update' if 'chore' in branches else 'chore/template-update'
    update_branch = stem
    suffix = 1
    while any(name == update_branch or name.startswith(update_branch + '/') for name in branches):
        update_branch = f'{stem}-{suffix}'
        suffix += 1
    return dict(project=str(root), original_branch=original,
                original_commit=git(root, 'rev-parse', 'HEAD'), target_branch=target_branch,
                base_commit=base, source=source, source_ref=old_ref, source_commit=old_hash,
                target_ref=ref, target_commit=target_hash, project_name=base_answers['project_name'],
                update_branch=update_branch, already_current=target_hash == old_hash,
                source_interface=source_interface, target_interface=target_interface,
                project_review_adoption=adoption, bulk_template_update_adoption=adopts_bulk,
                bulk_template_update_managed=manages_bulk,
                ownership_snapshot=ownership_tree(root, base, managed_bulk=manages_bulk))



def run_profile_resolver(root, base_commit, *, revision=None, refresh=False):
    # BASE is the already checked project commit saved by plan. The candidate
    # Worktree and integration commit supply only the data under inspection.
    with tempfile.TemporaryDirectory(prefix='template-update-validator-') as temporary:
        trusted = Path(temporary)
        for name in ('prepare.py', 'workspace_profiles.py', 'workspace_runtime.py'):
            (trusted / name).write_text(git(root, 'show', f'{base_commit}:.devenv/{name}') + '\n')
        script = (
            "from pathlib import Path; import sys; "
            "sys.path.insert(0, sys.argv[1]); "
            "from workspace_runtime import update_workspace, verify_team_lock; "
            "app = Path(sys.argv[2]); "
            "update_workspace(app) if sys.argv[4] == 'refresh' "
            "else verify_team_lock(app, sys.argv[3] or None)"
        )
        python = os.environ.get('COPIER_PYTHON') or sys.executable
        result = subprocess.run([python, '-I', '-c', script, str(trusted), str(root), revision or '',
                                 'refresh' if refresh else 'verify'],
                                cwd=trusted, text=True, capture_output=True)
        if result.returncode:
            raise ValueError(result.stderr.strip() or 'Could not process the team lock')
        return result.stdout.strip()


def verify_profile_lock(root, base_commit, revision=None):
    run_profile_resolver(root, base_commit, revision=revision)


def verify_existing_answers(base, current, interface_migration):
    # Interface 2 moves these settings from Copier to Compose and Dockerfiles.
    retired = {'container_command', 'container_home', 'container_shell', 'custom_build',
               'custom_image', 'custom_user', 'personal_enabled'} if interface_migration else set()
    migrated = interface_migration and current['_source_commit'] != base['_source_commit']
    for key, value in base.items():
        if not isinstance(key, str) or key.startswith('_'):
            continue
        if key in retired and key not in current:
            continue
        expected = ('debian', 'alpine') if migrated and key == 'variant' and value == 'custom' else (value,)
        if key not in current or type(current[key]) is not type(value) or current[key] not in expected:
            raise ValueError(f'The update changed the existing Copier answer {key!r}.')


def inspect(state, ready=False, *, verify_lock=True):
    tools()
    root, branch = repository(state['project'])
    check_imports(root)
    target_head = git(root, 'rev-parse', f"refs/heads/{state['target_branch']}")
    integrated = target_head != state['base_commit']
    if integrated:
        recorded = state.get('integration_commit')
        if (not isinstance(recorded, str) or not HASH.fullmatch(recorded)
                or target_head != recorded):
            raise ValueError('Main branch changed. Do not integrate or render again.')
        if branch not in (state['target_branch'], state['original_branch']):
            raise ValueError('Finish on the target or original branch. Verify the branch assignment.')
        # The update branch may already have been deleted during cleanup. If it
        # still exists, it must identify the exact previously reviewed commit.
        update = subprocess.run(['git', '-C', str(root), 'rev-parse', '--verify',
                                 '--quiet', f"refs/heads/{state['update_branch']}"],
                                text=True, capture_output=True)
        if update.returncode not in (0, 1) or (update.returncode == 0 and update.stdout.strip() != recorded):
            raise ValueError('Update branch does not match the recorded integration commit.')
        if git(root, 'status', '--porcelain=v1', '--untracked-files=all'):
            raise ValueError('A clean worktree and index are required to finish.')
    elif branch != state['update_branch']:
        raise ValueError('Current branch is not the recorded update branch. Verify which branch to use.')
    original_expected = (target_head if integrated and state['original_branch'] == state['target_branch']
                         else state['original_commit'])
    if git(root, 'rev-parse', '--verify', f"refs/heads/{state['original_branch']}") != original_expected:
        raise ValueError('Original branch changed. Clarify how to restore it.')
    git(root, 'merge-base', '--is-ancestor', state['base_commit'], target_head if integrated else 'HEAD')
    base = answers(git(root, 'show', f"{state['base_commit']}:.copier-answers.yml"))
    current = (answers(git(root, 'show', f'{target_head}:.copier-answers.yml'))
               if integrated else read_answers(root))
    for key, expected in (('_src_path', state['source']), ('project_name', state['project_name'])):
        if current.get(key) != expected or base.get(key) != expected:
            raise ValueError('The source or answers do not match the recorded update.')
    if (base['_commit'], base['_source_commit']) != (state['source_ref'], state['source_commit']):
        raise ValueError('Baseline does not match the update record.')
    interface_migration = (state.get('source_interface'), state.get('target_interface')) == (1, 2)
    verify_existing_answers(base, current, interface_migration)
    pair = current['_commit'], current['_source_commit']
    target = state['target_ref'], state['target_commit']
    # Copier describes a commit with Git's preferred tag, which can differ
    # from the selected release when several immutable tags identify one commit.
    # Accept that alias only after independently resolving both tags.
    if pair != target and pair[1] == target[1]:
        if release_tuple(pair[0])[0] != release_tuple(target[0])[0]:
            raise ValueError('Release alias crosses a major version boundary. Do not integrate. '
                             'Select a release with an unambiguous major version tag on its own commit. '
                             'Do not change metadata manually.')
        with tempfile.TemporaryDirectory(prefix='template-update-alias-') as temporary:
            mirror = Path(temporary) / 'source.git'
            git(root, 'clone', '--mirror', '--', state['source'], str(mirror))
            for ref in (pair[0], target[0]):
                if git(mirror, 'rev-parse', '--verify', f'refs/tags/{ref}^{{commit}}') != target[1]:
                    raise ValueError('Release alias does not identify the verified target commit.')
        pair = target
    if pair not in (target, (state['source_ref'], state['source_commit'])):
        raise ValueError('Metadata matches neither the baseline nor the target.')
    conflicts = git(root, 'ls-files', '--unmerged')
    # An integrated update is checked from its exact committed tree, even when
    # the untouched original feature branch has already been restored.
    git_command = ['git', '-C', str(root)]
    blobs = {}
    if integrated:
        # Gitlinks identify submodule commits, not readable file blobs.
        # Keep file and symlink blobs, but never treat a gitlink as a file.
        tree = subprocess.check_output([*git_command, 'ls-tree', '-rz', target_head]).split(b'\0')
        for entry in filter(None, tree):
            info, name = entry.split(b'\t', 1)
            _, kind, oid = info.split()
            if kind == b'blob':
                blobs[name] = oid
        names = blobs
    else:
        names = subprocess.check_output(
            [*git_command, 'ls-files', '-z', '--cached', '--others', '--exclude-standard']).split(b'\0')
        index = subprocess.check_output([*git_command, 'ls-files', '-z', '--stage']).split(b'\0')
        for entry in filter(None, index):
            info, name = entry.split(b'\t', 1)
            mode, oid, stage = info.split()
            if stage == b'0' and mode in (b'100644', b'100755'):
                blobs[name] = oid
    reviews = state.get('literal_marker_reviews', [])
    if not isinstance(reviews, list):
        raise ValueError('Literal markers require review records tied to a path and hash.')
    approved = {}
    for review in reviews:
        if (not isinstance(review, dict) or not isinstance(review.get('path'), str)
                or not isinstance(review.get('sha256'), str)
                or not re.fullmatch(r'[0-9a-f]{64}', review['sha256'])
                or not isinstance(review.get('reason'), str) or not review['reason'].strip()
                or review['path'] in approved):
            raise ValueError('Invalid review record for literal markers.')
        approved[review['path']] = review
    used_reviews = set()
    suspicious = []
    with subprocess.Popen([*git_command, 'cat-file', '--batch'], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as batch:
        for name in set(filter(None, names)):
            relative = name.decode(errors='surrogateescape')
            path = root / relative
            versions = []
            if not integrated and path.is_file() and not path.is_symlink():
                versions.append(path.read_bytes())
            if name in blobs:
                data = read_blob(batch, blobs[name])
                if not integrated and name == b'.copier-answers.yml':
                    verify_existing_answers(base, answers(data), interface_migration)
                versions.append(data)
            if path.suffix == '.rej':
                suspicious.append(relative)  # Never exempt rejected patches or unmerged index entries.
            for data in versions:
                if not marker_conflict(data):
                    continue
                proof = approved.get(relative)
                if proof and hashlib.sha256(data).hexdigest() == proof['sha256']:
                    used_reviews.add(relative)
                else:
                    suspicious.append(relative)
        batch.stdin.close()
        if batch.wait():
            raise ValueError('Git could not check blobs for conflict markers.')
    if set(approved) != used_reviews:
        raise ValueError('Stale or unmatched review record for literal markers.')
    # A .gitignore rule must not conceal rejected patches. Do not read ignored
    # files (potential secrets), only detect their .rej names.
    ignored = subprocess.run(['git', '-C', str(root), 'ls-files', '-z', '--others',
                              '--ignored', '--exclude-standard'], check=True,
                             capture_output=True).stdout.split(b'\0')
    suspicious.extend(name.decode(errors='surrogateescape') for name in filter(None, ignored)
                      if name.endswith(b'.rej'))
    if ready or integrated:
        revision = target_head if integrated else git(root, 'rev-parse', 'HEAD')
        package_revision = revision if revision != state['base_commit'] else None
        adopted_bulk = False
        if state.get('bulk_template_update_adoption', True):
            adopted_bulk = skill_adoption(state, BULK_TEMPLATE_UPDATE, revision=package_revision,
                                          check_worktree=not integrated)
        managed_bulk = adopted_bulk or state.get('bulk_template_update_managed', False)
        # Older plans treated every entry at the new skill path as project-owned.
        # Exclude only the verified adoption from the current ownership comparison.
        snapshot = state.get('ownership_snapshot')
        if snapshot is not None:
            actual = ownership_tree(root, revision, managed_bulk=managed_bulk)
            migration_paths = ()
            if interface_migration:
                migration_paths = ('compose.yaml', 'Dockerfile')
                compose = (git(root, 'show', f'{target_head}:compose.yaml') if integrated
                           else (root / 'compose.yaml').read_text())
                services = mapping(compose).get('services', {})
                dev = services.get('dev', {}) if isinstance(services, dict) else None
                if (not isinstance(dev, dict)
                        or dev.get('extends') != {'file': '.devenv/compose.yaml', 'service': 'dev'}
                        or 'base' not in services):
                    raise ValueError('Runtime interface migration is incomplete. Check compose.yaml.')
                dockerfile_exists = ('Dockerfile' in actual if integrated
                                     else (root / 'Dockerfile').is_file())
                if not dockerfile_exists:
                    raise ValueError('Dockerfile is missing for the new runtime interface.')
            expected = {k: v for k, v in snapshot.items() if k not in migration_paths}
            actual = {k: v for k, v in actual.items() if k not in migration_paths}
            if actual != expected:
                raise ValueError('Template update changed project-owned/imported files')
            if not integrated:
                verify_owned_worktree(root, expected, migration_paths, managed_bulk=managed_bulk)
        if conflicts or suspicious:
            paths = set(suspicious)
            if conflicts:
                paths.update(git(root, 'diff', '--name-only', '--diff-filter=U').splitlines())
            raise ValueError('Unresolved conflicts: ' + ', '.join(sorted(paths)))
        if pair != target:
            raise ValueError('Target metadata is missing. Inspect the partial render before taking further action. Do not render again.')
        if state.get('project_review_adoption', True):
            project_review_adoption(state, revision=package_revision, check_worktree=not integrated)
        if verify_lock and state.get('target_interface') == 3:
            verify_profile_lock(root, state['base_commit'], target_head if integrated else None)
        diff_check(root)
        diff_check(root, '--cached')
    return dict(metadata_state='target' if pair == target else 'base',
                phase='integrated' if integrated else 'updating',
                integration_commit=target_head if integrated else None,
                literal_marker_reviews=sorted(used_reviews),
                unmerged=bool(conflicts), suspicious_paths=sorted(set(suspicious)),
                head=git(root, 'rev-parse', 'HEAD'),
                status=git(root, 'status', '--porcelain=v1', '--untracked-files=all'))


def refresh_profile_lock(state):
    """Resume only the profile refresh on the recorded, unintegrated update."""
    report = inspect(state, ready=True, verify_lock=False)
    if (state.get('target_interface') != 3 or report['phase'] != 'updating'
            or report['head'] != state['base_commit']):
        raise ValueError('Resuming the lock refresh requires the original, unchanged update branch.')
    root = Path(state['project'])
    if git(root, 'status', '--porcelain=v1', '--untracked-files=all', '--', 'workspace.lock'):
        raise ValueError('workspace.lock changed after the base commit. Preserve the current lock.')
    changes = run_profile_resolver(root, state['base_commit'], refresh=True)
    report = inspect(state, ready=True)
    report['profile_lock_changes'] = changes.splitlines()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    start = commands.add_parser('plan')
    start.add_argument('--project', required=True, type=Path)
    start.add_argument('--target-branch')
    start.add_argument('--ref')
    legacy = commands.add_parser('legacy-base')
    legacy.add_argument('--project', required=True, type=Path)
    legacy.add_argument('--old-commit', required=True)
    for name in ('inspect', 'review', 'refresh-profile-lock',
                 'preflight-project-review', 'preflight-bulk-template-update'):
        command = commands.add_parser(name)
        command.add_argument('--state', required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'plan':
            result = plan(args.project, args.target_branch, args.ref)
        elif args.command == 'legacy-base':
            result = legacy_basis(args.project, args.old_commit)
        else:
            state = json.loads(args.state.read_text())
            if args.command == 'refresh-profile-lock':
                result = refresh_profile_lock(state)
            elif args.command == 'preflight-project-review':
                result = {'project_review_adoption': project_review_adoption(state, before=True)}
            elif args.command == 'preflight-bulk-template-update':
                result = {'bulk_template_update_adoption': skill_adoption(state, BULK_TEMPLATE_UPDATE, before=True)}
            else:
                result = inspect(state, ready=args.command == 'review')
        print(json.dumps(result, indent=2, sort_keys=True))
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, f'template-update: {exc}\n')


if __name__ == '__main__':
    main()

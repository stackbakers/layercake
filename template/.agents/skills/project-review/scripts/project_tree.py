"""Read project trees and reproduce independently corroborated Copier releases."""

from dataclasses import dataclass
from fnmatch import fnmatchcase
from functools import cached_property, lru_cache
import hashlib
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import sys
import tempfile


SCRIPTS = Path(__file__).resolve().parent
INSTALLATION = SCRIPTS.parents[3]
CHECKER = INSTALLATION / '.agents/skills/template-update/scripts/check-update.py'
ANSWERS = '.copier-answers.yml'
LOCK = 'workspace.lock'
MANIFEST = 'workspace.yaml'


def git_env():
    protocols = os.environ.get('GIT_ALLOW_PROTOCOL', 'file:git:http:https:ssh').split(':')
    local = {'GIT_DIR', 'GIT_COMMON_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY',
             'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_GRAFT_FILE', 'GIT_SHALLOW_FILE', 'GIT_NAMESPACE'}
    return {**{key: value for key, value in os.environ.items() if key not in local},
            'GIT_TERMINAL_PROMPT': '0', 'GIT_OPTIONAL_LOCKS': '0', 'GIT_NO_LAZY_FETCH': '1',
            'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_ALLOW_PROTOCOL': ':'.join(
                item for item in ('file', 'git', 'http', 'https', 'ssh') if item in protocols)}


def isolated_git_env():
    environment = {key: value for key, value in git_env().items()
                   if not key.startswith('GIT_CONFIG') and key != 'GIT_ATTR_SOURCE'}
    environment.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM='1')
    return environment


def git(root, *args, missing=(), data=None, environment=None):
    result = subprocess.run(['git', '-c', 'core.fsmonitor=false', '-C', str(root), *args],
                            env=git_env() if environment is None else environment, input=data, capture_output=True)
    if result.returncode in missing:
        return None
    if result.returncode:
        raise ValueError(f'Git could not complete {args[0]}.')
    return result.stdout


def commit(root, name):
    return git(root, 'rev-parse', '--verify', '--end-of-options', f'{name}^{{commit}}').decode().strip()


def temporary_base(root):
    for base in (Path(tempfile.gettempdir()), Path('/tmp'), Path('/var/tmp')):
        if base.is_dir() and not base.resolve().is_relative_to(root):
            return base
    raise ValueError('No temporary directory is available outside the project.')


def installed_file(relative):
    path = (INSTALLATION / relative).resolve()
    if not path.is_relative_to(INSTALLATION) or not path.is_file():
        raise ValueError(f'The trusted installation is missing its regular {relative} tool file.')
    return path.read_bytes()


def load_checker(private):
    path = private / 'check-update.py'
    path.write_bytes(installed_file(CHECKER.relative_to(INSTALLATION)))
    return runpy.run_path(str(path))


@dataclass(frozen=True)
class Entry:
    mode: str
    data: bytes = b''
    oid: bytes = b''

    @cached_property
    def fingerprint(self):
        data = self.oid if self.mode == '160000' else self.data
        return self.mode, hashlib.sha256(data).hexdigest()


def file_entry(path, info):
    if stat.S_ISLNK(info.st_mode):
        return Entry('120000', os.fsencode(os.readlink(path)))
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('Entry is not a regular file, symlink or submodule.')
    # Opening without following links protects against a leaf changing type
    # between lstat and the read. The capture is checked again after review.
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        observed = os.fstat(stream.fileno())
        if not stat.S_ISREG(observed.st_mode) or not os.path.samestat(info, observed):
            raise ValueError('Entry changed while being captured.')
        return Entry('100755' if info.st_mode & stat.S_IXUSR else '100644', stream.read())


def rendered_tree(root):
    return {path.relative_to(root).as_posix(): file_entry(path, info)
            for path in root.rglob('*') if not stat.S_ISDIR((info := path.lstat()).st_mode)}


def file_at(root, name, staged):
    path = root / name
    # A tracked directory can have been replaced with a symlink. Its former
    # child entries are deletions, and the link itself is captured separately.
    for parent in path.parents:
        if parent == root:
            break
        if parent.is_symlink():
            return None
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    if stat.S_ISDIR(info.st_mode):
        if staged and staged.mode == '160000':
            if not (path / '.git').exists():
                return staged if not any(path.iterdir()) else None
            subroot = Path(os.fsdecode(git(path, 'rev-parse', '--show-toplevel')).strip())
            if subroot.resolve() == path:
                return Entry('160000', oid=commit(path, 'HEAD').encode())
        if staged:
            return None
        raise ValueError('Directory or embedded repository cannot be read as a file.')
    return file_entry(path, info)


class Project:
    def __init__(self, path):
        self.root = Path(os.fsdecode(git(path, 'rev-parse', '--show-toplevel')).strip()).resolve()
        if self.root != path.resolve():
            raise ValueError('Specify the Git project root explicitly.')
        self.head = commit(self.root, 'HEAD')

    def recorded_parent(self, revision):
        # rev-list hides parent edges at shallow boundaries. Read the actual
        # commit object before deciding that a commit has no parent.
        headers = git(self.root, 'cat-file', 'commit', revision).split(b'\n\n', 1)[0].split(b'\n')
        for line in headers:
            if line.startswith(b'parent '):
                return line.split()[1].decode()
        return None

    def first_parent(self, revision):
        parent = self.recorded_parent(revision)
        if parent:
            try:
                return commit(self.root, parent)
            except ValueError:
                raise ValueError(f'The first parent {parent} of {revision} is unavailable. '
                                 'Fetch the missing project history before reviewing this commit.') from None
        return None

    @lru_cache(maxsize=256)
    def tree(self, revision):
        entries = {}
        for raw in git(self.root, 'ls-tree', '-r', '-z', revision).split(b'\0'):
            if raw:
                info, name = raw.split(b'\t', 1)
                mode, _, oid = info.split()
                entries[os.fsdecode(name)] = Entry(mode.decode(), oid=oid)
        return entries

    @lru_cache(maxsize=256)
    def materialize(self, entry):
        if entry and entry.oid and entry.mode != '160000':
            return Entry(entry.mode, git(self.root, 'cat-file', 'blob', entry.oid.decode()))
        return entry

    @cached_property
    def external_filters(self):
        output = git(self.root, 'config', '--null', '--get-regexp',
                     r'^filter\..*\.(clean|smudge|process|required)$', missing=(1,)) or b''
        settings = {}
        for record in output.split(b'\0'):
            key, _, value = record.partition(b'\n')
            settings[key] = value
        drivers = set()
        for key, value in settings.items():
            name, _, setting = key.removeprefix(b'filter.').rpartition(b'.')
            if setting == b'required':
                value = git(self.root, 'config', '--bool', '--get', os.fsdecode(key)).strip()
                if value == b'true':
                    drivers.add(name)
            elif value:
                drivers.add(name)
        return drivers

    def normalize_files(self, tree, index, stored, gaps, *, render=None):
        regular = [name for name, entry in tree.items() if name not in stored and entry.mode.startswith('100')]
        if not regular:
            return set()
        environment = isolated_git_env()
        if render is not None:
            git(render, 'init', '--quiet', '--template=', environment=environment)
            git(render, 'config', 'core.attributesFile', os.devnull, environment=environment)
        encoded = b''.join(os.fsencode(name) + b'\0' for name in regular)
        fields = git(render or self.root, 'check-attr', '-z', '--stdin', 'text', 'eol', 'crlf', 'ident',
                     'working-tree-encoding', 'filter', data=encoded,
                     environment=environment if render is not None else None).split(b'\0')
        attributes = {name: {} for name in regular}
        filtered = set()
        for path, key, value in zip(fields[::3], fields[1::3], fields[2::3]):
            name = os.fsdecode(path)
            if key == b'filter':
                if value not in (b'set', b'unset', b'unspecified') and value in self.external_filters:
                    filtered.add(name)
            elif value != b'unspecified':
                attributes[name][key] = value
        if render is None:
            for name in sorted(filtered):
                staged = self.materialize(index.get(name))
                if staged is None or not staged.mode.startswith('100') or staged.data != tree[name].data:
                    gaps[name] = 'An external Git filter may transform this file and its worktree bytes differ from the index.'
        names = [name for name in regular
                 if (render is not None or name not in filtered)
                 and (b'\r\n' in tree[name].data or b'working-tree-encoding' in attributes[name]
                      or (attributes[name].get(b'ident') == b'set' and b'$Id:' in tree[name].data))]
        if names:
            self.apply_builtin_clean(tree, index, gaps, names, attributes, environment, render=render is not None)
        return filtered

    def apply_builtin_clean(self, tree, index, gaps, names, attributes, environment, *, render):
        autocrlf = b'false'
        if not render:
            configured = git(self.root, 'config', '--get', 'core.autocrlf', missing=(1,))
            if configured and configured.strip().lower() == b'input':
                autocrlf = b'input'
            else:
                autocrlf = git(self.root, 'config', '--bool', '--get', 'core.autocrlf', missing=(1,)) or b'false'
        # Transfer only built-in clean attributes and staged blobs into an
        # isolated repository, so no project filters or hooks can run.
        with tempfile.TemporaryDirectory(prefix='project-review-clean-', dir=temporary_base(self.root)) as directory:
            scratch = Path(directory)

            def conversion(*args, data=None):
                return git(scratch, *args, data=data, environment=environment)

            conversion('init', '--quiet', '--template=')
            conversion('config', 'core.autocrlf', autocrlf.decode().strip())
            conversion('config', 'core.attributesFile', os.devnull)
            rules = []
            for number, name in enumerate(names):
                flags = []
                for key, value in attributes[name].items():
                    if any(character in b' \t\r\n\v\f' for character in value):
                        gaps[name] = 'Git reported an unsupported clean attribute value.'
                        break
                    flags.append(key if value == b'set' else b'-' + key if value == b'unset' else key + b'=' + value)
                if flags and name not in gaps:
                    rules.append(str(number).encode() + b' ' + b' '.join(flags) + b'\n')
            info = scratch / '.git/info'
            info.mkdir(exist_ok=True)
            (info / 'attributes').write_bytes(b''.join(rules))
            for number, name in enumerate(names):
                if name in gaps:
                    continue
                stage = self.materialize(index.get(name))
                if stage and stage.mode.startswith('100') and b'\r\n' in stage.data:
                    oid = conversion('hash-object', '-w', '--stdin', '--no-filters', data=stage.data).decode().strip()
                    conversion('update-index', '--add', '--cacheinfo', f'{stage.mode},{oid},{number}')
                entry = tree[name]
                # git add consults the staged blob to retain previously
                # committed CRLF in auto mode. git hash-object does not.
                (scratch / str(number)).write_bytes(entry.data)
                try:
                    conversion('add', '--', str(number))
                    tree[name] = Entry(entry.mode, conversion('show', f':{number}'))
                except ValueError:
                    gaps[name] = 'Git could not apply the built-in clean conversion.'

    def working_tree(self, *, include_untracked):
        raw_index = git(self.root, 'ls-files', '--stage', '-z')
        index = {}
        for raw in raw_index.split(b'\0'):
            if raw:
                info, name = raw.split(b'\t', 1)
                mode, oid, stage = info.split()
                if stage != b'0':
                    raise ValueError('The project index contains unmerged entries.')
                index[os.fsdecode(name)] = Entry(mode.decode(), oid=oid)
        tree = {}
        gaps = {}
        stored = set()
        flags = git(self.root, 'ls-files', '-v', '-z')
        trust_mode = git(self.root, 'config', '--bool', '--get', 'core.fileMode', missing=(1,)) != b'false\n'
        has_symlinks = git(self.root, 'config', '--bool', '--get', 'core.symlinks', missing=(1,)) != b'false\n'
        skipped = {os.fsdecode(item[2:]) for item in flags.split(b'\0') if item.startswith((b'S ', b's '))}
        untracked = git(self.root, 'ls-files', '--others', '--exclude-standard', '-z') if include_untracked else b''
        names = {os.fsdecode(name).rstrip('/') for name in untracked.split(b'\0') if name}
        for name in sorted(index.keys() | names):
            try:
                staged = index.get(name)
                entry = file_at(self.root, name, staged)
                if entry is None and name in skipped:
                    entry = self.materialize(staged)
                    stored.add(name)
                if entry is not None:
                    if staged and entry.mode.startswith('100') and (
                            (not has_symlinks and staged.mode == '120000')
                            or (not trust_mode and staged.mode.startswith('100'))):
                        entry = Entry(staged.mode, entry.data)
                    tree[name] = entry
            except (OSError, ValueError) as error:
                gaps[name] = error.strerror if isinstance(error, OSError) else str(error)
        data = [(name, entry.fingerprint) for name, entry in sorted(tree.items())]
        self.normalize_files(tree, index, stored, gaps)
        original = self.materialize(self.tree(self.head).get(ANSWERS))
        if (ANSWERS in gaps or original != tree.get(ANSWERS)
                or original != self.materialize(index.get(ANSWERS))):
            raise ValueError('Copier metadata differs from the committed version in the index or worktree.')
        digest = hashlib.sha256(raw_index + flags)
        digest.update(json.dumps([self.head, data, gaps], sort_keys=True).encode())
        return tree, gaps, digest.hexdigest()

    def comparison(self, branch):
        branch = branch.removeprefix('refs/heads/')
        local = f'refs/heads/{branch}'
        git(self.root, 'check-ref-format', local)
        tip = git(self.root, 'rev-parse', '--verify', '--quiet', f'{local}^{{commit}}', missing=(1,))
        # for-each-ref omits configuration for a local branch which no longer
        # exists. Read its configured remote and merge ref directly as fallback.
        refs = git(self.root, 'for-each-ref', '--format=%(refname)%00%(upstream)', local).decode().splitlines()
        configured = dict(line.split('\0', 1) for line in refs)
        upstream = configured.get(local, '')
        if not tip and not upstream:
            remote = git(self.root, 'config', '--get', f'branch.{branch}.remote', missing=(1,))
            merge = git(self.root, 'config', '--get', f'branch.{branch}.merge', missing=(1,))
            if remote and merge and merge.startswith(b'refs/heads/'):
                remote = os.fsdecode(remote).strip()
                merge = os.fsdecode(merge).strip()
                if remote == '.':
                    upstream = merge
                else:
                    # Respect the configured tracking refspec, including
                    # repos that map branch names into a nonstandard namespace.
                    specs = git(self.root, 'config', '--get-all', f'remote.{remote}.fetch', missing=(1,))
                    for spec in os.fsdecode(specs or b'').splitlines():
                        source, _, destination = spec.lstrip('+').partition(':')
                        if destination and fnmatchcase(merge, source):
                            prefix, wildcard, suffix = source.partition('*')
                            captured = merge[len(prefix):len(merge) - len(suffix) if suffix else None]
                            upstream = destination.replace('*', captured) if wildcard else destination
                            break
        tracked = (git(self.root, 'rev-parse', '--verify', '--quiet', f'{upstream}^{{commit}}', missing=(1,))
                   if upstream else None)
        if not tip and not tracked:
            remote_ref = branch if branch.startswith('refs/remotes/') else f'refs/remotes/{branch}'
            tracked = git(self.root, 'rev-parse', '--verify', '--quiet', f'{remote_ref}^{{commit}}', missing=(1,))
            if not tracked:
                raise ValueError('The local base branch and its configured upstream are unavailable.')
            upstream = remote_ref
        if tracked and (not tip or git(self.root, 'rev-list', '--count',
                                       f'{tip.decode().strip()}..{tracked.decode().strip()}').strip() != b'0'):
            tip, local = tracked, upstream
        base = git(self.root, 'merge-base', self.head, tip.decode().strip()).decode().strip()
        return base, local, tip.decode().strip()


@dataclass
class Baseline:
    answers: dict
    tree: dict
    interface: int | None
    clean_gaps: dict
    filtered: set
    unavailable: str | None = None


@dataclass
class History:
    baseline: Baseline
    retained: dict
    gaps: dict
    lock: Entry | None
    lock_gap: str | None
    origin_unavailable: str | None


class ReleaseUnavailable(ValueError):
    pass


class Provenance:
    def __init__(self, project, private):
        self.project = project
        self.private = private
        self.checker = load_checker(private)
        self.checker['tools']()
        self.mirrors = {}
        self.baselines = {}
        self.histories = {}
        self.last_known = {}
        self.runtime = None

    def baseline(self, data):
        key = json.dumps(data, sort_keys=True)
        if key in self.baselines:
            return self.baselines[key]
        source, tag, oid = (data[key] for key in ('_src_path', '_commit', '_source_commit'))
        address = self.private / f'source-{len(self.mirrors)}.git'
        if source not in self.mirrors:
            if '://' not in source and ':' not in source and not Path(source).is_absolute():
                raise ValueError('The recorded local template source must be absolute.')
            if Path(source).resolve() == self.project.root:
                raise ValueError('The template source identifies the review project itself.')
            try:
                git(self.project.root, 'clone', '--quiet', '--mirror', '--', source, str(address))
            except ValueError:
                raise ReleaseUnavailable(f'The recorded source is unavailable for {tag} ({oid}).') from None
            self.mirrors[source] = address
        mirror = self.mirrors[source]
        try:
            actual = commit(mirror, f'refs/tags/{tag}')
        except ValueError:
            raise ReleaseUnavailable(f'The recorded release {tag} ({oid}) is unavailable.') from None
        if actual != oid:
            raise ReleaseUnavailable(f'The recorded release {tag} moved from {oid} to {actual}.')
        interface = self.checker['compatible'](mirror, oid)
        destination = self.private / f'render-{len(self.baselines)}'
        user_data = {key: value for key, value in data.items() if not key.startswith('_')}
        self.checker['render_verified'](mirror, oid, destination, data, environment=isolated_git_env())
        tree = rendered_tree(destination)
        generated = tree.get(ANSWERS)
        if not generated or generated.mode not in ('100644', '100755'):
            raise ValueError(f'Missing regular metadata in the verified render of {tag}.')
        generated_data = self.checker['mapping'](generated.data.decode())
        if (generated_data.get('_source_commit') != oid
                or {key: value for key, value in generated_data.items() if not key.startswith('_')} != user_data):
            raise ValueError(f'The recorded answers do not reproduce the verified release {tag}.')
        # Copier wrote the temporary mirror path. Restore provenance through
        # the rendered YAML, preserving the selected (verified) tag alias.
        metadata = generated.data.decode()
        lines = metadata.splitlines(keepends=True)
        for i, line in enumerate(lines):
            if line.startswith('_src_path:'):
                lines[i] = self.checker['yaml'].safe_dump({'_src_path': source}, width=4096)
            if line.startswith('_commit:'):
                lines[i] = '_commit: ' + tag + '\n'
        tree[ANSWERS] = Entry(generated.mode, ''.join(lines).encode())
        clean_gaps = {}
        filtered = self.project.normalize_files(tree, {}, set(), clean_gaps, render=destination)
        if ANSWERS in clean_gaps:
            raise ValueError(f'The verified render of {tag} has unconvertible Copier metadata.')
        baseline = Baseline(data, tree, interface, clean_gaps, filtered)
        self.baselines[key] = baseline
        return baseline

    def managed(self, name):
        return name not in (ANSWERS, LOCK) and not self.checker['protected'](name)

    def matches(self, tree, name, expected):
        return self.project.materialize(tree.get(name)) == expected

    def corroborate(self, revision, tree, data, parents):
        states = [p for p, _ in parents]
        for parent in states:
            old = parent.baseline.answers
            if old['_src_path'] != data['_src_path'] or old['project_name'] != data['project_name']:
                raise ValueError(f'Uncorroborated Copier source or project change at {revision}.')
        inherited = [p for p in states if p.baseline.answers == data]
        if inherited:
            return inherited[0].baseline
        for parent in states:
            old = parent.baseline.answers
            if self.checker['release_tuple'](old['_commit']) > self.checker['release_tuple'](data['_commit']):
                raise ValueError(f'Uncorroborated release downgrade at {revision}.')
        old = states[0].baseline if states else None
        if old:
            # Validate original answers before using changed answers to render.
            self.checker['verify_existing_answers'](old.answers, data, old.interface == 1)
        try:
            baseline = self.baseline(data)
        except ReleaseUnavailable as error:
            # Only selected endpoints require a render. An unavailable older
            # release can instead limit proof of paths retained from it.
            return Baseline(data, {}, None, {}, set(), str(error))
        if old is None or all(p.baseline.unavailable for p in states):
            witnesses = [name for name, entry in baseline.tree.items()
                         if self.managed(name) and name not in baseline.clean_gaps and self.matches(tree, name, entry)]
            if len(witnesses) < 2:
                raise ValueError(f'Generated release and answers lack corroborating files at {revision}.')
        else:
            for parent, parent_tree in parents:
                before = parent.baseline
                self.checker['verify_existing_answers'](before.answers, data,
                                                        (before.interface, baseline.interface) == (1, 2))
                changed = {name for name in before.tree.keys() | baseline.tree.keys()
                           if self.managed(name) and before.tree.get(name) != baseline.tree.get(name)}
                if not changed or any(tree.get(name) != parent_tree.get(name)
                                      and name not in baseline.clean_gaps and name not in before.clean_gaps
                                      and self.matches(tree, name, baseline.tree.get(name)) for name in changed):
                    return baseline
            raise ValueError(f'Uncorroborated Copier release transition at {revision}.')
        return baseline

    def verified_lock(self, baseline, retained, manifest, current):
        if not manifest or not current or manifest.mode != '100644' or current.mode != '100644':
            raise ValueError('Missing regular workspace manifest or lock.')
        if self.runtime is None:
            self.runtime = self.private / 'profile-resolver'
            self.runtime.mkdir()
            (self.runtime / 'workspace_profiles.py').write_bytes(installed_file('.devenv/workspace_profiles.py'))
        profile = Path(tempfile.mkdtemp(dir=self.private, prefix='profile-data-'))
        for name, entry in {**baseline.tree, **retained}.items():
            if entry is not None and entry.mode in ('100644', '100755'):
                target = profile / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(entry.data)
        (profile / MANIFEST).write_bytes(manifest.data)
        (profile / LOCK).write_bytes(current.data)
        program = (
            'from pathlib import Path; import sys; sys.path.insert(0, sys.argv[1]); '
            'from workspace_profiles import GitSources, Origin, Profile, read_lock, resolve, write_json; '
            'root = Path(sys.argv[2]); profile = Profile(root, Origin(sys.argv[3])); '
            'resolve(profile, GitSources(root.parent / "profile-objects", root.parent / "profile-trees")); '
            'write_json(profile.lock, read_lock(profile)); '
        )
        result = subprocess.run([sys.executable, '-I', '-c', program, str(self.runtime),
                                 str(profile), str(self.project.root)], cwd=self.private,
                                env=git_env(), capture_output=True)
        if result.returncode:
            raise ValueError('Workspace lock could not be verified against its manifest and pinned inputs.')
        return Entry('100644', (profile / LOCK).read_bytes())

    def retained(self, revision, tree, baseline, parents, known, shallow):
        defaults = {}
        gaps = {}
        for name in known:
            expected = baseline.tree.get(name)
            if not parents:
                if baseline.unavailable:
                    gaps[name] = f'The original generated default cannot be reconstructed. {baseline.unavailable}'
                elif name in baseline.clean_gaps:
                    gaps[name] = baseline.clean_gaps[name]
                elif self.matches(tree, name, expected):
                    defaults[name] = expected
                elif shallow:
                    gaps[name] = f'Shallow project history at {revision} cannot prove which generated default was retained.'
                else:
                    gaps[name] = f'First recorded tree at {revision} does not prove which generated default was retained.'
                continue
            choices = [p for p, parent_tree in parents if parent_tree.get(name) == tree.get(name)]
            if not choices:
                choices = [p for p, _ in parents]
            candidates = {p.retained.get(name) for p in choices}
            uncertain = [p.gaps.get(name) or p.origin_unavailable for p in choices if name not in p.retained]
            uncertain = [reason for reason in uncertain if reason]
            if uncertain:
                gaps[name] = uncertain[0]
            elif len(candidates) != 1:
                gaps[name] = f'Parent histories disagree on the generated default at {revision}.'
            else:
                defaults[name] = candidates.pop()
        return defaults, gaps

    def history(self, revision):
        project = self.project
        graph = (b'' if revision in self.histories else
                 git(project.root, 'rev-list', '--topo-order', '--reverse', '--parents', revision))
        for line in graph.decode().splitlines():
            current, *raw_parents = line.split()
            if current in self.histories:
                continue
            tree = project.tree(current)
            metadata = project.materialize(tree.get(ANSWERS))
            known_parents = tuple(dict.fromkeys(p for parent in raw_parents for p in self.last_known[parent]))
            if metadata is None:
                self.histories[current] = None
                self.last_known[current] = known_parents
                continue
            if metadata.mode not in ('100644', '100755'):
                raise ValueError(f'Copier metadata is not a regular file at {current}.')
            data = self.checker['answers'](metadata.data.decode())
            parents = [(self.histories[p], project.tree(p)) for p in known_parents]
            states = [p for p, _ in parents]
            baseline = self.corroborate(current, tree, data, parents)
            origin_unavailable = next((p.origin_unavailable for p in states if p.origin_unavailable), None)
            if not parents and baseline.unavailable:
                origin_unavailable = f'The original generated default cannot be reconstructed. {baseline.unavailable}'
            known = {name for name in baseline.tree if self.checker['protected'](name)}
            shallow = not raw_parents and project.recorded_parent(current) is not None
            if not parents and (baseline.unavailable or shallow):
                known.update(name for name in tree if self.checker['protected'](name))
            for parent in states:
                known.update(parent.retained)
                known.update(name for name in parent.gaps if self.checker['protected'](name))
            retained, gaps = self.retained(current, tree, baseline, parents, known, shallow)
            same_release = [p for p in states if p.baseline is baseline]
            for name in baseline.filtered - retained.keys():
                current_entry = self.project.materialize(tree.get(name))
                comparable = (current_entry is not None and current_entry.mode.startswith('100')
                              and current_entry.data == baseline.tree[name].data)
                if not comparable and (not same_release or all(name in parent.gaps for parent in same_release)):
                    gaps[name] = 'An external Git filter prevents corroborating the rendered default.'
            gaps.update((name, reason) for name, reason in baseline.clean_gaps.items() if name not in retained)
            raw_lock = tree.get(LOCK)
            inherited = [parent for parent, parent_tree in parents if raw_lock == parent_tree.get(LOCK)]
            if inherited and all((p.lock, p.lock_gap) == (inherited[0].lock, inherited[0].lock_gap) for p in inherited):
                lock, lock_gap = inherited[0].lock, inherited[0].lock_gap
            else:
                lock, lock_gap = baseline.tree.get(LOCK), None
                rendered_manifest = retained.get(MANIFEST, baseline.tree.get(MANIFEST))
                transitioned = not parents or all(p.baseline is not baseline for p in states)
                if (rendered_manifest and MANIFEST not in gaps
                        and transitioned and self.matches(tree, MANIFEST, rendered_manifest)):
                    try:
                        lock = self.verified_lock(baseline, retained, rendered_manifest, project.materialize(raw_lock))
                    except ValueError as error:
                        lock_gap = str(error)
                elif states:
                    candidates = {(p.lock, p.lock_gap) for p in states}
                    if len(candidates) == 1:
                        lock, lock_gap = candidates.pop()
                        if transitioned and MANIFEST in gaps:
                            lock_gap = 'A changed lock has no verified generated manifest.'
                    else:
                        lock_gap = 'Parent histories disagree on the generated lock.'
                elif rendered_manifest:
                    lock_gap = 'Generated workspace lock has no verified manifest in project history.'
            if origin_unavailable and lock is None and not lock_gap:
                lock_gap = 'The original generated workspace lock is unavailable.'
            self.histories[current] = History(baseline, retained, gaps, lock, lock_gap, origin_unavailable)
            self.last_known[current] = (current,)
        history = self.histories[revision]
        if not history:
            raise ValueError(f'No tracked Copier baseline at {revision}.')
        if history.baseline.unavailable:
            raise ValueError(history.baseline.unavailable)
        return history

    def effective(self, revision):
        state = self.history(revision)
        tree = dict(state.baseline.tree)
        for name, entry in {**state.retained, LOCK: state.lock}.items():
            if entry is None:
                tree.pop(name, None)
            else:
                tree[name] = entry
        gaps = dict(state.gaps)
        if state.lock_gap:
            gaps[LOCK] = state.lock_gap
        return tree, gaps

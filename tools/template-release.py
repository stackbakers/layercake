#!/usr/bin/env python3
"""Generate a versioned project or a local, verified release bundle. No upload."""
import argparse
import gzip
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile


# The generator belongs to the running toolchain. SOURCE and the Copier
# destination supply data only, even when they contain files of these names.
_runtime = Path(__file__).resolve().parents[1] / "template/.devenv"
sys.path.insert(0, str(_runtime))
try:
    from workspace_profiles import GitSources, Origin, Profile, canonical_source, git_environment, update
    from workspace_runtime import validate_profile_compose
finally:
    sys.path.pop(0)


COPIER_VERSION = '9.19.1'
RELEASE = re.compile(r'v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)')


def check_version():
    try:
        installed = version('copier')
    except PackageNotFoundError as exc:
        raise ValueError(f'Copier {COPIER_VERSION} is missing. Install requirements-dev.txt.') from exc
    if installed != COPIER_VERSION:
        raise ValueError(f'Unsupported Copier version {installed}. Version {COPIER_VERSION} is required.')


def source_location(source):
    return canonical_source(source)


def validate_destination(destination):
    if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
        raise ValueError(f'Destination is not a regular directory: {destination}')
    if destination.is_dir() and any(destination.iterdir()):
        raise ValueError(f'Destination is not empty: {destination}. Choose an empty or new directory.')


def validate_inputs(source, ref, project_name, destination):
    # Validate before creating even an output directory or importing Copier.
    check_version()
    if not RELEASE.fullmatch(ref):
        raise ValueError('Select an explicit immutable vMAJOR.MINOR.PATCH release tag.')
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', project_name):
        raise ValueError('Invalid project name. Use [a-z0-9][a-z0-9_-]* without path separators or spaces.')
    validate_destination(destination)
    if not destination.parent.is_dir():
        raise ValueError(f'Output parent directory is missing: {destination.parent}')
    return source_location(source)


def render(source, ref, project_name, destination, data=None):
    from copier import run_copy, Settings
    import yaml

    tag = f'refs/tags/{ref}'
    refs = GitSources.list_refs(source, tag + '*')
    expected_commit = refs.get(tag + '^{}', refs.get(tag, ''))
    if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', expected_commit):
        raise ValueError(f'The source has no release tag {ref}.')
    previous_protocols = os.environ.get('GIT_ALLOW_PROTOCOL')
    os.environ['GIT_ALLOW_PROTOCOL'] = git_environment()['GIT_ALLOW_PROTOCOL']
    try:
        run_copy(source, destination, vcs_ref=expected_commit, data={'project_name': project_name, **(data or {})},
                 defaults=True, quiet=True, settings=Settings(), unsafe=False)
    finally:
        if previous_protocols is None:
            os.environ.pop('GIT_ALLOW_PROTOCOL', None)
        else:
            os.environ['GIT_ALLOW_PROTOCOL'] = previous_protocols
    answers_path = destination / '.copier-answers.yml'
    if answers_path.is_symlink() or any(destination.rglob('.git')):
        raise ValueError('Rendered Git metadata and symlinked Copier answers are forbidden')
    answers = yaml.safe_load(answers_path.read_text())
    if answers.get('_commit') != ref:
        raise ValueError('The source must resolve the selected release tag unambiguously.')
    commit = answers.get('_source_commit', '')
    if not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', commit):
        raise ValueError('Copier metadata is missing the full source commit ID.')
    if commit != expected_commit:
        raise ValueError('Copier metadata does not identify the selected release commit.')
    if answers.get('_src_path') != source or answers.get('project_name') != project_name:
        raise ValueError('The source address or answers do not match the request.')
    return commit


def tree_inventory(root):
    """Capture file contents and executable modes, rejecting links/special files."""
    result = {}
    for path in sorted(root.rglob('*')):
        relative = path.relative_to(root).as_posix()
        if relative == ".git" or relative.startswith(".git/"):
            continue
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            result[relative] = {'type': 'directory', 'mode': '0755'}
        elif stat.S_ISREG(mode):
            result[relative] = {
                'type': 'file', 'mode': '0755' if mode & 0o111 else '0644',
                'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        else:
            raise ValueError(f'Release contents cannot include links or special files: {relative}')
    return result


def normalize_permissions(root, inventory):
    root.chmod(0o755)
    for name, item in inventory.items():
        (root / name).chmod(int(item['mode'], 8))


def write_archive(root, archive, inventory):
    # Reproducible TAR/GZip metadata, independent of checkout time, owner and umask.
    with archive.open('wb') as stream:
        with gzip.GzipFile(filename='', mode='wb', fileobj=stream, mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode='w', format=tarfile.PAX_FORMAT) as tar:
                for name, item in inventory.items():
                    entry = tarfile.TarInfo(name)
                    entry.mode = int(item['mode'], 8)
                    if item['type'] == 'directory':
                        entry.type = tarfile.DIRTYPE
                        tar.addfile(entry)
                    else:
                        entry.size = (root / name).stat().st_size
                        with (root / name).open('rb') as source:
                            tar.addfile(entry, source)


def verify_archive(archive, inventory):
    actual = {}
    with tarfile.open(archive, 'r:gz') as tar:
        for entry in tar:
            if entry.name in actual:
                raise ValueError(f'Duplicate archive path: {entry.name}')
            item = {'type': 'directory' if entry.isdir() else 'file',
                    'mode': f'{entry.mode:04o}'}
            if entry.isfile():
                with tar.extractfile(entry) as source:
                    item['sha256'] = hashlib.sha256(source.read()).hexdigest()
            elif not entry.isdir():
                raise ValueError(f'Unsupported archive entry type: {entry.name}')
            actual[entry.name] = item
    if actual != inventory:
        raise ValueError('Archive does not match the freshly generated file tree.')


def initialize_workspace(project, output, temporary):
    profile = Profile(project, Origin(str(output.resolve())))
    sources = GitSources(temporary / "objects", temporary / "sources")
    update(profile, sources, validate=lambda stack: validate_profile_compose(stack, project))


def initial_commit(project):
    subprocess.run(["git", "init", "--initial-branch=main", str(project)],
                   check=True, capture_output=True, text=True)
    subprocess.run(["git", "-C", str(project), "add", "--all"],
                   check=True, capture_output=True, text=True)
    # The toolchain has an ephemeral home, so use a reproducible identity for
    # the generated starting point. Later commits use the developer's identity.
    subprocess.run(["git", "-C", str(project), "-c", "user.name=Workspace Template",
                    "-c", "user.email=workspace-template@localhost", "-c", "commit.gpgsign=false",
                    "commit", "-m", "chore: initialize workspace"],
                   check=True, capture_output=True, text=True)


def create_output(command, source, ref, project_name, output, variant="debian", profile=None):
    if variant not in ("debian", "alpine"):
        raise ValueError("Choose debian or alpine")
    if command != "generate" and profile is not None:
        raise ValueError("PROFILE applies only to generation")
    output = Path(output).absolute()
    if command == "generate" and not ref:
        refs = GitSources.list_refs(source_location(source), "refs/tags/v*")
        tags = [name.removeprefix("refs/tags/") for name in refs]
        stable = [tag for tag in tags if RELEASE.fullmatch(tag)]
        if not stable:
            raise ValueError("No stable release tag was found in the template source.")
        ref = max(stable, key=lambda tag: tuple(map(int, tag[1:].split("."))))
    source = validate_inputs(source, ref, project_name, output)
    # Complete profile validation before publishing files to the target.
    with tempfile.TemporaryDirectory(prefix='template-render-') as temporary:
        root = Path(temporary)
        project = root / 'project'
        data = {"variant": variant}
        if profile:
            profile_source, _, profile_manifest = profile.partition("#")
            data.update(profile_source=source_location(profile_source),
                        profile_manifest=profile_manifest or "workspace.yaml")
        commit = render(source, ref, project_name, project, data)
        managed = (project / "workspace.yaml").is_file()
        if profile and not managed:
            raise ValueError("The selected template release does not support PROFILE")
        if managed:
            initialize_workspace(project, output, root)
        inventory = tree_inventory(project)
        normalize_permissions(project, inventory)
        if command == 'generate':
            if managed:
                initial_commit(project)
            validate_destination(output)
            shutil.copytree(project, output, dirs_exist_ok=True)
            return
        bundle = root / 'bundle'
        bundle.mkdir()
        archive = bundle / f'{project_name}-{ref}.tar.gz'
        write_archive(project, archive, inventory)
        verify_archive(archive, inventory)
        manifest = bundle / f'{project_name}-{ref}.manifest.json'
        manifest.write_text(json.dumps({
            'schema_version': 1, 'source': source, 'source_commit': commit, 'ref': ref,
            'copier_version': COPIER_VERSION, 'answers': {'project_name': project_name, 'variant': variant},
            'archive': archive.name, 'tree': inventory,
        }, indent=2, sort_keys=True) + '\n')
        checksum = bundle / f'{project_name}-{ref}.sha256'
        checksum.write_text(''.join(
            f'{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n'
            for path in (archive, manifest)))
        normalize_permissions(bundle, tree_inventory(bundle))
        validate_destination(output)
        shutil.copytree(bundle, output, dirs_exist_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('generate', 'release'))
    parser.add_argument('--source', required=True, help='Git source as a local path or a URL without credentials')
    parser.add_argument('--ref', default='', help='Explicit vMAJOR.MINOR.PATCH release tag')
    parser.add_argument('--project-name', required=True)
    parser.add_argument('--output', required=True, type=Path, help='New or empty output directory with an existing parent directory')
    parser.add_argument('--variant', choices=('debian', 'alpine'), default='debian')
    parser.add_argument('--profile', help='Parent profile as a Git source optionally followed by #manifest-path')
    args = parser.parse_args()
    try:
        create_output(args.command, args.source, args.ref, args.project_name, args.output, args.variant, args.profile)
    except Exception as exc:
        parser.exit(1, f'template-release: {exc}\n')


if __name__ == '__main__':
    main()

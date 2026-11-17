#!/usr/bin/env python3
"""Generate a versioned project or a local, verified release bundle. No upload."""
import argparse
import gzip
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import re
import shutil
import stat
import tarfile
import tempfile
import sys
import os
import types
from urllib.parse import urlsplit


COPIER_VERSION = '9.19.1'
RELEASE = re.compile(r'v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)')


def check_version():
    try:
        installed = version('copier')
    except PackageNotFoundError as exc:
        raise ValueError(f'Copier {COPIER_VERSION} fehlt; requirements-dev.txt installieren.') from exc
    if installed != COPIER_VERSION:
        raise ValueError(f'Nicht unterstützte Copier-Version {installed}; benötigt {COPIER_VERSION}.')


def source_location(source):
    if not source or any(ord(char) < 32 for char in source):
        raise ValueError('Eine Quelladresse ohne Steuerzeichen ist erforderlich.')
    address = urlsplit(source)
    if address.password is not None or (address.scheme in ('http', 'https') and address.username):
        raise ValueError('Keine Zugangsdaten in der Quelladresse; Git-Credentialverwaltung verwenden.')
    path = Path(source).expanduser()
    return str(path.resolve()) if path.is_dir() else source


def validate_destination(destination):
    if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
        raise ValueError(f'Ziel ist kein reguläres Verzeichnis: {destination}')
    if destination.is_dir() and any(destination.iterdir()):
        raise ValueError(f'Zielverzeichnis ist nicht leer: {destination}; leeren oder neuen Zielordner wählen')


def validate_inputs(source, ref, project_name, destination):
    # Validate before creating even an output directory or importing Copier.
    check_version()
    if not RELEASE.fullmatch(ref):
        raise ValueError('Release explizit als unveränderliches vMAJOR.MINOR.PATCH-Tag wählen.')
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', project_name):
        raise ValueError('Ungültiger Projektname: erwartet [a-z0-9][a-z0-9_-]*, ohne Pfadtrenner oder Leerzeichen.')
    validate_destination(destination)
    if not destination.parent.is_dir():
        raise ValueError(f'Übergeordnetes Ausgabeverzeichnis fehlt: {destination.parent}')
    return source_location(source)


def render(source, ref, project_name, destination, data=None):
    from copier import run_copy, Settings
    import yaml

    run_copy(source, destination, vcs_ref=ref, data={'project_name': project_name, **(data or {})},
             defaults=True, quiet=True, settings=Settings(), unsafe=False)
    answers = yaml.safe_load((destination / '.copier-answers.yml').read_text())
    if answers.get('_commit') != ref:
        raise ValueError('Quelle muss das gewählte Release-Tag eindeutig auflösen.')
    commit = answers.get('_source_commit', '')
    if not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', commit):
        raise ValueError('Vollständiger Quellcommit fehlt in den Copier-Metadaten.')
    if answers.get('_src_path') != source or answers.get('project_name') != project_name:
        raise ValueError('Quelladresse oder Antworten stimmen nicht mit dem Auftrag überein.')
    return commit


def tree_inventory(root):
    """Capture file contents and executable modes, rejecting links/special files."""
    result = {}
    for path in sorted(root.rglob('*')):
        relative = path.relative_to(root).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            result[relative] = {'type': 'directory', 'mode': '0755'}
        elif stat.S_ISREG(mode):
            result[relative] = {
                'type': 'file', 'mode': '0755' if mode & 0o111 else '0644',
                'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        else:
            raise ValueError(f'Links und Spezialdateien sind keine Releaseinhalte: {relative}')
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
                raise ValueError(f'Doppelter Archivpfad: {entry.name}')
            item = {'type': 'directory' if entry.isdir() else 'file',
                    'mode': f'{entry.mode:04o}'}
            if entry.isfile():
                with tar.extractfile(entry) as source:
                    item['sha256'] = hashlib.sha256(source.read()).hexdigest()
            elif not entry.isdir():
                raise ValueError(f'Unerlaubter Archivtyp: {entry.name}')
            actual[entry.name] = item
    if actual != inventory:
        raise ValueError('Archiv entspricht nicht dem frisch generierten Dateibaum.')


def create_output(command, source, ref, project_name, output, variant="debian", selections=None, custom_image="", custom_build=False, runtime_options=None):
    if variant not in ('debian', 'alpine', 'custom'):
        raise ValueError('Unknown VARIANT; choose debian, alpine or custom')
    if variant == 'custom' and not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9/_.:@-]*', custom_image):
        raise ValueError('Custom requires explicit CUSTOM_IMAGE')
    runtime_options = runtime_options or {}
    command_args = runtime_options.get('container_command', ['sleep', 'infinity'])
    if not isinstance(command_args, list) or not command_args or not all(isinstance(arg,str) and '\0' not in arg for arg in command_args):
        raise ValueError('Container command must be a nonempty JSON array of strings')
    if 'container_shell' in runtime_options and not re.fullmatch(r'/[A-Za-z0-9/_.-]+',runtime_options['container_shell']):
        raise ValueError('Container shell must be an absolute executable path')
    selections = selections or []
    if variant != 'debian' and any(s.get('kind') == 'personal' for s in selections):
        raise ValueError('Personal extension supports Debian only')
    output = Path(output).absolute()
    source = validate_inputs(source, ref, project_name, output)
    # Copier renders outside the source repository. Only complete, checked output
    # is copied to the requested path; no Git init and no existing files replaced.
    with tempfile.TemporaryDirectory(prefix='template-render-') as temporary:
        root = Path(temporary)
        project = root / 'project'
        commit = render(source, ref, project_name, project, dict(variant=variant,
            personal_enabled=any(s.get('kind') == 'personal' for s in selections),
            custom_image=custom_image, custom_build=custom_build,
            **{**dict(container_shell="/bin/sh" if variant == "custom" else "/bin/bash"), **(runtime_options or {})}))
        # Fresh render permissions depend on the caller umask; normalize before
        # validating the imported ownership modes from the immutable lock.
        normalize_permissions(project, tree_inventory(project))
        # Use the reviewed generator-owned materializer, never execute Python
        # supplied by the selected template release or write caches into output.
        helper = Path(__file__).resolve().parents[1] / 'template/infra/components.py'
        components = types.ModuleType('generation_components')
        components.__file__ = str(helper)
        exec(compile(helper.read_bytes(), str(helper), 'exec'), components.__dict__)
        if json.loads((project / '.devenv.json').read_text()).get('interface') != components.INTERFACE:
            raise ValueError('Selected template requires a different integration interface')
        if variant == 'custom':
            # Custom has no implicit toolchain. Remove only the bundled seed.
            shutil.rmtree(project / '.vendor', ignore_errors=True)
            (project / components.LOCK).unlink(missing_ok=True)
        if selections:
            components.install(project, selections, variant)
        components.verify(project)
        shutil.rmtree(project / ".local", ignore_errors=True)
        if variant != 'custom' and 'tools:tools' not in components.read_lock(project)['components']:
            raise ValueError('Standard variants require a fixed tools component')
        inventory = tree_inventory(project)
        normalize_permissions(project, inventory)
        if command == 'generate':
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
            'components': components.read_lock(project),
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
    parser.add_argument('--source', required=True, help='Git-Quelle, lokal oder URL ohne Credentials')
    parser.add_argument('--ref', required=True, help='Explizites vMAJOR.MINOR.PATCH-Release-Tag')
    parser.add_argument('--project-name', required=True)
    parser.add_argument('--output', required=True, type=Path, help='Neuer oder leerer Ausgabeordner; Parent muss existieren')
    parser.add_argument('--variant', choices=('debian', 'alpine', 'custom'), default='debian')
    parser.add_argument('--components', type=Path, help='JSON array of explicit kind/name/source/ref selections')
    parser.add_argument('--custom-image', default='')
    parser.add_argument('--custom-build', action='store_true')
    parser.add_argument('--shell'); parser.add_argument('--home'); parser.add_argument('--user')
    parser.add_argument('--command', dest='runtime_command', help='JSON array of exact container command arguments')
    args = parser.parse_args()
    try:
        create_output(args.command, args.source, args.ref, args.project_name, args.output, args.variant,
                      json.loads(args.components.read_text()) if args.components else [], args.custom_image, args.custom_build,
                      {key: value for key, value in {"container_shell":args.shell, "container_home":args.home, "custom_user":args.user,
                       "container_command":json.loads(args.runtime_command) if args.runtime_command else None}.items() if value is not None})
    except Exception as exc:
        parser.exit(1, f'template-release: {exc}\n')


if __name__ == '__main__':
    main()

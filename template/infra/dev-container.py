#!/usr/bin/env python3
"""Terminal lifecycle for project-owned Compose, with explicit sandbox opt-in."""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

ROOT = globals().get('PROJECT_ROOT', Path(__file__).resolve().parents[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))
import components
import project_config as project
import interactive_env as interactive
DOCKER = shlex.split(os.environ.get('DOCKER_CMD', 'docker'))


def run(args, capture=False, env=None, check=True):
    result = subprocess.run(args, cwd=ROOT, env=env, text=True,
                            stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.PIPE if capture else None)
    if check and result.returncode:
        # Compose diagnostics can include expanded secret values. Do not relay.
        raise ValueError('Docker operation failed: ' + ' '.join(args[len(DOCKER):len(DOCKER)+2]))
    return result


def runtime():
    doc = project.read_devcontainer(ROOT)
    lock = components.verify(ROOT)
    files = project.compose_files(ROOT)
    services = {'services': {doc['service']: {}}}
    entry = services['services'][doc['service']]
    scoped_environment = project.compose_environment(ROOT, os.environ)
    if doc['mode'] == 'sandbox':
        name = scoped_environment.get('COMPOSE_PROJECT_NAME')
        if not name:
            raise ValueError('Sandbox requires an explicit project name in .env/.devenv.json')
        entry['container_name'] = name
    packages = set()
    commands = {}
    for component in lock['components'].values():
        integration = component.get('integration', {})
        for path in integration.get('compose', []):
            fragment = json.loads((ROOT / path).read_text())
            values = fragment['services']['dev'].get('environment', {})
            environment = entry.setdefault('environment', {})
            for key,value in values.items():
                if key in environment and environment[key] != value:
                    raise ValueError('Selected integration environment collision: ' + key)
                environment[key] = value
        packages.update(integration.get('packages', []))
        commands.update(integration.get('commands', {}))
        for capability in component.get('capabilities', []):
            if capability != 'docker-host':
                raise ValueError('Unknown runtime integration capability')
            socket = Path(os.environ.get('DOCKER_SOCKET_PATH', '/var/run/docker.sock'))
            if not socket.is_socket():
                raise ValueError('Selected Docker host integration requires a local Docker socket')
            entry.setdefault('volumes', []).append(dict(type='bind', source=str(socket), target='/var/run/docker.sock', bind={'create_host_path': False}))
            gid = os.environ.get('DOCKER_SOCKET_GID', str(socket.stat().st_gid))
            if not gid.isdecimal():
                raise ValueError('DOCKER_SOCKET_GID must be a numeric daemon-host group')
            entry['group_add'] = [gid]
    # Explicitly allow external worktree gitdirs at their original absolute paths.
    metadata = [str(Path(path).resolve()) for path in doc.get('git_metadata', [])]
    for path in metadata:
        if not Path(path).is_dir():
            raise ValueError('Configured Git metadata missing: ' + path)
        entry.setdefault('volumes', []).append(dict(type='bind', source=path, target=path, bind={'create_host_path': False}))
    pointer = ROOT / '.git'
    if pointer.is_file():
        text = pointer.read_text().strip()
        if not text.startswith('gitdir: '):
            raise ValueError('Invalid external Git metadata pointer')
        gitdir = (ROOT / text[8:]).resolve()
        try:
            gitdir.relative_to(ROOT)
        except ValueError:
            if not any(gitdir == Path(path) or Path(path) in gitdir.parents for path in metadata):
                raise ValueError('External worktree metadata must be configured in .devenv.json git_metadata')
    if pointer.is_file() and (gitdir / 'commondir').is_file():
        common = (gitdir / (gitdir / 'commondir').read_text().strip()).resolve()
        if not common.is_relative_to(ROOT) and not any(common == Path(path) or Path(path) in common.parents for path in metadata):
            raise ValueError('External worktree common metadata must be explicitly configured')
    local = ROOT / '.local'
    if local.is_symlink():
        raise ValueError('Runtime state directory may not be a symlink')
    local.mkdir(mode=0o700, exist_ok=True)
    overlay = local / 'integration.compose.json'
    if overlay.is_symlink():
        raise ValueError('Runtime integration path is a symlink')
    overlay.write_text(json.dumps(services))
    files.append(str(overlay))
    env = scoped_environment
    env['INTEGRATION_PACKAGES'] = ' '.join(sorted(packages))
    return doc, files, env, commands


def compose(args, capture=False, check=True):
    doc, files, env, commands = runtime()
    # Config must include services referenced by additional_contexts even when
    # Compose filters inactive profiles before resolving those references.
    # Activate build-only services for inspection, never for lifecycle actions.
    if args and args[0] == 'config':
        args = ['--profile', 'build', *args]
    return run([*DOCKER, 'compose', *[arg for path in files for arg in ('-f', path)], *args], capture, env, check)


def configuration():
    result = compose(['config', '--format', 'json'], capture=True)
    config = json.loads(result.stdout)
    service = project.read_devcontainer(ROOT)['service']
    if service not in config['services']:
        raise ValueError('Configured development service missing from Compose')
    return config, service


def init():
    env = ROOT / '.env'
    if not env.exists() and not env.is_symlink():
        example = (ROOT / '.env.example').read_text()
        example = re.sub(r'^HOST_UID=.*$', 'HOST_UID=' + str(os.getuid()), example, flags=re.M)
        example = re.sub(r'^HOST_GID=.*$', 'HOST_GID=' + str(os.getgid()), example, flags=re.M)
        with env.open('x') as stream:
            stream.write(example)
    secret = ROOT / 'secrets.env'
    if not secret.exists() and not secret.is_symlink():
        fd = os.open(secret, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    compose(['config', '--quiet'], capture=True)
    print('Local parameters initialized; existing values preserved; Compose valid')



def record_images(config):
    images = {}
    for service,entry in config['services'].items():
        if not entry.get('image'):
            continue
        result = run([*DOCKER,'image','inspect','--format','{{.Id}}',entry['image']],True,check=False)
        if result.returncode == 0:
            images[service] = dict(image=entry['image'],image_id=result.stdout.strip())
    local = ROOT / '.local'
    if local.is_symlink():
        raise ValueError('Image provenance directory may not be a symlink')
    local.mkdir(mode=0o700,exist_ok=True)
    path = local / 'build-images.json'
    if path.is_symlink():
        raise ValueError('Image provenance path may not be a symlink')
    path.write_text(json.dumps(images,indent=2,sort_keys=True)+'\n')

def up(recreate=False):
    config, service = configuration()
    entry = config['services'][service]
    # Build consumes named service contexts: tools -> optional personal -> dev.
    if entry.get('build'):
        compose(['--profile', 'build', 'build', service])
    ids = compose(['ps', '--all', '--quiet', service], capture=True).stdout.split()
    current = json.loads(run([*DOCKER, 'inspect', ids[0]], True).stdout)[0] if ids else None
    image = run([*DOCKER, 'image', 'inspect', entry['image']], True, check=False)
    if image.returncode:
        compose(['pull', service])
        image = run([*DOCKER, 'image', 'inspect', entry['image']], True)
    desired = json.loads(image.stdout)[0]['Id']
    record_images(config)
    desired_hash = compose(['config', '--hash', service], capture=True).stdout.strip().split()[-1]
    if current:
        stale = current['Image'] != desired or current['Config'].get('Labels', {}).get('com.docker.compose.config-hash') != desired_hash
        if recreate and current['State']['Running']:
            raise ValueError('Stop the running development session first: make stop; make recreate')
        if stale and not recreate:
            raise ValueError('Image/configuration changed; preserve this session and use make stop; make recreate')
    args = ['up', '-d', '--no-build', '--force-recreate' if recreate else '--no-recreate', service]
    compose(args)
    print('Development service ready; Home volume retained')


def execute(command, directory='.', tty=None, interactive_session=False):
    doc = project.read_devcontainer(ROOT)
    relative = Path(directory)
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('Exec directory must be inside the project workspace')
    if not command:
        raise ValueError('exec requires -- COMMAND [ARG ...]')
    if tty is None:
        tty = sys.stdin.isatty() and sys.stdout.isatty()
    # No shell strings: punctuation, whitespace and exit status remain literal.
    environment = interactive.exec_environment(ROOT, os.environ) if interactive_session else []
    args = ['exec', *([] if tty else ['-T']), *environment, '--workdir', doc['workspace'].rstrip('/') + '/' + relative.as_posix(), doc['service'], *command]
    return compose(args, check=False).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('init', 'build', 'rebuild', 'up', 'recreate', 'stop', 'down', 'config', 'shell', 'tmux', 'exec', 'host-check'))
    parser.add_argument('--directory', default='.')
    parser.add_argument('--no-tty', action='store_true')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command
    if command and command[0] == '--':
        command = command[1:]
    try:
        doc = project.read_devcontainer(ROOT)
        if doc['mode'] == 'sandbox':
            if args.action in ('up', 'recreate', 'host-check'):
                spec = importlib.util.spec_from_file_location('compat_engine', ROOT / 'infra/compat/engine.py')
                engine = importlib.util.module_from_spec(spec); spec.loader.exec_module(engine)
                engine.ROOT = ROOT
                # Both modes consume exactly the same selected files/fragments,
                # local project namespace, socket/group and runtime environment.
                engine.compose = lambda *arguments, capture=False: compose(list(arguments), capture=capture).stdout
                if args.action == 'host-check':
                    engine.preflight()
                else:
                    compose(['--profile', 'build', 'build', doc['service']])
                    directory = ROOT / '.local/dev-container'
                    if directory.is_symlink():
                        raise ValueError('Sandbox state directory may not be a symlink')
                    directory.mkdir(parents=True,exist_ok=True,mode=0o700)
                    with (directory / 'lock').open('a') as lock:
                        try:
                            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            raise ValueError('Another sandbox lifecycle operation is active')
                        engine.up(args.action == 'recreate')
                return 0
        if args.action == 'init':
            init()
        elif args.action in ('up', 'recreate'):
            local = ROOT / '.local'; local.mkdir(mode=0o700, exist_ok=True)
            with (local / 'lifecycle.lock').open('a') as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise ValueError('Another lifecycle operation is active')
                up(args.action == 'recreate')
        elif args.action in ('build', 'rebuild'):
            config, service = configuration()
            if config['services'][service].get('build'):
                compose(['--profile', 'build', 'build', *(['--no-cache'] if args.action == 'rebuild' else []), service])
                record_images(config)
        elif args.action == 'config':
            compose(['config', '--quiet'], capture=True)
            print('Compose configuration valid (runtime values omitted)')
        elif args.action in ('stop', 'down'):
            compose([args.action, *([doc['service']] if args.action == 'stop' else [])])
        elif args.action == 'host-check':
            compose(['version'], capture=True)
            print('Compose available; selected integrations remain explicit')
        elif args.action == 'exec':
            return execute(command, args.directory, False if args.no_tty else None)
        else:
            executable = doc['shell'] if args.action == 'shell' else 'tmux'
            # Direct exec needs no shell/Python in custom images. Check executable
            # by attempting it, then provide a concise actionable failure.
            status = execute([executable, *(['new-session', '-A', '-s', 'dev'] if args.action == 'tmux' else [])], args.directory, interactive_session=True)
            if status in (126, 127):
                raise ValueError('Configured ' + args.action + ' executable missing; choose/install it explicitly in your image')
            return status
        return 0
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, 'devenv: ' + str(exc) + '\n')


if __name__ == '__main__':
    raise SystemExit(main())

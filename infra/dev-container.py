#!/usr/bin/env python3
"""Start the Compose development service with the reviewed Engine sandbox policy."""
import argparse
import copy
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


policy = load_module('sandbox_policy', ROOT / 'infra/security/prepare.py')
engine = load_module('engine_container', ROOT / 'infra/security/engine-container.py')
project = load_module('project_config', ROOT / 'infra/project_config.py')
DOCKER = engine.DOCKER
STAMP = 'devenv.agent-delivery.configuration'


def run(*args, capture=False, timeout=None):
    return subprocess.run(list(args), cwd=ROOT, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None, timeout=timeout).stdout


def docker_json(*args):
    return json.loads(run(*DOCKER, *args, capture=True))


def compose(*args, capture=False):
    access = os.environ.get('DOCKER_ACCESS', '0')
    if access not in ('0', '1'):
        raise ValueError('DOCKER_ACCESS must be 0 or 1')
    files = [argument for path in project.compose_files(ROOT, docker_access=access == '1')
             for argument in ('-f', path)]
    return run(*DOCKER, 'compose', *files, *args, capture=capture)


def configuration():
    config = json.loads(compose('config', '--format', 'json', capture=True))
    dev = project.read_devcontainer(ROOT)
    for key in ('features', 'mounts', 'containerEnv', 'containerUser', 'capAdd', 'securityOpt', 'privileged'):
        if dev.get(key):
            raise ValueError('Devcontainer option ' + key + ' is not supported by the Engine workflow; use Dockerfile/Compose')
    service = dev['service']
    entry = config['services'][service]
    name = entry.get('container_name')
    if not name or not entry.get('image'):
        raise ValueError('Development service requires container_name and image; run make init')
    return config, service, name


def preflight():
    engine.local_endpoint()
    info = docker_json('info', '--format', '{{json .}}')
    if info.get('OSType') != 'linux' or info.get('Architecture') not in ('x86_64', 'amd64'):
        raise ValueError('Sandbox requires a Linux x86_64 Docker daemon')
    security = info.get('SecurityOptions') or []
    if not any('apparmor' in option for option in security):
        raise ValueError('Docker host requires AppArmor; see infra/security/README.md')
    if any('rootless' in option for option in security):
        raise ValueError('Rootless Docker is not validated for this sandbox workflow')


def fingerprint(config, image):
    content = {'compose': config, 'image': image, 'apparmor': policy.apparmor(),
               'seccomp': policy.seccomp()}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def write_private(path, document):
    temporary = path.with_suffix('.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(document, stream, indent=2)
        stream.write('\n')
    temporary.chmod(0o600)
    temporary.replace(path)


def integrated_request(details, stamp, previous=None):
    """Keep Compose ownership so VS Code, exec and down find the same service."""
    source = copy.deepcopy(details)
    if previous:
        old_volumes = {mount['Destination']: mount for mount in previous['Mounts']
                       if mount['Type'] == 'volume'}
        # Reuse anonymous volumes when their target still exists. Named volumes
        # explicitly changed in Compose must keep the newly configured source.
        explicit_targets = {entry['Target'] for entry in source['HostConfig'].get('Mounts') or []
                            if entry.get('Source')}
        for binding in source['HostConfig'].get('Binds') or []:
            parts = binding.split(':')
            if len(parts) >= 2:
                explicit_targets.add(parts[1])
        for mount in source['Mounts']:
            if (mount['Type'] == 'volume' and mount['Destination'] in old_volumes
                    and mount['Destination'] not in explicit_targets):
                mount['Name'] = old_volumes[mount['Destination']]['Name']
    request = policy.engine_create_request([source])
    request['Labels'].update(details['Config'].get('Labels') or {})
    request['Labels'][engine.LABEL] = 'v1'
    request['Labels'][STAMP] = stamp
    return request


def find_container(name):
    ids = run(*DOCKER, 'container', 'ls', '-aq', '--filter', 'name=^/' + re.escape(name) + '$', capture=True).split()
    return docker_json('inspect', ids[0])[0] if ids else None


def matches_policy(details):
    host = details['HostConfig']
    # The defaults are non-empty only on the prototype; transformed proc lists
    # may be empty, so compare the active named profile and embedded seccomp here.
    expected = ['apparmor=' + policy.NAME,
                'seccomp=' + json.dumps(policy.seccomp(), separators=(',', ':'))]
    return (details.get('AppArmorProfile') == policy.NAME
            and all(item in (host.get('SecurityOpt') or []) for item in expected)
            and not any(path.startswith('/proc/') for key in ('MaskedPaths', 'ReadonlyPaths')
                        for path in host.get(key) or []))


def checkpoint_path():
    return ROOT / '.local/dev-container/replacement.json'


def pending_replacement(config, service, name):
    path = checkpoint_path()
    if not path.exists():
        return None
    saved = json.loads(path.read_text())
    if (saved.get('version') != 1 or saved.get('project') != config['name']
            or saved.get('service') != service or saved.get('name') != name):
        raise ValueError('Pending container replacement belongs to another configuration; inspect ' + str(path))
    return saved['previous']


def save_replacement(config, service, name, previous):
    # This is a transaction checkpoint, separate from the historical backup.
    # Never overwrite it with a newly created prototype on a retry.
    write_private(checkpoint_path(), {'version': 1, 'project': config['name'],
                  'service': service, 'name': name, 'previous': previous})
    write_private(ROOT / '.local/dev-container/previous-inspect.json', [previous])


def dependent_services(config, service):
    """Include indirect dependents and namespace references, even before normalization."""
    selected = {service}
    while True:
        added = set()
        for name, entry in config['services'].items():
            dependencies = set(entry.get('depends_on') or [])
            for key in ('network_mode', 'ipc', 'pid'):
                value = entry.get(key) or ''
                if value.startswith('service:'):
                    dependencies.add(value[len('service:'):])
            dependencies.update(value.split(':', 1)[0] for value in entry.get('links') or [])
            dependencies.update(value.split(':', 1)[0] for value in entry.get('volumes_from') or []
                                if not value.startswith('container:'))
            if name not in selected and dependencies & selected:
                added.add(name)
        if not added:
            return selected - {service}
        selected.update(added)


def up(recreate=False):
    preflight()
    config, service, name = configuration()
    image = docker_json('image', 'inspect', config['services'][service]['image'])[0]['Id']
    stamp = fingerprint(config, image)
    legacy = find_container(name + '-sandbox')
    if legacy and legacy['State']['Running']:
        raise ValueError('Stop the legacy ' + name + '-sandbox container on the host first; shared HOME must not run twice')
    current = find_container(name)
    previous = pending_replacement(config, service, name)
    if current:
        labels = current['Config'].get('Labels') or {}
        if (labels.get('com.docker.compose.project') != config['name']
                or labels.get('com.docker.compose.service') != service):
            raise ValueError('Container name belongs to another project; refusing replacement')
        ready = (labels.get(engine.LABEL) == 'v1' and labels.get(STAMP) == stamp
                 and matches_policy(current) and current['Image'] == image)
        if not ready or recreate:
            if not recreate and previous is None:
                command = ('make DOCKER_ACCESS=1 recreate'
                           if os.environ.get('DOCKER_ACCESS') == '1' else 'make recreate')
                raise ValueError('Container configuration/image changed. On the host: make stop; ' + command)
            if current['State']['Running']:
                raise ValueError('Stop the development container from a host terminal with make stop first')
            if previous is None:
                previous = current
                save_replacement(config, service, name, previous)
            run(*DOCKER, 'rm', current['Id'])  # No force and no volume deletion.
            current = None
    # Update other services without traversing back to the Engine-managed
    # development service. --no-start leaves dependency ordering/health checks
    # to the final up, after all containers have their desired configuration.
    deferred = dependent_services(config, service)
    others = [entry for entry in config['services'] if entry != service and entry not in deferred]
    if others:
        compose('up', '--no-start', '--no-deps', '--no-build', *others)
    replacing = not current or previous is not None
    if not current:
        # Compose resolves mounts, networks, ports, dependencies and daemon defaults.
        # This prototype is never started with the default security policy.
        compose('create', '--no-build', '--no-recreate', service)
        prototype = docker_json('inspect', name)[0]
        if prototype['State']['Running']:
            raise ValueError('Unexpected running prototype; refusing removal')
        if prototype['Image'] != image:
            raise ValueError('Image changed during creation; retry after the concurrent build finishes')
        if previous is None:
            previous = prototype
            save_replacement(config, service, name, previous)
        request = integrated_request(prototype, stamp, previous)
        # Docker creates an empty named volume if an old anonymous volume was
        # pruned. Refuse that apparent recovery instead of silently losing data.
        names = [mount['Source'] for mount in request['HostConfig'].get('Mounts') or []
                 if mount['Type'] == 'volume' and mount.get('Source')]
        if names:
            docker_json('volume', 'inspect', *names)
        write_private(ROOT / '.local/dev-container/request.json', request)
        run(*DOCKER, 'rm', prototype['Id'])
        engine.create(name, request)
    if deferred:
        # Namespace-sharing services must reference the final Engine container,
        # never the disposable prototype or a removed predecessor.
        compose('up', '--no-start', '--no-deps', '--no-build',
                *(['--force-recreate'] if replacing else []),
                *(entry for entry in config['services'] if entry in deferred))
    try:
        # Compose starts dependencies while --no-recreate preserves the Engine policy.
        compose('up', '-d', '--no-build', '--no-recreate')
        result = json.loads(run(*DOCKER, 'exec', name, 'python3', '/opt/agent-tools/runtime-check.py', capture=True, timeout=180))
        if (not isinstance(result, dict) or result.get('filesystem_sandbox') is not True
                or result.get('apparmor_profile') != policy.NAME + ' (enforce)'):
            raise ValueError('Incomplete runtime verification')
    except (ValueError, OSError, subprocess.SubprocessError):
        # A failed sandbox must never be presented to VS Code as usable.
        run(*DOCKER, 'stop', name)
        raise ValueError('Sandbox start/check failed; see infra/security/README.md for host setup')
    checkpoint_path().unlink(missing_ok=True)
    print('Development container ready: ' + name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('up', 'check-host', 'build', 'rebuild', 'stop', 'down', 'config', 'shell', 'tmux'))
    parser.add_argument('--recreate', action='store_true')
    args = parser.parse_args()
    try:
        if args.action == 'check-host':
            preflight()
            print('Docker platform supports the workflow; profile loading is verified at start.')
            return
        if args.action != 'up':
            service = project.read_devcontainer(ROOT)['service']
            if args.action == 'build':
                compose('build', service)
            elif args.action == 'rebuild':
                compose('build', '--no-cache', service)
            elif args.action == 'stop':
                compose('stop', service)
            elif args.action == 'down':
                compose('down')
            elif args.action == 'config':
                compose('config', '--quiet')
            else:
                command = (shlex.split(os.environ.get('CONTAINER_SHELL', 'zsh')) if args.action == 'shell'
                           else [*shlex.split(os.environ.get('TMUX', 'tmux')), 'new-session', '-A', '-s', 'docker'])
                environment = [argument for name in ('TZ', 'TERM', 'VTE_VERSION', 'DISPLAY')
                               if name != 'TZ' or os.environ.get('TZ')
                               for argument in ('-e', name + '=' + os.environ.get(name, ''))]
                compose('exec', *environment, '-e', 'COLORTERM=truecolor', service, *command)
            return
        if Path('/.dockerenv').exists():
            raise ValueError('Run make up/recreate on the Docker host; workspace bind sources are host paths')
        directory = ROOT / '.local/dev-container'
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (directory / 'lock').open('w') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError('Another development-container operation is running')
            up(args.recreate)
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()

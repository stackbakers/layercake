#!/usr/bin/env python3
"""Explicit lifecycle for reviewed Engine requests; never replace containers."""
import argparse
import http.client
import json
import os
from pathlib import Path
import re
import shlex
import socket
import subprocess
from urllib.parse import quote

LABEL = 'devenv.agent-delivery.engine'
DOCKER = shlex.split(os.environ.get('DOCKER_CMD', 'docker'))


def docker_json(*args):
    return json.loads(subprocess.check_output([*DOCKER, *args], text=True))


def require_managed(name):
    details = docker_json('inspect', name)[0]
    if (details.get('Config', {}).get('Labels') or {}).get(LABEL) != 'v1':
        raise ValueError('Refusing lifecycle operation on an unmanaged container')
    return details['Id']


def local_endpoint():
    selected = {}
    iterator = iter(DOCKER[1:])
    for argument in iterator:
        if argument in ('--context', '-c', '--host', '-H'):
            value = next(iterator, None)
            if value is None:
                raise ValueError('Missing Docker global option value: ' + argument)
            selected['context' if argument in ('--context', '-c') else 'host'] = value
        elif argument.startswith(('--context=', '--host=')):
            key, value = argument[2:].split('=', 1)
            selected[key] = value
        elif argument.startswith('-H') and len(argument) > 2:
            selected['host'] = argument[2:]
        elif argument.startswith('-c') and len(argument) > 2:
            selected['context'] = argument[2:]
    if 'host' in selected and 'context' in selected:
        raise ValueError('Docker --host and --context cannot be combined')
    context_name = selected.get('context')
    endpoint = selected.get('host')
    if not context_name and not endpoint:
        context_name = os.environ.get('DOCKER_CONTEXT')
        if not context_name:
            endpoint = os.environ.get('DOCKER_HOST')
    if not endpoint:
        context = docker_json('context', 'inspect', *([context_name] if context_name else []))[0]
        endpoint = context['Endpoints']['docker']['Host']
    if not endpoint.startswith('unix://'):
        raise ValueError('Only local Unix-socket Docker endpoints are supported')
    return endpoint


def create(name, request):
    if request.get('Labels', {}).get(LABEL) != 'v1':
        raise ValueError('Request lacks the generator ownership label')
    # Inspect the image locally; creation must not resolve an unexpected tag.
    if not str(request.get('Image', '')).startswith('sha256:'):
        raise ValueError('A pinned local image ID is required')
    docker_json('image', 'inspect', request['Image'])
    endpoint = local_endpoint()

    class Connection(http.client.HTTPConnection):
        def connect(self):
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.settimeout(30)
            self.sock.connect(endpoint[len('unix://'):])

    connection = Connection('localhost', timeout=30)
    try:
        connection.request('POST', '/containers/create?name=' + quote(name, safe=''),
                           json.dumps(request), {'Content-Type': 'application/json'})
        response = connection.getresponse()
        result = json.loads(response.read())
        if response.status != 201:
            raise ValueError(result.get('message', 'Engine creation failed'))
        print(result['Id'])
        for warning in result.get('Warnings') or []:
            print(warning, file=__import__('sys').stderr)
        return result['Id']
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('create', 'start', 'status', 'stop', 'remove'))
    parser.add_argument('name')
    parser.add_argument('--request', type=Path, help='Reviewed JSON, required for create')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*', args.name):
        parser.error('Invalid container name')
    try:
        if args.action == 'create':
            if not args.request:
                parser.error('--request is required for create')
            create(args.name, json.loads(args.request.read_text()))
        else:
            if args.request:
                parser.error('--request is only valid for create')
            container = require_managed(args.name)
            if args.action == 'status':
                info = docker_json('inspect', container)[0]
                print(json.dumps({'Id': container, 'State': info['State']}, indent=2))
            elif args.action == 'remove':
                subprocess.run([*DOCKER, 'rm', container], check=True)
            else:
                subprocess.run([*DOCKER, args.action, container], check=True)
    except (ValueError, OSError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()

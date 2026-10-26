"""Exercise fresh template startup, reuse and fail-closed recovery without Docker mutations."""
import copy
from contextlib import ExitStack
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('dev_container', ROOT / 'infra/dev-container.py')
dev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dev)
runtime_spec = importlib.util.spec_from_file_location('runtime_check', ROOT / 'infra/security/runtime-check.py')
runtime = importlib.util.module_from_spec(runtime_spec)
runtime_spec.loader.exec_module(runtime)


class DevContainerTests(unittest.TestCase):
    def setUp(self):
        self.config = {'name': 'fresh-project', 'services': {'fresh-project': {
            'container_name': 'fresh-project', 'image': 'fresh-project:latest'}}}
        self.prototype = {'Id': 'prototype', 'Image': 'sha256:current',
            'Config': {'Image': 'fresh-project:latest', 'User': 'vscode',
                'Env': ['EXAMPLE=value'], 'Volumes': {'/cache': {}}, 'Labels': {
                    'com.docker.compose.project': 'fresh-project',
                    'com.docker.compose.service': 'fresh-project',
                    'com.docker.compose.config-hash': 'compose-hash'}},
            'State': {'Running': False}, 'AppArmorProfile': 'docker-default',
            'HostConfig': {'Init': True, 'Binds': ['/host/project:/workspace', 'fresh-project_home:/home/vscode'],
                'Mounts': None, 'MaskedPaths': ['/proc/keys', '/sys/firmware'],
                'ReadonlyPaths': ['/proc/sys'], 'NetworkMode': 'fresh-project_default'},
            'Mounts': [{'Type': 'volume', 'Name': 'anonymous-cache', 'Destination': '/cache', 'RW': True},
                {'Type': 'volume', 'Name': 'fresh-project_home', 'Destination': '/home/vscode', 'RW': True}],
            'NetworkSettings': {'Networks': {'fresh-project_default': {'GwPriority': 10}}}}

    def configured(self):
        current = copy.deepcopy(self.prototype)
        current['Config']['Labels'][dev.engine.LABEL] = 'v1'
        current['Config']['Labels'][dev.STAMP] = dev.fingerprint(self.config, current['Image'])
        current['AppArmorProfile'] = dev.policy.NAME
        current['HostConfig'].update(dev.policy.engine_host_config([self.prototype]))
        return current

    def patches(self, current=None):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(dev, 'preflight'))
        stack.enter_context(patch.object(dev, 'configuration', return_value=(self.config, 'fresh-project', 'fresh-project')))
        stack.enter_context(patch.object(dev, 'find_container', side_effect=lambda name:
            None if name.endswith('-sandbox') else current))
        stack.enter_context(patch.object(dev, 'docker_json', side_effect=lambda *args:
            [{'Id': 'sha256:current'}] if args[:2] == ('image', 'inspect') else [self.prototype]))
        mocks = {name: stack.enter_context(patch.object(dev, name))
                 for name in ('compose', 'run', 'write_private')}
        mocks['run'].return_value = '{"filesystem_sandbox":true,"apparmor_profile":"devenv-agent-delivery-v1 (enforce)"}'
        return mocks, stack.enter_context(patch.object(dev.engine, 'create'))

    def test_fresh_project_never_starts_default_prototype(self):
        mocks, create = self.patches()
        dev.up()
        mocks['compose'].assert_any_call('create', '--no-build', '--no-recreate', 'fresh-project')
        mocks['compose'].assert_any_call('up', '-d', '--no-build', '--no-recreate')
        name, request = create.call_args.args
        self.assertEqual(name, 'fresh-project')
        self.assertEqual(request['Image'], 'sha256:current')
        self.assertEqual(request['Labels']['com.docker.compose.service'], 'fresh-project')
        self.assertEqual(request['HostConfig']['MaskedPaths'], ['/sys/firmware'])
        self.assertEqual(request['HostConfig']['ReadonlyPaths'], [])
        self.assertEqual(request['Env'], ['EXAMPLE=value'])
        self.assertEqual(request['HostConfig']['Mounts'][0]['Source'], 'anonymous-cache')
        mocks['run'].assert_any_call(dev.DOCKER, 'rm', 'prototype')
        self.assertFalse(any(call.args[1:2] == ('start',) for call in mocks['run'].call_args_list))

    def test_existing_managed_container_is_reused(self):
        mocks, create = self.patches(self.configured())
        dev.up()
        create.assert_not_called()
        mocks['write_private'].assert_not_called()
        self.assertEqual(mocks['compose'].call_args_list, [unittest.mock.call('up', '-d', '--no-build', '--no-recreate')])

    def test_changed_or_unmanaged_container_requires_explicit_recreate(self):
        mocks, create = self.patches(self.prototype)
        with self.assertRaisesRegex(ValueError, 'make stop; make recreate'):
            dev.up()
        create.assert_not_called()
        mocks['run'].assert_not_called()

    def test_recreate_refuses_running_container(self):
        self.prototype['State']['Running'] = True
        mocks, create = self.patches(self.prototype)
        with self.assertRaisesRegex(ValueError, 'host terminal'):
            dev.up(recreate=True)
        mocks['run'].assert_not_called()
        create.assert_not_called()

    def test_explicit_recreate_replaces_even_matching_stopped_container(self):
        current = self.configured()
        mocks, create = self.patches(current)
        dev.up(recreate=True)
        mocks['run'].assert_any_call(dev.DOCKER, 'rm', current['Id'])
        create.assert_called_once()

    def test_recreate_archives_stopped_container_and_reuses_anonymous_volume(self):
        previous = copy.deepcopy(self.prototype)
        previous['Id'] = 'old'
        previous['Mounts'][0]['Name'] = 'old-cache'
        mocks, create = self.patches(previous)
        dev.up(recreate=True)
        self.assertEqual(mocks['write_private'].call_args_list[0].args[1], [previous])
        mocks['run'].assert_any_call(dev.DOCKER, 'rm', 'old')
        mounts = create.call_args.args[1]['HostConfig']['Mounts']
        self.assertEqual(mounts[0]['Source'], 'old-cache')

    def test_wrong_project_is_never_removed(self):
        self.prototype['Config']['Labels']['com.docker.compose.project'] = 'other'
        mocks, create = self.patches(self.prototype)
        with self.assertRaisesRegex(ValueError, 'another project'):
            dev.up(recreate=True)
        mocks['run'].assert_not_called()
        create.assert_not_called()

    def test_running_legacy_container_blocks_parallel_home_use(self):
        mocks, create = self.patches()
        with patch.object(dev, 'find_container', return_value={'State': {'Running': True}}):
            with self.assertRaisesRegex(ValueError, 'shared HOME'):
                dev.up()
        mocks['compose'].assert_not_called()
        create.assert_not_called()

    def test_failed_runtime_check_stops_development_container(self):
        mocks, _ = self.patches(self.configured())
        mocks['run'].side_effect = [subprocess.CalledProcessError(1, 'runtime-check'), None]
        with self.assertRaisesRegex(ValueError, 'Sandbox start/check failed'):
            dev.up()
        mocks['run'].assert_called_with(dev.DOCKER, 'stop', 'fresh-project')

    def test_empty_runtime_output_is_not_accepted_as_verification(self):
        mocks, _ = self.patches(self.configured())
        mocks['run'].return_value = ''
        with self.assertRaisesRegex(ValueError, 'Sandbox start/check failed'):
            dev.up()
        mocks['run'].assert_called_with(dev.DOCKER, 'stop', 'fresh-project')

    def test_runtime_timeout_stops_container(self):
        mocks, _ = self.patches(self.configured())
        mocks['run'].side_effect = [subprocess.TimeoutExpired('runtime-check', 180), None]
        with self.assertRaisesRegex(ValueError, 'Sandbox start/check failed'):
            dev.up()
        mocks['run'].assert_called_with(dev.DOCKER, 'stop', 'fresh-project')

    def test_preflight_rejects_unsupported_hosts(self):
        for info in ({'OSType': 'windows', 'Architecture': 'amd64'},
                     {'OSType': 'linux', 'Architecture': 'aarch64'},
                     {'OSType': 'linux', 'Architecture': 'x86_64', 'SecurityOptions': []},
                     {'OSType': 'linux', 'Architecture': 'x86_64', 'SecurityOptions': ['name=apparmor', 'name=rootless']}):
            with self.subTest(info=info), patch.object(dev.engine, 'local_endpoint', return_value='unix:///unused'), \
                    patch.object(dev, 'docker_json', return_value=info):
                with self.assertRaises(ValueError):
                    dev.preflight()

    def test_configuration_rejects_ignored_devcontainer_features(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(dev, 'ROOT', Path(directory)), \
                patch.object(dev, 'compose', return_value=json.dumps(self.config)):
            target = Path(directory) / '.devcontainer/devcontainer.json'
            target.parent.mkdir()
            target.write_text(json.dumps({'service': 'fresh-project', 'features': {'example': {}}}))
            with self.assertRaisesRegex(ValueError, 'features'):
                dev.configuration()


class RuntimeCheckTests(unittest.TestCase):
    def test_standard_profile_fails_before_any_doctor_call(self):
        with patch.object(runtime.Path, 'read_text', return_value='docker-default (enforce)'), \
                patch.object(runtime.subprocess, 'run') as doctor:
            with self.assertRaisesRegex(SystemExit, 'Wrong AppArmor profile'):
                runtime.main()
            doctor.assert_not_called()

    def test_sandbox_unavailable_or_missing_report_fails(self):
        for report in ('', '{"filesystem_sandbox":false}'):
            with self.subTest(report=report), \
                    patch.object(runtime.Path, 'read_text', return_value=dev.policy.NAME + ' (enforce)'), \
                    patch.object(runtime.subprocess, 'run', return_value=SimpleNamespace(stdout=report)):
                with self.assertRaisesRegex(SystemExit, 'Bubblewrap sandbox unavailable'):
                    runtime.main()

    def test_provider_auth_is_not_required_for_local_sandbox_verification(self):
        report = '{"filesystem_sandbox":true,"harnesses":{"claude-code":{"auth":"missing"}}}'
        with patch.object(runtime.Path, 'read_text', return_value=dev.policy.NAME + ' (enforce)'), \
                patch.object(runtime.subprocess, 'run', return_value=SimpleNamespace(stdout=report)), \
                patch('builtins.print') as output:
            runtime.main()
            self.assertTrue(json.loads(output.call_args.args[0])['filesystem_sandbox'])


if __name__ == '__main__':
    unittest.main()

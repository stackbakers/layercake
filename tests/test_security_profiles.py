"""Validate opt-in policy deltas without loading policies or changing host rights."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "template"
SECURITY = ROOT / 'infra/security'
spec = importlib.util.spec_from_file_location('prepare_security', SECURITY / 'prepare.py')
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)
smoke_spec = importlib.util.spec_from_file_location('sandbox_smoke', ROOT / 'infra/agent-tools/sandbox-smoke.py')
smoke = importlib.util.module_from_spec(smoke_spec)
smoke_spec.loader.exec_module(smoke)
engine_spec = importlib.util.spec_from_file_location('engine_container', SECURITY / 'engine-container.py')
engine = importlib.util.module_from_spec(engine_spec)
engine_spec.loader.exec_module(engine)


class ProfileTests(unittest.TestCase):
    def test_full_engine_request_preserves_gateway_priorities(self):
        original = {'Image': 'sha256:abc', 'Config': {'Image': 'example'},
            'HostConfig': {'MaskedPaths': ['/sys/firmware'],
                'ReadonlyPaths': ['/proc/sys'], 'NetworkMode': 'internal'},
            'Mounts': [], 'NetworkSettings': {'Networks': {
                'internal': {'GwPriority': 0, 'IPAddress': '172.20.0.2'},
                'outbound': {'GwPriority': 100, 'IPAddress': '172.21.0.2'}}}}
        before = json.dumps(original)
        result = prepare.engine_create_request([original])
        self.assertEqual(result['NetworkingConfig']['EndpointsConfig'], {
            'internal': {'GwPriority': 0}, 'outbound': {'GwPriority': 100}})
        self.assertEqual(json.dumps(original), before)

    def test_full_engine_request_preserves_mounts_networks_and_pins_volume(self):
        original = {'Image': 'sha256:abc', 'Config': {'Image': 'mutable:tag',
            'Env': ['EXAMPLE=value'], 'Entrypoint': ['entrypoint'], 'Cmd': ['sleep', 'infinity'],
            'Volumes': {'/home/user': {}}, 'Labels': {'com.docker.compose.project': 'old', 'custom': 'keep'}},
            'HostConfig': {'MaskedPaths': ['/proc/keys', '/sys/firmware'],
                'ReadonlyPaths': ['/proc/sys'], 'Binds': ['/host/work:/workspace:rw'],
                'NetworkMode': 'project_default', 'Init': True},
            'Mounts': [{'Type': 'volume', 'Name': 'persisted-home', 'Destination': '/home/user', 'RW': True}],
            'NetworkSettings': {'Networks': {'project_default': {'Aliases': ['service'],
                'IPAddress': '172.20.0.2', 'IPAMConfig': {'IPv4Address': '172.20.0.3'}}}}}
        before = json.dumps(original)
        result = prepare.engine_create_request([original])
        self.assertEqual(json.dumps(original), before)
        self.assertEqual(result['Image'], 'sha256:abc')
        self.assertEqual(result['Env'], ['EXAMPLE=value'])
        self.assertEqual(result['HostConfig']['Binds'], ['/host/work:/workspace:rw'])
        self.assertEqual(result['HostConfig']['Mounts'][0]['Source'], 'persisted-home')
        self.assertTrue(result['HostConfig']['Init'])
        self.assertNotIn('com.docker.compose.project', result['Labels'])
        self.assertEqual(result['Labels']['custom'], 'keep')
        self.assertEqual(result['NetworkingConfig']['EndpointsConfig']['project_default'],
            {'Aliases': ['service'], 'IPAMConfig': {'IPv4Address': '172.20.0.3'}})

    def test_lifecycle_refuses_unmanaged_container(self):
        for labels in (None, {}, {engine.LABEL: 'unknown'}):
            with patch.object(engine, 'docker_json', return_value=[{'Id': 'id', 'Config': {'Labels': labels}}]):
                with self.assertRaises(ValueError):
                    engine.require_managed('existing')

    def test_engine_creation_reports_conflict_without_replacing(self):
        response = unittest.mock.Mock(status=409)
        response.read.return_value = b'{"message":"name already exists"}'
        with patch.object(engine, 'docker_json', return_value=[]), \
                patch.dict('os.environ', {'DOCKER_HOST': 'unix:///unused', 'DOCKER_CONTEXT': ''}), \
                patch('http.client.HTTPConnection.request') as request, \
                patch('http.client.HTTPConnection.getresponse', return_value=response):
            with self.assertRaisesRegex(ValueError, 'name already exists'):
                engine.create('example', {'Image': 'sha256:abc', 'Labels': {engine.LABEL: 'v1'}})
            self.assertEqual(request.call_count, 1)
            self.assertEqual(request.call_args.args[0], 'POST')

    def test_engine_fragment_preserves_other_masks_and_security_options(self):
        host = {'MaskedPaths': ['/proc/keys', '/sys/firmware', '/custom/masked'],
                'ReadonlyPaths': ['/proc/sys', '/custom/readonly'],
                'SecurityOpt': ['no-new-privileges', 'apparmor=old', 'seccomp=old']}
        original = json.dumps(host)
        result = prepare.engine_host_config([{'HostConfig': host}])
        self.assertEqual(result['MaskedPaths'], ['/sys/firmware', '/custom/masked'])
        self.assertEqual(result['ReadonlyPaths'], ['/custom/readonly'])
        self.assertEqual(result['SecurityOpt'][:2], ['no-new-privileges', 'apparmor=devenv-agent-delivery-v1'])
        self.assertEqual(json.loads(result['SecurityOpt'][2].split('=', 1)[1]), prepare.seccomp())
        self.assertEqual(json.dumps(host), original)
        self.assertEqual(set(result), {'MaskedPaths', 'ReadonlyPaths', 'SecurityOpt'})

    def test_engine_fragment_rejects_missing_or_ambiguous_defaults(self):
        for document in ({}, [], [{}, {}], [{}], [{'HostConfig': {'MaskedPaths': [], 'ReadonlyPaths': []}}]):
            with self.assertRaises(ValueError):
                prepare.engine_host_config(document)
        for path in ('relative', '/sys/../proc/keys', '//sys/firmware', '/sys//firmware', '/sys/firmware\n', '/'):
            with self.assertRaises(ValueError):
                prepare.engine_host_config([{'HostConfig': {'MaskedPaths': [path], 'ReadonlyPaths': ['/proc/sys']}}])
        with self.assertRaises(ValueError):
            prepare.engine_host_config([{'HostConfig': {'MaskedPaths': ['/sys/firmware'],
                'ReadonlyPaths': ['/proc/sys'], 'SecurityOpt': ['systempaths=unconfined']}}])

    def test_generated_profiles_match_sources(self):
        self.assertEqual(json.loads((SECURITY / 'seccomp.json').read_text()), prepare.seccomp())
        self.assertEqual((SECURITY / 'apparmor.profile').read_text(), prepare.apparmor())

    def test_seccomp_retains_every_upstream_rule_and_default(self):
        base = json.loads((SECURITY / 'upstream/seccomp-default.json').read_text())
        effective = prepare.seccomp()
        self.assertEqual(effective['defaultAction'], 'SCMP_ACT_ERRNO')
        self.assertEqual(effective['syscalls'][:len(base['syscalls'])], base['syscalls'])
        self.assertEqual({k:v for k,v in effective.items() if k!='syscalls'}, {k:v for k,v in base.items() if k!='syscalls'})
        extra = effective['syscalls'][len(base['syscalls']):]
        self.assertEqual(set(n for rule in extra for n in rule['names']), {'clone','unshare','mount','umount2','pivot_root'})
        self.assertTrue(all(rule['includes']=={'arches':['amd64']} for rule in extra))

    def test_clone_requires_user_namespace_and_rejects_foreign_flags(self):
        rule=next(r for r in prepare.seccomp()['syscalls'] if r.get('includes')=={'arches':['amd64']} and r['names']==['clone'])
        arg=rule['args'][0]
        def permitted(flags):return flags & arg['value'] == arg['valueTwo']
        newuser=0x10000000
        self.assertTrue(permitted(newuser|0x20000|0x20000000|17))
        self.assertTrue(permitted(newuser|0x20000|0x40000000|17))
        for flags in (17,0x20000|17,newuser|0x2000000,newuser|0x10000):
            self.assertFalse(permitted(flags))

    def test_unshare_does_not_allow_arbitrary_namespace_combinations(self):
        extra=[r for r in prepare.seccomp()['syscalls'] if r.get('includes')=={'arches':['amd64']} and r['names']==['unshare']]
        self.assertEqual({r['args'][0]['value'] for r in extra},{0x10000000,0x20000000})
        self.assertTrue(all(r['args'][0]['op']=='SCMP_CMP_EQ' for r in extra))

    def test_apparmor_preserves_specific_denials(self):
        template=(SECURITY/'upstream/apparmor-template.go').read_text().split('const baseTemplate = `',1)[1].split('`',1)[0]
        profile=prepare.apparmor()
        for line in template.splitlines():
            if line.strip().startswith('deny ') and line.strip()!='deny mount,':
                self.assertIn(line,profile)
        self.assertIn('abi <abi/4.0>',profile)
        self.assertIn('  userns,',profile)
        self.assertNotIn('  mount,',profile)
        self.assertNotIn('flags=(unconfined)',profile)
        self.assertNotIn('{{',profile)

    def test_apparmor_covers_bubblewrap_propagation_and_atime_remounts(self):
        profile = prepare.apparmor()
        self.assertIn('mount options=(rprivate) -> /oldroot/,', profile)
        self.assertNotIn('mount options=(rprivate) -> /,', profile)
        for suffix in ('', ',relatime', ',noatime', ',nodiratime', ',noatime,nodiratime'):
            self.assertIn(f'mount options=(remount,bind,ro,nosuid,nodev{suffix}) -> /**,', profile)
            self.assertIn(f'mount options=(remount,bind,rw,nosuid,nodev,noexec{suffix}) -> /**,', profile)

    def test_network_probe_rejects_outer_namespace_even_without_docker_network(self):
        observed = []
        def unisolated_run(name, argv, **kwargs):
            result = subprocess.run(argv, capture_output=True, timeout=5)
            observed.append((name, result.returncode, kwargs))
        smoke.check_network_isolation(unisolated_run, lambda code: [sys.executable, '-c', code])
        self.assertEqual(observed, [('checks-network-denied', 0, {'checks': True, 'expect': 1})])

    def test_apparmor_all_exact_mount_rules_support_bubblewrap_silent_flag(self):
        profile = prepare.apparmor()
        for line in profile.splitlines():
            if line.startswith('  mount options=(') and ',silent)' not in line:
                self.assertIn(line.replace(') ->', ',silent) ->'), profile)
        self.assertIn('mount options=(rslave,silent) -> /,', profile)
        self.assertIn('mount options=(rprivate,silent) -> /oldroot/,', profile)

    def test_compose_handles_renamed_project_without_mutating_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);path=root/'docker-compose.yml'
            content='services:\n  renamed-project:\n    image: example\nvolumes:\n  home:\n'
            path.write_text(content)
            overlay=prepare.compose(root)
            self.assertEqual(set(overlay['services']),{'renamed-project'})
            options=overlay['services']['renamed-project']['security_opt']
            self.assertEqual(options[0],'apparmor=devenv-agent-delivery-v1')
            self.assertEqual(path.read_text(),content)
            self.assertNotIn('cap_add',overlay['services']['renamed-project'])
            path.write_text('services:\n  first:\n  second:\n')
            with self.assertRaises(ValueError):prepare.compose(root)


if __name__=='__main__':unittest.main()

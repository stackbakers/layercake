"""Host runner contract without a daemon; opt-in real local-daemon integration."""
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import selectors
import socket
import time
import tempfile
import unittest
import uuid

REPO = Path(__file__).resolve().parents[1]
RUNNER = REPO / 'tools/template-toolchain.sh'
IMAGE_ID = 'sha256:' + 'f' * 64


class ToolchainRunnerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='toolchain-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.log = self.root / 'docker.jsonl'
        docker = self.bin / 'docker'
        docker.write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
if sys.argv[1] == 'run' and os.environ.get('RUN_WAIT'):
    import signal, time
    signal.signal(signal.SIGTERM, lambda *args: sys.exit(143))
with open(os.environ['DOCKER_LOG'], 'a') as stream:
    stream.write(json.dumps(sys.argv[1:]) + '\\n')
if sys.argv[1] == 'build' and '--iidfile' in sys.argv:
    Path(sys.argv[sys.argv.index('--iidfile') + 1]).write_text(os.environ['IMAGE_ID'] + '\\n')
if sys.argv[1] == 'run' and '/component-selections.json' in ' '.join(sys.argv):
    print(os.environ.get('COMPONENT_TRANSPORT', 'plain'))
if sys.argv[1] == 'run' and os.environ.get('RUN_WAIT'):
    while True:
        time.sleep(0.01)
sys.exit(int(os.environ.get('BUILD_STATUS' if sys.argv[1] == 'build' else 'RUN_STATUS', '0')))
''')
        docker.chmod(0o755)
        self.parent = self.root / 'output space, "quote" $;`'
        self.parent.mkdir()
        self.source = self.root / 'source space, "quote" $;`'
        self.source.mkdir()
        self.env = dict(os.environ, PATH=f'{self.bin}:{os.environ["PATH"]}',
                        DOCKER_LOG=str(self.log), IMAGE_ID=IMAGE_ID, NAME='sample', REF='v1.0.0',
                        OUT=str(self.parent / 'new'), SOURCE=str(self.source),
                        HOME=str(self.root / 'home'), SSH_AUTH_SOCK='')

    def run_tool(self, operation='generate', *args, **env):
        return subprocess.run(['sh', str(RUNNER), operation, *args], cwd=REPO,
                              env=dict(self.env, **env), text=True, capture_output=True)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_make_generate_accepts_omitted_ref_but_release_requires_it(self):
        env = self.env.copy()
        del env["REF"]
        for operation in ("generate", "release"):
            result = subprocess.run(["make", operation], cwd=REPO, env=env, capture_output=True)
            if operation == "generate":
                self.assertEqual(result.returncode, 0, result.stderr)
                args = self.calls()[-1]
                self.assertEqual(args[args.index("--ref") + 1], "")
            else:
                self.assertNotEqual(result.returncode, 0)

    def ssh_fixture(self):
        agent = self.root / 'agent, "quote" $(shell false);`'
        agent_socket = socket.socket(socket.AF_UNIX)
        self.addCleanup(agent_socket.close)
        agent_socket.bind(str(agent))
        known_hosts = Path(self.env['HOME']) / '.ssh/known_hosts'
        known_hosts.parent.mkdir(parents=True)
        known_hosts.write_text('fixture-host-key\n')
        return agent, known_hosts

    def test_ssh_sources_forward_agent_and_known_hosts_readonly(self):
        agent, known_hosts = self.ssh_fixture()
        for operation in ('generate', 'release'):
            for source in ('example.invalid:team/template.git',
                           'git@example.invalid:team/template.git',
                           'ssh://git@example.invalid/team/template.git',
                           'git+ssh://git@example.invalid/team/template.git'):
                with self.subTest(operation=operation, source=source):
                    self.log.unlink(missing_ok=True)
                    result = subprocess.run(['make', '--no-print-directory', operation,
                                             f'SSH_AUTH_SOCK={agent}'], cwd=REPO,
                                            env=dict(self.env, SOURCE=source),
                                            text=True, capture_output=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    run = self.calls()[1]
                    mounts = [next(csv.reader([run[i + 1]]))
                              for i, arg in enumerate(run) if arg == '--mount']
                    self.assertIn(['type=bind', f'source={agent}',
                                   'target=/run/host-ssh-agent', 'readonly'], mounts)
                    self.assertIn(['type=bind', f'source={known_hosts}',
                                   'target=/run/host-ssh-known-hosts', 'readonly'], mounts)
                    self.assertEqual(len(mounts), 4)
                    self.assertIn('SSH_AUTH_SOCK=/run/host-ssh-agent', run)
                    self.assertIn('GIT_SSH_COMMAND=ssh -o BatchMode=yes -o StrictHostKeyChecking=yes '
                                  '-o UserKnownHostsFile=/run/host-ssh-known-hosts', run)
                    self.assertEqual(run[run.index('--source') + 1], source)

    def test_ssh_prerequisites_fail_before_build(self):
        agent, known_hosts = self.ssh_fixture()
        for path in ('', str(self.root / 'missing'), str(known_hosts)):
            with self.subTest(path=path):
                result = self.run_tool(SOURCE='git@example.invalid:repo.git', SSH_AUTH_SOCK=path)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('SSH_AUTH_SOCK', result.stderr)
                self.assertEqual(self.calls(), [])
        known_hosts.unlink()
        result = self.run_tool(SOURCE='git@example.invalid:repo.git', SSH_AUTH_SOCK=str(agent))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('known_hosts', result.stderr)
        self.assertEqual(self.calls(), [])

    def test_non_ssh_sources_do_not_receive_ssh_credentials(self):
        agent, _ = self.ssh_fixture()
        for source in (str(self.source), 'https://example.invalid/template.git'):
            with self.subTest(source=source):
                self.log.unlink(missing_ok=True)
                result = self.run_tool(SOURCE=source, SSH_AUTH_SOCK=str(agent))
                self.assertEqual(result.returncode, 0, result.stderr)
                run = self.calls()[1]
                self.assertNotIn(str(agent), ' '.join(run))
                self.assertFalse(any(arg.startswith(('SSH_AUTH_SOCK=', 'GIT_SSH_COMMAND='))
                                     for arg in run))

    def test_file_url_sources_are_decoded_and_mounted_read_only(self):
        profile = self.root / 'profile space, quote" $'
        profile.mkdir()
        result = self.run_tool(SOURCE=self.source.as_uri(), PROFILE=profile.as_uri())
        self.assertEqual(result.returncode, 0, result.stderr)
        run = self.calls()[1]
        mounts = [next(csv.reader([run[i + 1]])) for i, arg in enumerate(run) if arg == '--mount']
        for source, option in ((self.source, '--source'), (profile, '--profile')):
            self.assertIn(['type=bind', f'source={source}', f'target={source}', 'readonly'], mounts)
            self.assertEqual(run[run.index(option) + 1], str(source))
        self.assertNotIn('SSH_AUTH_SOCK=/run/host-ssh-agent', run)

    def test_escaped_profile_filename_preserves_manifest_separator(self):
        profile = self.root / 'profile # numbered'
        profile.mkdir()
        selection = profile.as_uri() + '#qa/workspace.yaml'
        result = self.run_tool(PROFILE=selection)
        self.assertEqual(result.returncode, 0, result.stderr)
        run = self.calls()[1]
        option = run[run.index('--profile') + 1]
        self.assertEqual(option.split('#', 1)[1], 'qa/workspace.yaml')
        self.assertIn('%23', option.split('#', 1)[0])
        self.assertTrue(any(f'source={profile}' in arg for arg in run))

    def test_explicit_scp_profile_mounts_credentials(self):
        agent, _ = self.ssh_fixture()
        profile = 'example.invalid:private/profiles.git#profiles/team/workspace.yaml'
        result = self.run_tool(PROFILE=profile, SSH_AUTH_SOCK=str(agent))
        self.assertEqual(result.returncode, 0, result.stderr)
        run = self.calls()[1]
        self.assertEqual(run[run.index('--profile') + 1], profile)
        self.assertIn('SSH_AUTH_SOCK=/run/host-ssh-agent', run)

    def test_named_remote_helper_rejected_before_forwarding_credentials(self):
        result = self.run_tool(PROFILE='unsupported::repo', PROFILE_SSH='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Git source protocol', result.stderr)
        self.assertEqual(self.calls(), [])

    def test_argument_boundaries_mounts_ownership_and_lifetime(self):
        result = self.run_tool(REF='v1.0.0;$(touch SHOULD_NOT_EXIST)')
        self.assertEqual(result.returncode, 0, result.stderr)
        build, run = self.calls()
        self.assertEqual(build[:-2], ['build', '--file', str(REPO / 'tools/toolchain.Dockerfile'),
                                     '--tag', 'devenv-template:toolchain', '--iidfile'])
        self.assertEqual(build[-1], str(REPO))
        self.assertFalse(Path(build[-2]).exists())
        self.assertIn('--rm', run)
        self.assertIn('--init', run)
        self.assertEqual(run[run.index('--user') + 1], f'{os.getuid()}:{os.getgid()}')
        mounts = [next(csv.reader([run[i + 1]])) for i, arg in enumerate(run) if arg == '--mount']
        for path, readonly in ((REPO, True), (self.source, True), (self.parent / 'new', False)):
            mount = next(item for item in mounts if f'source={path}' in item)
            self.assertIn(f'target={path}', mount)
            self.assertEqual('readonly' in mount, readonly)
        command = run[run.index(IMAGE_ID) + 1:]
        self.assertEqual(command, ['python', str(REPO / 'tools/template-release.py'), 'generate',
            '--source', str(self.source), '--ref', 'v1.0.0;$(touch SHOULD_NOT_EXIST)',
            '--project-name', 'sample', '--output', str(self.parent / 'new')])
        for forbidden in ('--privileged', '--cap-add', '--device', '--pid', '--ipc', '--network', '--name'):
            self.assertNotIn(forbidden, run)
        self.assertNotIn('docker.sock', ' '.join(run))
        self.assertFalse((REPO / 'SHOULD_NOT_EXIST').exists())

    def test_make_defaults_and_overrides_and_no_host_python(self):
        for source in ('', str(self.source)):
            with self.subTest(source=source):
                self.log.unlink(missing_ok=True)
                result = subprocess.run(['make', '--no-print-directory', 'generate'], cwd=REPO,
                    env=dict(self.env, SOURCE=source), text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                run = self.calls()[1]
                self.assertEqual(run[run.index('--source') + 1], source or str(REPO))
        self.assertNotIn('template-toolchain', (REPO / 'template/Makefile').read_text())
        self.assertNotIn('template-toolchain', (REPO / 'template/.devenv/devenv.mk').read_text())

    def test_make_passes_literal_dollars_and_shell_characters(self):
        marker = self.root / 'must-not-exist'
        literal = f'v1.0.0;$(shell touch {marker});`echo value` $HOME'
        for command_line in (False, True):
            with self.subTest(command_line=command_line):
                self.log.unlink(missing_ok=True)
                command = ['make', '--no-print-directory', 'generate']
                if command_line:
                    command.append(f'REF={literal}')
                result = subprocess.run(command, cwd=REPO,
                    env=dict(self.env, REF=literal), text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                run = self.calls()[1]
                self.assertEqual(run[run.index('--ref') + 1], literal)
                self.assertFalse(marker.exists())

    def test_missing_values_fail_before_build_with_usage(self):
        for key in ('NAME', 'REF', 'OUT'):
            with self.subTest(key=key):
                result = subprocess.run(['make', '--no-print-directory', 'release'], cwd=REPO,
                    env=dict(self.env, **{key: ''}), text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Usage:', result.stderr)
                self.assertEqual(self.calls(), [])

    def test_relative_paths_and_url_source(self):
        relative_source = os.path.relpath(self.source, REPO)
        relative_out = os.path.relpath(self.parent / 'new', REPO)
        result = self.run_tool(SOURCE=relative_source, OUT=relative_out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(self.source), self.calls()[1])
        self.log.unlink()
        url = 'https://example.invalid/template.git'
        result = self.run_tool(SOURCE=url)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(url, self.calls()[1])
        self.assertNotIn('GIT_CONFIG_COUNT=1', self.calls()[1])

    def test_make_resolves_output_home_prefix_without_evaluating_path(self):
        for operation in ('generate', 'release'):
            with self.subTest(operation=operation):
                self.log.unlink(missing_ok=True)
                result = subprocess.run([
                    'make', '--no-print-directory', operation, 'OUT=~/new $;`',
                ], cwd=REPO, env=dict(self.env, HOME=str(self.parent)),
                    text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                run = self.calls()[1]
                output = self.parent / 'new $;`'
                self.assertEqual(run[run.index('--output') + 1], str(output))
                self.assertTrue(output.is_dir())
                mounts = [next(csv.reader([run[i + 1]]))
                          for i, arg in enumerate(run) if arg == '--mount']
                self.assertIn(['type=bind', f'source={output}', f'target={output}'], mounts)

    def test_bare_tilde_output_resolves_to_home(self):
        result = self.run_tool(OUT='~', HOME=str(self.parent))
        self.assertEqual(result.returncode, 0, result.stderr)
        run = self.calls()[1]
        self.assertEqual(run[run.index('--output') + 1], str(self.parent))

    def test_home_prefix_output_checks_precede_build(self):
        occupied = self.parent / 'occupied'
        occupied.mkdir()
        (occupied / '.keep').write_text('preserve')
        (self.parent / 'link').symlink_to(self.parent / 'missing')
        for output, home in (
            ('~/occupied', str(self.parent)),
            ('~/link', str(self.parent)),
            ('~/missing/new', str(self.parent)),
            ('~/new', str(self.source)),
            ('~/new', ''),
        ):
            with self.subTest(output=output, home=home):
                result = self.run_tool(OUT=output, HOME=home)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.calls(), [])
        self.assertEqual((occupied / '.keep').read_text(), 'preserve')

    def test_unsafe_or_existing_outputs_and_missing_parents_precede_build(self):
        existing = self.parent / 'existing'
        existing.mkdir()
        (existing / '.keep').write_text('preserve')
        link = self.parent / 'broken'
        link.symlink_to(self.parent / 'missing')
        for output in (existing, link, REPO / 'new', self.source / 'new',
                       self.parent / 'missing/new',
                       Path('/toolchain-test-nonexistent-output')):
            with self.subTest(output=output):
                result = self.run_tool(OUT=str(output))
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.calls(), [])
        self.assertNotEqual(self.run_tool(SOURCE='/').returncode, 0)
        self.assertEqual(self.calls(), [])
        alias = self.parent / 'source-alias'
        alias.symlink_to(self.source, target_is_directory=True)
        self.assertNotEqual(self.run_tool(OUT=str(alias / 'new')).returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_target_directly_under_tmp(self):
        with tempfile.TemporaryDirectory(dir='/tmp', prefix='generate-target-') as target:
            result = self.run_tool(OUT=target)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_existing_empty_target_is_mounted_directly(self):
        output = self.parent / 'empty'
        output.mkdir()
        result = self.run_tool(OUT=str(output))
        self.assertEqual(result.returncode, 0, result.stderr)
        mounts = [next(csv.reader([self.calls()[1][i + 1]]))
                  for i, arg in enumerate(self.calls()[1]) if arg == '--mount']
        self.assertIn(['type=bind', f'source={output}', f'target={output}'], mounts)

    def test_worktree_git_metadata_paths_are_readonly_without_host_git(self):
        git_dir = self.root / 'external metadata, "$;' / 'worktree'
        git_dir.mkdir(parents=True)
        common_dir = self.root / 'common metadata, "$;'
        common_dir.mkdir()
        (self.source / '.git').write_text(f'gitdir: {os.path.relpath(git_dir, self.source)}\n')
        (git_dir / 'commondir').write_text(os.path.relpath(common_dir, git_dir) + '\n')
        result = self.run_tool()
        self.assertEqual(result.returncode, 0, result.stderr)
        run = self.calls()[1]
        mounts = [next(csv.reader([run[i + 1]])) for i, arg in enumerate(run) if arg == '--mount']
        for path in (git_dir, common_dir):
            self.assertIn(['type=bind', f'source={path}', f'target={path}', 'readonly'], mounts)
        self.assertEqual(run[run.index('--source') + 1], str(self.source))
        self.assertEqual(len(self.calls()), 2)  # build/run only; no host Git invocation
        for parent in (git_dir, common_dir):
            with self.subTest(parent=parent):
                self.log.unlink(missing_ok=True)
                self.assertNotEqual(self.run_tool(OUT=str(parent / 'new')).returncode, 0)
                self.assertEqual(self.calls(), [])

    def test_worktree_nested_gitdir_needs_only_common_metadata_mount(self):
        common_dir = self.root / 'main repository metadata'
        git_dir = common_dir / 'worktrees/linked'
        git_dir.mkdir(parents=True)
        (self.source / '.git').write_text(f'gitdir: {git_dir}\n')
        (git_dir / 'commondir').write_text('../..\n')
        result = self.run_tool()
        self.assertEqual(result.returncode, 0, result.stderr)
        run = self.calls()[1]
        mounts = [next(csv.reader([run[i + 1]])) for i, arg in enumerate(run) if arg == '--mount']
        self.assertIn(['type=bind', f'source={common_dir}', f'target={common_dir}', 'readonly'], mounts)
        self.assertFalse(any(f'source={git_dir}' in mount for mount in mounts))

    def test_build_and_run_failures_propagate_and_no_persistent_container(self):
        self.assertEqual(self.run_tool(BUILD_STATUS='17').returncode, 17)
        self.assertEqual(len(self.calls()), 1)
        self.log.unlink()
        self.assertEqual(self.run_tool(RUN_STATUS='23').returncode, 23)
        self.assertIn('--rm', self.calls()[1])
        self.assertEqual(len(self.calls()), 2)

    def test_output_cannot_expose_internal_tmp_or_home(self):
        for parent in (Path('/tmp/toolchain-home'),):
            if not parent.is_dir():
                continue
            with self.subTest(parent=parent):
                result = self.run_tool(SOURCE='https://example.invalid/template.git',
                                       OUT=str(parent / (self.root.name + '-output')))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('internal temporary toolchain data', result.stderr)
                self.assertEqual(self.calls(), [])

    def test_signals_reach_docker_process(self):
        process = subprocess.Popen(['sh', str(RUNNER), 'check'], cwd=REPO,
            env=dict(self.env, RUN_WAIT='1'), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: process.kill() if process.poll() is None else None)
        deadline = time.monotonic() + 5
        while len(self.calls()) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(len(self.calls()), 2)
        process.terminate()
        process.communicate(timeout=5)
        self.assertEqual(process.returncode, 143)
        self.assertIn('--rm', self.calls()[1])

    def test_failed_check_fails_host_and_internal_make(self):
        result = subprocess.run(['make', '--no-print-directory', 'check'], cwd=REPO,
            env=dict(self.env, RUN_STATUS='23'), text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        python = self.bin / 'python'
        python.write_text('#!/bin/sh\nexit 19\n')
        python.chmod(0o755)
        result = subprocess.run(['make', '--no-print-directory', '-f',
            'tools/toolchain-checks.mk', 'check'], cwd=REPO,
            env=self.env, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Error 19', result.stderr)

    def test_checks_use_internal_make_and_run_preserves_arguments(self):
        for target in ('check', 'test', 'test-plain'):
            self.log.unlink(missing_ok=True)
            self.assertEqual(self.run_tool(target).returncode, 0)
            command = self.calls()[1]
            self.assertEqual(command[command.index(IMAGE_ID) + 1:],
                ['make', '--no-print-directory', '-f', 'tools/toolchain-checks.mk', target])
        self.log.unlink()
        self.assertEqual(self.run_tool('run', 'printf', '%s', 'space $;`').returncode, 0)
        self.assertEqual(self.calls()[1][-3:], ['printf', '%s', 'space $;`'])

    def test_build_context_is_allowlisted(self):
        rules = (REPO / 'tools/toolchain.Dockerfile.dockerignore').read_text().splitlines()
        self.assertEqual([line for line in rules if line and not line.startswith('#')], [
            '**', '!requirements-dev.txt', '!tools/', '!tools/toolchain-entrypoint.sh',
            '!tools/toolchain.Dockerfile', '!tools/toolchain.Dockerfile.dockerignore'])


@unittest.skipUnless(os.environ.get('TOOLCHAIN_DOCKER_TESTS') == '1',
                     'Live toolchain integration requires TOOLCHAIN_DOCKER_TESTS=1 and matching local Docker host paths')
class ToolchainDockerTests(unittest.TestCase):
    def build_image(self):
        with tempfile.TemporaryDirectory() as directory:
            iid_file = Path(directory) / 'image'
            build = subprocess.run(['sh', str(RUNNER), 'bootstrap', '--iidfile', str(iid_file)],
                                   cwd=REPO, text=True, capture_output=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            return iid_file.read_text().strip()

    def test_agent_and_known_hosts_work_through_readonly_mount(self):
        def docker(*args):
            result = subprocess.run(['docker', *args], text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout.strip()

        image = self.build_image()
        volume = docker('volume', 'create', f'toolchain-ssh-test-{uuid.uuid4().hex}')
        self.addCleanup(subprocess.run, ['docker', 'volume', 'rm', volume],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        identity = f'{os.getuid()}:{os.getgid()}'
        docker('run', '--rm', '--mount', f'type=volume,source={volume},target=/fixture',
               image, 'chown', identity, '/fixture')
        agent = docker('run', '--detach', '--rm', '--init', '--user', identity,
                       '--mount', f'type=volume,source={volume},target=/fixture', image,
                       'sh', '-c',
                       'umask 077; ssh-keygen -q -t ed25519 -N "" -f /tmp/test-key && '
                       'printf "fixture.invalid " > /fixture/host-ssh-known-hosts && '
                       'cat /tmp/test-key.pub >> /fixture/host-ssh-known-hosts && '
                       'exec ssh-agent -a /fixture/host-ssh-agent sh -c '
                       '\'ssh-add /tmp/test-key >/dev/null && touch /fixture/ready && exec sleep 300\'')
        self.addCleanup(subprocess.run, ['docker', 'stop', '--time', '1', agent],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            ready = subprocess.run(['docker', 'exec', agent, 'test', '-f', '/fixture/ready'],
                                   capture_output=True)
            if ready.returncode == 0:
                break
            time.sleep(0.05)
        self.assertEqual(ready.returncode, 0, 'Test SSH agent did not become ready')
        client = ('run', '--rm', '--init', '--user', identity, '--mount',
                  f'type=volume,source={volume},target=/run,readonly',
                  '--env', 'SSH_AUTH_SOCK=/run/host-ssh-agent', image)
        self.assertIn('ED25519', docker(*client, 'ssh-add', '-l'))
        self.assertIn('fixture.invalid', docker(*client, 'ssh-keygen', '-F', 'fixture.invalid',
                                               '-f', '/run/host-ssh-known-hosts'))

    def test_ssh_client_is_available_to_host_user(self):
        result = subprocess.run([
            'docker', 'run', '--rm', '--init', '--user', f'{os.getuid()}:{os.getgid()}',
            self.build_image(), 'ssh', '-V',
        ], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('OpenSSH_', result.stderr)

    def test_real_generation_release_and_failures(self):
        import yaml
        from tests.test_copier_releases import git, commit, contents
        with tempfile.TemporaryDirectory(prefix='toolchain live ') as temporary:
            root = Path(temporary)
            source = root / 'source space'
            source.mkdir()
            shutil.copyfile(REPO / 'copier.yml', source / 'copier.yml')
            shutil.copytree(REPO / 'template', source / 'template',
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            git(source, 'init', '-q')
            commit(source, 'Fixture release')
            git(source, 'tag', 'v1.0.0')
            before = contents(source)
            parent = root / 'outputs space'
            parent.mkdir()
            env = dict(os.environ, NAME='sample', REF='v1.0.0', SOURCE=str(source))
            def run(target, output):
                return subprocess.run(['make', '--no-print-directory', target], cwd=REPO,
                    env=dict(env, OUT=str(output)), text=True, capture_output=True)
            project = parent / 'project'
            result = run('generate', project)
            self.assertEqual(result.returncode, 0, result.stderr)
            answers = yaml.safe_load((project / '.copier-answers.yml').read_text())
            self.assertEqual(answers['_src_path'], str(source))
            self.assertEqual(answers['_source_commit'], git(source, 'rev-parse', 'HEAD'))
            self.assertTrue((project / 'Makefile').is_file())
            for path in project.rglob('*'):
                self.assertEqual((path.stat().st_uid, path.stat().st_gid), (os.getuid(), os.getgid()))
            self.assertNotEqual(run('generate', project).returncode, 0)
            bundle = parent / 'bundle'
            result = run('release', bundle)
            self.assertEqual(result.returncode, 0, result.stderr)
            for line in (bundle / 'sample-v1.0.0.sha256').read_text().splitlines():
                checksum, name = line.split('  ')
                self.assertEqual(hashlib.sha256((bundle / name).read_bytes()).hexdigest(), checksum)
            self.assertEqual(contents(source), before)
            worktree = root / 'linked worktree space'
            git(source, 'worktree', 'add', '--detach', str(worktree), 'v1.0.0')
            worktree_before = contents(worktree)
            git_pointer = (worktree / '.git').read_bytes()
            env['SOURCE'] = str(worktree)
            linked_project = parent / 'linked project'
            result = run('generate', linked_project)
            self.assertEqual(result.returncode, 0, result.stderr)
            answers = yaml.safe_load((linked_project / '.copier-answers.yml').read_text())
            self.assertEqual(answers['_src_path'], str(worktree))
            self.assertEqual(answers['_source_commit'], git(source, 'rev-parse', 'HEAD'))
            self.assertEqual((linked_project / 'Makefile').read_bytes(), (project / 'Makefile').read_bytes())
            self.assertEqual(contents(worktree), worktree_before)
            self.assertEqual((worktree / '.git').read_bytes(), git_pointer)

    def test_sigterm_stops_python_and_removes_container(self):
        # An unhandled SIGTERM is ignored by Python when it is PID 1. Docker's
        # init process must forward it to Python and reap it before --rm runs.
        with tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(['sh', str(RUNNER), 'run', 'python', '-u', '-c',
                'import socket,time; print("READY " + socket.gethostname(), flush=True); time.sleep(300)'],
                cwd=REPO, stdout=subprocess.PIPE, stderr=errors, text=True)
            self.addCleanup(lambda: process.kill() if process.poll() is None else None)
            container = None
            selector = selectors.DefaultSelector()
            self.addCleanup(selector.close)
            selector.register(process.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline and process.poll() is None:
                if not selector.select(timeout=1):
                    continue
                line = process.stdout.readline()
                if line.startswith('READY '):
                    container = line.strip().split()[1]
                    break
            self.assertIsNotNone(container, 'Toolchain Python did not become ready')
            # Cleanup only the container created by this test if the regression
            # prevents normal termination. No preexisting container is touched.
            self.addCleanup(subprocess.run, ['docker', 'rm', '--force', container],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            process.terminate()
            process.communicate(timeout=10)
            self.assertNotEqual(process.returncode, 0)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                result = subprocess.run(['docker', 'inspect', container],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if result.returncode != 0:
                    break
                time.sleep(0.1)
            self.assertNotEqual(result.returncode, 0, 'Cancelled toolchain container still exists')

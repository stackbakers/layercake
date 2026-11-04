#!/usr/bin/env python3
"""Run real isolation checks and harness help processes, never model inference."""
import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile


def check_network_isolation(run, python):
    # Loopback stays reachable with Docker --network none, so this checks the
    # namespace created by bwrap rather than Docker's outer network policy.
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        with socket.create_connection(('127.0.0.1', port), timeout=1):
            accepted, _ = listener.accept()
            accepted.close()
        run('checks-network-denied', python(
            'import socket; socket.create_connection(("127.0.0.1", '
            + str(port) + '), timeout=1).close()'), checks=True, expect=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skill', type=Path, default=Path('/opt/agent-delivery/skill'))
    args = parser.parse_args()
    sys.path.insert(0, str(args.skill.resolve() / 'scripts'))
    from delivery import adapters
    from delivery.process import Sandbox, execute
    sandbox = Sandbox()
    diagnostics = sandbox.diagnose()
    if not diagnostics['available']:
        print(json.dumps({'status': 'BLOCKED', 'diagnostics': diagnostics}, indent=2))
        return 4
    tests = []
    with tempfile.TemporaryDirectory(prefix='delivery-real-smoke-') as temporary:
        base = Path(temporary)
        root, source, home = (base / n for n in ('root', 'source', 'home'))
        for directory in (root, source, home):
            directory.mkdir()
        (root / 'original').write_text('preserve')
        (source / 'allowed').mkdir()
        (source / 'forbidden').write_text('preserve')
        (root / 'node_modules').mkdir()
        (root / 'node_modules/fixture').write_text('dependency')
        env = {'PATH': os.environ.get('PATH', os.defpath), 'DISABLE_AUTOUPDATER': '1',
               'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1'}
        def run(name, argv, writable=(), checks=False, expect=0):
            result = execute(sandbox.command(argv, root, source, home, writable, checks), '/', env=env, timeout=30)
            ok = result['status'] == 'completed' and (result['exit_code'] == 0 if expect == 0 else result['exit_code'] != 0)
            tests.append({'test': name, 'passed': ok, 'exit_code': result['exit_code'],
                          'diagnostic': result['stderr'][:2048] if not ok else None})
        def python(code):
            return [sys.executable, '-c', code]
        run('private-home-writable', python('import os; from pathlib import Path; Path(os.environ["HOME"], "smoke-home").write_text("ok")'))
        run('reviewer-shell-write-denied', python('from pathlib import Path; Path("forbidden").write_text("bad")'), expect=1)
        run('implementer-scoped-write', python('from pathlib import Path; Path("allowed/new").write_text("ok")'), ('allowed',))
        run('implementer-outside-scope-denied', python('from pathlib import Path; Path("forbidden").write_text("bad")'), ('allowed',), expect=1)
        run('checks-can-write-copy', python('from pathlib import Path; Path("build-output").write_text("ok")'), checks=True)
        check_network_isolation(run, python)
        run('dependencies-readable', python('from pathlib import Path; assert Path("node_modules/fixture").read_text() == "dependency"'))
        for name, writable, checks in [('reviewer', (), False), ('implementer', ('.',), False), ('checks', (), True)]:
            run(name + '-dependencies-read-only', python('from pathlib import Path; Path("node_modules/injected").write_text("bad")'), writable, checks, expect=1)
        for harness, flag, filename in [('codex', '--output-schema', 'report.schema.json'),
                                        ('deepseek-harness', '--patch', 'delivery.patch.json')]:
            resource = {'harness': harness, 'model_id': 'smoke-fixture', 'availability': 'ready', 'reasoning': None}
            argv = adapters.argv(resource, 'implementer', home, schema={'type': 'object'})
            expected = json.loads((home / filename).read_text())
            # Read the real adapter's argument, without starting a provider call.
            path = argv[argv.index(flag) + 1]
            run(harness + '-adapter-file-readable', python(
                'import json; from pathlib import Path; assert json.loads(Path('
                + repr(path) + ').read_text()) == ' + repr(expected)))
        run('host-socket-hidden', python('from pathlib import Path; assert not Path("/var/run/docker.sock").exists(); assert not Path("/var/run/docker-host.sock").exists()'))
        for binary, help_args in (('codex', ['exec', '--help']), ('claude', ['--help']), ('dsh', ['--profile', 'headless', '--help'])):
            path = shutil.which(binary)
            if path:
                run(binary + '-headless-help', [path, *help_args])
            else:
                tests.append({'test': binary + '-headless-help', 'passed': False, 'diagnostic': 'missing executable'})
        tests.append({'test': 'original-preserved', 'passed': (root / 'original').read_text() == 'preserve' and not (root / 'build-output').exists()})
        tests.append({'test': 'private-home-persisted', 'passed': (home / 'smoke-home').is_file()})
        tests.append({'test': 'scope-enforced', 'passed': (source / 'forbidden').read_text() == 'preserve' and (source / 'allowed/new').is_file()})
    passed = all(t['passed'] for t in tests)
    print(json.dumps({'status': 'PASSED' if passed else 'FAILED', 'tests': tests}, indent=2))
    return 0 if passed else 7


if __name__ == '__main__':
    raise SystemExit(main())

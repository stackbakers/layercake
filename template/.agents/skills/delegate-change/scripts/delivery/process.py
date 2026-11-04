"""Bounded process groups and fail-closed filesystem isolation."""
import os
from pathlib import Path
import selectors
import shutil
import signal
import subprocess
import tempfile
import time
from .config import DeliveryError
from .storage import identity
from .evidence import Evidence

MAX_OUTPUT = 8 * 1024 * 1024
SANDBOX_HOME = "/tmp/delivery-home"


def terminate(process, grace=1):
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        pass
    # The leader may exit before a grandchild; kill the entire owned group.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def execute(argv, cwd, prompt='', timeout=60, env=None, on_start=None, evidence_dir=None, evidence_metadata=None, on_output=None, child_umask=None):
    started = time.monotonic()
    output = {'stdout': bytearray(), 'stderr': bytearray()}
    status = 'completed'
    capture_truncated = False
    evidence = Evidence(evidence_dir, evidence_metadata) if evidence_dir else None
    with tempfile.TemporaryFile() as stdin:
        stdin.write(prompt.encode())
        stdin.seek(0)
        try:
            process = subprocess.Popen(argv, cwd=cwd, stdin=stdin, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, env=env, shell=False, start_new_session=True,
                                       umask=-1 if child_umask is None else child_umask)
        except BaseException:
            if evidence:
                evidence.finish('spawn-failed',None,time.monotonic()-started)
            raise
        try:
            if on_start:
                on_start({'pid': process.pid, 'start': identity(process.pid)})
            with selectors.DefaultSelector() as sel:
                for name in output:
                    sel.register(getattr(process, name), selectors.EVENT_READ, name)
                while sel.get_map():
                    if time.monotonic() - started >= timeout:
                        status = 'timed-out'
                        break
                    for key, _ in sel.select(timeout=min(.1, timeout)):
                        chunk = os.read(key.fd, 65536)
                        if not chunk:
                            sel.unregister(key.fileobj)
                        else:
                            if on_output: on_output()
                            if evidence and not evidence.append(key.data,chunk):
                                status = evidence.error
                                break
                            output[key.data].extend(chunk)
                            if evidence and len(output[key.data]) > MAX_OUTPUT // 2:
                                capture_truncated = True
                                del output[key.data][:-MAX_OUTPUT // 2]
                            if not evidence and sum(map(len, output.values())) > MAX_OUTPUT:
                                status = 'output-limit'
                                break
                    if status != 'completed':
                        break
            if status == 'completed':
                try:
                    process.wait(timeout=max(.01, timeout - (time.monotonic() - started)))
                except subprocess.TimeoutExpired:
                    status = 'timed-out'
        except BaseException:
            status = 'interrupted'
            raise
        finally:
            terminate(process)
            process.stdout.close()
            process.stderr.close()
            if evidence:
                evidence.metadata['capture_truncated'] = capture_truncated
                evidence.finish(status,process.returncode,time.monotonic()-started)
                if evidence.error:
                    status=evidence.error
    return {'exit_code': process.returncode, 'status': status, 'capture_truncated': capture_truncated,
            'seconds': time.monotonic() - started,
            **{k: v.decode(errors='replace') for k, v in output.items()}}


class Sandbox:
    def __init__(self):
        self.binary = shutil.which('bwrap')

    def diagnose(self):
        """Exercise both production policies; report restrictions without changing them."""
        def read(path):
            try:
                return Path(path).read_text().strip()
            except OSError:
                return None
        status = read('/proc/self/status') or ''
        details = {'available': False, 'binary': self.binary,
                   'apparmor_profile': read('/proc/self/attr/current'),
                   'apparmor_restrict_unprivileged_userns': read('/proc/sys/kernel/apparmor_restrict_unprivileged_userns'),
                   'max_user_namespaces': read('/proc/sys/user/max_user_namespaces'),
                   'seccomp': next((line.split(':', 1)[1].strip() for line in status.splitlines() if line.startswith('Seccomp:')), None),
                   'policies': {}}
        if not self.binary:
            details['reason'] = 'bubblewrap-missing'
            return details
        with tempfile.TemporaryDirectory(prefix='delivery-sandbox-probe-') as tmp:
            base = Path(tmp)
            root, source, home = (base / n for n in ('root', 'source', 'home'))
            for directory in (root, source, home):
                directory.mkdir()
            for policy, checks in (('read-only', False), ('checks', True)):
                result = execute(self.command(['/usr/bin/true'], root, source, home, checks=checks),
                                 '/', timeout=10, env={'PATH': os.defpath})
                details['policies'][policy] = {'exit_code': result['exit_code'], 'status': result['status'],
                                               'diagnostic': result['stderr'][:2048].replace(tmp, '<probe>')}
        details['available'] = all(p['exit_code'] == 0 and p['status'] == 'completed' for p in details['policies'].values())
        details['reason'] = None if details['available'] else 'sandbox-policy-unavailable'
        return details

    def probe(self):
        return self.diagnose()['available']

    def command(self, argv, root, copy, home, writable=(), checks=False):
        if not self.binary:
            raise DeliveryError('RESOURCE_UNAVAILABLE: Bubblewrap fehlt', 4)
        # Isolate process namespace, host sockets, temporary files and persisted home.
        command = [self.binary, '--die-with-parent', '--new-session', '--unshare-user',
                   '--unshare-pid', '--unshare-ipc', '--unshare-uts', '--cap-drop', 'ALL',
                   '--ro-bind', '/', '/', '--proc', '/proc', '--dev', '/dev',
                   '--tmpfs', '/run', '--tmpfs', '/tmp', '--tmpfs', '/home', '--tmpfs', '/root',
                   # /tmp is private and writable; / itself is already read-only.
                   '--bind', str(home), SANDBOX_HOME, '--setenv', 'HOME', SANDBOX_HOME,
                   '--setenv', 'CODEX_HOME', SANDBOX_HOME + '/.codex',
                   '--setenv', 'CLAUDE_CONFIG_DIR', SANDBOX_HOME + '/.claude',
                   '--setenv', 'DSH_HOME', SANDBOX_HOME + '/.dsh',
                   '--ro-bind', str(copy), str(root)]
        if checks:
            command += ['--bind', str(copy), str(root), '--unshare-net']
        else:
            for relative in writable:
                command += ['--bind', str(copy / relative), str(root / relative)]
        # Dependencies are visible but never writable by either checks or workers.
        if (root / 'node_modules').is_dir():
            # Snapshot copying excludes dependencies. Prepare the mountpoint before
            # the source tree becomes read-only; never follow a worker symlink.
            target = copy / 'node_modules'
            if target.is_symlink() or (target.exists() and not target.is_dir()):
                raise DeliveryError('Ungültiger node_modules-Mountpunkt in Arbeitskopie')
            target.mkdir(exist_ok=True)
            command += ['--ro-bind', str(root / 'node_modules'), str(root / 'node_modules')]
        return command + ['--chdir', str(root), '--', *argv]

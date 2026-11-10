"""Generic Bubblewrap policy used by container diagnostics, independent of delegation."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

SANDBOX_HOME = "/tmp/sandbox-home"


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
                process = subprocess.run(self.command(['/usr/bin/true'], root, source, home, checks=checks),
                                         cwd='/', env={'PATH': os.defpath}, capture_output=True, text=True)
                result = {'exit_code': process.returncode, 'status': 'completed', 'stderr': process.stderr}
                details['policies'][policy] = {'exit_code': result['exit_code'], 'status': result['status'],
                                               'diagnostic': result['stderr'][:2048].replace(tmp, '<probe>')}
        details['available'] = all(p['exit_code'] == 0 and p['status'] == 'completed' for p in details['policies'].values())
        details['reason'] = None if details['available'] else 'sandbox-policy-unavailable'
        return details

    def probe(self):
        return self.diagnose()['available']

    def command(self, argv, root, copy, home, writable=(), checks=False):
        if not self.binary:
            raise ValueError('Bubblewrap fehlt')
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
                raise ValueError('Ungültiger node_modules-Mountpunkt in Arbeitskopie')
            target.mkdir(exist_ok=True)
            command += ['--ro-bind', str(root / 'node_modules'), str(root / 'node_modules')]
        return command + ['--chdir', str(root), '--', *argv]

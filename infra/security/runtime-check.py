#!/usr/bin/env python3
"""Fail closed when VS Code or Make started a container with the wrong policy."""
import json
from pathlib import Path
import subprocess
import sys


def main():
    profile = Path('/proc/self/attr/current').read_text().strip()
    if profile != 'devenv-agent-delivery-v1 (enforce)':
        sys.exit('Wrong AppArmor profile: ' + profile +
                 '. On the host run make stop; make recreate, then Reopen in Container. '
                 'Use make recreate instead of the native VS Code Rebuild Container command.')
    result = subprocess.run(['agent-delivery', 'doctor', '--sandbox-only'], capture_output=True, text=True, timeout=180)
    try:
        report = json.loads(result.stdout)
        available = isinstance(report, dict) and report.get('filesystem_sandbox') is True
    except ValueError:
        available = False
    if not available:
        sys.exit('Bubblewrap sandbox unavailable. Run agent-delivery doctor --sandbox-only; see infra/security/README.md')
    print(json.dumps({'filesystem_sandbox': True, 'apparmor_profile': profile}))


if __name__ == '__main__':
    main()

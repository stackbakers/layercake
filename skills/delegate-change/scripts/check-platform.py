#!/usr/bin/env python3
"""Fail closed unless native capabilities and resolvable skills are evidenced."""
import argparse
import json
from pathlib import Path
import sys


def check(provider, capabilities, skills):
    if provider != 'codex':
        raise ValueError('Equivalent native review/queue/delegation workflow is not evidenced for ' + provider)
    required = {'spawn_agent', 'send_message', 'wait_agent', 'queue'}
    missing = required - set(capabilities)
    if missing:
        raise ValueError('Missing native capabilities: ' + ', '.join(sorted(missing)))
    for name in ('commit', 'review-agent'):
        path = skills.get(name)
        if not path or not Path(path).is_file():
            raise ValueError('Missing resolvable native skill: ' + name)
    return {'provider': provider, 'supported': True, 'skills': skills}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider', required=True)
    parser.add_argument('--evidence', required=True, type=Path,
                        help='Current session tool inventory and resolved skill paths as JSON')
    args = parser.parse_args()
    try:
        document = json.loads(args.evidence.read_text())
        print(json.dumps(check(args.provider, document['capabilities'], document['skills'])))
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()

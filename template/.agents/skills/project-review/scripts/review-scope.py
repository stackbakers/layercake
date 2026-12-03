#!/usr/bin/env python3
"""Prepare and verify a read-only project review handoff."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parent


def require_installation(project):
    project = project.resolve()
    installation = SCRIPTS.parents[3]
    if any(path.is_relative_to(project) for path in (installation, Path(sys.prefix).resolve(),
                                                      Path(sys.executable).absolute())):
        raise ValueError('Use independently trusted installations of the review helper and Copier outside the project.')
    if not sys.flags.isolated:
        raise ValueError('Run the review helper with Python isolated mode (-I).')


def temporary(project):
    return Path(tempfile.mkdtemp(prefix='project-review-', dir=temporary_base(project.root)))


def capture(project, target, private):
    revision = project.head
    comparison = None
    fingerprint = None
    if target.commit:
        revision = commit(project.root, target.commit)
        old_revision = project.first_parent(revision)
        compare = 'commit'
    elif target.branch:
        old_revision, ref, tip = project.comparison(target.branch)
        comparison = dict(ref=ref, tip=tip, name=target.branch)
        compare = 'branch'
    else:
        old_revision = None
        compare = 'working-tree'
    provenance = Provenance(project, private)
    base_new, gaps = provenance.effective(revision)
    failures = {}
    if old_revision:
        base_old, old_gaps = provenance.effective(old_revision)
        gaps.update(old_gaps)
        before = project.tree(old_revision)
    else:
        base_old = base_new
        before = base_new
    if compare != 'commit':
        after, failures, fingerprint = project.working_tree(include_untracked=compare == 'working-tree')
        if commit(project.root, 'HEAD') != project.head:
            raise ValueError('The project HEAD changed while capturing the working tree.')
    else:
        after = project.tree(revision)
    if old_revision:
        gaps = {name: reason for name, reason in gaps.items()
                if project.materialize(before.get(name)) != project.materialize(after.get(name))}
    gaps.update(failures)
    scope, patch = scoped_patch(project, before, after, base_old, base_new, gaps, bounded=old_revision is not None)
    return dict(status='ready' if scope else 'incomplete' if gaps else 'empty', project=str(project.root),
                target=compare, before=old_revision, after=revision, comparison=comparison,
                release=provenance.history(revision).baseline.answers['_commit'],
                baseline_commit=provenance.history(revision).baseline.answers['_source_commit'],
                before_release=(provenance.history(old_revision).baseline.answers['_commit'] if old_revision else None),
                before_baseline_commit=(provenance.history(old_revision).baseline.answers['_source_commit']
                                        if old_revision else None),
                fingerprint=fingerprint, scope=scope, gaps=gaps), patch


def prepare(args):
    project = Project(args.project)
    directory = temporary(project)
    try:
        with tempfile.TemporaryDirectory(dir=directory, prefix='render-') as scratch:
            report, patch = capture(project, args, Path(scratch))
        if report['scope']:
            data = patch.encode('utf-8')
            (directory / 'scope.patch').write_bytes(data)
            report['patch_sha256'] = hashlib.sha256(data).hexdigest()
        (directory / 'scope.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        return {**report, 'report': str(directory / 'scope.json'),
                'patch': str(directory / 'scope.patch') if report['scope'] else None}
    except BaseException:
        shutil.rmtree(directory)
        raise


def handoff(args):
    report = read_report(args.scope)
    if report['status'] != 'ready':
        return report
    if not args.reviewer or args.reviewer.name != 'SKILL.md' or args.reviewer.parent.name != 'review-agent' or not args.reviewer.is_file():
        return {**report, 'status': 'incomplete', 'reason': 'Installed review-agent skill is unavailable.'}
    if args.reviewer.resolve().is_relative_to(Path(report['project']).resolve()):
        return {**report, 'status': 'incomplete', 'reason': 'Use the installed review-agent outside the review project.'}
    patch = args.scope.with_name('scope.patch').resolve()
    if not patch.is_file() or hashlib.sha256(patch.read_bytes()).hexdigest() != report.get('patch_sha256'):
        return {**report, 'status': 'incomplete', 'reason': 'The captured patch is missing or has changed.'}
    return {**report, 'reviewer': str(args.reviewer.resolve()), 'report': str(args.scope.resolve()),
            'patch': str(patch)}


def read_report(path):
    return json.loads(path.read_text(encoding='utf-8'))


def changed_since(report):
    if report['fingerprint'] is None:
        return False
    try:
        project = Project(Path(report['project']))
        return (project.working_tree(include_untracked=report['target'] == 'working-tree')[2] != report['fingerprint']
                or commit(project.root, 'HEAD') != project.head)
    except (ValueError, OSError):
        return True


def valid_finding(finding, scope):
    if not isinstance(finding, dict) or finding.get('priority') not in ('P0', 'P1', 'P2', 'P3'):
        return False
    if not all(isinstance(finding.get(key), str) and finding[key].strip() for key in ('title', 'explanation', 'path')):
        return False
    side, start, end = (finding.get(key) for key in ('side', 'start', 'end'))
    if side == 'metadata':
        return start is None and end is None and any(
            item['path'] == finding['path'] and item['metadata'] for item in scope)
    if side not in ('old', 'new') or type(start) is not int or type(end) is not int or start < 1 or end < start:
        return False
    return any(item['path'] == finding['path'] and any(start <= hi and end >= lo for lo, hi in item[side])
               for item in scope)


def finish(args):
    report = read_report(args.scope)
    if report['status'] != 'ready':
        return report
    report['working_tree_changed'] = changed_since(report)
    if not args.result:
        return {**report, 'status': 'incomplete', 'reason': 'Reviewer delegation did not complete.'}
    try:
        result = read_report(args.result)
        findings = result['findings']
        assessment = result['assessment']
        gaps = result.get('gaps', [])
        if (not isinstance(findings, list) or not all(valid_finding(item, report['scope']) for item in findings)
                or not isinstance(assessment, str) or not assessment.strip()
                or not isinstance(gaps, list) or not all(isinstance(item, str) for item in gaps)):
            raise ValueError('Invalid review result.')
    except (KeyError, AttributeError, OSError, TypeError, ValueError):
        return {**report, 'status': 'incomplete', 'reason': 'The reviewer did not return a valid result within the captured scope.'}
    return {**report, 'status': 'completed', 'findings': findings, 'assessment': assessment, 'review_gaps': gaps}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    start = commands.add_parser('prepare')
    start.add_argument('--project', type=Path, required=True)
    selection = start.add_mutually_exclusive_group()
    selection.add_argument('--commit')
    selection.add_argument('--branch')
    resolve = commands.add_parser('handoff')
    resolve.add_argument('--scope', type=Path, required=True)
    resolve.add_argument('--reviewer', type=Path)
    complete = commands.add_parser('finish')
    complete.add_argument('--scope', type=Path, required=True)
    complete.add_argument('--result', type=Path)
    args = parser.parse_args()
    try:
        project = args.project if args.command == 'prepare' else Path(read_report(args.scope)['project'])
        require_installation(project)
        load_tools()
        report = {'prepare': prepare, 'handoff': handoff, 'finish': finish}[args.command](args)
    except (ValueError, OSError, KeyError) as error:
        report = {'status': 'blocked' if args.command == 'prepare' else 'incomplete',
                  'reason': error.strerror if isinstance(error, OSError) else str(error)}
    except (TypeError, AttributeError):
        report = {'status': 'blocked' if args.command == 'prepare' else 'incomplete',
                  'reason': 'A required record has an invalid structure.'}
    except KeyboardInterrupt:
        report = {'status': 'incomplete', 'reason': 'Review preparation or verification was interrupted.'}
    print(json.dumps(report, indent=2))
    return 1 if report['status'] in ('blocked', 'incomplete') else 0


def load_tools():
    global scoped_patch, Project, Provenance, commit, temporary_base
    if any((SCRIPTS / name).resolve().parent != SCRIPTS for name in ('project_patch.py', 'project_tree.py')):
        raise ValueError('The trusted review installation must supply its own package helpers.')
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SCRIPTS))
    from project_patch import scoped_patch
    from project_tree import Project, Provenance, commit, temporary_base


if __name__ == '__main__':
    sys.exit(main())

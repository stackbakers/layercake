"""Exercise the bulk CLI with real Git repositories and a fake Codex executable."""

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / 'template/.agents/skills/bulk-template-update/scripts/bulk-template-update.py'
SKILL = Path('.agents/skills/template-update/SKILL.md')
TARGET = 'b' * 40
FAKE_CODEX = """
import json
import os
from pathlib import Path
import subprocess
import sys
import time

args = sys.argv[1:]
assert args[0] == 'exec' and 'resume' not in args
root = Path(args[args.index('-C') + 1])
state = Path(args[args.index('--add-dir') + 1])
result = Path(args[args.index('--output-last-message') + 1])
assert result.parent == state
assert Path.cwd() == root
schema = Path(args[args.index('--output-schema') + 1])
assert schema.parent == state and json.loads(schema.read_text())['type'] == 'object'
assert os.environ['TMPDIR'] == str(state)
assert 'GIT_DIR' not in os.environ and 'GIT_INDEX_FILE' not in os.environ
assert 'GIT_CONFIG_COUNT' not in os.environ and 'GIT_CONFIG_KEY_0' not in os.environ
prompt = args[-1]
assert json.dumps(str(root / '.agents/skills/template-update/SKILL.md')) in prompt
assert json.dumps(str(state)) in prompt
modes = json.loads(os.environ['FAKE_WORKERS'])
mode = modes[str(root)]

def event(kind):
    with open(os.environ['FAKE_EVENTS'], 'a') as events:
        print(json.dumps([kind, str(root), str(state), prompt]), file=events)

def git(*args):
    return subprocess.check_output(['git', *args], text=True, stderr=subprocess.PIPE).strip()

event('start')
try:
    time.sleep(0.03)
    base = git('rev-parse', 'main')
    original_branch = git('branch', '--show-current')
    original_commit = git('rev-parse', 'HEAD')
    state_data = dict(project=str(root), source_commit='a' * 40, target_commit='a' * 40,
                      target_ref='v1.0.0', base_commit=base, target_branch='main',
                      original_branch=original_branch, original_commit=original_commit,
                      already_current=True)
    evidence = dict(project=str(root), outcome='already current', reason='', target_ref='v1.0.0',
                    target_commit='a' * 40, integration_commit='', checks=[])
    if mode == 'approval':
        git('switch', '-c', 'chore/template-update')
        (root / 'unfinished.txt').write_text('preserve the partial render')
        state_data.update(phase='rendered', update_branch='chore/template-update')
        evidence.update(outcome='blocked', reason='Approval needed for a required runtime check.')
    if mode in ('updated', 'wrong-commit', 'failed-review', 'failed-check', 'missing-selection',
                'omitted-check', 'downgraded-check', 'mismatched-checks', 'unrestored-feature',
                'wrong-original', 'changed-feature'):
        state_data['required_checks'] = ['checker review', 'project tests']
        (state / 'update.json').write_text(json.dumps(state_data))
        git('switch', 'main')
        (root / 'integrated.txt').write_text('recorded integration')
        git('add', 'integrated.txt')
        git('commit', '-m', 'Integrate verified update')
        integration = git('rev-parse', 'HEAD')
        state_data.update(target_ref='v1.1.0', target_commit='b' * 40,
                          integration_commit=integration, already_current=False)
        evidence.update(outcome='updated', target_ref='v1.1.0', target_commit='b' * 40,
                        integration_commit=integration,
                        checks=[dict(name=name, required=True, result='passed')
                                for name in state_data['required_checks']])
        review = dict(phase='integrated', integration_commit=integration, status='',
                      metadata_state='target', unmerged=False, suspicious_paths=[])
        if mode == 'wrong-commit':
            evidence['integration_commit'] = base
        if mode == 'failed-review':
            review['phase'] = 'updating'
        if mode == 'failed-check':
            evidence['checks'][1]['result'] = 'failed'
        if mode == 'missing-selection':
            del state_data['required_checks']
        if mode == 'omitted-check':
            evidence['checks'].pop()
        if mode == 'downgraded-check':
            evidence['checks'][1].update(required=False, result='skipped')
        state_data['check_results'] = [dict(check) for check in evidence['checks']]
        if mode == 'mismatched-checks':
            evidence['checks'][1]['name'] = 'different tests'
        if mode != 'unrestored-feature':
            git('switch', original_branch)
        if mode == 'wrong-original':
            state_data.update(original_branch='main', original_commit=base)
        if mode == 'changed-feature':
            git('commit', '--allow-empty', '-m', 'Unexpected feature change')
        (state / 'review.json').write_text(json.dumps(review))
    if mode == 'wrong-current':
        state_data['source_commit'] = 'b' * 40
    if mode == 'wrong-project':
        evidence['project'] = str(root.parent)
    (state / 'update.json').write_text(json.dumps(state_data))
    if mode == 'exit':
        sys.exit(7)
    if mode != 'missing-result':
        result.write_text('broken' if mode == 'malformed' else json.dumps(evidence))
finally:
    event('end')
"""


class BulkTemplateUpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='bulk-update-test-')
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.bin = self.directory / 'bin'
        self.bin.mkdir()
        fake = self.bin / 'codex'
        fake.write_text(f'#!{sys.executable}\n' + FAKE_CODEX, encoding='utf-8')
        fake.chmod(0o700)
        self.events = self.directory / 'events.jsonl'
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1',
                        GIT_AUTHOR_NAME='Bulk Test', GIT_AUTHOR_EMAIL='bulk@example.invalid',
                        GIT_COMMITTER_NAME='Bulk Test', GIT_COMMITTER_EMAIL='bulk@example.invalid')
        self.modes = {}

    def git(self, root, *args):
        return subprocess.run(['git', '-C', str(root), *args], env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def repo(self, name, mode='already current', *, skill=True, metadata=None):
        root = self.directory / name
        root.mkdir(parents=True)
        args = ['init', '-q', '-b', 'main']
        if metadata is not None:
            args.extend(('--separate-git-dir', str(metadata)))
        self.git(root, *args)
        if skill:
            path = root / SKILL
            path.parent.mkdir(parents=True)
            path.write_text(f'Local instructions for {name}', encoding='utf-8')
        self.git(root, 'add', '.')
        self.git(root, 'commit', '--allow-empty', '-qm', 'Fixture start')
        self.modes[str(root)] = mode
        return root

    def batch(self, *paths, expected=0, umask=0o022, **overrides):
        command = [sys.executable, str(SCRIPT), '--', *map(str, paths)]
        env = dict(self.env, PATH=f'{self.bin}{os.pathsep}{self.env["PATH"]}',
                   TMPDIR=str(self.directory), FAKE_EVENTS=str(self.events),
                   FAKE_WORKERS=json.dumps(self.modes))
        env.update(overrides)
        result = subprocess.run(command, cwd=self.directory, env=env, text=True,
                                capture_output=True, umask=umask)
        self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
        return json.loads(result.stdout)

    def test_preflights_roots_and_preserves_input_order(self):
        first = self.repo('first project')
        subdir = first / 'subdir'
        subdir.mkdir()
        alias = self.directory / 'alias'
        alias.symlink_to(first, target_is_directory=True)
        outer = self.repo('outer')
        nested = self.repo('outer/inner')
        main = self.repo('main project')
        linked = self.directory / 'linked'
        self.git(main, 'worktree', 'add', '-b', 'linked', str(linked))
        clone = self.directory / 'independent clone'
        self.git(self.directory, 'clone', str(main), str(clone))
        self.modes[str(clone)] = 'already current'
        other = self.repo('metadata owner')
        separated = self.repo('separated', metadata=other / 'foreign.git')

        args = ['first project', 'missing', subdir, alias, outer, nested, main, linked,
                clone, other, separated]
        rows = self.batch(*args, expected=1)
        self.assertEqual([row['input'] for row in rows], list(map(str, args)))
        self.assertEqual([row['outcome'] for row in rows], [
            'already current', 'blocked', 'blocked', 'skipped', 'blocked', 'blocked',
            'blocked', 'blocked', 'already current', 'blocked', 'blocked',
        ])
        self.assertIn('root', rows[2]['reason'])
        self.assertIn('overlaps', rows[4]['reason'])
        self.assertIn('shared', rows[6]['reason'])
        self.assertIn('metadata overlaps', rows[9]['reason'])
        events = [json.loads(line) for line in self.events.read_text().splitlines()]
        self.assertEqual([event[:2] for event in events], [
            ['start', str(first)], ['end', str(first)], ['start', str(clone)], ['end', str(clone)],
        ])

    def test_invalid_filesystem_root_does_not_exclude_private_state(self):
        metadata = self.directory / 'external-metadata'
        target = self.repo('project', metadata=metadata)
        blocked, current = self.batch('/', target, expected=1, TMPDIR=str(metadata),
                                      TEMP=str(self.directory))
        self.assertEqual(blocked['input'], '/')
        self.assertEqual(blocked['outcome'], 'blocked')
        self.assertEqual(current['outcome'], 'already current')
        state = Path(current['state_directory'])
        self.assertEqual(state.parent.parent, self.directory)
        self.assertFalse(state.is_relative_to(metadata))

    def test_serial_same_basename_workers_and_git_environment(self):
        first = self.repo('one/project', 'updated')
        second = self.repo('two/project')
        before = self.git(second, 'rev-parse', 'HEAD')
        index = (second / '.git/index').read_bytes()
        rows = self.batch(first, second, GIT_DIR=str(second / '.git'),
                          GIT_INDEX_FILE=str(second / '.git/index'),
                          GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='core.worktree',
                          GIT_CONFIG_VALUE_0=str(second))
        self.assertEqual([row['outcome'] for row in rows], ['updated', 'already current'])
        self.assertEqual(rows[0]['target_commit'], TARGET)
        self.assertEqual(rows[0]['integration_commit'], self.git(first, 'rev-parse', 'HEAD'))
        self.assertEqual(rows[0]['review'], 'passed')
        self.assertEqual(rows[0]['checks'], [
            dict(name='checker review', required=True, result='passed'),
            dict(name='project tests', required=True, result='passed'),
        ])
        self.assertEqual(self.git(second, 'rev-parse', 'HEAD'), before)
        self.assertEqual((second / '.git/index').read_bytes(), index)

        events = [json.loads(line) for line in self.events.read_text().splitlines()]
        self.assertEqual([event[:2] for event in events], [
            ['start', str(first)], ['end', str(first)], ['start', str(second)], ['end', str(second)],
        ])
        states = [Path(row['state_directory']) for row in rows]
        self.assertNotEqual(*states)
        self.assertEqual([event[2] for event in events], [str(states[0])] * 2 + [str(states[1])] * 2)
        for active, other, entry, event in zip((first, second), (second, first), states, events[::2]):
            self.assertNotIn(str(other), event[3])
            self.assertNotIn(str(states[1] if entry == states[0] else states[0]), event[3])
            self.assertFalse(entry.is_relative_to(active))
            self.assertEqual(stat.S_IMODE(entry.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(entry.parent.stat().st_mode), 0o700)
        self.assertEqual(json.loads((states[0].parent / 'report.json').read_text()), rows)

    def test_unusable_results_block_and_a_later_worker_runs(self):
        modes = ('exit', 'missing-result', 'malformed', 'wrong-project', 'wrong-current',
                 'wrong-commit', 'failed-review', 'failed-check', 'missing-selection',
                 'omitted-check', 'downgraded-check', 'mismatched-checks')
        roots = [self.repo(mode, mode) for mode in modes]
        missing = self.repo('missing skill', skill=False)
        redirected = self.repo('redirected skill', skill=False)
        (redirected / SKILL.parent).parent.mkdir(parents=True)
        (redirected / SKILL.parent).symlink_to(roots[0] / SKILL.parent, target_is_directory=True)
        final = self.repo('final')
        rows = self.batch(*roots, missing, redirected, final, expected=1)
        for row, fragment in zip(rows, (
            'status 7', 'Missing or invalid result.json', 'Malformed result.json',
            'different project', 'verified baseline', 'successful review', 'successful review',
            'Required check results', 'Selected required checks', 'Required check results',
            'Required check results', 'disagree with the recorded check results',
            'Missing target-local skill', 'Missing target-local skill',
        )):
            self.assertEqual(row['outcome'], 'blocked')
            self.assertIn(fragment, row['reason'])
            self.assertTrue(Path(row['state_directory']).is_dir())
        self.assertEqual(rows[-1]['outcome'], 'already current')
        self.assertEqual(json.loads(self.events.read_text().splitlines()[-1])[:2], ['end', str(final)])

    def test_feature_branch_must_be_restored_at_its_original_commit(self):
        modes = ('updated', 'unrestored-feature', 'wrong-original', 'changed-feature')
        roots = [self.repo(mode, mode) for mode in modes]
        feature_commits = {}
        for root in roots:
            self.git(root, 'switch', '-c', 'feature')
            self.git(root, 'commit', '--allow-empty', '-m', 'Independent feature work')
            feature_commits[root] = self.git(root, 'rev-parse', 'HEAD')
        rows = self.batch(*roots, expected=1)
        self.assertEqual([row['outcome'] for row in rows], ['updated', 'blocked', 'blocked', 'blocked'])
        self.assertIn('restore the original branch', rows[1]['reason'])
        self.assertIn('prelaunch checkout', rows[2]['reason'])
        self.assertIn('restore the original branch', rows[3]['reason'])
        restored = roots[0]
        self.assertEqual(self.git(restored, 'branch', '--show-current'), 'feature')
        self.assertEqual(self.git(restored, 'rev-parse', 'HEAD'), feature_commits[restored])
        self.assertEqual(self.git(restored, 'rev-parse', 'main'), rows[0]['integration_commit'])

    def test_worker_keeps_project_umask_with_private_state_directory(self):
        project = self.repo('umask', 'updated')
        row, = self.batch(project, umask=0o002)
        self.assertEqual(stat.S_IMODE((project / 'integrated.txt').stat().st_mode), 0o664)
        state = Path(row['state_directory'])
        self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(state.parent.stat().st_mode), 0o700)

    def test_approval_preserves_partial_render_and_next_target_completes(self):
        paused = self.repo('paused', 'approval')
        next_root = self.repo('next')
        rows = self.batch(paused, next_root, expected=1)
        row = rows[0]
        self.assertEqual(row['outcome'], 'blocked')
        self.assertIn('Approval needed', row['reason'])
        state = json.loads((Path(row['state_directory']) / 'update.json').read_text())
        self.assertEqual(state['phase'], 'rendered')
        self.assertEqual(self.git(paused, 'branch', '--show-current'), state['update_branch'])
        self.assertEqual((paused / 'unfinished.txt').read_text(), 'preserve the partial render')
        self.assertEqual(rows[1]['outcome'], 'already current')


if __name__ == '__main__':
    unittest.main()

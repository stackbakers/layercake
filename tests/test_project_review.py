"""Exercise the delivered review scope and adoption workflow with real Git and Copier."""

import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

from .test_copier_releases import REPO, commit, contents, git, release
from .test_template_update import CHECK, check


PACKAGE = Path('.agents/skills/project-review')
SCRIPT = PACKAGE / 'scripts/review-scope.py'
MIXED = Path('infra/mixed.txt')
UPDATER = Path('infra/template-update.py')


class ProjectReviewFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory(prefix='project-review-tests-')
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        cls.source = cls.root / 'source'
        cls.source.mkdir()
        shutil.copyfile(REPO / 'copier.yml', cls.source / 'copier.yml')
        shutil.copytree(REPO / 'template', cls.source / 'template', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        tree = cls.source / 'template'
        (tree / MIXED).write_text('heading\nrelease A\nsetting=default\ntrailer\n')
        (tree / 'infra/deleted.txt').write_text('first\nsecond\n')
        (tree / 'infra/variant.txt.jinja').write_text('{{ project_name }}:{{ variant }}\n')
        git(cls.source, 'init', '-q', '-b', 'main')
        commit(cls.source, 'Release A')
        git(cls.source, 'tag', '-a', 'v1.0.0', '-m', 'Release A')
        (tree / MIXED).write_text('heading\nrelease B\nsetting=default\ntrailer\n')
        with (tree / 'compose.yaml.jinja').open('a') as stream:
            stream.write('# Later release default\n')
        (tree / PACKAGE / 'SKILL.md').write_text((tree / PACKAGE / 'SKILL.md').read_text() + '\nRelease B.\n')
        commit(cls.source, 'Release B')
        git(cls.source, 'tag', 'v1.1.0')
        (tree / 'infra/release-c.txt').write_text('New managed file\n')
        commit(cls.source, 'Release C')
        git(cls.source, 'tag', 'v1.2.0')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=self.root, prefix='case-')
        self.addCleanup(temporary.cleanup)
        self.case = Path(temporary.name)
        self.project = self.case / 'project'

    def generate(self, ref='v1.0.0', *, source=None, variant='debian', profile=None):
        release.create_output('generate', str(source or self.source), ref, 'review-test', self.project,
                              variant=variant, profile=profile)

    def run_scope(self, command, *args):
        process = subprocess.run([sys.executable, '-B', str(self.project / SCRIPT), command, *map(str, args)],
                                 cwd=self.case, capture_output=True, text=True)
        self.assertIn(process.returncode, (0, 1), process.stderr)
        self.assertTrue(process.stdout, process.stderr)
        output = json.loads(process.stdout)
        if 'report' in output and command == 'prepare':
            directory = Path(output['report']).parent
            self.addCleanup(shutil.rmtree, directory)
            self.assertFalse(directory.is_relative_to(self.project))
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        return output

    def scope(self, *args):
        return self.run_scope('prepare', '--project', self.project, *args)

    def updated(self, ref, *, start=True, state=None):
        state = state or check.plan(self.project, ref=ref)
        if start:
            git(self.project, 'switch', '-c', state['update_branch'])
        subprocess.run([sys.executable, str(self.project / UPDATER), '--ref', state['target_commit']],
                       cwd=self.project, check=True, capture_output=True, text=True)
        git(self.project, 'add', '-A')
        return state


class ProjectReviewTests(ProjectReviewFixture):
    def test_variant_and_missing_or_moved_baseline(self):
        mirror = self.case / 'source'
        git(self.case, 'clone', '-q', str(self.source), str(mirror))
        self.generate(source=mirror, variant='alpine')
        self.assertEqual((self.project / 'infra/variant.txt').read_text(), 'review-test:alpine\n')
        self.assertEqual(self.scope()['status'], 'empty')
        git(mirror, 'tag', '-f', 'v1.0.0', 'v1.1.0')
        result = self.scope()
        self.assertEqual(result['status'], 'blocked')
        self.assertIn('v1.0.0 moved', result['reason'])
        git(mirror, 'tag', '-d', 'v1.0.0')
        self.assertIn('v1.0.0', self.scope()['reason'])
        shutil.rmtree(mirror)
        self.assertIn('recorded source is unavailable', self.scope()['reason'])

    def test_changed_metadata_blocks_scope_before_selecting_it(self):
        self.generate()
        metadata = self.project / '.copier-answers.yml'
        pristine = metadata.read_text()
        # A staged metadata edit cannot be hidden behind the original worktree.
        metadata.write_text(pristine.replace('variant: debian', 'variant: alpine'))
        git(self.project, 'add', metadata.name)
        metadata.write_text(pristine)
        self.assertIn('differs from the committed version', self.scope()['reason'])
        metadata.write_text(pristine.replace(str(self.source), str(self.case / 'unrelated-source')))
        commit(self.project, 'Uncorroborated source change')
        self.assertIn('Uncorroborated Copier source', self.scope()['reason'])

    def test_profile_lock_uses_the_generated_pin_without_following_the_branch(self):
        profile = self.case / 'profile'
        profile.mkdir()
        (profile / 'workspace.yaml').write_text('version: 1\nlayers: []\n')
        (profile / 'workspace.lock').write_text('{"version": 1, "layers": {}}\n')
        git(profile, 'init', '-q', '-b', 'main')
        commit(profile, 'Working profile')
        initial = git(profile, 'rev-parse', 'HEAD')
        self.generate(profile=str(profile))
        lock = json.loads((self.project / 'workspace.lock').read_text())
        self.assertEqual(lock['parent']['commit'], initial)
        (profile / 'workspace.yaml').write_text('broken manifest\n')
        commit(profile, 'A branch tip that must never be selected')
        report = self.scope()
        self.assertEqual(report['status'], 'empty', report)
        self.assertEqual(report['gaps'], {})
        self.assertEqual(json.loads((self.project / 'workspace.lock').read_text()), lock)

    def test_protected_defaults_come_from_history_and_ambiguity_is_explicit(self):
        self.generate()
        compose = self.project / 'compose.yaml'
        original = compose.read_text()
        self.updated('v1.1.0')
        commit(self.project, 'Template update retains old Compose default')
        self.assertEqual(compose.read_text(), original)
        report = self.scope()
        self.assertEqual(report['status'], 'empty', report)
        git(self.project, 'switch', '--orphan', 'unproven')
        git(self.project, 'checkout', 'chore/template-update', '--', '.')
        commit(self.project, 'Only the current snapshot was imported')
        report = self.scope()
        self.assertEqual(report['status'], 'incomplete', report)
        self.assertIn('First recorded tree', report['gaps']['compose.yaml'])
        (self.project / 'app.py').write_text('app = 1\n')
        report = self.scope()
        self.assertEqual(report['status'], 'ready', report)
        self.assertEqual([item['path'] for item in report['scope']], ['app.py'])
        self.assertIn('compose.yaml', report['gaps'])

    def test_moved_optional_release_does_not_hide_unrelated_project_edits(self):
        source = self.case / 'source'
        git(self.case, 'clone', '-q', str(self.source), str(source))
        self.generate(source=source)
        self.updated('v1.1.0')
        commit(self.project, 'Template update')
        git(source, 'tag', '-f', 'v1.0.0', 'v1.2.0')
        (self.project / 'app.py').write_text('app = 1\n')
        report = self.scope()
        self.assertEqual(report['status'], 'ready', report)
        self.assertIn('v1.0.0 moved', report['gaps']['compose.yaml'])
        self.assertEqual([item['path'] for item in report['scope']], ['app.py'])
        self.assertEqual(self.scope('--commit', 'HEAD')['status'], 'blocked')

    def test_default_captures_project_changes_and_preserves_state(self):
        self.generate()
        mixed = self.project / MIXED
        mixed.write_text(mixed.read_text().replace('setting=default', 'setting=committed'))
        commit(self.project, 'Set committed project override')
        mixed.write_text(mixed.read_text().replace('heading', 'staged'))
        git(self.project, 'add', MIXED.as_posix())
        mixed.write_text(mixed.read_text().replace('trailer', 'unstaged'))
        compose = self.project / 'compose.yaml'
        lines = len(compose.read_text().splitlines())
        with compose.open('a') as stream:
            stream.write('  app:\n    image: app:local\n')
        (self.project / 'app.py').write_text('one\ntwo\n')
        (self.project / 'infra/deleted.txt').unlink()
        (self.project / '.env').write_text('fixture-ignored\n')
        (self.project / 'link').symlink_to('.env')
        refs, index = git(self.project, 'show-ref'), git(self.project, 'ls-files', '--stage')
        tree = contents(self.project)
        # The helper may inspect symlink entries, including links to ignored
        # files, without reading the destination or capturing its contents.
        report = self.scope()
        by_path = {item['path']: item for item in report['scope']}
        self.assertEqual(set(by_path), {'app.py', 'compose.yaml', 'infra/deleted.txt', MIXED.as_posix(), 'link'})
        self.assertEqual(by_path['app.py']['new'], [[1, 2]])
        self.assertEqual(by_path['compose.yaml']['new'], [[lines + 1, lines + 2]])
        self.assertEqual(by_path['infra/deleted.txt']['old'], [[1, 2]])
        self.assertEqual(by_path['infra/deleted.txt']['new'], [])
        self.assertEqual(by_path[MIXED.as_posix()]['old'], [[1, 1], [3, 4]])
        self.assertEqual(by_path[MIXED.as_posix()]['new'], [[1, 1], [3, 4]])
        patch = Path(report['patch']).read_text()
        self.assertIn('+ 1 .env', patch)
        self.assertNotIn('fixture-ignored', patch)
        self.assertEqual(contents(self.project), tree)
        self.assertEqual(git(self.project, 'ls-files', '--stage'), index)
        self.assertEqual(git(self.project, 'show-ref'), refs)

    def test_commit_omits_inherited_transitions_and_keeps_removed_override(self):
        self.generate()
        mixed = self.project / MIXED
        mixed.write_text(mixed.read_text().replace('setting=default', 'setting=override'))
        commit(self.project, 'Project setting')
        state = self.updated('v1.1.0')
        mixed.write_text('heading\nrelease B\nsetting=override\ntrailer\n')
        git(self.project, 'add', MIXED.as_posix())
        check.inspect(state, ready=True)
        commit(self.project, 'Pure Copier update')
        (self.project / 'app.py').write_text('unrelated worktree\n')
        report = self.scope('--commit', 'HEAD')
        self.assertEqual(report['status'], 'empty', report)
        mixed.write_text(mixed.read_text().replace('setting=override', 'setting=default'))
        git(self.project, 'add', MIXED.as_posix())
        git(self.project, 'commit', '-m', 'Remove project override')
        report = self.scope('--commit', 'HEAD')
        self.assertEqual([item['path'] for item in report['scope']], [MIXED.as_posix()])
        self.assertEqual(report['scope'][0]['old'], [[3, 3]])
        self.assertEqual(report['scope'][0]['new'], [])
        mixed.write_text(mixed.read_text().replace('setting=default\n', ''))
        git(self.project, 'add', MIXED.as_posix())
        git(self.project, 'commit', '-m', 'Delete one inherited line')
        self.assertEqual(self.scope('--commit', 'HEAD')['scope'][0]['old'], [[3, 3]])
        git(self.project, 'revert', '--no-edit', 'HEAD')
        restored = self.scope('--commit', 'HEAD')['scope'][0]
        self.assertEqual(restored['old'], [])
        self.assertEqual(restored['new'], [[3, 3]])

    def test_root_commit_uses_the_render_and_worktree_respects_sparse_checkout(self):
        self.generate()
        (self.project / 'app.py').write_text('app = 1\n')
        git(self.project, 'add', 'app.py')
        git(self.project, 'commit', '--amend', '--no-edit')
        report = self.scope('--commit', 'HEAD')
        self.assertIsNone(report['before'])
        self.assertEqual([item['path'] for item in report['scope']], ['app.py'])
        git(self.project, 'update-index', '--skip-worktree', MIXED.as_posix())
        (self.project / MIXED).unlink()
        report = self.scope()
        self.assertEqual([item['path'] for item in report['scope']], ['app.py'])

    def test_branch_uses_upstream_and_actual_merge_base_with_adjacent_changes(self):
        self.generate()
        original = git(self.project, 'rev-parse', 'HEAD')
        git(self.project, 'branch', 'feature')
        (self.project / 'base-only.txt').write_text('independent base branch\n')
        commit(self.project, 'Local base advanced')
        git(self.project, 'switch', '-c', 'upstream-fixture')
        (self.project / 'remote-only.txt').write_text('remote base advanced\n')
        commit(self.project, 'Remote base advance')
        git(self.project, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
        git(self.project, 'config', 'remote.origin.fetch', '+refs/heads/*:refs/remotes/origin/*')
        git(self.project, 'config', 'branch.main.remote', 'origin')
        git(self.project, 'config', 'branch.main.merge', 'refs/heads/main')
        git(self.project, 'switch', 'feature')
        state = check.plan(self.project, target_branch='feature', ref='v1.1.0')
        self.updated('v1.1.0', state=state)
        mixed = self.project / MIXED
        mixed.write_text(mixed.read_text().replace('setting=default', 'setting=project'))
        (self.project / 'app.py').write_text('committed app\n')
        commit(self.project, 'Apply template release and change adjacent project lines')
        (self.project / 'app.py').write_text('working app\n')
        (self.project / 'untracked.txt').write_text('outside branch diff\n')
        report = self.scope('--branch', 'main')
        self.assertEqual(report['comparison']['ref'], 'refs/remotes/origin/main')
        self.assertEqual(report['before'], original)
        self.assertEqual([item['path'] for item in report['scope']], ['app.py', MIXED.as_posix()])
        selected = report['scope'][1]
        self.assertEqual(selected['old'], [[3, 3]])
        self.assertEqual(selected['new'], [[3, 3]])
        patch = Path(report['patch']).read_text()
        self.assertIn('+ 1 working app', patch)
        self.assertNotIn('release B', patch)
        bounded = self.scope('--commit', 'HEAD')
        patch = Path(bounded['patch']).read_text()
        self.assertIn('+ 1 committed app', patch)
        self.assertNotIn('working app', patch)
        # A saved branch configuration can outlive its local ref.
        git(self.project, 'update-ref', '-d', 'refs/heads/main')
        upstream_only = self.scope('--branch', 'main')
        self.assertEqual(upstream_only['comparison']['ref'], 'refs/remotes/origin/main')
        self.assertEqual(upstream_only['before'], original)

    def test_review_lifecycle_without_an_installed_reviewer(self):
        self.generate()
        self.assertFalse((self.project / '.agents/skills/review-agent').exists())
        self.assertEqual(self.scope()['status'], 'empty')
        (self.project / 'empty-tool').touch()
        report = self.scope()
        self.assertEqual(report['scope'], [dict(path='empty-tool', operation='add', old=[], new=[], metadata=True)])
        self.assertIn('unavailable', self.run_scope('handoff', '--scope', report['report'])['reason'])
        interrupted = self.run_scope('finish', '--scope', report['report'])
        self.assertEqual(interrupted['status'], 'incomplete')
        self.assertIn('did not complete', interrupted['reason'])
        result = Path(report['report']).with_name('result.json')
        result.write_text(json.dumps({'findings': [dict(priority='P2', title='Restore the generated script',
                          explanation='The empty script cannot perform its task.', path='empty-tool',
                          side='metadata', start=None, end=None)], 'assessment': 'Actionable problem.'}))
        (self.project / 'empty-tool').write_text('changed after capture')
        finished = self.run_scope('finish', '--scope', report['report'], '--result', result)
        self.assertEqual(finished['status'], 'completed', finished)
        self.assertTrue(finished['working_tree_changed'])
        bogus = json.loads(result.read_text())
        bogus['findings'][0]['path'] = 'another-file'
        result.write_text(json.dumps(bogus))
        self.assertEqual(self.run_scope('finish', '--scope', report['report'], '--result', result)['status'], 'incomplete')


class ProjectReviewAdoptionTests(ProjectReviewFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.old_source = cls.root / 'adoption-source'
        cls.old_source.mkdir()
        archive = subprocess.check_output(['git', 'archive', 'v8.5.0', 'copier.yml', 'template'], cwd=REPO)
        with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
            bundle.extractall(cls.old_source, filter='data')
        git(cls.old_source, 'init', '-q', '-b', 'main')
        commit(cls.old_source, 'Latest release without the project review skill')
        git(cls.old_source, 'tag', 'v8.5.0')
        shutil.copyfile(REPO / 'copier.yml', cls.old_source / 'copier.yml')
        shutil.copytree(REPO / 'template', cls.old_source / 'template', dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        commit(cls.old_source, 'First release with the project review skill')
        git(cls.old_source, 'tag', 'v8.6.0')
        with (cls.old_source / 'template' / PACKAGE / 'SKILL.md').open('a') as stream:
            stream.write('\nUpdated skill from the next release.\n')
        commit(cls.old_source, 'Update the installed skill')
        git(cls.old_source, 'tag', 'v8.6.1')

    def old_plan(self):
        older = self.case / 'saved-check-update.py'
        shutil.copyfile(self.project / CHECK, older)
        result = subprocess.run([sys.executable, str(older), 'plan', '--project', str(self.project), '--ref', 'v8.6.0'],
                                cwd=self.project, check=True, capture_output=True, text=True)
        state = json.loads(result.stdout)
        self.assertNotIn('project_review_adoption', state)
        return older, state

    def test_first_and_subsequent_adoption_with_actual_old_checker(self):
        self.generate('v8.5.0', source=self.old_source)
        unrelated = self.project / '.agents/skills/custom/SKILL.md'
        unrelated.parent.mkdir()
        unrelated.write_text('Project skill\n')
        commit(self.project, 'Add a project-owned skill')
        self.assertFalse((self.project / PACKAGE).exists())
        older, state = self.old_plan()
        self.assertTrue(check.project_review_adoption(state, before=True))
        self.updated('v8.6.0', state=state)
        state_path = self.case / 'original-record.json'
        state_path.write_text(json.dumps(state))
        rejected = subprocess.run([sys.executable, str(older), 'review', '--state', str(state_path)],
                                  cwd=self.project, capture_output=True, text=True)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn('project-owned', rejected.stderr)
        checker = self.case / 'verified-target-check-update.py'
        checker.write_text(git(self.old_source, 'show', f"{state['target_commit']}:template/{CHECK.as_posix()}") + '\n')

        def review():
            return subprocess.run([sys.executable, str(checker), 'review', '--state', str(state_path)],
                                  cwd=self.project, capture_output=True, text=True)

        result = review()
        self.assertEqual(result.returncode, 0, result.stderr)
        adopted = self.project / PACKAGE / 'SKILL.md'
        original = adopted.read_text()
        adopted.write_text('Unverified modification\n')
        self.assertIn('did not deliver the verified package', review().stderr)
        adopted.write_text(original)
        commit(self.project, 'Adopt the verified project review skill')
        state['integration_commit'] = git(self.project, 'rev-parse', 'HEAD')
        git(self.project, 'switch', 'main')
        git(self.project, 'merge', '--ff-only', state['update_branch'])
        state_path.write_text(json.dumps(state))
        result = review()
        self.assertEqual(json.loads(result.stdout)['phase'], 'integrated', result.stderr)
        self.assertEqual(self.scope('--commit', 'HEAD')['status'], 'empty')
        followup = self.updated('v8.6.1')
        self.assertFalse(followup['project_review_adoption'])
        self.assertEqual(check.inspect(followup, ready=True)['phase'], 'updating')
        self.assertIn('Updated skill from the next release.', adopted.read_text())
        self.assertEqual(unrelated.read_text(), 'Project skill\n')

    def test_first_adoption_rejects_a_project_skill_with_the_same_name(self):
        self.generate('v8.5.0', source=self.old_source)
        existing = self.project / PACKAGE / 'SKILL.md'
        existing.parent.mkdir()
        existing.write_text('Existing project skill\n')
        commit(self.project, 'Add an unrelated project skill at the future template path')
        _, state = self.old_plan()
        with self.assertRaisesRegex(ValueError, 'Project skill collision'):
            check.project_review_adoption(state, before=True)
        with self.assertRaisesRegex(ValueError, 'Project skill collision'):
            check.plan(self.project, ref='v8.6.0')
        self.assertEqual(existing.read_text(), 'Existing project skill\n')
        self.assertEqual(git(self.project, 'status', '--porcelain'), '')

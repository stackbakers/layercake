"""Real Copier/Git integration outside the repository; no Docker or publication."""
from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

import yaml
from copier import run_copy, Settings


REPO = Path(__file__).resolve().parents[1]
BULK_SKILL = Path('.agents/skills/bulk-template-update')
UPDATE_SKILL = Path('.agents/skills/template-update')
CHECKER = UPDATE_SKILL / 'scripts/check-update.py'
UPDATER = Path('infra/template-update.py')
# The shallow CI checkout already fetches this historical fixture tag.
HISTORICAL_RELEASE = 'v8.5.0'
PROJECT_REVIEW = Path('.agents/skills/project-review')
spec = importlib.util.spec_from_file_location('template_release', REPO / 'tools/template-release.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def git(root, *args):
    # All callers use newly initialized fixture repositories, never the project.
    return subprocess.run(['git', '-C', str(root), *args], check=True, text=True,
                          capture_output=True, env=dict(os.environ,
                          GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1',
                          GIT_AUTHOR_NAME='Template Test', GIT_COMMITTER_NAME='Template Test',
                          GIT_AUTHOR_EMAIL='template@example.invalid',
                          GIT_COMMITTER_EMAIL='template@example.invalid')).stdout.strip()


def commit(root, message):
    git(root, 'add', '-A')
    git(root, '-c', 'commit.gpgsign=false', 'commit', '-m', message)


def contents(root):
    return {path.relative_to(root).as_posix(): (path.read_bytes(), path.stat().st_mode & 0o777)
            for path in root.rglob('*') if path.is_file() and '.git' not in path.relative_to(root).parts}


class CopierReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='copier-integration-')
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        cls.source = cls.root / 'source'
        cls.source.mkdir()
        shutil.copyfile(REPO / 'copier.yml', cls.source / 'copier.yml')
        shutil.copytree(REPO / 'template', cls.source / 'template',
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        # Versioned canaries prove that the render boundary and exclusions work,
        # even when unwanted data accidentally exists in the source Git tree.
        for base in (cls.source, cls.source / 'template'):
            for name in ('.env', '.env.private', '.local/marker', '.venv/marker',
                         '.agent-delivery/marker', 'node_modules/marker',
                         '__pycache__/marker.pyc', 'tests/marker', 'openspec/marker'):
                target = base / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('fixture-local-data\n')
        # Exercise first adoption with a shipped checker and its original instructions.
        source_template = cls.source / 'template'
        adopted_skills = (BULK_SKILL, PROJECT_REVIEW)
        for package in adopted_skills:
            shutil.rmtree(source_template / package)
        historical_files = (CHECKER, UPDATE_SKILL / 'SKILL.md', UPDATER)
        for path in historical_files:
            data = subprocess.check_output(
                ['git', 'show', f'{HISTORICAL_RELEASE}:template/{path}'], cwd=REPO)
            (source_template / path).write_bytes(data)
        cls.historical_skill = (source_template / UPDATE_SKILL / 'SKILL.md').read_bytes()
        project = source_template / 'infra/fixture'
        project.mkdir(parents=True, exist_ok=True)
        for name in ('update.txt', 'conflict.txt', 'deleted.txt', 'user-deleted.txt', 'keep.txt'):
            (project / name).write_text('release A\n')
        executable = project / 'executable.sh'
        executable.write_text('#!/bin/sh\nexit 0\n')
        executable.chmod(0o755)
        git(cls.source, 'init', '-q')
        git(cls.source, 'add', '-f', '.')
        commit(cls.source, 'Fixture release A')
        git(cls.source, 'tag', 'v1.0.0')
        cls.commit_a = git(cls.source, 'rev-parse', 'HEAD')
        for package in adopted_skills:
            shutil.copytree(REPO / 'template' / package, source_template / package,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        for path in historical_files:
            shutil.copyfile(REPO / 'template' / path, source_template / path)
        (cls.source / 'docs').mkdir()
        for path in ('README.md', 'docs/development.md'):
            shutil.copyfile(REPO / path, cls.source / path)
        (project / 'update.txt').write_text('release B\n')
        (project / 'conflict.txt').write_text('template release B\n')
        (project / 'deleted.txt').unlink()
        (project / 'added.txt').write_text('new in B\n')
        commit(cls.source, 'Fixture release B')
        git(cls.source, 'tag', '-a', 'v1.1.0', '-m', 'Fixture annotated release B')
        cls.commit_b = git(cls.source, 'rev-parse', 'HEAD')
        # Uncommitted changes must not contaminate an explicit release render.
        (project / 'update.txt').write_text('unreleased dirty data\n')
        (project / 'untracked.txt').write_text('unreleased local data\n')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=self.root, prefix='case-')
        self.addCleanup(temporary.cleanup)
        self.case = Path(temporary.name)

    def generate(self, output, name='sample-project', ref='v1.0.0', source=None):
        release.create_output('generate', str(source or self.source), ref, name, output)

    def copy(self, output, name='sample-project', ref='v1.0.0', source=None):
        return run_copy(str(source or self.source), output, vcs_ref=ref,
                        data={'project_name': name}, defaults=True, quiet=True,
                        settings=Settings())

    def update(self, output, ref='v1.1.0'):
        # Other CLI tests intentionally install a process-wide private umask.
        # Run this fixture with explicit permissions in its own process, without
        # changing the caller's policy or weakening tree/mode comparisons.
        script = ('import sys; from copier import run_update, Settings; '
                  "run_update(sys.argv[1], vcs_ref=sys.argv[2], defaults=True, exclude=['compose.yaml','Dockerfile','project/**','project.mk','.devenv.json','.vendor/**','.components.lock.json'], "
                  'overwrite=True, quiet=True, settings=Settings())')
        result = subprocess.run([sys.executable, '-c', script, str(output), ref],
                                text=True, capture_output=True, umask=0o022)
        self.assertEqual(result.returncode, 0, result.stderr)

    def initialize_project(self, output):
        if not (output / '.git').exists():
            git(output, 'init', '-q')
            commit(output, 'Own project history')

    def assert_same_tree(self, first, second):
        actual, expected = contents(first), contents(second)
        self.assertEqual(actual.keys(), expected.keys())
        for name in actual:
            self.assertEqual(actual[name], expected[name], name)

    def test_generator_treats_rendered_python_as_data(self):
        source = self.case / 'untrusted-source'
        git(self.case, 'clone', '--quiet', str(self.source), str(source))
        sentinel = self.case / 'render-executed'
        program = f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n"
        for name in ('workspace_profiles.py', 'workspace_runtime.py', 'prepare.py'):
            (source / 'template/.devenv' / name).write_text(program)
        commit(source, 'Fixture with untrusted rendered code')
        git(source, 'tag', 'v1.2.0')
        output = self.case / 'generated'
        release.create_output('generate', str(source), 'v1.2.0', 'sample', output)
        self.assertFalse(sentinel.exists())
        self.assertEqual((output / '.devenv/workspace_profiles.py').read_text(), program)
        self.assertEqual(yaml.safe_load((output / 'workspace.lock').read_text())['layers'], {})

    def test_installed_version_and_config_match_pin(self):
        release.check_version()
        self.assertIn(f'copier=={release.COPIER_VERSION}', (REPO / 'requirements-dev.txt').read_text())
        config = yaml.safe_load((REPO / 'copier.yml').read_text())
        self.assertEqual(config['_min_copier_version'], release.COPIER_VERSION)
        self.assertEqual(config['_subdirectory'], 'template')
        self.assertNotIn('_tasks', config)
        self.assertNotIn('_migrations', config)
        self.assertNotIn('_jinja_extensions', config)

    def test_release_rejects_profile_option_without_creating_output(self):
        output = self.case / 'bundle'
        with self.assertRaisesRegex(ValueError, 'PROFILE applies only to generation'):
            release.create_output('release', str(self.source), 'v1.0.0', 'sample', output,
                                  profile=str(self.source))
        self.assertFalse(output.exists())

    def test_generation_rejects_incorrect_source_commit_in_rendered_answers(self):
        source = self.case / 'incorrect-source'
        git(self.case, 'clone', '--quiet', str(self.source), str(source))
        path = source / 'template/.copier-answers.yml.jinja'
        path.write_text(path.read_text().replace(
            '{{ _copier_conf.vcs_ref_hash | to_json }}', json.dumps(self.commit_a)))
        commit(source, 'Fixture with inconsistent release metadata')
        git(source, 'tag', '-a', 'v1.2.0', '-m', 'Fixture annotated release')
        output = self.case / 'project'
        with self.assertRaisesRegex(ValueError, 'selected release commit'):
            release.create_output('generate', str(source), 'v1.2.0', 'sample', output)
        self.assertFalse(output.exists())

    def test_valid_names_record_origin_without_source_history_or_development_data(self):
        for name in ('a', '0', 'my-project', 'app_23', '42app-1'):
            with self.subTest(name=name):
                output = self.case / name
                self.generate(output, name=name)
                answers = yaml.safe_load((output / '.copier-answers.yml').read_text())
                self.assertEqual({key: answers[key] for key in ('_commit','_src_path','project_name','_source_commit')}, {'_commit': 'v1.0.0', '_src_path': str(self.source),
                                          'project_name': name, '_source_commit': self.commit_a})
                self.assertEqual(yaml.safe_load((output / 'compose.yaml').read_text())['name'], name)
                self.assertEqual((output / 'infra/fixture/update.txt').read_text(), 'release A\n')
                self.assertFalse((output / 'infra/fixture/untracked.txt').exists())
                self.assertEqual(git(output, 'rev-list', '--count', 'HEAD'), '1')
                self.assertEqual(git(output, 'status', '--porcelain'), '')
                for path in output.rglob('*'):
                    if '.git' in path.relative_to(output).parts:
                        continue
                    self.assertFalse(path.is_symlink(), str(path))
                    self.assertFalse(path.name.endswith('.jinja'), str(path))
                    self.assertNotIn(path.name, ('.git', '.local', '.venv', '.agent-delivery',
                        'tests', 'openspec', 'node_modules', '__pycache__', '.env', '.env.private',
                        'requirements-dev.txt', 'copier.yml'))
                self.assertTrue((output / 'workspace.lock').is_file())
                self.assertFalse((output / '.devenv/tmux.conf').exists())

    def test_invalid_names_are_rejected_by_copier_before_any_project_change(self):
        for name in ('', '../escape', 'a/b', 'a\\b', 'Upper', '-start', '_start',
                     'a b', 'a\nb', 'abc\n', 'app.name', 'ä', 'a\x00b'):
            with self.subTest(name=repr(name)):
                output = self.case / 'new'
                with self.assertRaisesRegex(ValueError, 'Invalid project name'):
                    self.copy(output, name=name)
                self.assertFalse(output.exists())
                existing = self.case / 'existing'
                existing.mkdir(exist_ok=True)
                (existing / 'local.txt').write_text('keep\n')
                before = contents(existing)
                with self.assertRaisesRegex(ValueError, 'Invalid project name'):
                    self.copy(existing, name=name)
                self.assertEqual(contents(existing), before)

    def test_unsupported_versions_and_invalid_inputs_leave_output_untouched(self):
        output = self.case / 'new'
        for installed in ('9.19.0', '9.20.0', '10.0.0'):
            with self.subTest(version=installed), patch.object(release, 'version', return_value=installed):
                with self.assertRaisesRegex(ValueError, 'Unsupported Copier version'):
                    self.generate(output)
                self.assertFalse(output.exists())
        with patch.object(release, 'version', side_effect=release.PackageNotFoundError):
            with self.assertRaisesRegex(ValueError, 'missing'):
                self.generate(output)
        for ref in ('HEAD', 'main', 'v1', 'v01.0.0', 'v1.0.0-rc1', 'v1.0.0\n'):
            with self.subTest(ref=ref), self.assertRaisesRegex(ValueError, 'Select an explicit'):
                self.generate(output, ref=ref)
        for name in ('a/b', 'a\\b', '', 'Bad'):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'Invalid project name'):
                self.generate(output, name=name)
        self.assertFalse(output.exists())
        self.assertEqual(list(self.case.iterdir()), [])

    def test_copier_minimum_version_guard_precedes_output(self):
        # Exercise Copier's real configuration guard, not our wrapper's guard.
        source = self.case / 'future-source'
        source.mkdir()
        (source / 'copier.yml').write_text('_min_copier_version: "999.0.0"\n')
        (source / 'file.txt').write_text('must not be written\n')
        output = self.case / 'project'
        from copier.errors import UnsupportedVersionError
        with self.assertRaises(UnsupportedVersionError):
            self.copy(output, source=source, ref='HEAD')
        self.assertFalse(output.exists())

    def test_existing_empty_output_is_used(self):
        for command in ('generate', 'release'):
            output = self.case / command
            output.mkdir()
            release.create_output(command, str(self.source), 'v1.0.0', 'sample', output)
            self.assertTrue(any(output.iterdir()))

    def test_missing_release_and_existing_output_do_not_modify_projects(self):
        output = self.case / 'project'
        with self.assertRaises(Exception):
            self.generate(output, ref='v9.9.9')
        self.assertFalse(output.exists())
        output.mkdir()
        (output / 'local.txt').write_text('preserve\n')
        before = contents(output)
        for command in ('generate', 'release'):
            with self.assertRaisesRegex(ValueError, 'not empty'):
                release.create_output(command, str(self.source), 'v1.0.0', 'sample', output)
            self.assertEqual(contents(output), before)

    def test_fresh_renders_and_verified_archive_have_identical_trees_and_modes(self):
        first, second = self.case / 'first', self.case / 'second'
        self.generate(first)
        # A different destination and umask cannot change release file modes.
        previous = os.umask(0o077)
        try:
            self.generate(second)
            release.create_output('release', str(self.source), 'v1.0.0', 'sample-project', self.case / 'bundle')
        finally:
            os.umask(previous)
        self.assertEqual(contents(first), contents(second))
        self.assertEqual(release.tree_inventory(first), release.tree_inventory(second))
        bundle = self.case / 'bundle'
        archive = bundle / 'sample-project-v1.0.0.tar.gz'
        extracted = self.case / 'extracted'
        with tarfile.open(archive) as tar:
            for member in tar:
                self.assertFalse(member.issym() or member.islnk())
                self.assertFalse(Path(member.name).is_absolute())
                self.assertNotIn('..', Path(member.name).parts)
            tar.extractall(extracted, filter='data')
        self.assertEqual(contents(first), contents(extracted))
        self.assertEqual(release.tree_inventory(first), release.tree_inventory(extracted))
        manifest = json.loads((bundle / 'sample-project-v1.0.0.manifest.json').read_text())
        self.assertEqual(manifest['source_commit'], self.commit_a)
        self.assertEqual(manifest['source'], str(self.source))
        self.assertEqual(manifest['ref'], 'v1.0.0')
        self.assertEqual(manifest['answers'], {'project_name': 'sample-project', 'variant': 'debian'})
        self.assertEqual(manifest['copier_version'], release.COPIER_VERSION)
        self.assertEqual(manifest['tree'], release.tree_inventory(extracted))
        self.assertEqual(manifest['archive'], archive.name)
        for line in (bundle / 'sample-project-v1.0.0.sha256').read_text().splitlines():
            digest, name = line.split('  ')
            self.assertEqual(digest, hashlib.sha256((bundle / name).read_bytes()).hexdigest())
        release.create_output('release', str(self.source), 'v1.0.0', 'sample-project', self.case / 'bundle2')
        self.assertEqual(contents(bundle), contents(self.case / 'bundle2'))

    def test_archive_verification_detects_changed_content(self):
        project = self.case / 'project'
        self.generate(project)
        archive = self.case / 'project.tar.gz'
        inventory = release.tree_inventory(project)
        release.write_archive(project, archive, inventory)
        (project / 'infra/fixture/update.txt').write_text('changed\n')
        with self.assertRaisesRegex(ValueError, 'does not match'):
            release.verify_archive(archive, release.tree_inventory(project))

    def test_two_releases_clean_update_and_repeat_are_clean(self):
        output = self.case / 'project'
        self.generate(output)
        self.initialize_project(output)
        self.assertEqual(git(output, 'rev-list', '--count', 'HEAD'), '1')
        self.update(output)
        self.assertEqual((output / 'infra/fixture/update.txt').read_text(), 'release B\n')
        self.assertEqual((output / 'infra/fixture/added.txt').read_text(), 'new in B\n')
        self.assertFalse((output / 'infra/fixture/deleted.txt').exists())
        answers = yaml.safe_load((output / '.copier-answers.yml').read_text())
        self.assertEqual(answers['_commit'], 'v1.1.0')
        self.assertEqual(answers['_source_commit'], self.commit_b)
        expected = self.case / 'fresh-b'
        self.generate(expected, ref='v1.1.0')
        self.assert_same_tree(output, expected)
        commit(output, 'Reviewed template update')
        before = contents(output)
        self.update(output)
        self.assertEqual(contents(output), before)
        self.assertEqual(git(output, 'status', '--porcelain'), '')

    def test_bulk_skill_adoption_uses_verified_target_checker(self):
        source = self.case / 'three-releases'
        git(self.case, 'clone', str(self.source), str(source))
        project = self.case / 'legacy'
        self.generate(project, source=source)
        self.assertFalse((project / BULK_SKILL).exists())
        skill_path = UPDATE_SKILL / 'SKILL.md'
        self.assertEqual((project / skill_path).read_bytes(), self.historical_skill)
        self.assertNotIn('preflight-bulk-template-update', (project / skill_path).read_text())
        saved = self.case / 'old-checker.py'
        shutil.copyfile(project / CHECKER, saved)

        def run_checker(checker, *args):
            return subprocess.run([sys.executable, str(checker), *args], cwd=project,
                                  text=True, capture_output=True, umask=0o022)

        plan = run_checker(saved, 'plan', '--project', str(project), '--ref', 'v1.1.0')
        self.assertEqual(plan.returncode, 0, plan.stderr)
        state = json.loads(plan.stdout)
        self.assertNotIn('bulk_template_update_adoption', state)
        state_path = self.case / 'update.json'
        state_path.write_text(json.dumps(state))
        target = state['target_commit']
        self.assertIn('docs/development.md#adopting-bulk-template-update', git(source, 'show', f'{target}:README.md'))
        upgrade_guide = git(source, 'show', f'{target}:docs/development.md')
        self.assertIn('preflight-bulk-template-update --state', upgrade_guide)
        checker = self.case / 'verified-target-checker.py'
        checker.write_text(git(source, 'show', f'{target}:template/{CHECKER}'))
        preflight = run_checker(checker, 'preflight-bulk-template-update', '--state', str(state_path))
        self.assertEqual(preflight.returncode, 0, preflight.stderr)
        self.assertTrue(json.loads(preflight.stdout)['bulk_template_update_adoption'])
        project_review = run_checker(checker, 'preflight-project-review', '--state', str(state_path))
        self.assertEqual(project_review.returncode, 0, project_review.stderr)
        self.assertTrue(json.loads(project_review.stdout)['project_review_adoption'])

        collision = project / BULK_SKILL / 'SKILL.md'
        collision.parent.mkdir()
        collision.write_text('Project-owned skill\n')
        preflight = run_checker(checker, 'preflight-bulk-template-update', '--state', str(state_path))
        self.assertIn('Project skill collision', preflight.stderr)
        self.assertEqual(collision.read_text(), 'Project-owned skill\n')
        shutil.rmtree(collision.parent)

        git(project, 'switch', '-c', state['update_branch'], state['base_commit'])
        update = subprocess.run(
            [sys.executable, 'infra/template-update.py', '--ref', state['target_commit']],
            cwd=project, text=True, capture_output=True, umask=0o022,
        )
        self.assertEqual(update.returncode, 0, update.stderr)

        def review(active_checker):
            return run_checker(active_checker, 'review', '--state', str(state_path))

        git(project, 'add', '--', str(BULK_SKILL))
        self.assertIn('project-owned', review(saved).stderr)
        reviewed = review(checker)
        self.assertEqual(reviewed.returncode, 0, reviewed.stderr)
        skill = project / BULK_SKILL / 'SKILL.md'
        original = skill.read_bytes()
        skill.write_text('Unverified modification\n')
        self.assertIn('verified package', review(checker).stderr)
        skill.write_bytes(original)
        commit(project, 'Adopt the verified bulk update skill')
        state['integration_commit'] = git(project, 'rev-parse', 'HEAD')
        state_path.write_text(json.dumps(state))
        git(project, 'switch', state['target_branch'])
        git(project, 'merge', '--ff-only', state['update_branch'])
        reviewed = review(checker)
        self.assertEqual(reviewed.returncode, 0, reviewed.stderr)
        self.assertEqual(json.loads(reviewed.stdout)['phase'], 'integrated')

        fresh = self.case / 'fresh'
        self.generate(fresh, ref='v1.1.0', source=source)
        for tree in (fresh, project):
            self.assertTrue((tree / UPDATE_SKILL / 'SKILL.md').is_file())
            self.assertTrue((tree / UPDATE_SKILL / 'scripts/check-update.py').is_file())
            self.assertTrue((tree / BULK_SKILL / 'SKILL.md').is_file())
            self.assertTrue((tree / BULK_SKILL / 'agents/openai.yaml').is_file())
            helper = tree / BULK_SKILL / 'scripts/bulk-template-update.py'
            result = subprocess.run([sys.executable, str(helper), '--', 'missing-repository'],
                                    cwd=tree, text=True, capture_output=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            row, = json.loads(result.stdout)
            self.assertEqual(row['outcome'], 'blocked')
        self.assert_same_tree(fresh / BULK_SKILL, project / BULK_SKILL)

        marker = '\nFollow-up release updates the managed bulk skill.\n'
        released_skill = source / 'template' / BULK_SKILL / 'SKILL.md'
        with released_skill.open('a') as stream:
            stream.write(marker)
        commit(source, 'Update the managed bulk skill in the next release')
        git(source, 'tag', 'v1.2.0')
        followup = run_checker(project / CHECKER, 'plan', '--project', str(project), '--ref', 'v1.2.0')
        self.assertEqual(followup.returncode, 0, followup.stderr)
        state = json.loads(followup.stdout)
        self.assertTrue(state['bulk_template_update_managed'])
        state_path.write_text(json.dumps(state))
        git(project, 'switch', '-c', state['update_branch'], state['base_commit'])
        update = subprocess.run(
            [sys.executable, str(UPDATER), '--ref', state['target_commit']],
            cwd=project, text=True, capture_output=True, umask=0o022,
        )
        self.assertEqual(update.returncode, 0, update.stderr)
        self.assertEqual(skill.read_text(), released_skill.read_text())
        reviewed = review(checker)
        self.assertEqual(reviewed.returncode, 0, reviewed.stderr)
        commit(project, 'Integrate the subsequent managed bulk-skill update')
        state['integration_commit'] = git(project, 'rev-parse', 'HEAD')
        state_path.write_text(json.dumps(state))
        git(project, 'switch', state['target_branch'])
        git(project, 'merge', '--ff-only', state['update_branch'])
        reviewed = review(checker)
        self.assertEqual(reviewed.returncode, 0, reviewed.stderr)
        self.assertEqual(json.loads(reviewed.stdout)['phase'], 'integrated')

    def test_update_preserves_same_named_local_bulk_skill_on_older_baseline(self):
        project = self.case / 'custom'
        self.generate(project)
        custom = project / BULK_SKILL / 'SKILL.md'
        custom.parent.mkdir()
        custom.write_text('Project-owned tool with the same name\n')
        commit(project, 'Keep a project-owned skill that predates template adoption')
        update = subprocess.run(
            [sys.executable, str(REPO / 'template' / UPDATER), '--project', str(project), '--ref', self.commit_b],
            cwd=project, text=True, capture_output=True, umask=0o022,
        )
        self.assertEqual(update.returncode, 0, update.stderr)
        self.assertEqual(custom.read_text(), 'Project-owned tool with the same name\n')
        self.assertEqual(list(custom.parent.iterdir()), [custom])
        self.assertEqual((project / 'infra/fixture/update.txt').read_text(), 'release B\n')

    def test_recorded_skill_baseline_supports_static_git_http(self):
        webroot = self.case / 'static'
        webroot.mkdir()
        bare = webroot / 'release.git'
        git(webroot, 'clone', '--bare', str(self.source), str(bare))
        git(bare, 'update-server-info')
        project = self.case / 'project'

        class StaticHandler(SimpleHTTPRequestHandler):
            def log_message(self, *_args):
                pass

        handler = partial(StaticHandler, directory=webroot)
        with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                source = f'http://127.0.0.1:{server.server_port}/release.git'
                with patch.dict(os.environ, {'NO_PROXY': '127.0.0.1', 'no_proxy': '127.0.0.1'}):
                    self.generate(project, ref='v1.1.0', source=source)
                    check = runpy.run_path(str(project / CHECKER))['recorded_baseline_has_skill']
                    self.assertTrue(check(project, str(BULK_SKILL)))
                    git(bare, 'tag', '--force', 'v1.1.0', 'v1.0.0')
                    git(bare, 'update-server-info')
                    with self.assertRaisesRegex(ValueError, 'Base tag changed'):
                        check(project, str(BULK_SKILL))
            finally:
                server.shutdown()
                worker.join()

    def test_two_releases_preserve_local_changes_and_local_deletion(self):
        output = self.case / 'project'
        self.generate(output)
        self.initialize_project(output)
        (output / 'infra/fixture/keep.txt').write_text('own adjustment\n')
        (output / 'infra/fixture/own.txt').write_text('own new file\n')
        (output / 'infra/fixture/user-deleted.txt').unlink()
        commit(output, 'Local customization')
        self.update(output)
        self.assertEqual((output / 'infra/fixture/keep.txt').read_text(), 'own adjustment\n')
        self.assertEqual((output / 'infra/fixture/own.txt').read_text(), 'own new file\n')
        self.assertFalse((output / 'infra/fixture/user-deleted.txt').exists())
        self.assertFalse((output / 'infra/fixture/deleted.txt').exists())
        self.assertEqual((output / 'infra/fixture/update.txt').read_text(), 'release B\n')
        commit(output, 'Reviewed update retaining customization')
        before = contents(output)
        self.update(output)
        self.assertEqual(contents(output), before)
        self.assertEqual(git(output, 'status', '--porcelain'), '')

    def test_two_releases_show_conflict_and_preserve_both_versions(self):
        output = self.case / 'project'
        self.generate(output)
        self.initialize_project(output)
        (output / 'infra/fixture/conflict.txt').write_text('own conflicting adjustment\n')
        commit(output, 'Local conflicting customization')
        self.update(output)
        conflict = (output / 'infra/fixture/conflict.txt').read_text()
        self.assertIn('<<<<<<<', conflict)
        self.assertIn('=======', conflict)
        self.assertIn('>>>>>>>', conflict)
        self.assertIn('own conflicting adjustment', conflict)
        self.assertIn('template release B', conflict)
        self.assertIn('UU infra/fixture/conflict.txt', git(output, 'status', '--porcelain'))
        (output / 'infra/fixture/conflict.txt').write_text('reviewed own adjustment with B\n')
        commit(output, 'Resolve update conflict explicitly')
        before = contents(output)
        self.update(output)
        self.assertEqual(contents(output), before)
        self.assertEqual(git(output, 'status', '--porcelain'), '')

    def test_archive_user_can_initialize_own_git_and_update(self):
        bundle = self.case / 'bundle'
        release.create_output('release', str(self.source), 'v1.0.0', 'sample-project', bundle)
        output = self.case / 'project'
        with tarfile.open(bundle / 'sample-project-v1.0.0.tar.gz') as tar:
            tar.extractall(output, filter='data')
        self.assertFalse((output / '.git').exists())
        for notice in ('LICENSE', 'DISCLAIMER.md'):
            self.assertEqual((output / notice).read_bytes(), (REPO / notice).read_bytes())
        self.initialize_project(output)
        (output / 'infra/fixture/keep.txt').write_text('archive user adjustment\n')
        commit(output, 'Customize archive project')
        self.update(output)
        self.assertEqual((output / 'infra/fixture/update.txt').read_text(), 'release B\n')
        self.assertEqual((output / 'infra/fixture/keep.txt').read_text(), 'archive user adjustment\n')

    def test_cli_defaults_to_latest_stable_and_reports_invalid_name(self):
        output = self.case / 'project'
        command = [sys.executable, str(REPO / 'tools/template-release.py'), 'generate',
                   '--source', str(self.source), '--project-name', '../bad', '--output', str(output)]
        result = subprocess.run(command, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Invalid project name', result.stderr)
        result = subprocess.run([*command, '--ref', 'v1.0.0'], text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Invalid project name', result.stderr)
        self.assertFalse(output.exists())
        command[command.index('../bad')] = 'cli-project'
        result = subprocess.run(command, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('v1.1.0', (output / '.copier-answers.yml').read_text())


if __name__ == '__main__':
    unittest.main()

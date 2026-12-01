"""Execute the documented update/migration workflow in isolated Git/Copier fixtures."""
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import yaml
from copier import run_copy, Settings

if __package__:
    from .test_copier_releases import REPO, commit, contents, git, release
else:
    from test_copier_releases import REPO, commit, contents, git, release


CHECK = Path('.agents/skills/template-update/scripts/check-update.py')
spec = importlib.util.spec_from_file_location('update_check', REPO / 'template' / CHECK)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class TemplateUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory(prefix='template-update-fixtures-')
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        cls.source = cls.root / 'source'
        cls.source.mkdir()
        shutil.copyfile(REPO / 'copier.yml', cls.source / 'copier.yml')
        shutil.copytree(REPO / 'template', cls.source / 'template',
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        (cls.source / 'template/infra/fixture').mkdir(parents=True, exist_ok=True)
        for name, text in {'keep.txt': 'base\n', 'change.txt': 'release A\n',
                           'conflict.txt': 'base\n', 'delete.txt': 'delete upstream\n'}.items():
            (cls.source / 'template/infra/fixture' / name).write_text(text)
        git(cls.source, 'init', '-q', '-b', 'main')
        commit(cls.source, 'Fixture A')
        cls.source_a = git(cls.source, 'rev-parse', 'HEAD')
        git(cls.source, 'tag', 'v1.0.0')
        (cls.source / 'template/infra/fixture/change.txt').write_text('release B\n')
        (cls.source / 'template/infra/fixture/conflict.txt').write_text('upstream B\n')
        (cls.source / 'template/infra/fixture/delete.txt').unlink()
        commit(cls.source, 'Fixture B')
        cls.source_b = git(cls.source, 'rev-parse', 'HEAD')
        git(cls.source, 'tag', '-a', 'v1.1.0', '-m', 'Annotated B')
        git(cls.source, 'tag', 'v1.9.0-rc1')
        git(cls.source, 'tag', 'v2.0.0')
        (cls.source / 'copier.yml').write_text('_min_copier_version: "999.0.0"\n_subdirectory: template\n')
        commit(cls.source, 'Incompatible future fixture')
        git(cls.source, 'tag', 'v1.2.0')

    def test_incompatible_template_interface_rejected_before_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            mirror=Path(directory)/'source'
            git(self.root,'clone','--quiet',str(self.source),str(mirror))
            path=mirror/'copier.yml';document=yaml.safe_load(path.read_text());document['_devenv_interface']=999;document['_min_copier_version']='9.19.1';document['_subdirectory']='template';path.write_text(yaml.safe_dump(document));commit(mirror,'incompatible interface fixture')
            before=contents(self.project)
            with self.assertRaisesRegex(ValueError,'interface'):
                check.compatible(mirror,git(mirror,'rev-parse','HEAD'))
            self.assertEqual(contents(self.project),before)

    def test_shared_update_branch_resolves_profile_lock_without_private_selection(self):
        layer = self.case / 'team-layer'
        layer.mkdir()
        git(layer, 'init', '-q', '-b', 'main')
        (layer / 'layer.yaml').write_text('version: 1\n')
        commit(layer, 'Layer release A')
        first = git(layer, 'rev-parse', 'HEAD')
        profile = self.project / 'workspace.yaml'
        settings = yaml.safe_load(profile.read_text())
        settings['layers'] = [{'id': 'team', 'source': str(layer), 'branch': 'main'}]
        profile.write_text(yaml.safe_dump(settings))
        subprocess.run([sys.executable, '.devenv/prepare.py', 'update-team'], cwd=self.project,
                       check=True, capture_output=True)
        lock = self.project / 'workspace.lock'
        before = lock.read_bytes()
        self.assertEqual(json.loads(before)['layers']['team']['commit'], first)
        commit(self.project, 'Team profile pinned to A')
        (layer / 'marker').write_text('revision B')
        commit(layer, 'Layer release B')
        second = git(layer, 'rev-parse', 'HEAD')
        local = self.project / '.local'
        local.mkdir()
        (local / 'workspace-path').write_text('/nonexistent-private-profile\n')
        state = self.plan()
        self.start(state)
        self.assertEqual(json.loads(lock.read_bytes())['layers']['team']['commit'], second)
        self.assertEqual(git(self.project, 'show', 'main:workspace.lock').strip(), before.decode().strip())
        self.assertEqual(check.inspect(state, ready=True)['phase'], 'updating')
        commit(self.project, 'chore(template): update and pin team layer')
        self.integrate(state)

    def test_update_and_resume_use_trusted_code_for_candidate_data(self):
        source = self.case / 'candidate-source'
        git(self.case, 'clone', '--quiet', str(self.source), str(source))
        git(source, 'switch', '-c', 'candidate', 'v1.1.0')
        sentinel = self.case / 'candidate-executed'
        program = f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n"
        for name in ('prepare.py', 'workspace_profiles.py', 'workspace_runtime.py'):
            (source / 'template/.devenv' / name).write_text(program)
        commit(source, 'Unreviewed candidate workspace program')
        git(source, 'tag', 'v1.3.0')
        self.project = self.case / 'candidate-project'
        release.create_output('generate', str(source), 'v1.0.0', 'sample', self.project)
        state = self.plan('v1.3.0')
        self.start(state)
        self.assertEqual((self.project / '.devenv/prepare.py').read_text(), program)
        self.assertFalse(sentinel.exists())
        self.assertEqual(check.inspect(state, ready=True)['phase'], 'updating')
        self.assertFalse(sentinel.exists())
        commit(self.project, 'Candidate project update')
        state['integration_commit'] = git(self.project, 'rev-parse', 'HEAD')
        git(self.project, 'switch', 'main')
        git(self.project, 'merge', '--ff-only', state['update_branch'])
        self.assertEqual(check.inspect(state, ready=True)['phase'], 'integrated')
        self.assertFalse(sentinel.exists())

        # Given an explicit data revision, the trusted validator must reject
        # that revision's malformed lock even after returning to a valid tree.
        git(self.project, 'switch', '-c', 'malformed-lock')
        (self.project / 'workspace.lock').write_text('version: 2\n')
        commit(self.project, 'Invalid inspected lock')
        bad_commit = git(self.project, 'rev-parse', 'HEAD')
        git(self.project, 'switch', 'main')
        with self.assertRaisesRegex(ValueError, 'lock version'):
            check.verify_profile_lock(self.project, state['base_commit'], bad_commit)
        self.assertFalse(sentinel.exists())

    def test_resume_refreshes_only_lock_using_saved_checker_and_basis(self):
        source = self.case / 'resume-source'
        git(self.case, 'clone', '--quiet', str(self.source), str(source))
        git(source, 'switch', '-c', 'candidate', 'v1.1.0')
        sentinel = self.case / 'unreviewed-resume-code'
        code = f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n"
        (source / 'template/.devenv/workspace_runtime.py').write_text(code)
        (source / 'template/Makefile').write_text(f"$(shell touch {sentinel})\n")
        commit(source, 'Candidate with unreviewed entry points')
        git(source, 'tag', 'v1.3.0')

        self.project = self.case / 'resume-project'
        release.create_output('generate', str(source), 'v1.0.0', 'sample', self.project)
        layer = self.case / 'shared-layer'
        layer.mkdir()
        git(layer, 'init', '-q', '-b', 'main')
        (layer / 'layer.yaml').write_text('version: 1\n')
        commit(layer, 'Initial layer')
        profile = self.project / 'workspace.yaml'
        data = yaml.safe_load(profile.read_text())
        data['layers'] = [{'id': 'team', 'source': str(layer), 'branch': 'main'}]
        profile.write_text(yaml.safe_dump(data))
        subprocess.run([sys.executable, '.devenv/prepare.py', 'update-team'], cwd=self.project,
                       check=True, capture_output=True)
        lock = self.project / 'workspace.lock'
        before = lock.read_bytes()
        commit(self.project, 'App team lock')
        (layer / 'marker').write_text('new lock')
        commit(layer, 'Next layer')
        expected = git(layer, 'rev-parse', 'HEAD')
        state = self.plan('v1.3.0')
        state_file = self.case / 'update.json'
        state_file.write_text(json.dumps(state))
        checker = self.case / 'trusted-check-update.py'
        shutil.copyfile(self.project / CHECK, checker)

        unreachable = layer.with_name('unreachable')
        layer.rename(unreachable)
        git(self.project, 'switch', '-c', state['update_branch'], state['base_commit'])
        result = subprocess.run([sys.executable, 'infra/template-update.py', '--ref', state['target_commit']],
                                cwd=self.project, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(layer), result.stderr)
        self.assertEqual(check.inspect(state)['metadata_state'], 'target')
        self.assertEqual(lock.read_bytes(), before)
        self.assertFalse(sentinel.exists())

        unreachable.rename(layer)
        pending = [sys.executable, str(checker), 'refresh-profile-lock', '--state', str(state_file)]
        result = subprocess.run(pending, cwd=self.project, check=True, capture_output=True, text=True)
        self.assertIn(expected, ' '.join(json.loads(result.stdout)['profile_lock_changes']))
        self.assertEqual(json.loads(lock.read_bytes())['layers']['team']['commit'], expected)
        self.assertEqual(git(self.project, 'rev-parse', 'HEAD'), state['base_commit'])
        self.assertFalse(sentinel.exists())
        self.assertEqual(check.inspect(state, ready=True)['phase'], 'updating')
        refusal = subprocess.run(pending, cwd=self.project, capture_output=True, text=True)
        self.assertNotEqual(refusal.returncode, 0)
        self.assertIn('Preserve the current lock', refusal.stderr)
        self.assertFalse(sentinel.exists())

    def test_legacy_mapping_guard_preserves_security_image_home_and_secret_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            legacy=Path(directory)/'legacy';legacy.mkdir();git(legacy,'init','-q','-b','main')
            (legacy/'docker-compose.yml').write_text('services:\n  old:\n    image: devenv/core:legacy\n    volumes: [old-home:/home/vscode]\n')
            (legacy/'.devcontainer').mkdir();(legacy/'.devcontainer/devcontainer.json').write_text('{"service":"old","securityMode":"engine","imageFamily":"debian"}')
            (legacy/'.agent-delivery').mkdir();(legacy/'.agent-delivery/telegram.env').write_text('TOKEN=synthetic-legacy-fixture\n')
            commit(legacy,'verified legacy basis');base=git(legacy,'rev-parse','HEAD')
            (legacy/'domain.txt').write_text('preserve domain');commit(legacy,'domain work')
            before=contents(legacy)
            result=check.legacy_basis(legacy,base)
            self.assertEqual(result['legacy_commit'],base);self.assertEqual(contents(legacy),before)
            self.assertFalse((legacy/'.copier-answers.yml').exists());self.assertFalse((legacy/'.devenv.json').exists())

    def test_unchanged_owned_symlink_and_gitlink_survive_review(self):
        (self.project / 'project').mkdir()
        link=self.project/'project/link';link.symlink_to('/nonexistent/foreign/target')
        module=self.project/'project/module';module.mkdir();git(module,'init','-q');(module/'file').write_text('one');commit(module,'module one');oid=git(module,'rev-parse','HEAD')
        git(self.project,'update-index','--add','--cacheinfo','160000',oid,'project/module');commit(self.project,'owned link and module')
        state=self.plan();self.start(state);self.assertEqual(check.inspect(state,ready=True)['metadata_state'],'target')
        link.unlink();link.symlink_to('/another/foreign/target')
        with self.assertRaisesRegex(ValueError,'project-owned'):check.inspect(state,ready=True)
        link.unlink();link.symlink_to('/nonexistent/foreign/target')
        (module/'file').write_text('two');commit(module,'module two')
        with self.assertRaisesRegex(ValueError,'submodule'):check.inspect(state,ready=True)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=self.root, prefix='case-')
        self.addCleanup(temporary.cleanup)
        self.case = Path(temporary.name)
        self.project = self.case / 'project'
        release.create_output('generate', str(self.source), 'v1.0.0', 'sample', self.project)
        self.assertEqual(git(self.project, 'rev-list', '--count', 'HEAD'), '1')

    def plan(self, ref='v1.1.0'):
        return check.plan(self.project, ref=ref)

    def start(self, state):
        git(self.project, 'switch', '-c', state['update_branch'], state['base_commit'])
        # Exactly the documented command, isolated umask as in release fixtures.
        result = subprocess.run([sys.executable, 'infra/template-update.py', '--ref', state['target_commit']],
                                cwd=self.project, text=True, capture_output=True, umask=0o022)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def integrate(self, state):
        check.inspect(state, ready=True)
        self.assertEqual(git(self.project, 'status', '--porcelain'), '')
        update_commit = git(self.project, 'rev-parse', 'HEAD')
        state['integration_commit'] = update_commit
        git(self.project, 'switch', state['target_branch'])
        git(self.project, 'merge', '--ff-only', state['update_branch'])
        git(self.project, 'merge-base', '--is-ancestor', update_commit, state['target_branch'])
        self.assertEqual(git(self.project, 'rev-parse', state['target_branch']), update_commit)
        self.assertEqual(check.inspect(state, ready=True)['phase'], 'integrated')
        git(self.project, 'branch', '-d', state['update_branch'])
        git(self.project, 'switch', state['original_branch'])
        return update_commit

    def assert_unchanged_failure(self, operation, pattern=None):
        before = contents(self.project)
        refs = git(self.project, 'show-ref')
        status = git(self.project, 'status', '--porcelain')
        head = git(self.project, 'rev-parse', 'HEAD')
        with self.assertRaisesRegex(ValueError, pattern or '.'):
            operation()
        self.assertEqual(contents(self.project), before)
        self.assertEqual(git(self.project, 'show-ref'), refs)
        self.assertEqual(git(self.project, 'status', '--porcelain'), status)
        self.assertEqual(git(self.project, 'rev-parse', 'HEAD'), head)

    def test_clean_update_preserves_customization_and_original_feature_branch(self):
        (self.project / 'infra/fixture/keep.txt').write_text('own customization\n')
        (self.project / 'openspec').mkdir()
        (self.project / 'openspec/spec.md').write_text('domain specification\n')
        (self.project / '.agent-delivery').mkdir()
        (self.project / '.agent-delivery/approval.json').write_text('{"local": true}\n')
        commit(self.project, 'Customize project and local approvals')
        git(self.project, 'branch', 'chore/template-update')
        git(self.project, 'switch', '-c', 'feature/work')
        (self.project / 'feature.txt').write_text('feature only\n')
        commit(self.project, 'Unrelated feature')
        feature_commit = git(self.project, 'rev-parse', 'HEAD')
        state = self.plan()
        self.assertEqual(state['original_branch'], 'feature/work')
        self.assertEqual(state['update_branch'], 'chore/template-update-1')
        self.assertEqual(state['source_commit'], self.source_a)
        self.assertEqual(state['target_commit'], self.source_b)
        self.start(state)
        self.assertFalse((self.project / 'feature.txt').exists())
        self.assertEqual(git(self.project, 'rev-parse', 'main'), state['base_commit'])
        self.assertEqual((self.project / 'infra/fixture/change.txt').read_text(), 'release B\n')
        self.assertEqual((self.project / 'infra/fixture/keep.txt').read_text(), 'own customization\n')
        self.assertFalse((self.project / 'infra/fixture/delete.txt').exists())
        self.assertEqual((self.project / 'openspec/spec.md').read_text(), 'domain specification\n')
        self.assertEqual((self.project / '.agent-delivery/approval.json').read_text(), '{"local": true}\n')
        check.inspect(state, ready=True)
        # A real project-owned check, not template-development test selection.
        result = subprocess.run([sys.executable, '-c',
            'from pathlib import Path; assert Path("infra/fixture/keep.txt").read_text() == "own customization\\n"'],
            cwd=self.project)
        self.assertEqual(result.returncode, 0)
        commit(self.project, 'chore(template): update to v1.1.0')
        self.integrate(state)
        self.assertEqual(git(self.project, 'symbolic-ref', '--short', 'HEAD'), 'feature/work')
        self.assertEqual(git(self.project, 'rev-parse', 'HEAD'), feature_commit)
        self.assertEqual(git(self.project, 'show', 'main:infra/fixture/change.txt'), 'release B')
        git(self.project, 'show-ref', '--verify', 'refs/heads/chore/template-update')

    def test_release_alias_on_same_commit_updates_and_resumes(self):
        source = self.case / 'alias-source'
        git(self.case, 'clone', '--quiet', str(self.source), str(source))
        git(source, 'tag', 'v1.1.1', self.source_b)
        path = self.project / '.copier-answers.yml'
        data = yaml.safe_load(path.read_text())
        data['_src_path'] = str(source)
        path.write_text(yaml.safe_dump(data))
        commit(self.project, 'Use isolated alias source')
        state = check.plan(self.project, ref='v1.1.1')
        self.assertEqual(state['target_ref'], 'v1.1.1')
        self.start(state)
        self.assertEqual(yaml.safe_load(path.read_text())['_commit'], 'v1.1.0')
        check.inspect(state, ready=True)
        # A fabricated tag or a tag on another commit cannot pass as an alias.
        for ref in ('v9.9.9', 'v1.0.0'):
            invalid = dict(data, _commit=ref, _source_commit=self.source_b)
            path.write_text(yaml.safe_dump(invalid))
            with self.assertRaises(ValueError):
                check.inspect(state, ready=True)
        path.write_text(yaml.safe_dump(dict(data, _commit='v1.1.0', _source_commit=self.source_b)))
        commit(self.project, 'chore(template): update through release alias')
        self.integrate(state)
        self.assertEqual(check.inspect(state, ready=True)['phase'], 'integrated')

    def test_cross_major_alias_blocks_integration_and_resume(self):
        # The fixture's v2.0.0 and annotated v1.1.0 identify the same commit.
        state = self.plan('v2.0.0')
        self.start(state)
        data = yaml.safe_load((self.project / '.copier-answers.yml').read_text())
        self.assertEqual(data['_commit'], 'v1.1.0')
        self.assertEqual(data['_source_commit'], state['target_commit'])
        for ready in (False, True):
            self.assert_unchanged_failure(lambda: check.inspect(state, ready=ready), 'major version boundary')
        self.assertEqual(git(self.project, 'rev-parse', 'main'), state['base_commit'])
        self.assertEqual(git(self.project, 'symbolic-ref', '--short', 'HEAD'), state['update_branch'])

    def test_submodule_survives_update_integration_and_resume(self):
        source = self.case / 'submodule'
        source.mkdir()
        (source / 'library.txt').write_text('project dependency\n')
        git(source, 'init', '-q')
        commit(source, 'Dependency fixture')
        git(self.project, '-c', 'protocol.file.allow=always', 'submodule',
            'add', str(source), 'vendor/library')
        commit(self.project, 'Add project submodule')
        dependency = git(self.project, 'rev-parse', 'HEAD:vendor/library')
        state = self.plan()
        self.start(state)
        check.inspect(state, ready=True)
        commit(self.project, 'chore(template): update with submodule')
        self.integrate(state)
        self.assertEqual(check.inspect(state, ready=True)['phase'], 'integrated')
        self.assertEqual(git(self.project, 'rev-parse', 'HEAD:vendor/library'), dependency)

    def test_default_selects_latest_stable_including_major(self):
        state = check.plan(self.project)
        self.assertEqual(state['target_ref'], 'v2.0.0')
        self.assertEqual(state['target_commit'], self.source_b)
        self.assertEqual(release.COPIER_VERSION, check.COPIER_VERSION)
        self.assert_unchanged_failure(lambda: self.plan('v1.2.0'), 'incompatible')
        for ref in ('HEAD', 'main', 'v1.9.0-rc1', 'v9.0.0'):
            self.assert_unchanged_failure(lambda: self.plan(ref))

    def test_dirty_tracked_staged_and_untracked_abort_without_changes(self):
        (self.project / 'infra/fixture/keep.txt').write_text('dirty\n')
        self.assert_unchanged_failure(self.plan, 'Dirty')
        git(self.project, 'add', 'infra/fixture/keep.txt')
        self.assert_unchanged_failure(self.plan, 'Dirty')
        commit(self.project, 'Record deliberate adjustment')
        (self.project / 'untracked.txt').write_text('do not overwrite\n')
        self.assert_unchanged_failure(self.plan, 'Dirty')

    def test_missing_invalid_and_unproven_metadata_abort(self):
        path = self.project / '.copier-answers.yml'
        path.unlink()
        commit(self.project, 'Legacy project without Copier basis')
        self.assert_unchanged_failure(self.plan, '[Mm]igration')
        for text in ('[]', 'bad: [', '_src_path: 17', yaml.safe_dump(dict(
                _src_path=str(self.source), _commit='v1.0.0',
                _source_commit='a' * 40, project_name='sample'))):
            path.write_text(text)
            commit(self.project, 'Fixture invalid basis')
            self.assert_unchanged_failure(self.plan)

    def test_unreachable_source_and_moved_basis_are_rejected(self):
        path = self.project / '.copier-answers.yml'
        data = yaml.safe_load(path.read_text())
        data['_src_path'] = str(self.case / 'nonexistent-source')
        path.write_text(yaml.safe_dump(data))
        commit(self.project, 'Unavailable origin')
        self.assert_unchanged_failure(self.plan)
        # A separate source proves a moved tag is rejected without changing shared fixtures.
        moved = self.case / 'moved-source'
        git(self.case, 'clone', '--quiet', str(self.source), str(moved))
        git(moved, 'tag', '-f', 'v1.0.0', self.source_b)
        data['_src_path'] = str(moved)
        path.write_text(yaml.safe_dump(data))
        commit(self.project, 'Moved source tag fixture')
        self.assert_unchanged_failure(self.plan, 'Base tag changed')

    def test_detached_foreign_operations_and_ambiguous_main_abort(self):
        git(self.project, 'switch', '--detach')
        self.assert_unchanged_failure(self.plan)
        git(self.project, 'switch', 'main')
        for name in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge',
                     'rebase-apply', 'sequencer', 'BISECT_START'):
            path = self.project / '.git' / name
            path.write_text(git(self.project, 'rev-parse', 'HEAD') + '\n')
            with self.subTest(operation=name):
                self.assert_unchanged_failure(self.plan, 'Git operation')
            path.unlink()
        git(self.project, 'branch', 'master')
        self.assert_unchanged_failure(self.plan, 'ambiguous')
        self.assertEqual(check.plan(self.project, target_branch='main', ref='v1.1.0')['target_branch'], 'main')
        git(self.project, 'update-ref', 'refs/remotes/origin/main', 'main')
        git(self.project, 'symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/main')
        self.assertEqual(self.plan()['target_branch'], 'main')
        self.assert_unchanged_failure(lambda: check.plan(self.project, target_branch='main~0', ref='v1.1.0'))

    def test_branch_namespace_collisions_choose_free_regular_branch(self):
        git(self.project, 'branch', 'chore/template-update/archive')
        state = self.plan()
        self.assertEqual(state['update_branch'], 'chore/template-update-1')
        git(self.project, 'switch', '-c', state['update_branch'], state['base_commit'])
        git(self.project, 'switch', 'main')
        git(self.project, 'branch', '-d', state['update_branch'])
        git(self.project, 'branch', '-d', 'chore/template-update/archive')
        git(self.project, 'branch', 'chore')
        state = self.plan()
        self.assertEqual(state['update_branch'], 'chore-template-update')
        git(self.project, 'switch', '-c', state['update_branch'], state['base_commit'])

    def test_conflict_resume_preserves_resolution_without_second_render(self):
        (self.project / 'infra/fixture/conflict.txt').write_text('local conflicting decision\n')
        commit(self.project, 'Local overlapping adjustment')
        state = self.plan()
        self.start(state)
        text = (self.project / 'infra/fixture/conflict.txt').read_text()
        self.assertIn('<<<<<<<', text)
        self.assertIn('local conflicting decision', text)
        self.assertIn('upstream B', text)
        self.assertTrue(check.inspect(state)['unmerged'])
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'conflicts')
        # Even a content-bound literal review can never waive an unmerged index.
        literal = dict(path='infra/fixture/conflict.txt',
                       sha256=hashlib.sha256(text.encode()).hexdigest(),
                       reason='Deliberate negative test; index conflict must remain blocked.')
        self.assert_unchanged_failure(
            lambda: check.inspect(dict(state, literal_marker_reviews=[literal]), ready=True), 'conflicts')
        self.assertEqual(git(self.project, 'rev-parse', 'main'), state['base_commit'])
        (self.project / 'infra/fixture/conflict.txt').write_text('reviewed local decision plus B\n')
        git(self.project, 'add', 'infra/fixture/conflict.txt')
        before = contents(self.project)
        with patch.object(check, 'plan', side_effect=AssertionError('No new update selection')):
            result = check.inspect(state, ready=True)
            self.assertEqual(result['metadata_state'], 'target')
            self.assertEqual(contents(self.project), before)
        commit(self.project, 'chore(template): resolve Copier conflict')
        self.integrate(state)
        self.assertEqual((self.project / 'infra/fixture/conflict.txt').read_text(), 'reviewed local decision plus B\n')

    def test_staged_markers_and_reject_files_block_even_without_unmerged_index(self):
        state = self.plan()
        self.start(state)
        path = self.project / 'infra/fixture/unresolved.txt'
        path.write_text('<<<<<<< ours\nold\n=======\nnew\n>>>>>>> theirs\n')
        git(self.project, 'add', 'infra/fixture/unresolved.txt')
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'conflicts')
        path.write_text('resolved\n')
        git(self.project, 'add', 'infra/fixture/unresolved.txt')
        reject = self.project / 'infra/fixture/leftover.rej'
        reject.write_text('rejected hunk\n')
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'conflicts')
        reject.write_text('<<<<<<< rejected\nold\n=======\nnew\n>>>>>>> patch\n')
        literal = dict(path='infra/fixture/leftover.rej',
                       sha256=hashlib.sha256(reject.read_bytes()).hexdigest(),
                       reason='Deliberate negative test; rejected patches cannot be exempted.')
        self.assert_unchanged_failure(
            lambda: check.inspect(dict(state, literal_marker_reviews=[literal]), ready=True), 'conflicts')
        reject.unlink()
        check.inspect(state, ready=True)
        (self.project / '.gitignore').write_text('*.rej\n')
        reject.write_text('ignored rejected hunk\n')
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'conflicts')

    def test_rst_underlines_preserve_unchanged_docs_and_allow_local_integration(self):
        text = 'Heading\n=======\nOrdinary project documentation.\n'
        (self.project / 'manual.rst').write_text(text)
        commit(self.project, 'Project RST documentation')
        state = self.plan()
        self.start(state)
        self.assertEqual(check.inspect(state)['suspicious_paths'], [])
        check.inspect(state, ready=True)
        # New or staged underlines also trigger git diff --check's generic
        # marker warning; that must not hide a real whitespace error.
        (self.project / 'new-manual.rst').write_text(text + 'trailing whitespace \n')
        git(self.project, 'add', 'new-manual.rst')
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'whitespace')
        (self.project / 'new-manual.rst').write_text(text)
        git(self.project, 'add', 'new-manual.rst')
        check.inspect(state, ready=True)
        commit(self.project, 'chore(template): update with RST documentation')
        self.integrate(state)
        self.assertEqual((self.project / 'manual.rst').read_text(), text)
        self.assertEqual((self.project / 'new-manual.rst').read_text(), text)

    def test_literal_marker_reviews_bind_path_hash_and_reason_without_hiding_whitespace(self):
        state = self.plan()
        self.start(state)
        path = self.project / 'marker-example.txt'
        text = '<<<<<<< ours\nold\n||||||| base\nbase\n=======\nnew\n>>>>>>> theirs\n'
        path.write_text(text)
        git(self.project, 'add', path.name)
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'conflicts')
        proof = dict(path=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                     reason='Reviewed teaching example; these are intentional literal markers.')
        state['literal_marker_reviews'] = [proof]
        self.assertEqual(check.inspect(state, ready=True)['literal_marker_reviews'], [path.name])
        # A different path, missing rationale or stale content cannot use the approval.
        for invalid in (dict(proof, path='other.txt'), dict(proof, reason=''),
                        dict(proof, sha256='0' * 64)):
            self.assert_unchanged_failure(
                lambda: check.inspect(dict(state, literal_marker_reviews=[invalid]), ready=True))
        path.write_text(text + 'changed after review\n')
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'conflicts')
        # Reviewing the worktree version must not approve different staged markers.
        state['literal_marker_reviews'] = [dict(proof, sha256=hashlib.sha256(path.read_bytes()).hexdigest())]
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'conflicts')
        path.write_text(text + 'trailing whitespace \n')
        git(self.project, 'add', path.name)
        state['literal_marker_reviews'] = [dict(proof, sha256=hashlib.sha256(path.read_bytes()).hexdigest())]
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'whitespace')
        path.write_text(text)
        git(self.project, 'add', path.name)
        state['literal_marker_reviews'] = [proof]
        check.inspect(state, ready=True)
        commit(self.project, 'chore(template): update with reviewed literal example')
        self.integrate(state)

    def test_staged_conflict_cannot_be_hidden_by_resolved_worktree_or_literal_review(self):
        state = self.plan()
        self.start(state)
        path = self.project / 'unresolved.txt'
        path.write_text('<<<<<<< ours\nold\n=======\nnew\n>>>>>>> theirs\n')
        git(self.project, 'add', path.name)
        path.write_text('resolved only in worktree\n')
        self.assertIn(path.name, check.inspect(state)['suspicious_paths'])
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'conflicts')
        git(self.project, 'add', path.name)
        check.inspect(state, ready=True)

    def test_integrated_resume_on_main_and_restored_feature_without_render_or_new_branch(self):
        for original in ('main', 'feature/original'):
            with self.subTest(original=original):
                # Each iteration needs an actual A -> B update.
                if original == 'main':
                    project_main = self.project
                else:
                    self.project = self.case / 'second-project'
                    release.create_output('generate', str(self.source), 'v1.0.0', 'sample', self.project)
                    self.assertEqual(git(self.project, 'rev-list', '--count', 'HEAD'), '1')
                    git(self.project, 'switch', '-c', original)
                    (self.project / 'feature.txt').write_text('feature content\n')
                    commit(self.project, 'Original feature work')
                state = self.plan()
                with patch.object(self, 'start', wraps=self.start) as render:
                    self.start(state)
                    check.inspect(state, ready=True)
                    commit(self.project, 'chore(template): update to B')
                    state['integration_commit'] = git(self.project, 'rev-parse', 'HEAD')
                    check.inspect(state, ready=True)
                    git(self.project, 'switch', 'main')
                    git(self.project, 'merge', '--ff-only', state['update_branch'])
                    before = contents(self.project)
                    refs = git(self.project, 'show-ref')
                    self.assertEqual(check.inspect(state)['phase'], 'integrated')
                    self.assertEqual(check.inspect(state, ready=True)['integration_commit'], state['integration_commit'])
                    self.assertEqual(contents(self.project), before)
                    self.assertEqual(git(self.project, 'show-ref'), refs)
                    if original != 'main':
                        tree = git(self.project, 'rev-parse', f'{original}^{{tree}}')
                        moved = git(self.project, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                                    'commit-tree', tree, '-p', state['original_commit'], '-m', 'Concurrent feature work')
                        git(self.project, 'update-ref', f'refs/heads/{original}', moved)
                        self.assert_unchanged_failure(lambda: check.inspect(state), 'Original branch changed')
                        git(self.project, 'update-ref', f'refs/heads/{original}', state['original_commit'])
                    git(self.project, 'branch', '-d', state['update_branch'])
                    git(self.project, 'switch', original)
                    self.assertEqual(check.inspect(state, ready=True)['phase'], 'integrated')
                    self.assertEqual(git(self.project, 'rev-parse', original),
                                     state['original_commit'] if original != 'main' else state['integration_commit'])
                    render.assert_called_once()
                # Exercise the public root adapter on the completed state too.
                state_path = self.case / 'integrated.json'
                state_path.write_text(json.dumps(state))
                for command in ('inspect', 'review'):
                    result = subprocess.run([sys.executable, str(REPO / CHECK), command,
                                             '--state', str(state_path)], text=True, capture_output=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout)['phase'], 'integrated')
        self.project = project_main

    def test_integrated_resume_rejects_unproven_dirty_or_advanced_target(self):
        state = self.plan()
        self.start(state)
        commit(self.project, 'chore(template): update to B')
        recorded = git(self.project, 'rev-parse', 'HEAD')
        git(self.project, 'switch', 'main')
        git(self.project, 'merge', '--ff-only', state['update_branch'])
        self.assert_unchanged_failure(lambda: check.inspect(state), 'Main branch changed')
        state['integration_commit'] = recorded
        self.assert_unchanged_failure(lambda: check.inspect(dict(state, integration_commit='0' * 40)),
                                      'Main branch changed')
        (self.project / 'untracked.txt').write_text('new unrelated work\n')
        self.assert_unchanged_failure(lambda: check.inspect(state), 'clean worktree')
        (self.project / 'untracked.txt').unlink()
        # A repointed update branch must not be interpreted as the reviewed update.
        git(self.project, 'update-ref', f"refs/heads/{state['update_branch']}", state['base_commit'])
        self.assert_unchanged_failure(lambda: check.inspect(state), 'Update branch does not match')
        git(self.project, 'update-ref', f"refs/heads/{state['update_branch']}", recorded)
        (self.project / 'later.txt').write_text('later unchecked work\n')
        commit(self.project, 'Unreviewed commit after integration')
        self.assert_unchanged_failure(lambda: check.inspect(state), 'Main branch changed')

    def test_failed_project_check_resume_and_moved_main_preserve_update(self):
        state = self.plan()
        self.start(state)
        result = subprocess.run([sys.executable, '-c',
            'from pathlib import Path; assert Path("infra/fixture/change.txt").read_text() == "reviewed B\\n"'],
            cwd=self.project, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)  # This deliberately failing project check blocks integration.
        self.assertEqual(git(self.project, 'rev-parse', 'main'), state['base_commit'])
        (self.project / 'infra/fixture/change.txt').write_text('reviewed B\n')
        before = contents(self.project)
        check.inspect(state, ready=True)  # Resume, no second Copier invocation.
        self.assertEqual(contents(self.project), before)
        result = subprocess.run([sys.executable, '-c',
            'from pathlib import Path; assert Path("infra/fixture/change.txt").read_text() == "reviewed B\\n"'],
            cwd=self.project)
        self.assertEqual(result.returncode, 0)
        commit(self.project, 'chore(template): reviewed B after check failure')
        check.inspect(state, ready=True)  # Also resumes after update commit.
        # A concurrent main update can be simulated without switching/overwriting the current tree.
        tree = git(self.project, 'rev-parse', 'main^{tree}')
        advanced = git(self.project, 'commit-tree', tree, '-p', state['base_commit'], '-m', 'Concurrent main')
        git(self.project, 'update-ref', 'refs/heads/main', advanced, state['base_commit'])
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'Main branch changed')
        self.assertEqual(git(self.project, 'symbolic-ref', '--short', 'HEAD'), state['update_branch'])

    def test_resume_rejects_wrong_branch_state_and_incomplete_render(self):
        state = self.plan()
        self.assert_unchanged_failure(lambda: check.inspect(state), 'update branch')
        git(self.project, 'switch', '-c', state['update_branch'], state['base_commit'])
        self.assertEqual(check.inspect(state)['metadata_state'], 'base')
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'Target metadata is missing')
        invalid = dict(state, source_commit='a' * 40)
        self.assert_unchanged_failure(lambda: check.inspect(invalid), 'Baseline')

    def test_already_current_and_downgrade_leave_project_unchanged(self):
        state = self.plan()
        self.start(state)
        commit(self.project, 'chore(template): update to B')
        self.integrate(state)
        before = contents(self.project)
        refs = git(self.project, 'show-ref')
        self.assertTrue(self.plan()['already_current'])
        self.assertEqual(contents(self.project), before)
        self.assertEqual(git(self.project, 'show-ref'), refs)
        self.assert_unchanged_failure(lambda: self.plan('v1.0.0'), 'Downgrade')

    def test_root_adapter_and_delivered_cli_use_same_checks_from_unrelated_cwd(self):
        outputs = []
        for script in (REPO / CHECK, self.project / CHECK):
            result = subprocess.run([sys.executable, str(script), 'plan',
                                     '--project', str(self.project), '--ref', 'v1.1.0'],
                                    cwd=self.case, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            outputs.append(json.loads(result.stdout))
        self.assertEqual(outputs[0], outputs[1])
        state = self.case / 'update.json'
        state.write_text(json.dumps(outputs[0]))
        self.start(outputs[0])
        for command in ('inspect', 'review'):
            result = subprocess.run([sys.executable, str(REPO / CHECK), command, '--state', str(state)],
                                    cwd=self.case, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['metadata_state'], 'target')

    def test_update_preserves_existing_copier_answers(self):
        state = self.plan()
        self.start(state)
        path = self.project / '.copier-answers.yml'
        original = yaml.safe_load(path.read_text())
        path.write_text(yaml.safe_dump(dict(original, new_answer='new default')))
        check.inspect(state, ready=True)
        for key, changed in (('variant', 'alpine'), ('profile_source', '/tmp/other-profile'),
                             ('profile_manifest', 'other.yaml')):
            with self.subTest(key=key):
                path.write_text(yaml.safe_dump({**original, key: changed}))
                for ready in (False, True):
                    self.assert_unchanged_failure(
                        lambda: check.inspect(state, ready=ready), f'Copier answer {key!r}')
        path.write_text(yaml.safe_dump(dict(original, variant='alpine')))
        git(self.project, 'add', path.name)
        path.write_text(yaml.safe_dump(original))
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'variant')
        git(self.project, 'add', path.name)
        del original['profile_manifest']
        path.write_text(yaml.safe_dump(original))
        self.assert_unchanged_failure(lambda: check.inspect(state, ready=True), 'profile_manifest')

    def test_wrong_tool_version_stops_before_changes(self):
        with patch.object(check, 'version', return_value='10.0.0'):
            self.assert_unchanged_failure(self.plan, 'Exactly Copier')

    def test_explicit_legacy_migration_then_update_retains_domain_and_approvals(self):
        # Old Git-merge style source: one independently versioned old template tree.
        legacy_source = self.case / 'legacy-source'
        legacy_source.mkdir()
        (legacy_source / 'infra/fixture').mkdir(parents=True)
        for name in ('keep.txt', 'change.txt', 'conflict.txt'):
            (legacy_source / 'infra/fixture' / name).write_text('base\n')
        git(legacy_source, 'init', '-q', '-b', 'main')
        commit(legacy_source, 'Verifiable legacy template base')
        legacy_commit = git(legacy_source, 'rev-parse', 'HEAD')
        legacy = self.case / 'legacy-project'
        git(self.case, 'clone', '--quiet', str(legacy_source), str(legacy))
        (legacy / 'infra/fixture/keep.txt').write_text('legacy own customization\n')
        (legacy / 'openspec').mkdir()
        (legacy / 'openspec/domain.md').write_text('irreplaceable domain data\n')
        (legacy / '.agent-delivery').mkdir()
        (legacy / '.agent-delivery/approval.json').write_text('{"approved": true}\n')
        commit(legacy, 'Legacy domain work and local approval')
        base = git(legacy, 'rev-parse', 'HEAD')
        before = contents(legacy)
        with self.assertRaisesRegex(ValueError, '[Mm]igration'):
            check.plan(legacy)
        self.assertEqual(contents(legacy), before)
        # Actual old tree export and ancestry evidence, not guessed metadata.
        git(legacy, 'merge-base', '--is-ancestor', legacy_commit, base)
        proof = check.legacy_basis(legacy, legacy_commit)
        self.assertEqual(proof['legacy_commit'], legacy_commit)
        self.assertEqual(proof['project_commit'], base)
        archive = self.case / 'old.tar'
        git(legacy_source, 'archive', '--output', str(archive), legacy_commit)
        old_tree = self.case / 'old-tree'
        with tarfile.open(archive) as tar:
            tar.extractall(old_tree, filter='data')
        self.assertEqual((old_tree / 'infra/fixture/keep.txt').read_text(), 'base\n')
        # Render new base with existing release functions, then pathwise transfer.
        rendered = self.case / 'rendered-base'
        release.create_output('generate', str(self.source), 'v1.0.0', 'sample', rendered)
        self.assertEqual(yaml.safe_load((rendered / '.copier-answers.yml').read_text())['_source_commit'], self.source_a)
        git(legacy, 'switch', '-c', 'chore/template-migration', base)
        for name, (data, mode) in contents(rendered).items():
            target = legacy / name
            old = old_tree / name
            if target.exists() and (not old.exists() or target.read_bytes() != old.read_bytes()):
                continue  # Explicit fixture mapping: project-owned local deviations preserved.
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            target.chmod(mode)
        # Metadatas are taken byte-for-byte from genuine generation.
        self.assertEqual((legacy / '.copier-answers.yml').read_bytes(), (rendered / '.copier-answers.yml').read_bytes())
        self.assertEqual((legacy / 'infra/fixture/keep.txt').read_text(), 'legacy own customization\n')
        commit(legacy, 'chore(template): establish rendered Copier basis with project deviations')
        # Required trial update on an isolated clone, before integrating migration.
        trial = self.case / 'migration-trial'
        git(self.case, 'clone', '--quiet', '--branch', 'chore/template-migration', str(legacy), str(trial))
        git(trial, 'branch', 'main')
        git(trial, 'symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/main')
        state = check.plan(trial, target_branch='main', ref='v1.1.0')
        previous = self.project
        self.project = trial
        try:
            self.start(state)
            check.inspect(state, ready=True)
            self.assertEqual((trial / 'infra/fixture/keep.txt').read_text(), 'legacy own customization\n')
            self.assertEqual((trial / 'infra/fixture/change.txt').read_text(), 'release B\n')
            self.assertEqual((trial / 'openspec/domain.md').read_text(), 'irreplaceable domain data\n')
            self.assertEqual((trial / '.agent-delivery/approval.json').read_text(), '{"approved": true}\n')
        finally:
            self.project = previous
        self.assertEqual(git(legacy, 'rev-parse', 'main'), base)
        git(legacy, 'switch', 'main')
        git(legacy, 'merge', '--ff-only', 'chore/template-migration')
        self.assertEqual(git(legacy, 'status', '--porcelain'), '')
        self.assertEqual((legacy / 'openspec/domain.md').read_text(), 'irreplaceable domain data\n')

    def test_unproven_legacy_origin_cannot_start_migration_or_invent_metadata(self):
        # No authoritative old source or integrated commit: stop at provenance check.
        answers_path = self.project / '.copier-answers.yml'
        answers_path.unlink()
        commit(self.project, 'Legacy with unknown origin')
        self.assert_unchanged_failure(self.plan, '[Mm]igration')
        for unproven in (None, 'HEAD', 'f' * 40):
            self.assert_unchanged_failure(lambda: check.legacy_basis(self.project, unproven))
        self.assertFalse(answers_path.exists())
        self.assertEqual(git(self.project, 'branch', '--format=%(refname:short)'), 'main')

    def install_migration_release(self, source, ref, tag):
        archive_path = self.case / f'{ref}.tar'
        git(REPO, 'archive', '--output', str(archive_path), ref, 'copier.yml', 'template')
        with tarfile.open(archive_path) as archive:
            archive.extractall(source, filter='data')
        commit(source, f'Runtime fixture from {ref}')
        git(source, 'tag', tag)

    def test_migrate_v1_project_on_update_branch(self):
        source = self.case / 'v1-to-v2'
        source.mkdir()
        git(source, 'init', '-q', '-b', 'main')
        self.install_migration_release(source, 'v0.1.2', 'v0.1.2')
        output = self.case / 'migrating-project'
        release.create_output('generate', str(source), 'v0.1.2', 'migration-test', output)
        git(output, 'init', '-q', '-b', 'main')
        compose_path = output / 'compose.yaml'
        document = yaml.safe_load(compose_path.read_text())
        document['services']['dev']['volumes'].append('./data:/data')
        compose_path.write_text(yaml.safe_dump(document))
        (output / 'project/packages.txt').write_text('jq\n')
        (output / 'project.mk').write_text('custom-check:\n\t@echo preserved-target\n')
        dockerfile_path = output / 'Dockerfile'
        dockerfile = (REPO / 'template/Dockerfile.jinja').read_text()
        dockerfile = dockerfile.replace(
            'USER dev', 'RUN apt-get update && apt-get install -y jq\n'
            'COPY --chmod=0755 project/user.sh /usr/local/bin/devenv-home\nUSER dev')
        dockerfile_path.write_text(dockerfile)
        skill = output / '.agents/skills/my-skill/SKILL.md'
        skill.parent.mkdir()
        skill.write_text('project skill\n')
        dotfile = output / 'project/user.sh'
        dotfile.write_text('#!/bin/sh\ntrue\n')
        secret = output / 'secrets.env'
        secret.write_text('EXAMPLE=do-not-copy\n')
        commit(output, 'Old project with mount, packages, skills and dotfiles')
        original = git(output, 'rev-parse', 'HEAD')

        shutil.rmtree(source / 'template')
        self.install_migration_release(source, 'v1.0.4', 'v1.0.0')
        git(source, 'tag', 'v2.0.0-rc.1')
        state = check.plan(output)
        self.assertEqual((state['source_interface'], state['target_interface']), (1, 2))
        self.assertEqual(state['target_ref'], 'v1.0.0')
        git(output, 'switch', '-c', state['update_branch'], state['base_commit'])
        updater = REPO / 'template/infra/template-update.py'
        result = subprocess.run([sys.executable, str(updater), '--ref', state['target_commit']],
                                cwd=output, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(git(output, 'rev-parse', 'main'), original)
        with self.assertRaisesRegex(ValueError, 'compose.yaml'):
            check.inspect(state, ready=True)

        # The Dockerfile already uses the new contract. Migrate Compose only.
        new = self.case / 'new-base'
        release.create_output('generate', str(source), 'v1.0.0', 'migration-test', new)
        current = yaml.safe_load((new / 'compose.yaml').read_text())
        current['services']['dev']['volumes'] = ['./data:/data']
        compose_path.write_text(yaml.safe_dump(current))
        dockerfile_path.unlink()
        with self.assertRaisesRegex(ValueError, 'Dockerfile is missing'):
            check.inspect(state, ready=True)
        dockerfile_path.write_text(dockerfile)
        check.inspect(state, ready=True)
        self.assertEqual(subprocess.check_output(['make', '-s', 'custom-check'],
                                                cwd=output, text=True), 'preserved-target\n')
        self.assertEqual(skill.read_text(), 'project skill\n')
        self.assertEqual(secret.read_text(), 'EXAMPLE=do-not-copy\n')
        self.assertEqual(dotfile.read_text(), '#!/bin/sh\ntrue\n')
        self.assertEqual(current['services']['dev']['volumes'], ['./data:/data'])
        self.assertEqual(git(output, 'diff', original, '--', 'Dockerfile'), '')
        commit(output, 'Migrate to Compose and Dockerfile contract')
        state['integration_commit'] = git(output, 'rev-parse', 'HEAD')
        git(output, 'switch', 'main')
        git(output, 'merge', '--ff-only', state['update_branch'])
        self.assertEqual(check.inspect(state, ready=True)['phase'], 'integrated')
        self.assertTrue(check.plan(output)['already_current'])

    def test_migrate_v1_custom_variant_to_supported_base(self):
        source = self.case / 'v1-custom-to-v2'
        source.mkdir()
        git(source, 'init', '-q', '-b', 'main')
        self.install_migration_release(source, 'v0.1.2', 'v0.1.2')
        project = self.case / 'custom'
        old_choices = {'project_name': 'migration-custom', 'variant': 'custom',
                       'custom_image': 'fixture.invalid/custom:dev', 'custom_build': True,
                       'custom_user': '1200:1300', 'container_home': '/srv/legacy-home',
                       'container_shell': '/bin/sh', 'container_command': ['sleep', '3600']}
        run_copy(str(source), project, vcs_ref='v0.1.2', data=old_choices,
                 defaults=True, quiet=True, settings=Settings())
        dockerfile = project / 'Dockerfile'
        recipe = 'COPY project/setup.sh /usr/local/bin/legacy-setup\n'
        with dockerfile.open('a') as build:
            build.write(recipe)
        (project / 'project/setup.sh').write_text('#!/bin/sh\nexit 0\n')
        git(project, 'init', '-q', '-b', 'main')
        commit(project, 'Original custom runtime')

        shutil.rmtree(source / 'template')
        self.install_migration_release(source, 'v1.0.4', 'v1.0.4')
        state = check.plan(project, ref='v1.0.4')
        git(project, 'switch', '-c', state['update_branch'], state['base_commit'])
        self.assertEqual(check.inspect(state)['metadata_state'], 'base')
        updater = REPO / 'template/infra/template-update.py'
        result = subprocess.run([sys.executable, str(updater), '--ref', state['target_commit']],
                                cwd=project, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        answers_path = project / '.copier-answers.yml'
        target_answers = yaml.safe_load(answers_path.read_text())
        self.assertEqual(target_answers['variant'], 'debian')
        self.assertEqual(check.inspect(state)['metadata_state'], 'target')
        with self.assertRaisesRegex(ValueError, 'compose.yaml'):
            check.inspect(state, ready=True)
        answers_path.write_text(yaml.safe_dump(dict(target_answers, variant='custom')))
        with self.assertRaisesRegex(ValueError, "answer 'variant'"):
            check.inspect(state, ready=True)
        answers_path.write_text(yaml.safe_dump(target_answers))

        fixture = self.case / 'target-comparison'
        release.create_output('generate', str(source), 'v1.0.4', old_choices['project_name'], fixture)
        compose_path = project / 'compose.yaml'
        old_compose = yaml.safe_load(compose_path.read_text())
        migrated = yaml.safe_load((fixture / 'compose.yaml').read_text())
        old_dev = old_compose['services']['dev']
        dev = migrated['services']['dev']
        for field in ('image', 'user', 'command'):
            dev[field] = old_dev[field]
        dev['environment'].update(HOME=old_dev['environment']['HOME'],
                                  SHELL=old_choices['container_shell'])
        dev['volumes'] = old_dev['volumes'][:1]
        compose_path.write_text(yaml.safe_dump(migrated))
        dockerfile.write_text('FROM base\n' + recipe + 'USER dev\n')
        check.inspect(state, ready=True)
        commit(project, 'Migrate explicit custom workspace settings')
        state['integration_commit'] = git(project, 'rev-parse', 'HEAD')
        git(project, 'switch', 'main')
        git(project, 'merge', '--ff-only', state['update_branch'])
        self.assertEqual(check.inspect(state, ready=True)['phase'], 'integrated')
        self.assertEqual(yaml.safe_load(compose_path.read_text())['services']['dev'], dev)
        self.assertIn(recipe, dockerfile.read_text())


if __name__ == '__main__':
    unittest.main()

"""Exercise the delivered review scope and adoption workflow with real Git and Copier."""

import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

from .test_copier_releases import REPO, commit, contents, git, release
from .test_template_update import CHECK, check


PACKAGE = Path('.agents/skills/project-review')
SCRIPT = PACKAGE / 'scripts/review-scope.py'
MIXED = Path('infra/mixed.txt')
MOVED = Path('infra/moved.txt')
RENAMED = Path('infra/renamed.txt')
RENAMED_DESTINATION = Path('infra/renamed-destination.txt')
EDITED_MOVE = Path('infra/format-old.txt')
EDITED_MOVE_DESTINATION = Path('infra/format-new.txt')
SHORT_MOVE = Path('infra/timeout-old.txt')
SHORT_MOVE_DESTINATION = Path('infra/timeout-new.txt')
ONE_LINE_MOVE = Path('infra/one-line-old.txt')
ONE_LINE_MOVE_DESTINATION = Path('infra/one-line-new.txt')
AMBIGUOUS_SHORT_MOVE = Path('infra/short-old.txt')
AMBIGUOUS_SHORT_DESTINATIONS = (Path('infra/short-new-a.txt'), Path('infra/short-new-b.txt'))
AMBIGUOUS_MOVE = Path('infra/similar-old.txt')
AMBIGUOUS_MOVE_DESTINATION = Path('infra/similar-new-a.txt')
RETIRED_DEFAULT = Path('project/example.mk')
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
        (tree / MOVED).write_text('one\nsetting\nneighbor\ntwo\nthree\nfour\nfive\nsix\nseven\n')
        (tree / RENAMED).write_text('header\nsetting=default\nneighbor=default\n')
        (tree / EDITED_MOVE).write_text('old format header\n' + ''.join(
            f'format field {number:02}\n' for number in range(2, 26)) + 'format setting: default\n')
        (tree / SHORT_MOVE).write_text('version=1\ntimeout=default\n')
        (tree / ONE_LINE_MOVE).write_text('cache-mode=auto\n')
        (tree / AMBIGUOUS_SHORT_MOVE).write_text('build=1\ntarget-directory=default\n')
        (tree / AMBIGUOUS_MOVE).write_text('old settings header\n' + ''.join(
            f'similar settings field {number:02}\n' for number in range(2, 12)) + 'ambiguous setting: default\n')
        for name in ('infra/duplicate-a.txt', 'infra/duplicate-b.txt'):
            (tree / name).write_text('duplicate template default\n')
        (tree / RETIRED_DEFAULT).parent.mkdir(exist_ok=True)
        (tree / RETIRED_DEFAULT).write_text('value := from-template\n')
        (tree / 'infra/deleted.txt').write_text('first\nsecond\n')
        (tree / 'infra/variant.txt.jinja').write_text('{{ project_name }}:{{ variant }}\n')
        git(cls.source, 'init', '-q', '-b', 'main')
        commit(cls.source, 'Release A')
        git(cls.source, 'tag', '-a', 'v1.0.0', '-m', 'Release A')
        (tree / MIXED).write_text('heading\nrelease B\nsetting=default\ntrailer\n')
        (tree / MOVED).write_text('two\nthree\nfour\nfive\nsix\nseven\none\nsetting\nneighbor\n')
        (tree / RENAMED).rename(tree / RENAMED_DESTINATION)
        (tree / EDITED_MOVE).rename(tree / EDITED_MOVE_DESTINATION)
        moved_file = tree / EDITED_MOVE_DESTINATION
        moved_file.write_text(moved_file.read_text().replace('old format header\n', 'new format header\nadded note\n'))
        (tree / SHORT_MOVE).unlink()
        (tree / SHORT_MOVE_DESTINATION).write_text('version=2\ntimeout=default\n')
        (tree / ONE_LINE_MOVE).unlink()
        (tree / ONE_LINE_MOVE_DESTINATION).write_text('cache-mode=fast\n')
        (tree / AMBIGUOUS_SHORT_MOVE).unlink()
        for build, name in enumerate(AMBIGUOUS_SHORT_DESTINATIONS, 2):
            (tree / name).write_text(f'build={build}\ntarget-directory=default\n')
        old_ambiguous = (tree / AMBIGUOUS_MOVE).read_text()
        (tree / AMBIGUOUS_MOVE).unlink()
        for name in (AMBIGUOUS_MOVE_DESTINATION, Path('infra/similar-new-b.txt')):
            (tree / name).write_text(old_ambiguous.replace('old settings header', f'new header for {name}'))
        for suffix in ('a', 'b'):
            (tree / f'infra/duplicate-{suffix}.txt').rename(tree / f'infra/new-duplicate-{suffix}.txt')
        (tree / RETIRED_DEFAULT).unlink()
        with (tree / 'compose.yaml.jinja').open('a') as stream:
            stream.write('# Later release default\n')
        (tree / PACKAGE / 'SKILL.md').write_text((tree / PACKAGE / 'SKILL.md').read_text() + '\nRelease B.\n')
        commit(cls.source, 'Release B')
        git(cls.source, 'tag', 'v1.1.0')
        (tree / 'infra/release-c.txt').write_text('New managed file\n')
        commit(cls.source, 'Release C')
        git(cls.source, 'tag', 'v1.2.0')
        cls.installation = cls.root / 'trusted-tools'
        cls.installation.mkdir()
        cls.extract_tools(cls.source, 'v1.2.0', git(cls.source, 'rev-parse', 'HEAD'), cls.installation)

    @staticmethod
    def extract_tools(source, tag, trusted_commit, destination):
        if git(source, 'rev-parse', '--verify', f'refs/tags/{tag}^{{commit}}') != trusted_commit:
            raise ValueError('The fixture release must match the independently selected commit.')
        paths = (PACKAGE, CHECK, Path('.devenv/workspace_profiles.py'))
        archive = subprocess.check_output(['git', '--no-replace-objects', 'archive', trusted_commit, *[str(Path('template') / path)
                                          for path in paths]], cwd=source)
        with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
            bundle.extractall(destination, filter='data')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=self.root, prefix='case-')
        self.addCleanup(temporary.cleanup)
        self.case = Path(temporary.name)
        self.project = self.case / 'project'

    def generate(self, ref='v1.0.0', *, source=None, variant='debian', profile=None):
        release.create_output('generate', str(source or self.source), ref, 'review-test', self.project,
                              variant=variant, profile=profile)

    def run_scope(self, command, *args):
        process = subprocess.run([sys.executable, '-I', '-B', str(self.installation / 'template' / SCRIPT),
                                  command, *map(str, args)],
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
    def test_isolated_tools_ignore_project_python_in_worktree_and_commits(self):
        self.generate()
        sentinel = self.case / 'untrusted-code-ran'
        paths = (CHECK, Path('.devenv/workspace_profiles.py'), PACKAGE / 'scripts/project_patch.py',
                 PACKAGE / 'scripts/project_tree.py')
        for path in paths:
            (self.project / path).write_text(f'from pathlib import Path\nPath({str(sentinel)!r}).touch()\n')
        commit(self.project, 'Poison project helper and dependencies')
        for path in paths:
            with (self.project / path).open('a') as program:
                program.write('raise RuntimeError("Untrusted worktree code")\n')
        report = self.scope()
        self.assertEqual(report['status'], 'ready', report)
        self.assertEqual({item['path'] for item in report['scope']}, {path.as_posix() for path in paths})
        direct = subprocess.run([sys.executable, '-I', '-B', str(self.project / SCRIPT), 'prepare',
                                 '--project', str(self.project)], cwd=self.project, capture_output=True, text=True,
                                env={**os.environ, 'PYTHONPATH': str(self.project / PACKAGE / 'scripts')})
        self.assertEqual(json.loads(direct.stdout)['status'], 'blocked', direct.stderr)
        self.assertFalse(sentinel.exists())

    def test_shallow_commit_does_not_pass_for_a_project_root_commit(self):
        self.generate()
        parent = git(self.project, 'rev-parse', 'HEAD')
        (self.project / 'app.py').write_text('application change\n')
        commit(self.project, 'A non-root target')
        cloned = self.case / 'shallow'
        git(self.case, 'clone', '--depth=1', self.project.as_uri(), str(cloned))
        self.project = cloned
        report = self.scope('--commit', 'HEAD')
        self.assertEqual(report['status'], 'blocked', report)
        self.assertIn(f'first parent {parent}', report['reason'])

    def test_shallow_history_reports_only_unresolved_retained_paths(self):
        self.generate()
        self.updated('v1.1.0')
        (self.project / 'app.py').write_text('local application\n')
        commit(self.project, 'Upgrade while retaining retired default')
        cloned = self.case / 'shallow'
        git(self.case, 'clone', '--depth=1', self.project.as_uri(), str(cloned))
        self.project = cloned
        git(cloned, 'branch', 'review-base')
        report = self.scope()
        self.assertEqual([item['path'] for item in report['scope']], ['app.py'], report)
        self.assertEqual(set(report['gaps']), {'compose.yaml', RETIRED_DEFAULT.as_posix()}, report)
        self.assertIn('Shallow project history', report['gaps'][RETIRED_DEFAULT.as_posix()])

        (cloned / RETIRED_DEFAULT).write_text('unresolved change\n')
        (cloned / 'project/local.mk').write_text('verified addition after the boundary\n')
        commit(cloned, 'Change a retained path and add a local file')
        report = self.scope('--branch', 'review-base')
        self.assertEqual([item['path'] for item in report['scope']], ['project/local.mk'], report)
        self.assertEqual(set(report['gaps']), {RETIRED_DEFAULT.as_posix()}, report)

    def test_worktree_line_endings_use_git_attributes(self):
        self.generate()
        assets = ('automatic.txt', 'explicit.txt', 'literal.txt', 'existing-crlf.txt')
        for name in assets:
            (self.project / name).write_bytes(b'baseline\r\n' if name == 'existing-crlf.txt' else b'baseline\n')
        (self.project / '.gitattributes').write_text('explicit.txt text eol=crlf filter=unconfigured\n'
                                                    'literal.txt -text\n')
        commit(self.project, 'Prepare tracked files')
        git(self.project, 'config', 'core.autocrlf', 'true')
        for name in ('.copier-answers.yml', *assets):
            path = self.project / name
            data = path.read_bytes().replace(b'\r\n', b'\n')
            path.write_bytes(data.replace(b'\n', b'\r\n'))
        report = self.scope('--branch', 'main')
        self.assertEqual([item['path'] for item in report['scope']], ['literal.txt'], report)
        (self.project / 'explicit.txt').write_bytes(b'changed\r\n')
        report = self.scope('--branch', 'main')
        patch = Path(report['patch']).read_bytes()
        self.assertIn(b'+ 1 changed\n', patch)
        (self.project / '.copier-answers.yml').write_bytes(
            (self.project / '.copier-answers.yml').read_bytes().replace(b'\r\n', b'\n'))
        git(self.project, 'config', 'core.autocrlf', 'false')
        (self.project / 'explicit.txt').write_bytes(b'baseline\r\n')
        report = self.scope('--branch', 'main')
        self.assertEqual([item['path'] for item in report['scope']], ['automatic.txt', 'literal.txt'], report)

    def test_worktree_clean_conversion_handles_ident_and_working_tree_encoding(self):
        self.generate()
        (self.project / '.gitattributes').write_text(
            'ident.txt ident\nencoded.txt working-tree-encoding=UTF-16LE text eol=crlf\n')
        ident = self.project / 'ident.txt'
        encoded = self.project / 'encoded.txt'
        ident.write_bytes(b'$Id$\noriginal\n')
        encoded.write_bytes('café\r\n'.encode('utf-16le'))
        commit(self.project, 'Track files with built-in clean attributes')
        ident.unlink()
        encoded.unlink()
        git(self.project, 'checkout-index', '-f', '--', ident.name, encoded.name)
        self.assertIn(b'$Id: ', ident.read_bytes())
        self.assertNotIn(b'\r\n', ident.read_bytes())
        report = self.scope('--branch', 'main')
        self.assertEqual(report['status'], 'empty', report)
        ident.write_bytes(ident.read_bytes().replace(b'original', b'changed'))
        encoded.write_bytes('thé\r\n'.encode('utf-16le'))
        report = self.scope('--branch', 'main')
        self.assertEqual(report['scope'], [
            dict(path=encoded.name, operation='modify', old=[[1, 1]], new=[[1, 1]], metadata=False),
            dict(path=ident.name, operation='modify', old=[[2, 2]], new=[[2, 2]], metadata=False),
        ], report)
        patch = Path(report['patch']).read_text()
        self.assertIn('+ 1 thé\n', patch)
        self.assertNotIn('$Id:', patch)
        encoded.write_bytes(b'\xff')
        report = self.scope('--branch', 'main')
        self.assertEqual(list(report['gaps']), [encoded.name], report)
        self.assertEqual([item['path'] for item in report['scope']], [ident.name], report)

    def test_rendered_defaults_are_cleaned_for_capture_and_release_corroboration(self):
        source = self.case / 'source'
        git(self.case, 'clone', '-q', str(self.source), str(source))
        git(source, 'switch', '--detach', 'v1.0.0')
        template = source / 'template'
        (template / '.gitattributes').write_text(
            'infra/identity.txt ident\ninfra/encoded.txt working-tree-encoding=UTF-16LE text eol=crlf\n')
        ident = Path('infra/identity.txt')
        encoded = Path('infra/encoded.txt')
        (template / ident).write_text('$Id$\noriginal\n')
        (template / encoded).write_bytes('café\r\n'.encode('utf-16le'))
        commit(source, 'Add generated files with built-in clean attributes')
        git(source, 'tag', 'v1.0.1')
        (template / encoded).write_bytes('thé\r\n'.encode('utf-16le'))
        commit(source, 'Change only the normalized contents of a generated file')
        git(source, 'tag', 'v1.0.2')
        self.generate('v1.0.1', source=source)
        self.assertIn(b'$Id: ', (self.project / ident).read_bytes())
        self.assertIn(b'\r\0\n\0', (self.project / encoded).read_bytes())
        self.assertEqual(self.scope()['status'], 'empty')
        project_ident = self.project / ident
        pristine = project_ident.read_bytes()
        project_ident.write_bytes(pristine.replace(b'original', b'changed'))
        report = self.scope()
        self.assertEqual(report['scope'], [
            dict(path=ident.as_posix(), operation='modify', old=[[2, 2]], new=[[2, 2]], metadata=False),
        ], report)
        project_ident.write_bytes(pristine)

        updated = self.case / 'generated-next-release'
        release.create_output('generate', str(source), 'v1.0.2', 'review-test', updated)
        for name in (encoded, Path('.copier-answers.yml')):
            shutil.copyfile(updated / name, self.project / name)
        commit(self.project, 'Adopt the release with only one normalized file change')
        report = self.scope('--commit', 'HEAD')
        self.assertEqual(report['status'], 'empty', report)

    def test_external_filters_preserve_comparable_paths_and_report_gaps(self):
        self.generate()
        (self.project / '.gitattributes').write_text(
            'infra/*.txt filter=external\ninactive.txt filter=unconfigured\nnew.txt filter=external\n')
        (self.project / 'inactive.txt').write_text('before\n')
        commit(self.project, 'Declare optional filters')
        sentinel = self.case / 'external-filter-ran'
        for name in ('clean', 'smudge', 'process'):
            git(self.project, 'config', f'filter.external.{name}', f'touch {sentinel} && cat')
        git(self.project, 'config', 'filter.external.required', 'true')
        report = self.scope('--branch', 'main')
        self.assertEqual(report['status'], 'empty', report)

        (self.project / MIXED).write_text('uncomparable worktree contents\n')
        (self.project / 'inactive.txt').write_text('changed despite its unconfigured driver\n')
        (self.project / 'new.txt').write_text('untracked and filtered\n')
        report = self.scope('--branch', 'main')
        self.assertEqual([item['path'] for item in report['scope']], ['inactive.txt'], report)
        self.assertEqual(set(report['gaps']), {MIXED.as_posix()}, report)
        self.assertIn('external Git filter', report['gaps'][MIXED.as_posix()])
        report = self.scope()
        self.assertEqual(set(report['gaps']), {MIXED.as_posix(), 'new.txt'}, report)
        self.assertFalse(sentinel.exists())

    def test_render_does_not_run_external_smudge_or_assume_an_unverified_default(self):
        source = self.case / 'source'
        git(self.case, 'clone', '-q', str(self.source), str(source))
        git(source, 'switch', '--detach', 'v1.0.0')
        (source / 'template/.gitattributes').write_text(f'{MIXED} filter=external\n')
        commit(source, 'Declare an optional filter on a generated file')
        git(source, 'tag', 'v1.0.1')
        self.generate('v1.0.1', source=source)
        sentinel = self.case / 'external-smudge-ran'
        config = self.case / 'git-config'
        config.write_text(f'[filter "external"]\n    smudge = touch {sentinel} && cat\n')
        with mock.patch.dict(os.environ, {'GIT_CONFIG_GLOBAL': str(config)}):
            report = self.scope()
        self.assertEqual(report['status'], 'empty', report)
        self.assertFalse(sentinel.exists())

        (self.project / MIXED).write_text('unverified historical contents\n')
        (self.project / 'app.py').write_text('local application\n')
        git(self.project, 'add', '-A')
        git(self.project, 'commit', '--amend', '--no-edit')
        with mock.patch.dict(os.environ, {'GIT_CONFIG_GLOBAL': str(config)}):
            report = self.scope('--commit', 'HEAD')
        self.assertEqual([item['path'] for item in report['scope']], ['app.py'], report)
        self.assertEqual(set(report['gaps']), {MIXED.as_posix()}, report)
        self.assertIn('corroborating the rendered default', report['gaps'][MIXED.as_posix()])
        self.assertFalse(sentinel.exists())

    def test_worktree_respects_index_executable_bit_when_filemode_is_disabled(self):
        self.generate()
        path = self.project / MIXED
        git(self.project, 'config', 'core.fileMode', 'false')
        path.chmod(0o755)
        self.assertEqual(self.scope()['status'], 'empty')
        git(self.project, 'config', 'core.fileMode', 'true')
        mode_change = [dict(path=MIXED.as_posix(), operation='modify', old=[], new=[], metadata=True)]
        self.assertEqual(self.scope()['scope'], mode_change)
        git(self.project, 'config', 'core.fileMode', 'false')
        git(self.project, 'update-index', '--chmod=+x', MIXED.as_posix())
        path.chmod(0o644)
        self.assertEqual(self.scope()['scope'], mode_change)
        path.unlink()
        path.symlink_to('variant.txt')
        self.assertIn('+ 1 variant.txt', Path(self.scope()['patch']).read_text())

    def test_worktree_treats_a_disabled_symlink_checkout_as_target_bytes(self):
        self.generate()
        link = self.project / 'tracked-link'
        link.symlink_to('original-target')
        (self.project / '.gitattributes').write_text('tracked-link text eol=lf\n')
        commit(self.project, 'Track a symbolic link')
        git(self.project, 'config', 'core.symlinks', 'false')
        link.unlink()
        git(self.project, 'checkout-index', '--force', '--', link.name)
        self.assertFalse(link.is_symlink())
        self.assertEqual(link.read_bytes(), b'original-target')
        self.assertEqual(git(self.project, 'status', '--porcelain'), '')
        report = self.scope('--branch', 'main')
        self.assertEqual(report['status'], 'empty', report)

        link.write_bytes(b'changed-target\r\n')
        self.assertIn('120000 120000', git(self.project, 'diff', '--raw', '--', link.name))
        report = self.scope('--branch', 'main')
        self.assertEqual(report['scope'], [
            dict(path=link.name, operation='modify', old=[[1, 1]], new=[[1, 1]], metadata=False),
        ], report)
        self.assertIn(b'+ 1 changed-target\r\n', Path(report['patch']).read_bytes())

        git(self.project, 'config', 'core.symlinks', 'true')
        report = self.scope('--branch', 'main')
        self.assertTrue(report['scope'][0]['metadata'], report)
        self.assertIn('120000..100644', Path(report['patch']).read_text())
        link.unlink()
        link.symlink_to('another-target')
        report = self.scope('--branch', 'main')
        self.assertFalse(report['scope'][0]['metadata'], report)
        self.assertIn('+ 1 another-target', Path(report['patch']).read_text())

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
        (self.project / RETIRED_DEFAULT).unlink()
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
        self.assertIn('v1.0.0 moved', report['gaps'][RETIRED_DEFAULT.as_posix()])
        self.assertEqual([item['path'] for item in report['scope']], ['app.py'])
        self.assertEqual(self.scope('--commit', 'HEAD')['status'], 'blocked')
        commit(self.project, 'Modify only the application')
        bounded = self.scope('--commit', 'HEAD')
        self.assertEqual([item['path'] for item in bounded['scope']], ['app.py'])
        self.assertEqual(bounded['gaps'], {}, bounded)
        (self.project / RETIRED_DEFAULT).write_text('value := updated\n')
        commit(self.project, 'Modify an unresolved protected file')
        bounded = self.scope('--commit', 'HEAD')
        self.assertEqual(bounded['status'], 'incomplete', bounded)
        self.assertEqual(set(bounded['gaps']), {RETIRED_DEFAULT.as_posix()})

    def test_worktree_file_replaced_by_directory_is_a_deletion(self):
        self.generate()
        path = self.project / 'infra/deleted.txt'
        path.unlink()
        path.mkdir()
        (path / 'new.txt').write_text('new project file\n')
        report = self.scope()
        self.assertEqual(report['gaps'], {}, report)
        self.assertEqual([(item['path'], item['operation']) for item in report['scope']],
                         [('infra/deleted.txt', 'delete'), ('infra/deleted.txt/new.txt', 'add')])
        bounded = self.scope('--branch', 'main')
        self.assertEqual(bounded['gaps'], {}, bounded)
        self.assertEqual([(item['path'], item['operation']) for item in bounded['scope']],
                         [('infra/deleted.txt', 'delete')])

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

    def test_template_section_move_does_not_report_an_unchanged_override(self):
        self.generate()
        section = self.project / MOVED
        section.write_text(section.read_text().replace('setting\nneighbor', 'override\nold app value'))
        commit(self.project, 'Set local override in generated section')
        git(self.project, 'branch', 'before-move')
        self.updated('v1.1.0')
        section.write_text('two\nthree\nfour\nfive\nsix\nseven\none\noverride\nold app value\n')
        commit(self.project, 'Template moves a section and retains the project override')
        report = self.scope('--commit', 'HEAD')
        self.assertEqual(report['status'], 'empty', report)
        section.write_text(section.read_text().replace('five', 'project edit').replace('old app value', 'new app value'))
        report = self.scope('--branch', 'before-move')
        self.assertEqual(report['scope'], [dict(path=MOVED.as_posix(), operation='modify', old=[[3, 3], [7, 7]],
                                                new=[[4, 4], [9, 9]], metadata=False)], report)
        patch = Path(report['patch']).read_text()
        self.assertNotIn('- 2 override', patch)
        self.assertNotIn('+ 8 override', patch)

    def test_template_file_move_preserves_original_paths_for_local_edits(self):
        self.generate()
        old = self.project / RENAMED
        new = self.project / RENAMED_DESTINATION
        customized = old.read_text().replace('=default', '=local')
        old.write_text(customized)
        commit(self.project, 'Customize the file before the move')
        git(self.project, 'branch', 'before-rename')
        self.updated('v1.1.0')
        if old.exists():
            old.unlink()
        new.write_text(customized)
        commit(self.project, 'Move the customized file as part of the template update')
        report = self.scope('--commit', 'HEAD')
        self.assertEqual(report['status'], 'empty', report)

        new.write_text(customized.replace('neighbor=local', 'neighbor=edited'))
        report = self.scope('--branch', 'before-rename')
        self.assertEqual(report['scope'], [
            dict(path=RENAMED_DESTINATION.as_posix(), operation='modify', old=[], new=[[3, 3]], metadata=False),
            dict(path=RENAMED.as_posix(), operation='modify', old=[[3, 3]], new=[], metadata=False),
        ], report)
        patch = Path(report['patch']).read_text()
        self.assertIn(f'(old path "{RENAMED}")', patch)
        self.assertIn('- 3 neighbor=local\n', patch)
        self.assertIn('+ 3 neighbor=edited\n', patch)
        self.assertNotIn('- 2 setting=local', patch)
        self.assertNotIn('+ 2 setting=local', patch)

    def test_project_rename_without_a_template_move_remains_in_scope(self):
        self.generate()
        old = self.project / RENAMED
        new = self.project / RENAMED_DESTINATION
        old.rename(new)
        commit(self.project, 'Rename a generated file independently of the template')
        report = self.scope('--commit', 'HEAD')
        self.assertEqual([(item['path'], item['operation']) for item in report['scope']],
                         [(RENAMED_DESTINATION.as_posix(), 'add'), (RENAMED.as_posix(), 'delete')], report)

    def test_template_file_move_with_an_edited_header_preserves_the_override(self):
        self.generate()
        old = self.project / EDITED_MOVE
        old.write_text(old.read_text().replace('format setting: default', 'format setting: local'))
        commit(self.project, 'Customize the last line of the generated file')
        git(self.project, 'branch', 'before-edited-move')
        self.updated('v1.1.0')
        old.unlink(missing_ok=True)
        new = self.project / EDITED_MOVE_DESTINATION
        new.write_text(new.read_text().replace('format setting: default', 'format setting: local'))
        commit(self.project, 'Retain the last line when the release moves and edits the file')
        report = self.scope('--commit', 'HEAD')
        self.assertEqual(report['status'], 'empty', report)

        new.write_text(new.read_text().replace('format setting: local', 'format setting: revised'))
        report = self.scope('--branch', 'before-edited-move')
        self.assertEqual(report['scope'], [
            dict(path=EDITED_MOVE_DESTINATION.as_posix(), operation='modify', old=[], new=[[27, 27]], metadata=False),
            dict(path=EDITED_MOVE.as_posix(), operation='modify', old=[[26, 26]], new=[], metadata=False),
        ], report)
        patch = Path(report['patch']).read_text()
        self.assertIn('- 26 format setting: local\n', patch)
        self.assertIn('+ 27 format setting: revised\n', patch)
        self.assertNotIn('+ 1 new format header', patch)

    def test_short_template_moves_keep_only_changed_project_edits_in_scope(self):
        self.generate()
        old = self.project / SHORT_MOVE
        single = self.project / ONE_LINE_MOVE
        old.write_text('version=1\ntimeout=custom\n')
        single.write_text('cache-mode=local\n')
        commit(self.project, 'Override two short generated settings')
        git(self.project, 'branch', 'before-short-moves')
        self.updated('v1.1.0')
        old.unlink(missing_ok=True)
        single.unlink(missing_ok=True)
        new = self.project / SHORT_MOVE_DESTINATION
        single_new = self.project / ONE_LINE_MOVE_DESTINATION
        new.write_text('version=2\ntimeout=custom\n')
        single_new.write_text('cache-mode=local\n')
        commit(self.project, 'Carry the settings across both template renames')
        report = self.scope('--commit', 'HEAD')
        self.assertEqual(report['status'], 'empty', report)

        single_new.write_text('cache-mode=local\nlog=verbose\n')
        report = self.scope('--branch', 'before-short-moves')
        self.assertEqual(report['scope'], [
            dict(path=ONE_LINE_MOVE_DESTINATION.as_posix(), operation='modify', old=[], new=[[2, 2]], metadata=False),
        ], report)
        self.assertEqual(report['gaps'], {}, report)

        new.write_text('version=2\ntimeout=revised\n')
        single_new.write_text('cache-mode=unrelated\n')
        other = self.project / 'app.py'
        other.write_text('local app change\n')
        git(self.project, 'add', other.name)
        report = self.scope('--branch', 'before-short-moves')
        self.assertEqual(report['scope'], [
            dict(path=other.name, operation='add', old=[], new=[[1, 1]], metadata=True),
            dict(path=SHORT_MOVE_DESTINATION.as_posix(), operation='modify', old=[], new=[[2, 2]], metadata=False),
            dict(path=SHORT_MOVE.as_posix(), operation='modify', old=[[2, 2]], new=[], metadata=False),
        ], report)
        self.assertEqual(set(report['gaps']), {ONE_LINE_MOVE.as_posix(), ONE_LINE_MOVE_DESTINATION.as_posix()}, report)

    def test_ambiguous_template_renames_report_override_paths(self):
        self.generate()
        old = self.project / 'infra/duplicate-a.txt'
        new = self.project / 'infra/new-duplicate-a.txt'
        old.write_text('customized value\n')
        similar = self.project / AMBIGUOUS_MOVE
        similar.write_text(similar.read_text().replace('ambiguous setting: default', 'ambiguous setting: local'))
        short = self.project / AMBIGUOUS_SHORT_MOVE
        short.write_text(short.read_text().replace('target-directory=default', 'target-directory=local'))
        commit(self.project, 'Customize files with ambiguous future replacements')
        self.updated('v1.1.0')
        old.unlink(missing_ok=True)
        similar.unlink(missing_ok=True)
        short.unlink(missing_ok=True)
        new.write_text('customized value\n')
        similar_new = self.project / AMBIGUOUS_MOVE_DESTINATION
        similar_new.write_text(similar_new.read_text().replace('ambiguous setting: default', 'ambiguous setting: local'))
        short_new = self.project / AMBIGUOUS_SHORT_DESTINATIONS[0]
        short_new.write_text(short_new.read_text().replace('target-directory=default', 'target-directory=local'))
        commit(self.project, 'Upgrade with multiple possible origins for each customized file')
        report = self.scope('--commit', 'HEAD')
        self.assertEqual(report['status'], 'incomplete', report)
        self.assertEqual(set(report['gaps']), {'infra/duplicate-a.txt', 'infra/new-duplicate-a.txt',
                                               AMBIGUOUS_MOVE.as_posix(), AMBIGUOUS_MOVE_DESTINATION.as_posix(),
                                               AMBIGUOUS_SHORT_MOVE.as_posix(),
                                               AMBIGUOUS_SHORT_DESTINATIONS[0].as_posix()}, report)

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
        unrelated_link = self.project / '.agents/skills/another-link'
        unrelated_link.symlink_to('custom')
        commit(self.project, 'Add a project-owned skill')
        self.assertFalse((self.project / PACKAGE).exists())
        older, state = self.old_plan()
        self.assertTrue(check.plan(self.project, ref='v8.6.0')['project_review_adoption'])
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
        omitted = self.project / PACKAGE / 'scripts/project_patch.py'
        git(self.project, 'rm', '--cached', omitted.relative_to(self.project).as_posix())
        git(self.project, 'commit', '-m', 'Incomplete adoption commit')
        self.assertTrue(omitted.is_file())
        self.assertIn('committed project-review package is incomplete', review().stderr)
        git(self.project, 'add', omitted.relative_to(self.project).as_posix())
        git(self.project, 'commit', '--amend', '-m', 'Adopt the verified project review skill')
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
        self.assertEqual(unrelated_link.readlink(), Path('custom'))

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

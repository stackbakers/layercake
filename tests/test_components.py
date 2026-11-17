"""Real fixed-revision imports and fail-before-write ownership checks."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from tests.test_copier_releases import git, commit, contents

REPO=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('component_imports',REPO/'template/infra/components.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class ComponentsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.source=self.root/'source';self.source.mkdir();git(self.source,'init','-q')
        (self.source/'packages').mkdir();(self.source/'skills/demo').mkdir(parents=True)
        (self.source/'skills/demo/SKILL.md').write_text('revision one')
        self.manifest=dict(interface=1,kind='skill',name='demo',files=['skills/demo/SKILL.md'])
        self.save_manifest();self.first=git(self.source,'rev-parse','HEAD')
        self.project=self.root/'project';self.project.mkdir()
        self.selection=dict(kind='skill',name='demo',source=str(self.source),ref=self.first)
    def save_manifest(self):
        (self.source/'packages/demo.json').write_text(json.dumps(self.manifest));commit(self.source,'fixture')
    def install(self,selection=None):return m.install(self.project,[selection or self.selection])
    def test_fixed_source_not_dirty_checkout_and_independent_output(self):
        (self.source/'skills/demo/SKILL.md').write_text('dirty ignored')
        lock=self.install();self.assertEqual((self.project/'.agents/skills/demo/SKILL.md').read_text(),'revision one')
        self.assertEqual(lock['components']['skill:demo']['revision'],self.first)
        shutil.rmtree(self.source);m.verify(self.project)
    def test_missing_revision_and_unsafe_allowlists_preserve_output(self):
        for ref in ['a'*40,'main','../bad']:
            with self.assertRaises(ValueError):self.install(dict(self.selection,ref=ref))
            self.assertEqual({k:v for k,v in contents(self.project).items() if not k.startswith('.local/')},{})
        for filename in ['.env','secrets.env','.local/transport.sqlite3','../escape','/absolute','.git/config','skills/demo/.env.token']:
            self.manifest['files']=[filename];self.save_manifest()
            with self.assertRaises(ValueError):self.install(dict(self.selection,ref=git(self.source,'rev-parse','HEAD')))
            self.assertEqual({k:v for k,v in contents(self.project).items() if not k.startswith('.local/')},{})
    def test_source_and_destination_symlink_escapes_rejected(self):
        file=self.source/'skills/demo/SKILL.md';file.unlink();file.symlink_to('/etc/passwd');commit(self.source,'symlink')
        with self.assertRaises(ValueError):self.install(dict(self.selection,ref=git(self.source,'rev-parse','HEAD')))
        (self.project/'.agents').symlink_to(self.source,target_is_directory=True)
        with self.assertRaises(ValueError):self.install()
    def test_import_changes_and_own_skill_collisions_abort(self):
        path=self.project/'.agents/skills/demo/SKILL.md';path.parent.mkdir(parents=True);path.write_text('own')
        before={k:v for k,v in contents(self.project).items() if not k.startswith('.local/')}
        with self.assertRaises(ValueError):self.install()
        self.assertEqual({k:v for k,v in contents(self.project).items() if not k.startswith('.local/')},before);path.unlink();path.parent.rmdir()
        self.install();path.write_text('local edit');before={k:v for k,v in contents(self.project).items() if not k.startswith('.local/')}
        with self.assertRaises(ValueError):self.install()
        self.assertEqual({k:v for k,v in contents(self.project).items() if not k.startswith('.local/')},before)
    def test_incompatible_and_unknown_fragments_abort_without_partial_update(self):
        self.install();before={k:v for k,v in contents(self.project).items() if not k.startswith('.local/')}
        for field,value in [('interface',2),('capabilities',['unknown']),('compose',['skills/demo/SKILL.md'])]:
            old=dict(self.manifest);self.manifest[field]=value;self.save_manifest()
            with self.assertRaises(ValueError):self.install(dict(self.selection,ref=git(self.source,'rev-parse','HEAD')))
            self.assertEqual({k:v for k,v in contents(self.project).items() if not k.startswith('.local/')},before);self.manifest=old
    def test_explicit_update_preserves_own_files_and_template_skill(self):
        self.install();own=self.project/'.agents/skills/own/SKILL.md';own.parent.mkdir();own.write_text('keep')
        updater=self.project/'.agents/skills/template-update/SKILL.md';updater.parent.mkdir();updater.write_text('template')
        (self.source/'skills/demo/SKILL.md').write_text('two');commit(self.source,'two')
        self.install(dict(self.selection,ref=git(self.source,'rev-parse','HEAD')))
        self.assertEqual((self.project/'.agents/skills/demo/SKILL.md').read_text(),'two')
        self.assertEqual(own.read_text(),'keep');self.assertEqual(updater.read_text(),'template')
    def test_io_failure_rolls_back_and_can_be_retried(self):
        self.install();before={k:v for k,v in contents(self.project).items() if not k.startswith('.local/')}
        (self.source/'skills/demo/SKILL.md').write_text('two');commit(self.source,'two')
        selection=dict(self.selection,ref=git(self.source,'rev-parse','HEAD'))
        original=Path.replace
        def fail(path,target):
            if Path(target).name==m.LOCK:raise OSError('synthetic interrupted commit')
            return original(path,target)
        with patch.object(Path,'replace',fail):
            with self.assertRaises(OSError):self.install(selection)
        # Handled failure rolls back completely; retry requires no manual file edits.
        self.assertFalse((self.project/(m.LOCK+'.tmp')).exists())
        self.assertEqual({k:v for k,v in contents(self.project).items() if not k.startswith('.local/')},before);self.install(selection);m.verify(self.project)
    def test_killed_update_recovers_from_durable_journal(self):
        import subprocess,sys
        self.install();(self.source/'skills/demo/SKILL.md').write_text('two');commit(self.source,'two')
        selection=dict(self.selection,ref=git(self.source,'rev-parse','HEAD'))
        script='''import importlib.util,json,os,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location('component_update',sys.argv[1]);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
original=Path.write_bytes
def interrupted(path,data):
    result=original(path,data)
    if path.parent.name.startswith('components-staging-'):os._exit(91)
    return result
Path.write_bytes=interrupted
m.install(Path(sys.argv[2]),[json.loads(sys.argv[3])])
'''
        result=subprocess.run([sys.executable,'-c',script,str(REPO/'template/infra/components.py'),str(self.project),json.dumps(selection)])
        self.assertEqual(result.returncode,91);self.assertEqual((self.project/'.agents/skills/demo/SKILL.md').read_text(),'revision one');self.assertTrue((self.project/'.local/components-transaction.json').is_file())
        self.install(selection);m.verify(self.project)
        self.assertEqual((self.project/'.agents/skills/demo/SKILL.md').read_text(),'two');self.assertFalse((self.project/'.local/components-transaction.json').exists())
    def test_foreign_lock_temporary_file_and_link_are_preserved(self):
        self.install();temporary=self.project/(m.LOCK+'.tmp')
        for symlink in [False,True]:
            target=self.root/'foreign';target.write_text('foreign owned')
            if symlink:temporary.symlink_to(target)
            else:temporary.write_text('foreign owned');temporary.chmod(0o444)
            before=temporary.lstat().st_mode
            with self.assertRaisesRegex(ValueError,'preserving'):self.install()
            self.assertEqual(temporary.lstat().st_mode,before);self.assertEqual(target.read_text(),'foreign owned')
            self.assertEqual(temporary.is_symlink(),symlink);self.assertEqual(temporary.read_text(),'foreign owned');temporary.unlink()
    def test_kill_during_partial_staged_write_keeps_import_recoverable(self):
        import subprocess,sys
        self.install();(self.source/'skills/demo/SKILL.md').write_text('second revision payload');commit(self.source,'two')
        selection=dict(self.selection,ref=git(self.source,'rev-parse','HEAD'))
        script='''import importlib.util,json,os,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location('component_update',sys.argv[1]);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
original=Path.write_bytes
def interrupted(path,data):
    if path.parent.name.startswith('components-staging-'):
        original(path,data[:max(1,len(data)//2)]);os._exit(92)
    return original(path,data)
Path.write_bytes=interrupted
m.install(Path(sys.argv[2]),[json.loads(sys.argv[3])])
'''
        result=subprocess.run([sys.executable,'-c',script,str(REPO/'template/infra/components.py'),str(self.project),json.dumps(selection)])
        self.assertEqual(result.returncode,92);self.assertEqual((self.project/'.agents/skills/demo/SKILL.md').read_text(),'revision one')
        self.assertTrue((self.project/'.local/components-transaction.json').exists());self.install(selection);m.verify(self.project)
        self.assertEqual((self.project/'.agents/skills/demo/SKILL.md').read_text(),'second revision payload')

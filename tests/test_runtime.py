"""Shared editor-free lifecycle and secret boundaries; Docker calls are fixtures."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

R=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('runtime_controller',R/'template/infra/dev-container.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
secret_spec=importlib.util.spec_from_file_location('secret_merge',R/'template/infra/migrate-secrets.py')
secrets=importlib.util.module_from_spec(secret_spec);secret_spec.loader.exec_module(secrets)

class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.doc=dict(interface=1,service='dev',variant='custom',shell='/bin/sh',home='/home/dev',workspace='/workspace',mode='compose',compose_files=['compose.yaml'],git_metadata=[])
        self.write_doc();(self.root/'compose.yaml').write_text('services: {}')
        (self.root/'.env.example').write_text('COMPOSE_PROJECT_NAME=fixture\nHOST_UID=1000\nHOST_GID=1000\n')
        patcher=patch.object(m,'ROOT',self.root);patcher.start();self.addCleanup(patcher.stop)
    def write_doc(self):(self.root/'.devenv.json').write_text(json.dumps(self.doc))
    def test_all_compose_commands_resolve_build_contexts_and_preserve_service_selection(self):
        for arguments in (['config', '--quiet'], ['config', '--format', 'json'], ['config', '--hash', 'dev']):
            with patch.object(m, 'run', return_value=subprocess.CompletedProcess([], 0)) as run:
                m.compose(arguments, capture=True)
            actual = run.call_args.args[0]
            self.assertEqual(actual[-len(arguments)-2:], ['--profile', 'build', *arguments])
        for arguments in (['up', '-d', '--no-build', 'dev'], ['stop', 'dev'], ['down'], ['exec', '-T', 'dev', 'true']):
            with patch.object(m, 'run', return_value=subprocess.CompletedProcess([], 0)) as run:
                m.compose(arguments)
            self.assertEqual(run.call_args.args[0][-len(arguments)-2:], ['--profile', 'build', *arguments])
    def test_init_secrets_optional_mode_and_existing_values_unchanged(self):
        with patch.object(m,'compose'):
            m.init();self.assertEqual((self.root/'secrets.env').stat().st_mode&0o777,0o600)
            (self.root/'secrets.env').write_text('TOKEN=literal $value with "quotes"\n');before=(self.root/'secrets.env').read_bytes()
            m.init();self.assertEqual((self.root/'secrets.env').read_bytes(),before)
        self.assertFalse((self.root/'.devcontainer').exists());m.runtime()
    def test_exec_argument_status_directory_and_pipe_preserved(self):
        with patch.object(m,'compose',return_value=subprocess.CompletedProcess([],37)) as run:
            self.assertEqual(m.execute(['printf','literal ;$(false) value'],'sub dir',False),37)
            self.assertEqual(run.call_args.args[0],['exec','-T','--workdir','/workspace/sub dir','dev','printf','literal ;$(false) value'])
        for directory in ['/outside','../escape']:
            with self.assertRaises(ValueError):m.execute(['true'],directory)
    def test_external_worktree_metadata_requires_explicit_mount(self):
        external=tempfile.TemporaryDirectory(prefix='external-git-');self.addCleanup(external.cleanup)
        metadata=Path(external.name);(self.root/'.git').write_text('gitdir: '+str(metadata))
        with self.assertRaisesRegex(ValueError,'External worktree'):m.runtime()
        self.doc['git_metadata']=[str(metadata)];self.write_doc();m.runtime()
        overlay=json.loads((self.root/'.local/integration.compose.json').read_text());self.assertEqual(overlay['services']['dev']['volumes'][0]['source'],str(metadata))
    def test_default_runtime_has_no_host_privileges_or_connector_start(self):
        doc,files,env,commands=m.runtime();overlay=json.loads(Path(files[-1]).read_text())
        self.assertEqual(overlay,{'services':{'dev':{}}});self.assertEqual(commands,{})
        self.assertFalse((self.root/'.local/delegate-telegram').exists())
    def test_changed_running_container_refuses_replacement(self):
        config={'services':{'dev':{'image':'example'}}}
        current={'Image':'old','Config':{'Labels':{'com.docker.compose.config-hash':'same'}},'State':{'Running':True}}
        def compose(args,**kwargs):return subprocess.CompletedProcess([],0,'id\n' if args[0]=='ps' else 'dev same\n')
        def run(args,*rest,**kwargs):return subprocess.CompletedProcess([],0,json.dumps([current]) if args[1]=='inspect' else '[{"Id":"new"}]')
        with patch.object(m,'configuration',return_value=(config,'dev')),patch.object(m,'compose',side_effect=compose) as c,patch.object(m,'run',side_effect=run):
            with self.assertRaisesRegex(ValueError,'Image/configuration changed'):m.up()
            self.assertFalse(any(call.args[0][0]=='up' for call in c.call_args_list))
            with self.assertRaisesRegex(ValueError,'Stop the running'):m.up(True)
    def test_secret_merge_conflicts_preserve_all_inputs_without_values(self):
        source=self.root/'old.env';source.write_text('TOKEN=old synthetic-secret\n');target=self.root/'secrets.env';target.write_text('TOKEN=new synthetic-secret\n')
        before=(source.read_bytes(),target.read_bytes())
        with self.assertRaisesRegex(ValueError,'Duplicate key: TOKEN') as error:secrets.merge([source],target)
        self.assertNotIn('synthetic-secret',str(error.exception));self.assertEqual((source.read_bytes(),target.read_bytes()),before)
        target.unlink();secrets.merge([source],target);self.assertEqual(target.stat().st_mode&0o777,0o600);self.assertEqual(source.read_bytes(),before[0])
    def test_inherited_compose_state_cannot_select_another_project_home(self):
        self.doc['project_name']='own-project';self.write_doc()
        parent=dict(os.environ,COMPOSE_PROJECT_NAME='parent-secret-project',COMPOSE_PROFILES='unrequested',DOCKER_DEFAULT_PLATFORM='linux/arm64',HOME='/parent/home')
        with patch.dict(m.os.environ,parent,clear=True):
            _,_,env,_=m.runtime()
        self.assertEqual(env['COMPOSE_PROJECT_NAME'],'own-project');self.assertNotIn('COMPOSE_PROFILES',env);self.assertNotIn('DOCKER_DEFAULT_PLATFORM',env)
        (self.root/'.env').write_text('COMPOSE_PROJECT_NAME=explicit-local\n')
        with patch.dict(m.os.environ,parent,clear=True):
            self.assertEqual(m.runtime()[2]['COMPOSE_PROJECT_NAME'],'explicit-local')
        with patch.dict(m.os.environ,dict(parent,COMPOSE_FILE='missing-other-project.yaml'),clear=True):
            with self.assertRaisesRegex(ValueError,'Compose file missing'):m.runtime()
        self.doc['profiles']=['selected'];self.write_doc()
        self.assertEqual(m.runtime()[2]['COMPOSE_PROFILES'],'selected')
    def test_explicit_sandbox_uses_same_scoped_namespace_without_fallback(self):
        self.doc.update(mode='sandbox',project_name='sandbox-fixture');self.write_doc()
        with patch.dict(m.os.environ,dict(os.environ,COMPOSE_PROJECT_NAME='unrelated-parent'),clear=True):
            _,files,env,_=m.runtime()
        overlay=json.loads(Path(files[-1]).read_text());self.assertEqual(overlay['services']['dev']['container_name'],'sandbox-fixture');self.assertEqual(env['COMPOSE_PROJECT_NAME'],'sandbox-fixture')
    def test_public_shell_and_tmux_apply_project_interactive_rules(self):
        import sys
        (self.root/'project').mkdir();(self.root/'project/interactive-env.json').write_text(json.dumps({'TERM':{'mode':'value','value':'project-term'},'DISPLAY':{'mode':'disabled'}}))
        for action in ['shell','tmux']:
            with patch.object(sys,'argv',['dev-container.py',action]),patch.dict(os.environ,{'TZ':'UTC','TERM':'host-term','VTE_VERSION':'fixture'},clear=True),patch.object(m,'compose',return_value=subprocess.CompletedProcess([],0)) as compose:
                self.assertEqual(m.main(),0)
            args=compose.call_args.args[0]
            for value in ['TZ=UTC','TERM=project-term','VTE_VERSION=fixture','COLORTERM=truecolor']:self.assertIn(value,args)
            self.assertFalse(any(arg.startswith('DISPLAY=') for arg in args));self.assertIn('/bin/sh' if action=='shell' else 'tmux',args)
    def test_public_sandbox_up_prepares_state_and_holds_replacement_lock(self):
        import sys,fcntl
        self.doc.update(mode='sandbox',project_name='isolated');self.write_doc()
        module=self.root/'infra/compat/engine.py';module.parent.mkdir(parents=True)
        module.write_text('import fcntl\nfrom pathlib import Path\ndef up(recreate):\n p=ROOT/".local/dev-container"\n assert p.is_dir()\n with (p/"lock").open("a") as held:\n  try: fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)\n  except BlockingIOError: pass\n  else: raise AssertionError("lifecycle lock not held")\n (p/"called").touch()\n')
        with patch.object(sys,'argv',['dev-container.py','up']),patch.object(m,'compose',return_value=subprocess.CompletedProcess([],0)):
            self.assertEqual(m.main(),0)
        directory=self.root/'.local/dev-container';self.assertTrue((directory/'called').exists());(directory/'called').unlink()
        with (directory/'lock').open('a') as held:
            fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with patch.object(sys,'argv',['dev-container.py','up']),patch.object(m,'compose',return_value=subprocess.CompletedProcess([],0)):
                with self.assertRaises(SystemExit):m.main()
        self.assertFalse((directory/'called').exists())

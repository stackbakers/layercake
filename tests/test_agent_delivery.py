"""Behavioral CLI, runner, subprocess and sandbox tests; no paid model calls."""
import contextlib
import hashlib
import copy
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'template/.agents/skills/delegate-change'
sys.path.insert(0, str(SKILL / 'scripts'))
from delivery import adapters
from delivery.cli import main, resume
from delivery.config import save_config, split_config, save_local, DeliveryError, Repository, atomic_json, merge, read_json, set_value, setup, validate
from delivery.process import Sandbox, execute
from delivery.runner import Runner, new_state, run_guarded, copy_source, copy_manifest, worker_prompt, INLINE_CONTEXT_CHARS
from delivery.storage import Journal, RepoLock, files, snapshot, identity


class FakeSandbox:
    """Test double only: never selectable through CLI/config/environment."""
    def probe(self):
        return True

    def command(self, argv, root, source, home, writable=(), checks=False):
        # Mimic --chdir shape used by checks, but execute only synthetic fixtures.
        wrapper = 'import os,sys; a=sys.argv; i=a.index("--chdir"); os.chdir(a[i+1].replace(a[1],a[2],1)); os.execvpe(a[i+3],a[i+3:],os.environ)'
        return [sys.executable, '-c', wrapper, str(root), str(source), '--chdir', str(root), '--', *argv]


class FakeAdapters:
    def __init__(self, scenario='repair'):
        self.scenario = scenario
        self.calls = []
    def probe(self, harness):
        return {'version':'fixture-v1','diagnostics':[], 'auth':'present','capabilities':['headless']}
    def prepare_home(self, home):
        home.mkdir(parents=True, exist_ok=True)
    def environment(self):
        return os.environ.copy()
    def argv(self, resource, role, home, session=None, schema=None, direct=False):
        self.calls.append((resource['id'], role, session))
        return [sys.executable, str(ROOT / 'tests/fixtures/delivery/worker.py'), self.scenario]
    parse = staticmethod(adapters.parse)


class AdapterPathTests(unittest.TestCase):
    def test_adapter_input_files_are_visible_at_the_sandbox_mount(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            for harness, flag in (('codex', '--output-schema'), ('deepseek-harness', '--patch')):
                with self.subTest(harness=harness), \
                        patch('delivery.adapters.shutil.which', return_value='/usr/bin/harness'):
                    resource = {'harness': harness, 'model_id': 'fixture',
                                'availability': 'ready', 'reasoning': None}
                    command = adapters.argv(resource, 'reviewer', home)
                    sandbox = Sandbox()
                    sandbox.binary = '/usr/bin/bwrap'
                    wrapped = sandbox.command(command, ROOT, home / 'source', home)
                    mount = wrapped.index('--bind')
                    source, target = map(Path, wrapped[mount + 1:mount + 3])
                    input_path = Path(command[command.index(flag) + 1])
                    self.assertTrue(input_path.is_relative_to(target))
                    document = json.loads((source / input_path.relative_to(target)).read_text())
                    self.assertIsInstance(document, dict if harness == 'codex' else list)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        subprocess.run(['git','init','-q',str(self.root)], check=True)
        (self.root / 'value.txt').write_text('0\n')
        (self.root / '.gitignore').write_text('.local/\n')
        self.repo = Repository(self.root)
        self.config = read_json(SKILL / 'config/defaults.json')
        self.config['configured'] = True
        self.config['verification']['no_checks_reason'] = 'Synthetic fixture verified by independent file-reading reviewer'
        pricing = {'currency':None,'input_per_million':None,'cached_input_per_million':None,'output_per_million':None,'verified_at':None}
        for rid, cost in [('cheap','economy'),('expensive','premium')]:
            self.config['resources'].append({'id':rid,'display_name':rid,'harness':'codex','model_id':'fixture',
                'reasoning':None,'enabled':True,'cost_class':cost,'implementation_policy':'normal' if rid=='cheap' else 'exception_only',
                'supported_roles':list(self.config['roles']),'availability':'ready','pricing':pricing})
        for role in self.config['roles'].values():
            role['candidates'] = ['expensive','cheap']
        self.task = {'task_id':'fix','run_id':'new','role':'implementer','goal':'Fix value',
                     'acceptance_criteria':['value.txt contains 1'], 'dependencies':[], 'context_files':['value.txt'],
                     'write_scope':['.'],'non_goals':['No commits'],'check_ids':[], 'base_snapshot':'new',
                     'max_minutes':1,'premium_exception_reason':None}

    def runner(self, scenario='repair', config=None):
        s = new_state(self.repo, config or self.config, copy.deepcopy(self.task), 'test-run')
        j = Journal(self.repo, s['run_id']); j.save(s)
        adapter = FakeAdapters(scenario)
        return Runner(self.repo, j, s, FakeSandbox(), adapter)

    def plan(self, runner):
        runner.decision({'action':'plan','snapshot':runner.s['snapshot'],'reason':'Cohesive fixture', 'packages':[copy.deepcopy(self.task)]})

    def continue_(self, runner):
        runner.decision({'action':'continue','snapshot':runner.s['snapshot'],'reason':'Use exact value 1; retain criterion'})

    def cli(self, *args):
        old = os.getcwd()
        try:
            os.chdir(self.root)
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                try:
                    code = main(list(args))
                except SystemExit as exc:
                    code = exc.code
            return code, out.getvalue(), err.getvalue()
        finally:
            os.chdir(old)

    def test_explicit_final_repair_increase_reserves_required_calls_atomically(self):
        self.assertEqual(self.cli('config', 'set', 'budget.max_calls', '50')[0], 0)
        self.assertEqual(self.cli('config', 'set', 'review.final_repair_max', '5')[0], 0)
        config, _ = self.repo.config()
        self.assertEqual(config['review']['final_repair_max'], 5)
        self.assertEqual(config['budget']['final_reserve_calls'], 11)
        self.assertEqual(config['budget']['max_calls'], 50)

    def test_large_context_is_complete_and_reachable_in_both_execution_modes(self):
        payload = {'task': self.task, 'schema': {}, 'brief': {},
                   'evidence': {'diff': 'ä' * 1_100_000, 'last_finding': 'retain me'}}
        for direct in (True, False):
            with self.subTest(direct=direct):
                home = self.root / ('direct-home' if direct else 'sandbox-home')
                prompt = worker_prompt('Reviewer instructions. ', payload, home, direct)
                self.assertLess(len(prompt), INLINE_CONTEXT_CHARS)
                expected = str(home / 'invocation-context.json') if direct else '/tmp/delivery-home/invocation-context.json'
                self.assertIn(expected, prompt)
                self.assertEqual(read_json(home / 'invocation-context.json'), payload)
                self.assertEqual((home / 'invocation-context.json').stat().st_mode & 0o777, 0o600)
                self.assertNotIn('retain me', prompt)

    def test_small_context_stays_inline_and_oversized_role_is_rejected(self):
        payload = {'task': self.task, 'evidence': {}}
        home = self.root / 'home'
        self.assertEqual(worker_prompt('role ', payload, home, True),
                         'role ' + json.dumps(payload, ensure_ascii=False))
        self.assertFalse(home.exists())
        with self.assertRaisesRegex(DeliveryError, 'INPUT_TOO_LARGE'):
            worker_prompt('x' * (INLINE_CONTEXT_CHARS + 1), payload, home, True)

    def test_native_failure_is_private_and_public_error_identifies_artifact(self):
        runner = self.runner()
        native = {'status': 'completed', 'exit_code': 1, 'seconds': 0.1,
                  'stdout': '', 'stderr': 'private-token: sample-secret; input_too_large'}
        with patch('delivery.runner.execute', return_value=native), \
                self.assertRaisesRegex(DeliveryError, 'private Diagnose: homes/') as error:
            runner.invoke('reviewer', copy.deepcopy(self.task))
        artifacts = list(runner.journal.path.glob('homes/*/native-failure.json'))
        self.assertEqual(len(artifacts), 1)
        self.assertEqual(read_json(artifacts[0])['stderr'], native['stderr'])
        self.assertEqual(artifacts[0].stat().st_mode & 0o777, 0o600)
        self.assertNotIn('sample-secret', str(error.exception))
        self.assertNotIn('sample-secret', (runner.journal.path / 'events.jsonl').read_text())

    def test_external_harness_versions_are_accepted_when_capabilities_match(self):
        for harness, binary in adapters.HARNESS_BINARIES.items():
            with self.subTest(harness=harness), patch('delivery.adapters.shutil.which', return_value='/project/bin/' + binary), \
                    patch('delivery.adapters.execute', side_effect=[
                        {'exit_code': 0, 'stdout': '999.0.0 (project harness)\n'},
                        {'exit_code': 0, 'stdout': '--json --output-schema --sandbox --json-schema --permission-mode --tools --session-id'},
                        {'exit_code': 0, 'stdout': '{}'},
                    ]) as execute_mock:
                result = adapters.probe(harness)
                self.assertEqual(result['version'], '999.0.0 (project harness)')
                self.assertIn('headless', result['capabilities'])
                self.assertEqual(result['diagnostics'], [])
                self.assertEqual(execute_mock.call_args_list[0].args[0][0], '/project/bin/' + binary)

    def test_external_harness_without_required_flags_is_rejected(self):
        for harness in adapters.HARNESS_BINARIES:
            with self.subTest(harness=harness), patch('delivery.adapters.shutil.which', return_value='/project/bin/harness'), \
                    patch('delivery.adapters.execute', side_effect=[
                        {'exit_code': 0, 'stdout': '999.0.0'},
                        {'exit_code': 0, 'stdout': '--help'},
                    ]):
                result = adapters.probe(harness)
                self.assertEqual(result['capabilities'], [])
                self.assertIn('missing-headless-flags', result['diagnostics'])

    def test_missing_or_broken_external_harness_is_rejected(self):
        with patch('delivery.adapters.shutil.which', return_value=None):
            result = adapters.probe('codex')
        self.assertFalse(result['installed'])
        self.assertEqual(result['capabilities'], [])
        for version in ({'exit_code': 1, 'stdout': ''}, {'exit_code': 0, 'stdout': ''}):
            with self.subTest(version=version), patch('delivery.adapters.shutil.which', return_value='/project/bin/codex'), \
                    patch('delivery.adapters.execute', return_value=version):
                result = adapters.probe('codex')
                self.assertEqual(result['capabilities'], [])
                self.assertIn('version-probe-failed', result['diagnostics'])

    def test_help_outside_git_has_no_side_effects(self):
        with tempfile.TemporaryDirectory() as temporary:
            p = subprocess.run([sys.executable,str(SKILL/'scripts/agent-delivery'),'help','config'],cwd=temporary,capture_output=True)
            self.assertEqual(p.returncode,0)
            self.assertEqual(list(Path(temporary).iterdir()),[])

    def test_setup_and_second_use_and_abort(self):
        initial,_ = self.repo.config()
        prompts=[]
        def ask(prompt):
            prompts.append(prompt)
            return 'ja' if prompt.startswith('Alle') else ''
        with contextlib.redirect_stdout(io.StringIO()):
            result=setup(self.repo,initial,ask)
        self.assertTrue(result['configured']); self.assertGreater(len(prompts),10)
        self.assertTrue(self.repo.config()[0]['configured'])
        original=self.repo.config_path.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(DeliveryError):
            setup(self.repo,result,lambda _: (_ for _ in ()).throw(EOFError()))
        self.assertEqual(original,self.repo.config_path.read_bytes())

    def test_noninteractive_first_run_requires_configuration(self):
        atomic_json(self.root/'task.json',self.task)
        code,_,err=self.cli('run','--task-file','task.json')
        self.assertEqual(code,3); self.assertIn('CONFIG_REQUIRED',err)
        self.assertFalse((self.repo.data/'runs').exists())

    def test_config_import_set_and_invalid_preserves_file(self):
        atomic_json(self.root/'import.json',self.config)
        self.assertEqual(self.cli('config','--file','import.json','--accept-defaults')[0],0)
        self.assertEqual(self.cli('config','set','budget.max_calls','30')[0],0)
        before=self.repo.config_path.read_bytes()
        for key,value in [('budget.max_calls','"30"'),('unexpected','1'),('configured','true')]:
            self.assertEqual(self.cli('config','set',key,value)[0],2)
            self.assertEqual(before,self.repo.config_path.read_bytes())
        self.assertEqual(self.repo.config()[0]['budget']['max_calls'],30)

    def test_merge_arrays_null_and_team_consent(self):
        self.assertEqual(merge({'a':{'x':1,'y':[1]}},{'a':{'x':None,'y':[2]}}),{'a':{'x':None,'y':[2]}})
        atomic_json(self.repo.config_path,split_config(self.config)[0])
        self.assertFalse(self.repo.config()[0]['configured'])
        self.repo.config_path.parent.mkdir(parents=True,exist_ok=True)
        self.repo.config_path.write_text('{')
        with self.assertRaises(DeliveryError): self.repo.config()
        self.assertEqual(self.repo.config_path.read_text(),'{')

    def test_worktrees_share_common_config_and_lock(self):
        # An unborn linked worktree is supported by git worktree add --orphan.
        sibling=self.root.parent/(self.root.name+'-linked')
        p=subprocess.run(['git','worktree','add','--orphan','-b','linked',str(sibling)],cwd=self.root,capture_output=True)
        if p.returncode: self.skipTest('Git does not support orphan linked worktrees')
        self.addCleanup(lambda: subprocess.run(['git','worktree','remove','--force',str(sibling)],cwd=self.root,capture_output=True))
        other=Repository(sibling)
        self.assertEqual(other.data,self.repo.data)
        with RepoLock(self.repo,'first'):
            with self.assertRaises(DeliveryError):
                with RepoLock(other,'second'): pass

    def test_snapshot_tracks_untracked_unstaged_not_logs(self):
        first=snapshot(self.root)
        (self.root/'new.py').write_text('x=1\n')
        second=snapshot(self.root); self.assertNotEqual(first,second)
        (self.root/'.local').mkdir(); (self.root/'.local/log').write_text('log')
        self.assertEqual(second,snapshot(self.root))
        (self.root/'new.py').write_text('x=2\n'); self.assertNotEqual(second,snapshot(self.root))

    def test_complete_e2e_with_review_repair_and_final(self):
        runner=self.runner()
        with RepoLock(self.repo,'test-run'):
            run_guarded(runner)
            self.assertEqual(runner.s['status'],'NEEDS_SUPERVISOR')
            self.assertEqual(runner.s['counters']['calls'],0)
            self.plan(runner); run_guarded(runner)
            self.assertEqual(runner.s['status'],'NEEDS_SUPERVISOR')
            self.assertEqual((self.root/'value.txt').read_text(),'2\n')
            self.continue_(runner); run_guarded(runner)
        self.assertEqual(runner.s['status'],'PASSED',runner.s['reason'])
        self.assertEqual((self.root/'value.txt').read_text(),'1\n')
        self.assertEqual(runner.s['counters']['repairs'],1)
        self.assertEqual(runner.s['counters']['calls'],5)
        self.assertTrue(all(c[0]=='cheap' for c in runner.adapters.calls))
        self.assertIsNone(runner.adapters.calls[-1][2])
        self.assertEqual(runner.s['final_snapshot'],snapshot(self.root))
        events=(runner.journal.path/'events.jsonl').read_text()
        self.assertNotIn('reasoning',events)

    def test_failed_last_repair_is_blocked(self):
        config=copy.deepcopy(self.config);config['repair'].update(regular_hard=1,regular_soft=1,max_total=1)
        runner=self.runner('never-fix',config)
        with RepoLock(self.repo,'test-run'):
            self.plan(runner);run_guarded(runner)
            self.continue_(runner);run_guarded(runner)
        self.assertEqual(runner.s['status'],'BLOCKED')
        self.assertEqual(runner.s['counters']['repairs'],1)
        self.assertNotEqual(runner.s['status'],'PASSED')

    def test_invalid_report_and_exit_error_never_import(self):
        for scenario in ('invalid','nonzero'):
            with self.subTest(scenario=scenario):
                runner=self.runner(scenario)
                with RepoLock(self.repo,'test-run'):
                    self.plan(runner);run_guarded(runner)
                self.assertEqual(runner.s['status'],'FAILED')
                self.assertEqual((self.root/'value.txt').read_text(),'0\n')

    def test_budget_reservation_keeps_final_reserve(self):
        runner=self.runner()
        runner.s['counters']['calls']=21
        with self.assertRaises(DeliveryError) as caught: runner.reserve('implementer')
        self.assertEqual(caught.exception.code,6)
        runner.reserve('final_reviewer',final=True)
        self.assertEqual(runner.journal.load()['counters']['calls'],22)

    def test_replan_preserves_counters_and_criteria(self):
        runner=self.runner();runner.s['counters'].update(calls=6,repairs=2)
        self.plan(runner)
        self.assertEqual(runner.s['counters']['calls'],6)
        bad=copy.deepcopy(self.task);bad['acceptance_criteria']=['weakened']
        with self.assertRaises(DeliveryError): runner.decision({'action':'plan','snapshot':runner.s['snapshot'],'reason':'bad','packages':[bad]})

    def test_strict_cost_rejects_before_calls(self):
        runner=self.runner();runner.c['budget'].update(mode='strict_cost',max_cost=10,final_reserve_cost=2)
        for resource in runner.c['resources']:resource['pricing']['currency']='USD'
        with self.assertRaises(DeliveryError) as caught:runner.preflight()
        self.assertEqual(caught.exception.code,4);self.assertEqual(runner.s['counters']['calls'],0)

    def test_missing_final_resource_blocks_before_write(self):
        runner=self.runner();runner.c['roles']['final_reviewer']['candidates']=[]
        run_guarded(runner)
        self.assertEqual(runner.s['status'],'BLOCKED');self.assertEqual(runner.s['counters']['calls'],0)

    def test_soft_limit_and_unjustified_premium(self):
        runner=self.runner();runner.s['counters']['regular']=3
        with self.assertRaises(DeliveryError):runner.reserve('implementer',repair=True)
        with self.assertRaises(DeliveryError):runner.choose('implementer','expensive')
        self.plan(runner)
        with self.assertRaises(DeliveryError):runner.decision({'action':'continue','snapshot':runner.s['snapshot'],'reason':'raise','soft_limits':{'regular':11}})

    def test_path_traversal_rejected(self):
        for value in ('../outside','/tmp/outside'):
            task=copy.deepcopy(self.task);task['write_scope']=[value]
            with self.assertRaises(DeliveryError):new_state(self.repo,self.config,task,'test')
        with self.assertRaises(DeliveryError):Journal(self.repo,'../escape')

    def test_parser_requires_native_final_and_filters_reasoning(self):
        lines='partial\n'+json.dumps({'type':'item.completed','item':{'type':'reasoning','text':'private'}})+'\n'
        self.assertIsNone(adapters.parse('codex',lines)['report'])
        self.assertIsNone(adapters.parse('deepseek-harness','{"type":"session","sessionId":"x"}\n')['report'])
        self.assertIsNone(adapters.parse('claude-code','{"type":"result","subtype":"error","is_error":true,"result":"{}"}')['report'])

    def test_direct_worker_uses_copy_without_sandbox(self):
        self.config['execution']['mode'] = 'direct'
        runner = self.runner()
        with patch.object(runner.sandbox, 'command', side_effect=AssertionError('sandbox used')):
            runner.invoke('implementer', runner.s['task'])
        self.assertEqual((self.root / 'value.txt').read_text(), '2\n')

    def test_direct_check_inherits_environment_and_respects_cwd(self):
        self.config['execution']['mode'] = 'direct'
        (self.root / 'sub').mkdir()
        (self.root / 'sub/input').write_text('copy input')
        self.config['verification']['checks'] = [{
            'id': 'direct-check', 'program': sys.executable,
            'args': ['-c', "import os;from pathlib import Path;assert Path('input').read_text()=='copy input';import subprocess;assert 'sub/input' in subprocess.check_output(['git','ls-files','--full-name'],text=True);assert os.environ['DIRECT_TEST_SOCKET']=='unix:///example.sock';Path('temporary').touch()"],
            'cwd': 'sub', 'required': True, 'timeout_minutes': 1}]
        runner = self.runner()
        with patch.dict(os.environ, {'DIRECT_TEST_SOCKET': 'unix:///example.sock'}), patch.object(runner.sandbox, 'command', side_effect=AssertionError('sandbox used')):
            self.assertTrue(runner.checks())
        self.assertFalse((self.root / 'sub/temporary').exists())

    def test_direct_dependencies_resolve_copied_workspace_and_stay_independent(self):
        import shutil
        if not shutil.which('node'):
            self.skipTest('Node is required for workspace module resolution')
        package = self.root / 'packages/lib'
        package.mkdir(parents=True)
        (package / 'package.json').write_text('{"name":"local-lib","main":"index.js"}')
        (package / 'index.js').write_text('module.exports="original"')
        modules = self.root / 'node_modules'; modules.mkdir()
        (modules / 'local-lib').symlink_to('../packages/lib')
        external = modules / 'external'; external.mkdir()
        (external / 'index.js').write_text('module.exports="dependency"')
        nested = self.root / 'apps/client/node_modules'; nested.mkdir(parents=True)
        (self.root / 'apps/client/main.js').write_text('')
        (nested / 'local-lib').symlink_to(package)  # absolute workspace link
        runner = self.runner()
        with tempfile.TemporaryDirectory(dir=self.repo.common) as tmp:
            source = Path(tmp) / 'source'; source.mkdir()
            copy_source(self.root, source, files(self.root))
            runner.prepare_direct(source)
            (source / 'packages/lib/index.js').write_text('module.exports="changed"')
            for cwd in (source, source / 'apps/client'):
                result = subprocess.check_output(['node', '-e', "console.log(require('local-lib'))"], cwd=cwd, text=True)
                self.assertEqual(result.strip(), 'changed')
            (source / 'node_modules/external/index.js').write_text('module.exports="new dependency"')
            self.assertEqual((external / 'index.js').read_text(), 'module.exports="dependency"')
        self.assertEqual((package / 'index.js').read_text(), 'module.exports="original"')

    def test_direct_dependencies_preserve_relative_external_links(self):
        runner = self.runner()
        with tempfile.TemporaryDirectory() as tmp:
            external = Path(tmp) / 'external'; external.mkdir()
            tool = external / 'tool'
            tool.write_text('#!/bin/sh\necho external-tool\n'); tool.chmod(0o755)
            (external / 'index.js').write_text('module.exports="external"')
            modules = self.root / 'node_modules'; (modules / '.bin').mkdir(parents=True)
            (modules / 'linked-package').symlink_to(os.path.relpath(external, modules))
            (modules / '.bin/linked-tool').symlink_to(os.path.relpath(tool, modules / '.bin'))
            with tempfile.TemporaryDirectory(dir=self.repo.common) as work:
                source = Path(work) / 'source'; source.mkdir()
                copy_source(self.root, source, files(self.root))
                runner.prepare_direct(source)
                self.assertEqual((source / 'node_modules/linked-package').resolve(), external)
                output = subprocess.check_output([str(source / 'node_modules/.bin/linked-tool')], text=True)
                self.assertEqual(output.strip(), 'external-tool')

    def test_direct_mode_broker_receives_only_manifested_source(self):
        runner = self.broker_runner()
        runner.direct = True
        def strict_broker(check, source, base, manifest, timeout, evidence_dir=None):
            self.assertEqual(copy_manifest(source), manifest)
            self.assertFalse((source / '.git').exists())
            self.assertFalse((source / 'node_modules').exists())
            return {'exit_code': 0, 'status': 'completed', 'seconds': 0,
                    'stdout': '', 'stderr': ''}
        with patch.object(runner, 'broker_check', side_effect=strict_broker) as broker:
            self.assertTrue(runner.checks())
            broker.assert_called_once()

    def test_direct_mode_requires_local_consent(self):
        (self.root / '.agent-delivery').mkdir()
        atomic_json(self.root / '.agent-delivery/config.json', {'execution': {'mode': 'direct'}})
        save_local(self.repo, {'configured': True, 'execution': {'mode': 'sandbox'}})
        with self.assertRaisesRegex(DeliveryError, 'lokale Zustimmung'):
            self.repo.config()
        self.config['execution']['mode'] = 'direct'
        save_config(self.repo, self.config, approve=True)
        self.assertEqual(self.repo.config()[0]['execution']['mode'], 'direct')

    def test_direct_codex_has_real_home_and_bypass_flag(self):
        home = self.root / 'home'; home.mkdir()
        resource = {**self.config['resources'][0], 'availability': 'ready'}
        with patch('delivery.adapters.shutil.which', return_value='/bin/codex'):
            command = adapters.argv(resource, 'implementer', home, direct=True)
        self.assertIn('--dangerously-bypass-approvals-and-sandbox', command)
        self.assertNotIn('--sandbox', command)
        self.assertIn(str(home / 'report.schema.json'), command)

    def test_timeout_kills_owned_child_group(self):
        script='import os,time; p=os.fork(); print(os.getpid(),flush=True); time.sleep(60)'
        result=execute([sys.executable,'-c',script],self.root,timeout=.2)
        self.assertEqual(result['status'],'timed-out')
        for pid in result['stdout'].split():
            self.assertIsNone(identity(int(pid)))

    def test_shell_characters_remain_data(self):
        text='$(touch PWNED); `touch PWNED`'
        result=execute([sys.executable,'-c','import sys;print(sys.stdin.read())'],self.root,prompt=text)
        self.assertEqual(result['stdout'].strip(),text);self.assertFalse((self.root/'PWNED').exists())

    def test_real_sandbox_rejects_shell_write(self):
        sandbox=Sandbox()
        if not sandbox.probe():self.skipTest('Host denies Bubblewrap user namespaces; fail-closed path separately tested')
        source=self.root/'copy';source.mkdir();(source/'value.txt').write_text('original')
        home=self.root/'home';home.mkdir()
        command=sandbox.command([sys.executable,'-c','from pathlib import Path;Path("value.txt").write_text("bad")'],self.root,source,home)
        result=execute(command,self.root)
        self.assertNotEqual(result['exit_code'],0);self.assertEqual((source/'value.txt').read_text(),'original')

    def test_e2e_executes_checks_in_copy_and_rechecks_final(self):
        runner=self.runner()
        runner.c['verification']['no_checks_reason']=None
        runner.c['verification']['checks']=[{'id':'value','program':sys.executable,
            'args':['-c','from pathlib import Path; assert Path("value.txt").read_text()=="1\\n"'],
            'cwd':'.','required':True,'timeout_minutes':1}]
        with RepoLock(self.repo,'test-run'):
            self.plan(runner);run_guarded(runner)
            self.assertEqual(runner.s['status'],'NEEDS_SUPERVISOR',runner.s['reason'])
            self.assertEqual(runner.s['checks'][0]['status'],'failed')
            self.continue_(runner);run_guarded(runner)
        self.assertEqual(runner.s['status'],'PASSED',runner.s['reason'])
        self.assertEqual(runner.s['checks'][0]['snapshot'],snapshot(self.root))
        self.assertEqual(runner.s['checks'][0]['exit_code'],0)
        events=[json.loads(line) for line in (runner.journal.path/'events.jsonl').read_text().splitlines()]
        self.assertEqual(len([e for e in events if e['type']=='check']),3)

    def broker_fixture(self, response='valid'):
        installation = tempfile.TemporaryDirectory()
        self.addCleanup(installation.cleanup)
        program = Path(installation.name) / 'broker'
        program.write_text('#!' + sys.executable + '\n' + """
import hashlib,json,os,sys,time
from pathlib import Path
request=json.load(sys.stdin)
assert 'DEEPSEEK_API_KEY' not in os.environ
assert 'DOCKER_HOST' not in os.environ
source=Path(request['source'])
assert (source/'value.txt').read_text() == '0\\n'
assert request['manifest']['value.txt']['hash'] == hashlib.sha256(b'0\\n').hexdigest()
r={'version':1,'request_id':request['request_id'],'snapshot':request['snapshot'],
   'check_id':request['check']['id'],'status':'passed','evidence_sha256':'a'*64}
""" + {
            'valid': 'print(json.dumps(r))',
            'stale': "r['snapshot']='b'*64; print(json.dumps(r))",
            'replayed': "r['request_id']='old'; print(json.dumps(r))",
            'wrong-check': "r['check_id']='other'; print(json.dumps(r))",
            'failed': "r['status']='failed'; print(json.dumps(r))",
            'nonzero': 'print(json.dumps(r)); sys.exit(1)',
            'malformed': 'print("not a receipt")',
            'empty': 'pass',
            'timeout': 'time.sleep(2)',
        }[response] + '\n')
        return {'program': str(program), 'sha256': hashlib.sha256(program.read_bytes()).hexdigest()}

    def broker_runner(self, response='valid'):
        runner = self.runner()
        runner.c['verification']['broker'] = self.broker_fixture(response)
        runner.c['verification']['checks'] = [{'id':'external-test','executor':'broker',
            # This deliberately untrusted command must never run on the host.
            'program':'untrusted-project-command','args':[],'cwd':'.',
            'required':True,'timeout_minutes':1}]
        runner.c['verification']['no_checks_reason'] = None
        return runner

    def test_broker_receipt_is_bound_to_check_snapshot_and_invocation(self):
        runner = self.broker_runner()
        with patch.dict(os.environ, {'DEEPSEEK_API_KEY':'not-forwarded', 'DOCKER_HOST':'not-forwarded'}):
            self.assertTrue(runner.checks())
        self.assertEqual(runner.s['checks'][0]['status'], 'passed')
        evidence = list((runner.journal.path/'check-evidence').glob('*.json'))
        self.assertEqual(len(evidence), 1)
        receipt = read_json(evidence[0])
        self.assertTrue(receipt['receipt_valid'])
        self.assertEqual(receipt['snapshot'], snapshot(self.root))
        self.assertEqual(receipt['broker_sha256'], runner.c['verification']['broker']['sha256'])
        self.assertEqual((self.root/'value.txt').read_text(), '0\n')

    def test_broker_rejects_missing_stale_replayed_failed_or_invalid_receipts(self):
        for response in ('stale','replayed','wrong-check','failed','nonzero','malformed','empty'):
            with self.subTest(response=response):
                runner = self.broker_runner(response)
                self.assertFalse(runner.checks())
                self.assertEqual(runner.s['checks'][0]['status'], 'failed')

    def test_broker_cannot_validate_an_externally_changed_original(self):
        runner = self.broker_runner()
        original = runner.broker_check
        def changed_original(*args, **kwargs):
            result = original(*args, **kwargs)
            (self.root/'value.txt').write_text('external edit')
            return result
        with patch.object(runner, 'broker_check', changed_original):
            with self.assertRaisesRegex(DeliveryError, 'externer Edit'):
                runner.checks()

    def test_broker_timeout_fails_even_without_receipt(self):
        runner = self.broker_runner('timeout')
        runner.c['verification']['checks'][0]['timeout_minutes'] = .001
        self.assertFalse(runner.checks())
        self.assertNotEqual(runner.s['checks'][0]['exit_code'], 0)

    def test_broker_requires_pinned_external_installation_and_local_consent(self):
        runner = self.broker_runner()
        config = runner.c
        validate(config, self.root)
        program = Path(config['verification']['broker']['program'])
        program.write_text('changed')
        with self.assertRaises(DeliveryError):
            runner.checks()
        config['verification']['broker'] = self.broker_fixture()
        atomic_json(self.repo.config_path,split_config(config)[0])
        save_local(self.repo, {'broker_program': config['verification']['broker']['program']})
        save_local(self.repo, {'configured': True, 'broker_program': config['verification']['broker']['program']})
        with self.assertRaisesRegex(DeliveryError, 'lokale Zustimmung'):
            self.repo.config()
        save_config(self.repo, config, approve=True)
        self.assertTrue(self.repo.config()[0]['configured'])
        config['verification']['broker']['program'] = str(self.root/'value.txt')
        with self.assertRaises(DeliveryError):
            validate(config, self.root)
        config['verification']['broker'] = None
        with self.assertRaises(DeliveryError):
            validate(config, self.root)

    def test_cli_can_inspect_and_explicitly_approve_inherited_broker(self):
        config = self.broker_runner().c
        atomic_json(self.repo.config_path,split_config(config)[0])
        save_local(self.repo, {'broker_program': config['verification']['broker']['program']})
        save_local(self.repo, {'configured': True, 'broker_program': config['verification']['broker']['program']})
        code, output, err = self.cli('config', 'show', '--json')
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(output)['effective']['verification'], config['verification'])
        # Inspection and unrelated configuration edits cannot authorize execution.
        with self.assertRaisesRegex(DeliveryError, 'lokale Zustimmung'):
            self.repo.config()
        before = self.repo.config_path.read_bytes()
        self.assertEqual(self.cli('config','set','language','"en"')[0], 2)
        self.assertEqual(self.repo.config_path.read_bytes(), before)
        atomic_json(self.root/'approved.json', config)
        code, _, err = self.cli('config','--file',str(self.root/'approved.json'),'--accept-defaults')
        self.assertEqual(code, 0, err)
        self.assertEqual(self.repo.config()[0]['verification'], config['verification'])

    def test_run_config_file_can_approve_inherited_broker(self):
        config = self.broker_runner().c
        atomic_json(self.repo.config_path,split_config(config)[0])
        save_local(self.repo, {'broker_program': config['verification']['broker']['program']})
        atomic_json(self.root/'approved.json', config)
        atomic_json(self.root/'task.json', self.task)
        def factory(repo, journal, state):
            return Runner(repo, journal, state, FakeSandbox(), FakeAdapters())
        with patch('delivery.cli.Runner', factory):
            code, output, err = self.cli('run','--task-file','task.json',
                '--config-file','approved.json','--accept-defaults')
        self.assertEqual(code, 5, err)
        # Import acknowledgement precedes the run's JSON status.
        self.assertEqual(json.loads(output[output.index('{'):])['status'], 'NEEDS_SUPERVISOR')
        self.assertEqual(self.repo.config()[0]['verification'], config['verification'])

    def test_cli_can_correct_unavailable_broker_without_running_it(self):
        config = self.broker_runner().c
        Path(config['verification']['broker']['program']).unlink()
        atomic_json(self.repo.config_path,split_config(config)[0])
        save_local(self.repo, {'broker_program': config['verification']['broker']['program']})
        self.assertEqual(self.cli('config','show','--json')[0], 0)
        with self.assertRaises(DeliveryError):
            self.repo.config()
        replacement = {'verification': {'broker': None, 'checks': [],
                       'no_checks_reason': 'Explicit fixture replacement'}}
        atomic_json(self.root/'replacement.json', replacement)
        code, _, err = self.cli('config','--file',str(self.root/'replacement.json'),'--accept-defaults')
        self.assertEqual(code, 0, err)
        self.assertEqual(self.repo.config()[0]['verification']['checks'], [])

    def test_final_repair_has_independent_recheck(self):
        runner=self.runner('final-repair')
        with RepoLock(self.repo,'test-run'):
            self.plan(runner);run_guarded(runner)
            self.assertEqual(runner.s['next_phase'],'FINAL_REPAIR')
            self.continue_(runner);run_guarded(runner)
        self.assertEqual(runner.s['status'],'PASSED',runner.s['reason'])
        self.assertEqual(runner.s['counters']['final_repairs'],1)
        final_calls=[c for c in runner.adapters.calls if c[1]=='final_reviewer']
        self.assertEqual(len(final_calls),2)
        self.assertTrue(all(c[2] is None for c in final_calls))

    def test_resume_external_edit_invalidates_passed_preserves_budget(self):
        runner=self.runner()
        with RepoLock(self.repo,'test-run'):
            self.plan(runner);run_guarded(runner)
            self.continue_(runner);run_guarded(runner)
        calls=runner.s['counters']['calls']
        (self.root/'value.txt').write_text('external edit\n')
        def factory(repo,journal,state):return Runner(repo,journal,state,FakeSandbox(),FakeAdapters())
        with patch('delivery.cli.Runner',factory),patch('delivery.cli.adapters.probe',FakeAdapters().probe):
            code,out,err=self.cli('resume','test-run')
        self.assertEqual(code,5,err)
        state=runner.journal.load()
        self.assertEqual(state['status'],'NEEDS_SUPERVISOR')
        self.assertEqual(state['counters']['calls'],calls)
        self.assertIsNone(state['final_snapshot'])
        self.assertEqual((self.root/'value.txt').read_text(),'external edit\n')

    def test_resume_review_interrupt_does_not_restart_writer(self):
        runner=self.runner()
        with RepoLock(self.repo,'test-run'):
            self.plan(runner)
            runner.transition('REVIEW')
            runner.transition('INTERRUPTED')
        self.assertEqual(runner.s['next_phase'],'REVIEW')
        decision={'action':'continue','snapshot':runner.s['snapshot'],'reason':'Resume interrupted read-only review'}
        atomic_json(self.repo.data/'decision.json',decision)
        fake=FakeAdapters()
        def factory(repo,journal,state):return Runner(repo,journal,state,FakeSandbox(),fake)
        with patch('delivery.cli.Runner',factory),patch('delivery.cli.adapters.probe',fake.probe):
            code,_,err=self.cli('resume','test-run','--decision',str(self.repo.data/'decision.json'))
        self.assertEqual(code,5,err)
        self.assertEqual(fake.calls[0][1],'reviewer')
        self.assertFalse(any(c[1]=='implementer' for c in fake.calls))

    def test_invalid_plan_is_rejected_by_attached_supervisor_contract(self):
        for packages in (None, []):
            runner = self.runner()
            with self.assertRaises(DeliveryError):
                runner.decision({'action': 'plan', 'snapshot': runner.s['snapshot'],
                                 'reason': 'Invalid plan', 'packages': packages})
            self.assertEqual(runner.s['counters']['calls'], 0)

    def test_codex_decision_wire_schema_and_null_normalization(self):
        from delivery.config import schema_check
        import jsonschema
        schema = read_json(SKILL / 'contracts/decision.schema.json')
        original = copy.deepcopy(schema)
        home = self.root / '.local' / 'codex-home'
        home.mkdir(parents=True)
        with patch('delivery.adapters.shutil.which', return_value='/usr/bin/codex'):
            argv = adapters.argv(self.config['resources'][0], 'supervisor', home,
                                 schema=schema, direct=True)
        self.assertIn('--output-schema', argv)
        wire = read_json(home / 'report.schema.json')
        def check_objects(node):
            if isinstance(node, dict):
                if node.get('type') == 'object':
                    self.assertEqual(set(node['required']), set(node['properties']))
                    self.assertFalse(node['additionalProperties'])
                for value in node.values():
                    check_objects(value)
            elif isinstance(node, list):
                for value in node:
                    check_objects(value)
        check_objects(wire)
        runner = self.runner()
        value = {key: None for key in schema['properties']}
        value.update(action='continue', snapshot=runner.s['snapshot'], reason='Continue')
        value['soft_limits'] = {'regular': 4, 'escalated': None}
        jsonschema.validate(value, wire)
        normalized = adapters.normalize_codex_optional(value, schema)
        schema_check(normalized, 'contracts/decision.schema.json')
        self.assertEqual(normalized['soft_limits'], {'regular': 4})
        self.assertNotIn('resource', normalized)
        self.plan(runner)
        runner.decision(normalized)
        self.assertEqual(runner.s['soft']['regular'], 4)
        self.assertEqual(schema, original)
        invalid = dict(value, reason=None)
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(invalid, wire)

    def test_import_keeps_code_and_discards_unreported_ignored_artifact(self):
        (self.root / '.gitignore').write_text('*.tsbuildinfo\n')
        runner = self.runner('ignored-artifact')
        self.plan(runner)
        runner.drive()
        self.assertEqual((self.root / 'value.txt').read_text(), '2\n')
        self.assertFalse((self.root / 'cache.tsbuildinfo').exists())
        self.assertIn('ignored_worker_artifacts', (runner.journal.path / 'events.jsonl').read_text())

    def test_only_new_ignored_regular_artifacts_are_disposable(self):
        from delivery.runner import ignored_additions
        (self.root / '.gitignore').write_text('*.tsbuildinfo\n')
        before = {'tracked.tsbuildinfo': {'kind': 'file'}}
        after = {**before, 'new.tsbuildinfo': {'kind': 'file'},
                 'link.tsbuildinfo': {'kind': 'symlink'}, 'code.ts': {'kind': 'file'}}
        self.assertEqual(ignored_additions(self.root, before, after), {'new.tsbuildinfo'})

    def test_attached_budget_profile_and_removed_supervisor_option(self):
        save_config(self.repo, self.config, approve=True)
        self.assertNotEqual(self.cli('config', 'profile', 'autonomous', '--supervisor-resource', 'cheap')[0], 0)
        code, _, err = self.cli('config', 'profile', 'autonomous')
        self.assertEqual(code, 0, err)
        config, _ = self.repo.config()
        self.assertNotIn('supervisor', config)
        self.assertNotIn('final_supervisor_calls', config['budget'])
        self.assertEqual(config['budget']['max_calls'], 80)
        self.assertGreaterEqual(config['budget']['final_reserve_calls'], 1 + 2 * config['review']['final_repair_max'])
        self.assertEqual(config['verification'], self.config['verification'])
        self.assertEqual(config['roles'], self.config['roles'])

    def test_evidence_capacity_fails_before_reserving_a_worker_call(self):
        runner=self.runner()
        with patch('delivery.runner.ensure_capacity',side_effect=DeliveryError('EVIDENCE_LIMIT',5)):
            with self.assertRaises(DeliveryError):runner.invoke('implementer',runner.s['task'])
        self.assertEqual(runner.s['counters']['calls'],0)

    def test_completion_record_requires_final_verified_snapshot(self):
        runner = self.runner()
        runner.transition('PASSED')
        self.assertFalse((runner.journal.path / 'completion.json').exists())
        runner.s['final_snapshot'] = runner.s['snapshot']
        runner.transition('PASSED')
        record = read_json(runner.journal.path / 'completion.json')
        self.assertEqual(record['snapshot'], runner.s['snapshot'])
        self.assertEqual(record['counters'], runner.s['counters'])
        self.assertIn('remaining_lifecycle', record)

    def test_final_replanning_preserves_final_phase_and_repair_count(self):
        runner = self.runner()
        runner.s.update(final_context=True)
        runner.s['counters']['final_repairs'] = 1
        self.plan(runner)
        self.assertEqual(runner.s['next_phase'], 'FINAL_REPAIR')
        self.assertEqual(runner.s['counters']['final_repairs'], 1)

    def test_final_plan_limits_worker_scope_and_goal(self):
        runner = self.runner()
        runner.s['final_context'] = True
        task = copy.deepcopy(self.task)
        task.update(goal='Narrow repair', write_scope=['value.txt'])
        runner.decision({'action': 'plan', 'snapshot': runner.s['snapshot'], 'reason': 'Narrow', 'packages': [task]})
        with patch.object(runner, 'preflight'), patch.object(runner, 'invoke', side_effect=RuntimeError('captured')) as invoke:
            with self.assertRaisesRegex(RuntimeError, 'captured'):
                runner.drive()
        self.assertEqual(invoke.call_args.args[1]['write_scope'], ['value.txt'])
        self.assertEqual(invoke.call_args.args[1]['goal'], 'Narrow repair')

    def test_external_change_after_final_limit_rechecks_without_repair(self):
        runner = self.runner()
        runner.s.update(status='INTERRUPTED', next_phase='FINAL_REVIEW', final_context=True)
        runner.s['counters']['final_repairs'] = runner.c['review']['final_repair_max']
        runner.save()
        (self.root / 'value.txt').write_text('external correction')
        with patch('delivery.cli.Runner.preflight'), patch('delivery.cli.run_guarded', side_effect=lambda r, prepare=None: (prepare() if prepare else None, r.s)[1]):
            self.cli('resume', 'test-run')
        state = runner.journal.load()
        self.assertEqual(state['status'], 'NEEDS_SUPERVISOR')
        self.assertEqual(state['next_phase'], 'CHECK')
        self.assertEqual(state['after_check'], 'PRE_FINAL_CHECK')

    def test_interrupted_final_writer_returns_to_final_repair(self):
        runner = self.runner()
        runner.s.update(status='FAILED', next_phase='FINAL_REPAIR',
                        final_context=True, inflight_phase='FINAL_REPAIR')
        runner.save()
        with patch('delivery.cli.Runner.preflight'), patch('delivery.cli.run_guarded', side_effect=lambda r, prepare=None: (prepare() if prepare else None, r.s)[1]):
            self.cli('resume', 'test-run')
        self.assertEqual(runner.journal.load()['next_phase'], 'CHECK')
        self.assertEqual(runner.journal.load()['after_check'], 'PRE_FINAL_CHECK')

    def test_limit_only_reload_preserves_phase_plan_and_counters(self):
        runner = self.runner()
        self.plan(runner)
        runner.s.update(status='NEEDS_SUPERVISOR', next_phase='FINAL_REPAIR')
        runner.s['counters'].update(calls=7, final_repairs=1)
        runner.save()
        updated = copy.deepcopy(self.config)
        updated['budget']['max_calls'] = 50
        updated['budget']['final_reserve_calls'] = 11
        updated['review']['final_repair_max'] = 5
        updated['repair']['regular_hard'] = 15
        save_config(self.repo, updated, approve=True)
        # Isolate policy adoption from the separately tested source-change gate.
        runner.s['snapshot'] = snapshot(self.root)
        runner.save()
        with patch('delivery.cli.Runner.preflight'), patch('delivery.cli.run_guarded', side_effect=lambda r, prepare=None: (prepare() if prepare else None, r.s)[1]):
            self.cli('resume', 'test-run', '--use-current-config')
        state = runner.journal.load()
        self.assertEqual(state['next_phase'], 'FINAL_REPAIR')
        self.assertEqual(state['tasks'], runner.s['tasks'])
        self.assertEqual(state['counters']['calls'], 7)
        self.assertEqual(state['counters']['final_repairs'], 1)

    def test_config_change_does_not_mutate_frozen_run(self):
        runner=self.runner()
        save_config(self.repo,self.config,approve=True)
        self.assertEqual(self.cli('config','set','budget.max_calls','40')[0],0)
        self.assertEqual(runner.journal.load()['config']['budget']['max_calls'],24)

    def test_repeated_findings_require_diagnosis_or_replan(self):
        runner=self.runner('never-fix')
        with RepoLock(self.repo,'test-run'):
            self.plan(runner);run_guarded(runner)
            self.continue_(runner);run_guarded(runner)
            with self.assertRaises(DeliveryError):self.continue_(runner)
        self.assertEqual(runner.s['status'],'NEEDS_SUPERVISOR')

    def test_no_checks_without_explanation_blocks(self):
        runner=self.runner();runner.c['verification']['no_checks_reason']=None
        run_guarded(runner)
        self.assertEqual(runner.s['status'],'BLOCKED')
        self.assertEqual(runner.s['counters']['calls'],0)

    def test_estimated_unknown_cost_blocks_next_call(self):
        runner=self.runner();runner.c['budget'].update(mode='estimated_cost',max_cost=10,final_reserve_cost=2)
        runner.s['unknown_cost_calls']=1
        with self.assertRaises(DeliveryError) as error:runner.reserve('implementer')
        self.assertEqual(error.exception.code,6)

    def test_cancel_paused_preserves_counters(self):
        runner=self.runner();runner.s['counters']['calls']=3;runner.save()
        code,_,err=self.cli('cancel','test-run')
        self.assertEqual(code,0,err)
        s=runner.journal.load();self.assertEqual(s['status'],'CANCELLED');self.assertEqual(s['counters']['calls'],3)

    def test_successful_exit_without_report_is_not_success(self):
        data='{"type":"turn.completed","usage":{"input_tokens":2}}\n'
        self.assertIsNone(adapters.parse('codex',data)['report'])

    def test_premium_exception_is_one_call_and_bounded(self):
        runner=self.runner()
        self.plan(runner)
        decision={'action':'continue','snapshot':runner.s['snapshot'],'reason':'Diagnosed narrow blocker',
          'resource':'expensive','exception':{'blocker':'Fixture','alternatives':['Refined cheap task'],
          'goal':'Fix one value','write_scope':['value.txt'],'max_minutes':1,'return_to_economy':True}}
        runner.decision(decision)
        with RepoLock(self.repo,'test-run'):run_guarded(runner)
        self.assertEqual(runner.adapters.calls[0][0],'expensive')
        self.assertEqual(runner.s['counters']['premium'],1)
        accepted = [read_json(p) for p in (runner.journal.path/'decisions').glob('accepted-*.json')]
        self.assertTrue(any(d.get('resource') == 'expensive' and d.get('exception') == decision['exception'] for d in accepted))
        self.assertEqual(runner.adapters.calls[1][0],'cheap')
        with self.assertRaises(DeliveryError):runner.reserve('implementer',premium=True)

    def test_dependency_mountpoint_rejects_symlinks_and_files(self):
        sandbox = Sandbox(); sandbox.binary = '/usr/bin/bwrap'
        source = self.root / 'source'; source.mkdir()
        (self.root / 'node_modules').mkdir()
        target = source / 'node_modules'
        target.symlink_to(self.root / 'node_modules', target_is_directory=True)
        with self.assertRaises(DeliveryError):
            sandbox.command(['/usr/bin/true'], self.root, source, self.root)
        target.unlink(); target.write_text('not a directory')
        with self.assertRaises(DeliveryError):
            sandbox.command(['/usr/bin/true'], self.root, source, self.root)

    def test_real_sandbox_dependencies_and_adapter_files(self):
        sandbox = Sandbox()
        if not sandbox.probe():
            self.skipTest('Bubblewrap production policies unavailable')
        source = self.root / 'source'; source.mkdir()
        home = self.root / 'home'; home.mkdir()
        dependencies = self.root / 'node_modules'; dependencies.mkdir()
        (dependencies / 'fixture.txt').write_text('dependency')
        (source / 'allowed').mkdir()
        # Real mounts must work for readers, scoped/full writers and checks.
        code = ('from pathlib import Path; '
                'assert Path("node_modules/fixture.txt").read_text() == "dependency"; '
                '\ntry: Path("node_modules/injected").write_text("bad")'
                '\nexcept OSError: pass'
                '\nelse: raise AssertionError("dependencies writable")')
        for writable, checks in [((), False), (('allowed',), False), (('.',), False), ((), True)]:
            with self.subTest(writable=writable, checks=checks):
                result = execute(sandbox.command([sys.executable, '-c', code], self.root,
                                 source, home, writable, checks), '/', timeout=15)
                self.assertEqual(result['exit_code'], 0, result['stderr'])
        self.assertFalse((dependencies / 'injected').exists())
        # Consume the actual adapter-generated paths without contacting providers.
        for harness, flag, filename in [('codex', '--output-schema', 'report.schema.json'),
                                        ('deepseek-harness', '--patch', 'delivery.patch.json')]:
            with self.subTest(harness=harness), patch('delivery.adapters.shutil.which', return_value=sys.executable):
                resource = {'harness': harness, 'model_id': 'fixture', 'availability': 'ready', 'reasoning': None}
                args = adapters.argv(resource, 'implementer', home, schema={'type': 'object'})
                expected = json.loads((home / filename).read_text())
                check = ('import json,sys; from pathlib import Path; '
                         'p=Path(sys.argv[sys.argv.index(' + repr(flag) + ')+1]); '
                         'assert json.loads(p.read_text()) == ' + repr(expected))
                result = execute(sandbox.command([sys.executable, '-c', check, *args[1:]],
                                 self.root, source, home), '/', timeout=15)
                self.assertEqual(result['exit_code'], 0, result['stderr'])

    def test_sandbox_diagnostics_missing_binary(self):
        sandbox=Sandbox();sandbox.binary=None
        info=sandbox.diagnose()
        self.assertFalse(info['available'])
        self.assertEqual(info['reason'],'bubblewrap-missing')

    def test_sandbox_probes_both_production_policies(self):
        sandbox=Sandbox();sandbox.binary='/usr/bin/bwrap'
        success={'exit_code':0,'status':'completed','stderr':''}
        failure={'exit_code':1,'status':'completed','stderr':'unshare: Operation not permitted'}
        with patch('delivery.process.execute',side_effect=[success,failure]) as process:
            info=sandbox.diagnose()
        self.assertFalse(info['available'])
        self.assertEqual(info['policies']['checks']['exit_code'],1)
        self.assertIn('--unshare-net',process.call_args_list[1].args[0])
        self.assertIn('--tmpfs',process.call_args_list[0].args[0])
        self.assertIn('Operation not permitted',info['policies']['checks']['diagnostic'])

    def test_doctor_fails_when_harnesses_work_but_sandbox_does_not(self):
        probe={'capabilities':['headless']}
        details={'available':False,'reason':'sandbox-policy-unavailable'}
        with patch('delivery.cli.adapters.probe',return_value=probe),patch('delivery.cli.Sandbox.diagnose',return_value=details):
            code,out,err=self.cli('doctor')
        self.assertEqual(code,4,err)
        self.assertEqual(json.loads(out)['sandbox_diagnostics'],details)

    def test_sandbox_only_doctor_ignores_project_configuration_and_providers(self):
        for available in (True, False):
            with self.subTest(available=available), \
                    patch('delivery.cli.Repository', side_effect=AssertionError('must not load project config')), \
                    patch('delivery.cli.adapters.probe', side_effect=AssertionError('must not probe providers')), \
                    patch('delivery.cli.Sandbox.diagnose', return_value={'available': available}):
                code, out, err = self.cli('doctor', '--sandbox-only')
                self.assertEqual(code, 0 if available else 4, err)
                self.assertEqual(json.loads(out)['filesystem_sandbox'], available)

    def test_missing_sandbox_fails_closed(self):
        runner=self.runner()
        runner.sandbox.probe=lambda:False
        run_guarded(runner)
        self.assertEqual(runner.s['status'],'BLOCKED');self.assertEqual(runner.s['counters']['calls'],0)


if __name__=='__main__':unittest.main()

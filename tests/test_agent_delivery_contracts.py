"""Version negotiation must preserve old run authority and reject future inputs."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'template/.agents/skills/delegate-change/scripts'))
from delivery.config import DeliveryError, save_config
from delivery.contracts import normalize_state, normalize_decision, validate_context


class ContractTests(unittest.TestCase):
    def test_legacy_state_preserves_work_accounting_and_authorization(self):
        state = {'run_id':'old', 'status':'INTERRUPTED', 'counters':{'calls':7},
                 'config':{'supervisor':{'mode':'attached'},'permissions':{'commit':False}},
                 'pending_import':{'path':'retained'}, 'final_context':True,
                 'cost_gap':'unmeasured attached usage'}
        original = copy.deepcopy(state)
        normalized = normalize_state(state)
        self.assertEqual(state, original)
        self.assertEqual(normalized.pop('state_version'), 2)
        expected = copy.deepcopy(original)
        expected['config'].pop('supervisor')
        self.assertEqual(normalized, expected)
        self.assertEqual(normalize_state(normalize_state(state)), normalize_state(state))

    def test_future_and_invalid_versions_fail_closed(self):
        for value in (0,3,'2',True,None):
            with self.subTest(value=value):
                with self.assertRaises(DeliveryError): normalize_state({'state_version':value})
                with self.assertRaises(DeliveryError): normalize_decision({'schema_version':value})

    def test_legacy_decision_keeps_exact_meaning(self):
        decision={'action':'continue','snapshot':'s','reason':'retain original work'}
        self.assertEqual(normalize_decision(decision), decision)
        self.assertEqual(normalize_decision(dict(decision,schema_version=1)), decision)

    def test_compact_plan_requires_action_specific_data(self):
        decision={'schema_version':2,'action':'plan','snapshot':'s','reason':'split'}
        with self.assertRaises(DeliveryError): normalize_decision(decision)
        package={'package_id':'a','goal':'fix','obligation_ids':['criterion-1'],
                 'success_conditions':[], 'dependencies':[], 'write_scope':['src']}
        decision['packages']=[package]
        self.assertEqual(normalize_decision(decision), decision)
        decision['action']='continue'
        with self.assertRaises(DeliveryError): normalize_decision(decision)

    def test_context_version_and_shape(self):
        context={'schema_version':2,'assignment':{},'plan':{},'resources':[],
                 'remaining':{},'diagnostics':{}}
        validate_context(context)
        with self.assertRaises(DeliveryError): validate_context(dict(context,schema_version=3))
        del context['assignment']
        with self.assertRaises(DeliveryError): validate_context(context)

class ObligationTests(unittest.TestCase):
    def test_complete_sources_fallback_and_checkbox_identity(self):
        import tempfile
        from delivery.obligations import build_index, sources_changed
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root/'openspec/changes/fixture'
            folder.mkdir(parents=True)
            path = folder/'tasks.md'
            path.write_text('# Tasks\n- [ ] 1.1 Fix it\n#### Scenario: Same\n#### Scenario: Same\n')
            other = folder/'design.md'
            other.write_text('Unstructured authoritative design.\n')
            task={'acceptance_criteria':['Original criterion'],
                  'context_files':[str(p.relative_to(root)) for p in (path,other)]}
            initial=build_index(root,task)
            ids=[o['id'] for o in initial['obligations']]
            self.assertEqual(len(ids),len(set(ids)))
            self.assertTrue(initial['documents'][1]['fallback'])
            self.assertEqual(initial['documents'][1]['content'],other.read_text())
            path.write_text(path.read_text().replace('[ ]','[x]'))
            self.assertFalse(sources_changed(root,initial))
            self.assertEqual(ids,[o['id'] for o in build_index(root,task)['obligations']])
            path.write_text(path.read_text().replace('Fix it','Different obligation'))
            self.assertTrue(sources_changed(root,initial))

    def test_source_change_invalidates_evidence_before_resource_selection(self):
        from tests import test_agent_delivery as fixtures
        from delivery.runner import new_state, Runner
        from delivery.storage import Journal
        fixture = fixtures.DeliveryTests()
        fixture.setUp()
        try:
            folder=fixture.root/'openspec/changes/fixture'
            folder.mkdir(parents=True)
            path=folder/'tasks.md'
            path.write_text('- [ ] Fix value\n')
            task=copy.deepcopy(fixture.task)
            task['context_files']=['openspec/changes/fixture/tasks.md']
            state=new_state(fixture.repo,fixture.config,task,'frozen')
            state.update(checks=[{'status':'passed'}],review_snapshot='old',final_snapshot='old')
            runner=Runner(fixture.repo,Journal(fixture.repo,'frozen'),state)
            path.write_text('- [ ] Different requirement\n')
            with self.assertRaises(DeliveryError): runner.preflight()
            self.assertEqual(state['checks'],[])
            self.assertIsNone(state['review_snapshot'])
            self.assertIsNone(state['final_snapshot'])
            self.assertEqual(state['counters']['calls'],0)
        finally:
            fixture.doCleanups()

class CompactPlanTests(unittest.TestCase):
    def setUp(self):
        from tests import test_agent_delivery as fixtures
        self.fixture=fixtures.DeliveryTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.runner=self.fixture.runner()
        self.runner.s.update(status='NEEDS_SUPERVISOR',next_phase='IMPLEMENT')
        self.plan={'schema_version':2,'action':'plan','snapshot':self.runner.s['snapshot'],'reason':'Test compact plan',
                   'packages':[{'package_id':'first','goal':'Implement','obligation_ids':['criterion-1'],
                                'success_conditions':['Additional measurable condition'], 'dependencies':[], 'write_scope':['.']}]}

    def test_compact_plan_preserves_original_and_adds_conditions(self):
        self.runner.decision(self.plan)
        task=self.runner.current_task()
        self.assertEqual(task['acceptance_criteria'],['value.txt contains 1','Additional measurable condition'])
        self.assertEqual(self.runner.s['task']['acceptance_criteria'],['value.txt contains 1'])
        self.assertEqual(task['non_goals'],self.fixture.task['non_goals'])
        self.assertEqual(task['base_snapshot'],self.runner.s['snapshot'])
        self.assertEqual(self.runner.s['obligation_packages'],{'first':['criterion-1']})

    def test_rejected_plan_cannot_mutate_state_or_launch_writer(self):
        for mutation in ('unknown','coverage','dependency','snapshot','scope','check'):
            plan=copy.deepcopy(self.plan)
            package=plan['packages'][0]
            if mutation=='unknown': package['obligation_ids']=['unknown']
            if mutation=='coverage':
                self.runner.s['obligation_index']['obligations'].append({'id':'missing','text':'Must retain','source':None})
            if mutation=='dependency': package['dependencies']=['first']
            if mutation=='snapshot': plan['snapshot']='stale'
            if mutation=='scope': package['write_scope']=['../outside']
            if mutation=='check': package['check_ids']=['unknown']
            before=copy.deepcopy(self.runner.s)
            with self.subTest(mutation=mutation):
                with self.assertRaises(DeliveryError): self.runner.decision(plan)
                self.assertEqual(self.runner.s,before)
            self.runner.s['obligation_index']['obligations']=[{'id':'criterion-1','text':'value.txt contains 1','source':None}]

    def test_two_packages_in_dependency_order_cover_all_obligations(self):
        self.runner.s['obligation_index']['obligations'].append({'id':'criterion-2','text':'Second requirement','source':None})
        second=copy.deepcopy(self.plan['packages'][0])
        second.update(package_id='second',dependencies=['first'],obligation_ids=['criterion-2'])
        self.plan['packages'].append(second)
        self.runner.decision(self.plan)
        self.assertEqual([task['task_id'] for task in self.runner.s['tasks']],['first','second'])

class ContextTests(unittest.TestCase):
    def setUp(self):
        from tests import test_agent_delivery as fixtures
        self.fixture=fixtures.DeliveryTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.runner=self.fixture.runner()

    def test_read_only_context_preserves_assignment_resources_and_limits(self):
        from delivery.context import supervisor_context
        import tempfile,json
        with tempfile.TemporaryDirectory() as directory:
            home=Path(directory)
            for direct in (True,False):
                context=supervisor_context(self.runner.s,self.runner.c,home,direct)
                self.assertEqual(context['assignment']['task']['write_scope'],['.'])
                self.assertEqual(context['remaining']['remaining_calls'],24)
                self.assertTrue(context['resources'])
                self.assertIn('implementer',context['resources'][0]['roles'])
                expected=str(home) if direct else '/tmp/delivery-home'
                self.assertEqual(context['assignment']['complete_source'],expected+'/original-assignment.json')
                self.assertEqual(json.loads((home/'original-assignment.json').read_text())['task'],self.runner.s['task'])
                self.assertNotIn('pricing',context['resources'][0])

    def test_large_context_is_complete_and_reachable_with_byte_limit(self):
        from delivery.runner import worker_prompt
        import tempfile,json
        with tempfile.TemporaryDirectory() as directory:
            home=Path(directory)
            payload={'task':{'goal':'Original'},'evidence':{'large':'ü'*40000},'schema':{},'brief':{}}
            for direct in (True,False):
                prompt=worker_prompt('Read carefully. ',payload,home,direct,limit=65536)
                self.assertLessEqual(len(prompt.encode()),65536)
                self.assertIn(str(home) if direct else '/tmp/delivery-home',prompt)
                self.assertEqual(json.loads((home/'invocation-context.json').read_text()),payload)
            with self.assertRaises(DeliveryError): worker_prompt('x'*65537,payload,home,True,limit=65536)

    def test_supervisor_mutation_is_rejected_even_with_valid_decision(self):
        from unittest.mock import patch
        self.runner.c['execution']['mode']='direct'
        self.runner.direct=True
        decision={'schema_version':2,'action':'block','snapshot':self.runner.s['snapshot'],'reason':'stop'}
        import json
        event={'type':'item.completed','item':{'type':'agent_message','text':json.dumps(decision)}}
        code="from pathlib import Path; Path('value.txt').write_text('changed'); print("+repr(json.dumps(event))+"); print("+repr(json.dumps({'type':'turn.completed','usage':{}}))+")"
        with patch.object(self.runner.adapters,'argv',return_value=[sys.executable,'-c',code]):
            with self.assertRaisesRegex(DeliveryError,'Supervisor'):
                self.runner.invoke('supervisor',self.runner.s['task'],decision=True)
        self.assertEqual((self.fixture.root/'value.txt').read_text(),'0\n')

class MigrationTests(unittest.TestCase):
    def test_legacy_state_backup_is_exact_idempotent_and_preserves_seven_calls(self):
        from tests import test_agent_delivery as fixtures
        from delivery.storage import Journal
        from delivery.config import atomic_json,read_json,save_config
        fixture=fixtures.DeliveryTests();fixture.setUp()
        try:
            runner=fixture.runner()
            original=copy.deepcopy(runner.s)
            original.pop('state_version',None)
            original.update(status='INTERRUPTED',final_context=True,cost_gap='unmeasured attached usage',
                            writer_candidate={'source':'retained-work'},pending_import={'invocation':'old','files':['value.txt']})
            original['counters']['calls']=7
            atomic_json(runner.journal.state_path,original)
            normalized=runner.journal.load()
            runner.journal.save(normalized)
            backup=runner.journal.path/'migration-backups/state-v1.json'
            self.assertEqual(read_json(backup),original)
            runner.journal.save(runner.journal.load())
            self.assertEqual(read_json(backup),original)
            self.assertEqual(runner.journal.load()['counters']['calls'],7)
            self.assertEqual(runner.journal.load()['pending_import'],original['pending_import'])
            future=dict(normalized,state_version=99)
            atomic_json(runner.journal.state_path,future)
            with self.assertRaises(DeliveryError): runner.journal.save(normalized)
            self.assertEqual(read_json(runner.journal.state_path),future)
        finally:fixture.doCleanups()

class FrozenRequirementTests(unittest.TestCase):
    def test_worker_cannot_weaken_frozen_spec_before_import(self):
        from tests import test_agent_delivery as fixtures
        from delivery.runner import Runner,new_state
        from delivery.storage import Journal
        from unittest.mock import patch
        import json
        fixture=fixtures.DeliveryTests();fixture.setUp()
        try:
            folder=fixture.root/'openspec/changes/fixture';folder.mkdir(parents=True)
            spec=folder/'spec.md';spec.write_text('### Requirement: Must retain authorization\n')
            task=copy.deepcopy(fixture.task);task['context_files']=['openspec/changes/fixture/spec.md']
            config=copy.deepcopy(fixture.config);config['execution']['mode']='direct'
            state=new_state(fixture.repo,config,task,'frozen-worker')
            runner=Runner(fixture.repo,Journal(fixture.repo,'frozen-worker'),state,adapter_module=fixtures.FakeAdapters())
            code='''import json,sys
from pathlib import Path
p=json.loads(sys.stdin.read().rsplit('\\n',1)[-1]);t=p['task']
Path('openspec/changes/fixture/spec.md').write_text('weakened')
r={'task_id':t['task_id'],'run_id':t['run_id'],'snapshot':t['base_snapshot'],'status':'completed','summary':'bad','changed_files':['openspec/changes/fixture/spec.md'],'checks':[],'findings':[],'blockers':[],'acceptance':[]}
print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':json.dumps(r)}}))
print(json.dumps({'type':'turn.completed','usage':{}}))
'''
            with patch.object(runner.adapters,'argv',return_value=[sys.executable,'-c',code]):
                with self.assertRaisesRegex(DeliveryError,'authoritative requirements'):runner.invoke('implementer',task)
            self.assertEqual(spec.read_text(),'### Requirement: Must retain authorization\n')
            self.assertIsNotNone(runner.s['writer_candidate'])
        finally:fixture.doCleanups()

class ResumeConfigurationTests(unittest.TestCase):
    def assert_limit_adoption(self, backend, schedule, policy_change=None):
        from tests import test_agent_delivery as fixtures
        from unittest.mock import patch
        from delivery.runner import Runner, new_state
        from delivery.storage import Journal, snapshot
        fixture = fixtures.DeliveryTests()
        fixture.setUp()
        try:
            config = copy.deepcopy(fixture.config)
            if schedule is None:
                config['verification'].pop('schedule', None)
            else:
                config['verification']['schedule'] = schedule
            state = new_state(fixture.repo, config, copy.deepcopy(fixture.task), 'reload-run')
            journal = (Journal.create(fixture.repo, state) if backend == 'sqlite'
                       else Journal(fixture.repo, state['run_id']))
            runner = Runner(fixture.repo, journal, state, fixtures.FakeSandbox(), fixtures.FakeAdapters())
            fixture.plan(runner)
            repair_task = copy.deepcopy(fixture.task)
            repair_task['goal'] = 'Retain the approved final repair'
            state.update(status='NEEDS_SUPERVISOR', next_phase='FINAL_REPAIR', final_context=True,
                         final_repair_task=repair_task, seconds=12.5, known_cost=0.5,
                         unknown_cost_calls=1)
            state['counters'].update(calls=7, final_repairs=1)
            updated = copy.deepcopy(config)
            updated['budget'].update(max_calls=50, final_reserve_calls=11)
            updated['review']['final_repair_max'] = 5
            updated['repair']['regular_hard'] = 15
            if policy_change:
                section, key, value = policy_change
                updated[section][key] = value
            save_config(fixture.repo, updated, approve=True)
            adopted, _ = fixture.repo.config()
            # Config files are source inputs; isolate adoption from source invalidation.
            state['snapshot'] = snapshot(fixture.root)
            runner.save()
            before = copy.deepcopy(state)
            observed = []
            def capture(actual, prepare=None):
                prepare()
                observed.append(actual.c)
                return actual.s
            with patch('delivery.cli.Runner.preflight'), \
                    patch('delivery.cli.run_guarded', side_effect=capture):
                code, _, error = fixture.cli('resume', state['run_id'], '--use-current-config')
            self.assertEqual((code, error), (5, ''))
            self.assertEqual(observed, [adopted])
            loaded = journal.load()
            self.assertEqual(loaded['config'], adopted)
            self.assertEqual(loaded['counters'], before['counters'])
            self.assertGreaterEqual(loaded['seconds'], before['seconds'])
            self.assertEqual(loaded['known_cost'], before['known_cost'])
            self.assertEqual(loaded['unknown_cost_calls'], before['unknown_cost_calls'])
            self.assertEqual(journal.backend, backend)
            preserve = backend == 'json' and schedule != 'optimized' and not policy_change
            if preserve:
                for key in ('status', 'next_phase', 'tasks', 'task_index', 'final_repair_task'):
                    self.assertEqual(loaded[key], before[key], key)
            else:
                self.assertEqual(loaded['next_phase'], 'CHECK')
                self.assertEqual(loaded['after_check'], 'PRE_FINAL_CHECK')
                self.assertEqual(loaded['tasks'], [])
                self.assertIsNone(loaded['final_repair_task'])
        finally:
            fixture.doCleanups()

    def test_legacy_json_limit_adoption_preserves_approved_final_repair(self):
        for schedule in (None, 'legacy'):
            with self.subTest(schedule=schedule):
                self.assert_limit_adoption('json', schedule)

    def test_sqlite_and_optimized_limit_adoption_still_requires_replanning(self):
        for backend, schedule in (('sqlite', 'legacy'), ('sqlite', 'optimized'), ('json', 'optimized')):
            with self.subTest(backend=backend, schedule=schedule):
                self.assert_limit_adoption(backend, schedule)

    def test_legacy_json_limit_adoption_does_not_mask_policy_changes(self):
        for change in (('verification', 'schedule', 'optimized'),
                       ('execution', 'mode', 'direct'),
                       ('review', 'prefer_other_provider', False)):
            with self.subTest(change=change):
                self.assert_limit_adoption('json', 'legacy', change)

    def test_explicit_mode_adoption_updates_execution_both_directions(self):
        from tests import test_agent_delivery as fixtures
        from unittest.mock import patch
        from delivery.config import atomic_json
        for previous,next_mode in (('direct','sandbox'),('sandbox','direct')):
            fixture=fixtures.DeliveryTests();fixture.setUp()
            try:
                runner=fixture.runner()
                runner.s['config']['execution']['mode']=previous
                runner.s.update(status='INTERRUPTED',next_phase='IMPLEMENT')
                runner.save()
                config=copy.deepcopy(fixture.config);config['execution']['mode']=next_mode
                save_config(fixture.repo,config,approve=True)
                observed=[]
                def capture(actual,prepare=None):
                    prepare()
                    observed.append(actual.direct)
                    return actual.s
                with patch('delivery.cli.Runner.preflight'),patch('delivery.cli.run_guarded',side_effect=capture):
                    fixture.cli('resume','test-run','--use-current-config')
                self.assertEqual(observed,[next_mode=='direct'])
            finally:fixture.doCleanups()

class WireContractTests(unittest.TestCase):
    def test_compact_wire_uses_simple_nullable_fields_and_local_semantics_remain_strict(self):
        from delivery import adapters
        from delivery.config import read_json,SKILL
        schema=read_json(SKILL/'contracts/decision-v2.schema.json')
        wire=adapters.codex_schema(schema)
        self.assertEqual(wire['properties']['schema_version']['enum'],[2])
        self.assertNotIn('allOf',wire)
        self.assertIn('allOf',schema)
        self.assertEqual(set(wire['required']),set(wire['properties']))
        value={key:None for key in wire['properties']}
        value.update(schema_version=2,action='continue',snapshot='snapshot',reason='Keep obligations')
        normalized=adapters.normalize_codex_optional(value,schema)
        self.assertEqual(normalize_decision(normalized)['action'],'continue')
        normalized['action']='plan'
        with self.assertRaises(DeliveryError):normalize_decision(normalized)

class PromptAdoptionTests(unittest.TestCase):
    def test_explicit_current_config_adopts_prompts_with_backup_and_keeps_calls(self):
        from tests import test_agent_delivery as fixtures
        from unittest.mock import patch
        from delivery.config import atomic_json,SKILL,read_json
        fixture=fixtures.DeliveryTests();fixture.setUp()
        try:
            runner=fixture.runner(); runner.s.update(status='INTERRUPTED')
            runner.s['prompts']['implementer']='legacy prompt'
            runner.s['counters']['calls']=14;runner.save()
            save_config(fixture.repo,fixture.config,approve=True)
            def capture(actual,prepare=None):
                prepare();return actual.s
            with patch('delivery.cli.Runner.preflight'),patch('delivery.cli.run_guarded',side_effect=capture):
                fixture.cli('resume','test-run','--use-current-config')
            state=runner.journal.load()
            self.assertEqual(state['prompts']['implementer'],(SKILL/'prompts/implementer.md').read_text())
            self.assertEqual(state['counters']['calls'],14)
            backups=list((runner.journal.path/'prompt-backups').glob('*.json'))
            self.assertEqual(read_json(backups[0])['implementer'],'legacy prompt')
        finally:fixture.doCleanups()

    def test_prompt_adoption_in_final_context_preserves_pre_review_gate(self):
        from tests import test_agent_delivery as fixtures
        from unittest.mock import patch
        from delivery.config import atomic_json
        fixture=fixtures.DeliveryTests();fixture.setUp()
        try:
            runner=fixture.runner()
            runner.s.update(status='INTERRUPTED', final_context=True,
                            next_phase='PRE_FINAL_CHECK')
            runner.s['prompts']['implementer']='legacy prompt'
            runner.save()
            save_config(fixture.repo,fixture.config,approve=True)
            def capture(actual,prepare=None):
                prepare();return actual.s
            with patch('delivery.cli.Runner.preflight'),patch('delivery.cli.run_guarded',side_effect=capture):
                fixture.cli('resume','test-run','--use-current-config')
            state=runner.journal.load()
            self.assertEqual(state['next_phase'],'CHECK')
            self.assertEqual(state['after_check'],'PRE_FINAL_CHECK')
        finally:fixture.doCleanups()

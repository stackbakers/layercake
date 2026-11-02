"""Contracts for shared policy and checkout-local configuration."""
import unittest
from tests.test_agent_delivery import SKILL
from delivery.config import DeliveryError, schema_check


class ConfigurationSchemaTests(unittest.TestCase):
    def test_local_settings_accept_only_explicit_machine_fields(self):
        schema_check({'configured': True, 'availability': {'worker': 'ready'},
                      'broker_program': '/opt/check-broker',
                      'execution': {'mode': 'direct'},
                      'verification': {'broker': {'program': '/opt/check-broker',
                                                   'sha256': 'a' * 64}, 'checks': []}},
                     'config/local.schema.json')
        for value in ({'budget': {'max_calls': 999}},
                      {'roles': {'implementer': {'candidates': ['other']}}},
                      {'availability': {'worker': 'invented'}},
                      {'broker_program': 'relative/path'},
                      {'resources': []}):
            with self.subTest(value=value), self.assertRaises(DeliveryError):
                schema_check(value, 'config/local.schema.json')

    def test_project_policy_rejects_machine_state_and_accepts_broker_hash(self):
        schema_check({'budget': {'max_calls': 80},
                      'verification': {'broker': {'sha256': 'a' * 64}}},
                     'config/project.schema.json')
        for value in ({'configured': True}, {'execution': {'consent': True}},
                      {'broker_program': '/opt/broker'},
                      {'verification': {'broker': {'program': '/opt/broker', 'sha256': 'a' * 64}}}):
            with self.subTest(value=value), self.assertRaises(DeliveryError):
                schema_check(value, 'config/project.schema.json')

    def test_shared_resource_cannot_publish_local_availability(self):
        # Construct a complete resource from the effective schema's contract.
        resource = {'id': 'worker', 'display_name': 'Worker', 'harness': 'codex',
                    'model_id': None, 'reasoning': None, 'enabled': True,
                    'cost_class': 'economy', 'implementation_policy': 'normal',
                    'supported_roles': ['implementer'],
                    'pricing': {'currency': None, 'input_per_million': None,
                                'cached_input_per_million': None,
                                'output_per_million': None, 'verified_at': None}}
        schema_check({'resources': [resource]}, 'config/project.schema.json')
        resource['availability'] = 'ready'
        with self.assertRaises(DeliveryError):
            schema_check({'resources': [resource]}, 'config/project.schema.json')


class ConfigurationResolutionTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        import subprocess
        from pathlib import Path
        from delivery.config import Repository
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        self.repo = Repository(self.root)

    def test_project_and_local_sources_are_separate_from_runtime(self):
        from delivery.config import atomic_json
        atomic_json(self.repo.config_path, {'budget': {'max_calls': 80}})
        atomic_json(self.repo.local_config_path, {'configured': True})
        config, sources = self.repo.config()
        self.assertEqual(config['budget']['max_calls'], 80)
        self.assertTrue(config['configured'])
        self.assertEqual(sources['team'], str(self.root / '.agent-delivery/config.json'))
        self.assertEqual(sources['local'], str(self.root / '.agent-delivery/config.local.json'))
        self.assertEqual(self.repo.data, self.repo.common / 'agent-delivery')
        # Old full snapshots no longer mask a subsequently shared budget change.
        atomic_json(self.repo.legacy_config_path, {'budget': {'max_calls': 999}})
        self.assertEqual(self.repo.config()[0]['budget']['max_calls'], 80)

    def test_legacy_only_requires_explicit_migration_without_writes(self):
        from delivery.config import atomic_json
        atomic_json(self.repo.legacy_config_path, {'configured': True})
        before = self.repo.legacy_config_path.read_bytes()
        with self.assertRaisesRegex(DeliveryError, 'config migrate'):
            self.repo.config(require_consent=False)
        self.assertEqual(self.repo.legacy_config_path.read_bytes(), before)
        self.assertFalse(self.repo.config_path.exists())
        self.assertFalse(self.repo.local_config_path.exists())

    def test_local_cannot_override_policy_at_resolution(self):
        from delivery.config import atomic_json
        atomic_json(self.repo.local_config_path, {'budget': {'max_calls': 999}})
        with self.assertRaises(DeliveryError):
            self.repo.config(require_consent=False)

    def test_direct_mode_requires_separate_matching_consent(self):
        from delivery.config import atomic_json
        atomic_json(self.repo.config_path, {'execution': {'mode': 'direct'}})
        self.assertEqual(self.repo.config(require_consent=False)[0]['execution']['mode'], 'direct')
        with self.assertRaisesRegex(DeliveryError, 'lokale Zustimmung'):
            self.repo.config()
        atomic_json(self.repo.local_config_path, {'configured': True, 'execution': {'mode': 'direct'}})
        self.repo.config()


class ConfigurationMigrationTests(ConfigurationResolutionTests):
    def legacy(self):
        from delivery.config import read_json, atomic_json
        value = read_json(SKILL / 'config/defaults.json')
        value.update(configured=True, supervisor={'mode': 'attached'})
        value['roles']['supervisor'] = {'candidates': [], 'fresh_context': False}
        atomic_json(self.repo.legacy_config_path, value)
        return value

    def test_migration_preserves_original_and_is_repeatable(self):
        from delivery.config import migrate
        original = self.legacy()
        before = self.repo.legacy_config_path.read_bytes()
        migrate(self.repo)
        config, _ = self.repo.config()
        self.assertEqual(config['budget'], original['budget'])
        self.assertTrue(config['configured'])
        self.assertNotIn('supervisor', config)
        migrate(self.repo)
        self.assertEqual(before, self.repo.legacy_config_path.read_bytes())
        self.assertIn('/.agent-delivery/config.local.json', (self.root / '.gitignore').read_text())

    def test_conflict_changes_neither_target_nor_ignore(self):
        from delivery.config import migrate, atomic_json
        self.legacy()
        atomic_json(self.repo.config_path, {'budget': {'max_calls': 99}})
        before = self.repo.config_path.read_bytes()
        with self.assertRaisesRegex(DeliveryError, 'Migrationskonflikt'):
            migrate(self.repo)
        self.assertEqual(self.repo.config_path.read_bytes(), before)
        self.assertFalse(self.repo.local_config_path.exists())
        self.assertFalse((self.root / '.gitignore').exists())

    def test_interrupted_migration_blocks_execution_and_retries(self):
        from unittest.mock import patch
        from delivery.config import migrate
        self.legacy()
        with patch('delivery.config.save_local', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                migrate(self.repo)
        with self.assertRaisesRegex(DeliveryError, 'config migrate'):
            self.repo.config()
        migrate(self.repo)
        self.assertTrue(self.repo.config()[0]['configured'])


class AttachedContractTests(unittest.TestCase):
    def test_removed_configuration_and_cli_are_rejected(self):
        from delivery.config import read_json
        from delivery.cli import parser
        from contextlib import redirect_stderr
        from io import StringIO
        config = read_json(SKILL / 'config/defaults.json')
        for schema in ('config/config.schema.json', 'config/project.schema.json'):
            with self.assertRaises(DeliveryError):
                schema_check({**config, 'supervisor': {'mode': 'detached'}}, schema)
        for args in (['run', '--task-file', 'task.json', '--background'],
                     ['resume', 'id', '--background'],
                     ['config', 'profile', 'autonomous', '--supervisor-resource', 'id']):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                parser().parse_args(args)

    def test_local_receipts_never_enter_source_snapshot_even_if_force_tracked(self):
        import subprocess
        from tests.test_agent_delivery import DeliveryTests
        from delivery.config import save_config, save_local
        from delivery.storage import files, snapshot
        fixture = DeliveryTests(); fixture.setUp()
        try:
            save_config(fixture.repo, fixture.config, approve=True)
            before = snapshot(fixture.root)
            local = {'configured': False, 'availability': {'cheap': 'unavailable'}}
            save_local(fixture.repo, local)
            self.assertEqual(before, snapshot(fixture.root))
            subprocess.run(['git', 'add', '-f', '.agent-delivery/config.local.json'], cwd=fixture.root, check=True)
            self.assertNotIn('.agent-delivery/config.local.json', files(fixture.root))
            self.assertEqual(before, snapshot(fixture.root))
        finally:
            fixture.temp.cleanup()

    def test_clone_shares_policy_without_consent(self):
        import subprocess
        from pathlib import Path
        from tests.test_agent_delivery import DeliveryTests
        from delivery.config import save_config, Repository
        fixture = DeliveryTests(); fixture.setUp()
        try:
            fixture.config['execution']['mode'] = 'direct'
            save_config(fixture.repo, fixture.config, approve=True)
            subprocess.run(['git', 'add', '.'], cwd=fixture.root, check=True)
            subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Fixture'], cwd=fixture.root, check=True)
            clone = fixture.root / 'clone'
            subprocess.run(['git', 'clone', '-q', str(fixture.root), str(clone)], check=True)
            repo = Repository(clone)
            self.assertFalse(repo.local_config_path.exists())
            self.assertEqual(repo.config(require_consent=False)[0]['budget'], fixture.config['budget'])
            with self.assertRaisesRegex(DeliveryError, 'lokale Zustimmung'):
                repo.config()
        finally:
            fixture.temp.cleanup()


class PremiumBoundaryTests(unittest.TestCase):
    def test_premium_denials_never_launch_a_provider(self):
        from tests.test_agent_delivery import DeliveryTests
        fixture = DeliveryTests(); fixture.setUp()
        try:
            for reason in ('policy', 'calls', 'wall', 'resource'):
                runner = fixture.runner()
                if reason == 'policy':
                    runner.c['premium_implementation']['policy'] = 'never'
                elif reason == 'calls':
                    runner.s['counters']['premium'] = 1
                elif reason == 'wall':
                    runner.s['seconds'] = runner.c['budget']['max_wall_minutes'] * 60
                with self.subTest(reason=reason), self.assertRaises(DeliveryError):
                    if reason == 'resource':
                        runner.choose('implementer', explicit='forbidden', premium=True)
                    else:
                        runner.reserve('implementer', premium=True)
                self.assertEqual(runner.adapters.calls, [])
                self.assertEqual(runner.s['counters']['calls'], 0)
            self.assertEqual(fixture.config['premium_implementation']['max_calls'], 1)
            self.assertEqual(fixture.config['premium_implementation']['max_minutes_per_call'], 10)
        finally:
            fixture.temp.cleanup()

    def test_invalid_exception_is_rejected_before_execution(self):
        from tests.test_agent_delivery import DeliveryTests
        fixture = DeliveryTests(); fixture.setUp()
        try:
            for field, value in (('blocker', ''), ('alternatives', []),
                                 ('max_minutes', 11), ('write_scope', ['outside.txt'])):
                runner = fixture.runner(); fixture.plan(runner)
                runner.current_task()['write_scope'] = ['value.txt']
                exception = {'blocker': 'Narrow blocker', 'alternatives': ['Regular attempt'],
                             'goal': 'Fix value', 'write_scope': ['value.txt'],
                             'max_minutes': 1, 'return_to_economy': True}
                exception[field] = value
                with self.subTest(field=field), self.assertRaises(DeliveryError):
                    runner.decision({'action': 'continue', 'snapshot': runner.s['snapshot'],
                                     'reason': 'Scoped exception', 'resource': 'expensive',
                                     'exception': exception})
                self.assertEqual(runner.adapters.calls, [])
        finally:
            fixture.temp.cleanup()


class ConfigurationWriterTests(ConfigurationResolutionTests):
    def test_policy_edits_leave_local_receipts_unchanged(self):
        import contextlib
        import io
        import os
        from delivery.cli import main
        from delivery.config import save_config, read_json
        config = read_json(SKILL / 'config/defaults.json')
        config['configured'] = True
        save_config(self.repo, config, approve=True)
        before = self.repo.local_config_path.read_bytes()
        old = os.getcwd()
        try:
            os.chdir(self.root)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(['config', 'set', 'budget.max_calls', '50']), 0)
                self.assertEqual(main(['config', 'profile', 'autonomous']), 0)
            self.assertEqual(self.repo.local_config_path.read_bytes(), before)
            self.assertEqual(read_json(self.repo.config_path)['budget']['max_calls'], 80)
        finally:
            os.chdir(old)

    def test_resource_example_is_valid_project_policy(self):
        from delivery.config import read_json
        schema_check(read_json(SKILL / 'config/resources.example.json'), 'config/project.schema.json')


class AttachedIntegrationTests(unittest.TestCase):
    def test_shared_config_premium_review_and_cli_resume(self):
        from unittest.mock import patch
        from tests.test_agent_delivery import DeliveryTests, FakeAdapters, FakeSandbox
        from delivery.config import save_config, atomic_json, read_json
        from delivery.runner import Runner
        fixture = DeliveryTests(); fixture.setUp()
        try:
            save_config(fixture.repo, fixture.config, approve=True)
            taskfile = fixture.repo.data / 'task.json'
            atomic_json(taskfile, fixture.task)
            adapter = FakeAdapters()
            def factory(repo, journal, state):
                return Runner(repo, journal, state, FakeSandbox(), adapter)
            import json
            with patch('delivery.cli.Runner', factory):
                code, output, err = fixture.cli('run', '--task-file', str(taskfile))
                self.assertEqual(code, 5, err)
                state = json.loads(output)
                run_id = state['run_id']
                private = fixture.repo.data / 'runs' / run_id
                for turn in range(10):
                    saved = read_json(private / 'state.json')
                    if saved['status'] == 'PASSED':
                        break
                    decision = {'action': 'continue', 'snapshot': saved['snapshot'],
                                'reason': 'Attached integration decision'}
                    if not saved['tasks']:
                        decision.update(action='plan', packages=[fixture.task])
                    if not adapter.calls:
                        decision.update(resource='expensive', exception={
                            'blocker': 'Narrow fixture blocker', 'alternatives': ['Regular attempt'],
                            'goal': 'Fix value', 'write_scope': ['value.txt'],
                            'max_minutes': 1, 'return_to_economy': True})
                    path = fixture.repo.data / 'decision.json'
                    atomic_json(path, decision)
                    code, output, err = fixture.cli('resume', run_id, '--decision', str(path))
                    self.assertIn(code, (0, 5), err)
                else:
                    self.fail('Attached integration did not finish')
            self.assertEqual(read_json(private / 'state.json')['status'], 'PASSED')
            self.assertFalse(any(role == 'supervisor' for _, role, _ in adapter.calls))
            self.assertEqual(adapter.calls[0][0], 'expensive')
            self.assertEqual(read_json(private / 'state.json')['counters']['premium'], 1)
            self.assertTrue((private / 'completion.json').exists())
        finally:
            fixture.temp.cleanup()


class LocalBindingTests(unittest.TestCase):
    def test_broker_definition_change_requires_new_consent(self):
        from tests.test_agent_delivery import DeliveryTests
        from delivery.config import save_config, read_json, atomic_json
        fixture = DeliveryTests(); fixture.setUp()
        try:
            config = fixture.broker_runner().c
            save_config(fixture.repo, config, approve=True)
            fixture.repo.config()
            policy = read_json(fixture.repo.config_path)
            policy['verification']['checks'][0]['id'] += '-changed'
            atomic_json(fixture.repo.config_path, policy)
            with self.assertRaisesRegex(DeliveryError, 'lokale Zustimmung'):
                fixture.repo.config()
        finally:
            fixture.temp.cleanup()

    def test_availability_update_changes_only_local_file(self):
        from tests.test_agent_delivery import DeliveryTests
        from delivery.config import save_config, save_local, read_json
        fixture = DeliveryTests(); fixture.setUp()
        try:
            save_config(fixture.repo, fixture.config, approve=True)
            before = fixture.repo.config_path.read_bytes()
            local = read_json(fixture.repo.local_config_path)
            local['availability']['cheap'] = 'unavailable'
            save_local(fixture.repo, local)
            self.assertEqual(before, fixture.repo.config_path.read_bytes())
            resource = next(r for r in fixture.repo.config()[0]['resources'] if r['id'] == 'cheap')
            self.assertEqual(resource['availability'], 'unavailable')
        finally:
            fixture.temp.cleanup()


class MigrationCLITests(ConfigurationResolutionTests):
    def test_documented_migration_command(self):
        import contextlib
        import io
        import os
        from delivery.cli import main
        from delivery.config import atomic_json, read_json
        legacy = read_json(SKILL / 'config/defaults.json')
        legacy.update(configured=True, supervisor={'mode': 'attached'})
        legacy['roles']['supervisor'] = {'candidates': [], 'fresh_context': False}
        atomic_json(self.repo.legacy_config_path, legacy)
        old = os.getcwd()
        try:
            os.chdir(self.root)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(['config', 'migrate']), 0)
                self.assertEqual(main(['config', 'validate']), 0)
        finally:
            os.chdir(old)


class ReviewRegressionTests(ConfigurationResolutionTests):
    def test_partial_legacy_overrides_resolve_team_and_defaults(self):
        from delivery.config import atomic_json, migrate
        atomic_json(self.repo.config_path, {'budget': {'max_calls': 40}, 'execution': {'mode': 'direct'}})
        atomic_json(self.repo.legacy_config_path, {'configured': True, 'language': 'en'})
        migrate(self.repo)
        config, _ = self.repo.config(require_consent=False)
        self.assertEqual(config['budget']['max_calls'], 40)
        self.assertEqual(config['language'], 'en')
        with self.assertRaisesRegex(DeliveryError, 'lokale Zustimmung'):
            self.repo.config()
        migrate(self.repo)

    def test_new_worktree_can_configure_after_migration_and_policy_change(self):
        import subprocess
        from delivery.config import atomic_json, migrate, Repository, save_config, read_json
        atomic_json(self.repo.legacy_config_path, {'configured': True})
        migrate(self.repo)
        policy = read_json(self.repo.config_path)
        policy['budget']['max_calls'] = 50
        atomic_json(self.repo.config_path, policy)
        subprocess.run(['git', 'add', '.'], cwd=self.root, check=True)
        subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=f@example.invalid', 'commit', '-qm', 'Fixture'], cwd=self.root, check=True)
        linked = self.root/'linked'
        subprocess.run(['git', 'worktree', 'add', '-qb', 'linked', str(linked)], cwd=self.root, check=True)
        repo = Repository(linked)
        config, _ = repo.config(require_consent=False)
        self.assertFalse(config['configured'])
        self.assertEqual(config['budget']['max_calls'], 50)
        config['configured'] = True
        save_config(repo, config, approve=True)
        self.assertTrue(repo.config()[0]['configured'])

    def test_invalid_verification_import_is_controlled_and_preserves_files(self):
        from tests.test_agent_delivery import DeliveryTests
        from delivery.config import atomic_json, save_config
        fixture = DeliveryTests(); fixture.setUp()
        try:
            save_config(fixture.repo, fixture.config, approve=True)
            before = fixture.repo.config_path.read_bytes()
            local_before = fixture.repo.local_config_path.read_bytes()
            for value in (None, [], 42, 'invalid'):
                path = fixture.repo.data/'invalid.json'
                atomic_json(path, {'verification': value})
                code, _, _ = fixture.cli('config', '--file', str(path), '--accept-defaults')
                self.assertEqual(code, 2)
                self.assertEqual(fixture.repo.config_path.read_bytes(), before)
                self.assertEqual(fixture.repo.local_config_path.read_bytes(), local_before)
        finally:
            fixture.doCleanups()

    def test_old_attached_run_resumes_with_frozen_limits(self):
        from tests.test_agent_delivery import DeliveryTests, FakeAdapters, FakeSandbox
        from delivery.config import atomic_json
        from delivery.runner import Runner
        from unittest.mock import patch
        fixture = DeliveryTests(); fixture.setUp()
        try:
            runner = fixture.runner()
            original = runner.s
            original['config']['supervisor'] = {'mode': 'attached'}
            original['config']['roles']['supervisor'] = {'candidates': [], 'fresh_context': False}
            original['prompts']['supervisor'] = 'Old supervisor prompt'
            original['counters']['calls'] = 7
            original['status'] = 'INTERRUPTED'
            atomic_json(runner.journal.state_path, original)
            fake = FakeAdapters()
            def factory(repo, journal, state):
                return Runner(repo, journal, state, FakeSandbox(), fake)
            with patch('delivery.cli.Runner', factory):
                code, _, err = fixture.cli('resume', 'test-run')
            self.assertEqual(code, 5, err)
            saved = runner.journal.load()
            self.assertEqual(saved['status'], 'NEEDS_SUPERVISOR')
            self.assertEqual(saved['counters']['calls'], 7)
            self.assertEqual(saved['config']['budget'], original['config']['budget'])
            self.assertNotIn('supervisor', saved['config'])
            self.assertTrue((runner.journal.path/'migration-backups/attached-config-state.json').exists())
        finally:
            fixture.doCleanups()


class PartialTeamMigrationTests(unittest.TestCase):
    def test_repeated_partial_migration_preserves_team_resource_availability(self):
        from tests.test_agent_delivery import DeliveryTests
        from delivery.config import atomic_json, migrate
        fixture = DeliveryTests(); fixture.setUp()
        try:
            atomic_json(fixture.repo.config_path, fixture.config)
            atomic_json(fixture.repo.legacy_config_path, {'configured': True})
            migrate(fixture.repo)
            migrate(fixture.repo)
            self.assertEqual(fixture.repo.config()[0]['resources'], fixture.config['resources'])
        finally:
            fixture.doCleanups()


class DurableMigrationTests(unittest.TestCase):
    def test_interruption_preserves_team_only_machine_data(self):
        from tests.test_agent_delivery import DeliveryTests
        from delivery.config import atomic_json, migrate, read_json
        from unittest.mock import patch
        for broker in (False, True):
            fixture = DeliveryTests(); fixture.setUp()
            try:
                config = fixture.broker_runner().c if broker else fixture.config
                atomic_json(fixture.repo.config_path, config)
                atomic_json(fixture.repo.legacy_config_path, {'configured': True})
                original = fixture.repo.legacy_config_path.read_bytes()
                with patch('delivery.config.save_local', side_effect=OSError('interrupted')):
                    with self.assertRaises(OSError):
                        migrate(fixture.repo)
                pending_before = fixture.repo.migration_pending.read_bytes()
                pending = read_json(fixture.repo.migration_pending)
                self.assertEqual(pending['local']['availability']['cheap'], 'ready')
                self.assertFalse(fixture.repo.local_config_path.exists())
                with self.assertRaises(DeliveryError):
                    fixture.repo.config()
                # A second interruption must preserve the exact durable targets.
                with patch('delivery.config.save_local', side_effect=OSError('interrupted again')):
                    with self.assertRaises(OSError):
                        migrate(fixture.repo)
                self.assertEqual(pending_before, fixture.repo.migration_pending.read_bytes())
                migrate(fixture.repo)
                saved, _ = fixture.repo.config(require_consent=False)
                self.assertEqual(saved['resources'], config['resources'])
                self.assertEqual(saved['verification']['broker'], config['verification']['broker'])
                self.assertEqual(original, fixture.repo.legacy_config_path.read_bytes())
                self.assertFalse(fixture.repo.migration_pending.exists())
                migrate(fixture.repo)
            finally:
                fixture.doCleanups()

    def test_invalid_migration_containers_fail_without_writes(self):
        from tests.test_agent_delivery import DeliveryTests
        from delivery.config import atomic_json
        for source in ('legacy', 'team'):
            for invalid in (None, [], {'resources': None}, {'resources': [None]},
                            {'resources': [{}]}, {'resources': [{'id': []}]}, {'verification': None},
                            {'verification': {'broker': []}}, {'supervisor': None}):
                fixture = DeliveryTests(); fixture.setUp()
                try:
                    atomic_json(fixture.repo.legacy_config_path, {'configured': True})
                    path = fixture.repo.legacy_config_path if source == 'legacy' else fixture.repo.config_path
                    atomic_json(path, invalid)
                    before = path.read_bytes()
                    with self.subTest(source=source, invalid=invalid):
                        code, _, err = fixture.cli('config', 'migrate')
                        self.assertEqual(code, 2, err)
                        self.assertEqual(path.read_bytes(), before)
                        self.assertFalse(fixture.repo.local_config_path.exists())
                        self.assertFalse(fixture.repo.migration_pending.exists())
                finally:
                    fixture.doCleanups()


class ImplicitAttachedMigrationTests(unittest.TestCase):
    def test_old_bindings_without_mode_migrate_and_repeat(self):
        import copy
        from tests.test_agent_delivery import DeliveryTests
        from delivery.config import atomic_json, migrate
        for roles, resources in ((True, False), (False, True), (True, True)):
            fixture = DeliveryTests(); fixture.setUp()
            try:
                team = copy.deepcopy(fixture.config)
                team.pop('configured')
                if roles:
                    team['roles']['supervisor'] = {'candidates': ['cheap'] if resources else [], 'fresh_context': False}
                if resources:
                    team['resources'][0]['supported_roles'].append('supervisor')
                self.assertNotIn('supervisor', team)
                atomic_json(fixture.repo.config_path, team)
                atomic_json(fixture.repo.legacy_config_path, {'configured': True})
                with self.subTest(roles=roles, resources=resources):
                    migrate(fixture.repo)
                    migrate(fixture.repo)
                    saved, _ = fixture.repo.config()
                    self.assertEqual(saved['roles'], fixture.config['roles'])
                    self.assertEqual(saved['resources'], fixture.config['resources'])
            finally:
                fixture.doCleanups()

    def test_old_budget_without_mode_migrates_and_repeats(self):
        from tests.test_agent_delivery import DeliveryTests
        from delivery.config import atomic_json, migrate
        from unittest.mock import patch
        for interrupted in (False, True):
            fixture = DeliveryTests(); fixture.setUp()
            try:
                atomic_json(fixture.repo.config_path, {'budget': {
                    'final_supervisor_calls': 2, 'final_reserve_calls': 5}})
                atomic_json(fixture.repo.legacy_config_path, {'configured': True})
                if interrupted:
                    with patch('delivery.config.save_local', side_effect=OSError('interrupted')):
                        with self.assertRaises(OSError):
                            migrate(fixture.repo)
                migrate(fixture.repo)
                migrate(fixture.repo)
                saved, _ = fixture.repo.config()
                self.assertNotIn('final_supervisor_calls', saved['budget'])
                self.assertEqual(saved['budget']['final_reserve_calls'], 5)
                self.assertEqual(saved['budget']['max_calls'], fixture.config['budget']['max_calls'])
            finally:
                fixture.doCleanups()

"""Process-level private evidence survives failure and interruption."""
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'template/.agents/skills/delegate-change/scripts'))
from delivery.process import execute
from delivery.evidence import Evidence


class EvidenceTests(unittest.TestCase):
    def test_streams_identity_hashes_and_permissions_on_success_and_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory)
            for exit_code in (0,3):
                attempt=base/str(exit_code)
                old=os.umask(0)
                try:
                    result=execute([sys.executable,'-c',f'import sys; print("private-secret"); print("failure",file=sys.stderr); sys.exit({exit_code})'],base,
                                   evidence_dir=attempt,evidence_metadata={'snapshot':'original','invocation':'test'})
                finally:
                    os.umask(old)
                manifest=json.loads((attempt/'manifest.json').read_text())
                self.assertEqual(result['exit_code'],exit_code)
                self.assertEqual(manifest['snapshot'],'original')
                self.assertEqual(attempt.stat().st_mode&0o777,0o700)
                for path in attempt.iterdir(): self.assertEqual(path.stat().st_mode&0o777,0o600)
                for stream in ('stdout','stderr'):
                    raw=(attempt/(stream+'.log')).read_bytes()
                    self.assertEqual(hashlib.sha256(raw).hexdigest(),manifest['streams'][stream]['sha256'])

    def test_catalog_cache_exemption_is_scoped_to_worker_homes(self):
        from delivery.evidence import retained_bytes
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory)
            evidence=base/'evidence';evidence.mkdir()
            for name in ('homes/worker/.codex/cache/remote_plugin_catalog/catalog.json',
                         'homes/worker/.codex/sessions/session.json',
                         'homes/worker/parsed-result.json',
                         'evidence/worker/.codex/cache/remote_plugin_catalog/report.json'):
                path=base/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'x'*100)
            self.assertEqual(retained_bytes(evidence),300)
            with patch('delivery.evidence.RUN_LIMIT',300):
                from delivery.evidence import ensure_capacity
                with self.assertRaisesRegex(Exception,'300/300 bytes'):ensure_capacity(evidence)

    def test_timeout_preserves_output(self):
        with tempfile.TemporaryDirectory() as directory:
            attempt=Path(directory)/'timeout'
            result=execute([sys.executable,'-c','import time; print("before timeout",flush=True); time.sleep(5)'],directory,timeout=.15,evidence_dir=attempt)
            self.assertEqual(result['status'],'timed-out')
            self.assertIn('before timeout',(attempt/'stdout.log').read_text())
            self.assertTrue(json.loads((attempt/'manifest.json').read_text())['incomplete'])

    def test_interrupt_preserves_manifest_and_terminates_child(self):
        with tempfile.TemporaryDirectory() as directory:
            attempt=Path(directory)/'interrupt'
            def interrupt(owner): raise KeyboardInterrupt()
            with self.assertRaises(KeyboardInterrupt):
                execute([sys.executable,'-c','import time; time.sleep(5)'],directory,on_start=interrupt,evidence_dir=attempt)
            self.assertEqual(json.loads((attempt/'manifest.json').read_text())['status'],'interrupted')

    def test_capacity_is_bounded_and_marked(self):
        with tempfile.TemporaryDirectory() as directory:
            attempt=Path(directory)/'limit'
            with patch('delivery.process.Evidence',side_effect=lambda path,metadata: Evidence(path,metadata,limit=100)):
                result=execute([sys.executable,'-c','print("x"*10000)'],directory,evidence_dir=attempt)
            self.assertEqual(result['status'],'evidence-limit')
            manifest=json.loads((attempt/'manifest.json').read_text())
            self.assertEqual(manifest['bytes'],100)
            self.assertTrue(manifest['incomplete'])

    def test_parser_buffer_limit_does_not_delete_complete_stream(self):
        with tempfile.TemporaryDirectory() as directory:
            attempt=Path(directory)/'large'
            with patch('delivery.process.MAX_OUTPUT',100):
                result=execute([sys.executable,'-c','print("x"*10000)'],directory,evidence_dir=attempt)
            self.assertEqual(result['status'],'completed')
            self.assertTrue(result['capture_truncated'])
            self.assertLessEqual(len(result['stdout']),50)
            self.assertEqual(len((attempt/'stdout.log').read_bytes()),10001)

    def test_report_collection_rejects_missing_links_special_and_capacity(self):
        from delivery.evidence import collect_reports
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory)
            source=base/'source'; source.mkdir()
            (source/'report.json').write_text('{"failed":true}')
            external=base/'external'; external.write_text('must not read')
            (source/'escape').symlink_to(external)
            os.mkfifo(source/'pipe')
            for ordinal,declared in enumerate((['report.json'],['missing'],['escape'],['pipe'],['../external'])):
                attempt=base/'evidence'/str(ordinal); attempt.mkdir(parents=True)
                record=collect_reports(source,attempt,declared)
                self.assertEqual(record['incomplete'],ordinal!=0)
                if ordinal==0:
                    self.assertEqual((attempt/record['files'][0]['path']).read_text(),'{"failed":true}')
            attempt=base/'evidence'/'small'; attempt.mkdir()
            self.assertTrue(collect_reports(source,attempt,['report.json'],limit=1)['incomplete'])
            self.assertFalse((attempt/'reports/0/report.json').exists())

    def test_failed_check_reports_and_streams_survive_temporary_source(self):
        from tests import test_agent_delivery as fixtures
        fixture=fixtures.DeliveryTests(); fixture.setUp()
        try:
            runner=fixture.runner()
            runner.direct=True
            runner.c['verification']['checks']=[{'id':'gate','program':sys.executable,
                'args':['-c','from pathlib import Path; print("private-failure"); Path("report.json").write_text("failed"); raise SystemExit(2)'],
                'cwd':'.','timeout_minutes':1,'required':True,'reports':['report.json']}]
            self.assertFalse(runner.checks())
            evidence=runner.journal.path/runner.s['checks'][0]['evidence_path']
            self.assertIn('private-failure',(evidence/'stdout.log').read_text())
            reports=json.loads((evidence/'reports.json').read_text())
            self.assertEqual((evidence/reports['files'][0]['path']).read_text(),'failed')
            self.assertFalse(list(runner.journal.path.glob('checks-*')))
        finally: fixture.doCleanups()

    def test_public_state_and_events_do_not_echo_private_diagnostics(self):
        from tests import test_agent_delivery as fixtures
        from delivery.cli import public_state
        fixture=fixtures.DeliveryTests(); fixture.setUp()
        try:
            runner=fixture.runner()
            runner.s['feedback']={'secret':'SECRET-MARKER'}
            runner.transition('BLOCKED','SECRET-MARKER')
            self.assertNotIn('SECRET-MARKER',json.dumps(public_state(runner.s)))
            self.assertNotIn('SECRET-MARKER',(runner.journal.path/'events.jsonl').read_text())
            self.assertIn('SECRET-MARKER',(runner.journal.path/'state.json').read_text())
        finally: fixture.doCleanups()

    def test_storage_failure_is_explicit_and_existing_output_survives(self):
        with tempfile.TemporaryDirectory() as directory:
            evidence=Evidence(Path(directory)/'failed')
            self.assertTrue(evidence.append('stderr',b'before failure'))
            with patch.object(evidence.streams['stdout'],'write',side_effect=OSError('SECRET-IO-DETAIL')):
                self.assertFalse(evidence.append('stdout',b'new output'))
            evidence.finish('evidence-storage-error',1,0)
            manifest=json.loads((evidence.path/'manifest.json').read_text())
            self.assertTrue(manifest['incomplete'])
            self.assertEqual(manifest['error'],'evidence-storage-error')
            self.assertNotIn('SECRET-IO-DETAIL',json.dumps(manifest))
            self.assertEqual((evidence.path/'stderr.log').read_bytes(),b'before failure')

    def test_fsync_failure_changes_native_verdict(self):
        from delivery import evidence as module
        with tempfile.TemporaryDirectory() as directory:
            real_fsync=os.fsync
            calls=[]
            def fail_once(fd):
                calls.append(fd)
                if len(calls)==1: raise OSError('injected storage failure')
                return real_fsync(fd)
            attempt=Path(directory)/'fsync'
            with patch.object(module.os,'fsync',side_effect=fail_once):
                result=execute([sys.executable,'-c','print("complete")'],directory,evidence_dir=attempt)
            self.assertEqual(result['status'],'evidence-storage-error')
            self.assertTrue(json.loads((attempt/'manifest.json').read_text())['incomplete'])

    def test_retained_evidence_is_reachable_in_both_role_environments(self):
        from delivery.context import materialize_evidence
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory); run=base/'run'; attempt=run/'evidence/attempt'
            attempt.mkdir(parents=True)
            (attempt/'stdout.log').write_text('actionable failing test')
            for direct in (True,False):
                home=base/str(direct);home.mkdir()
                context=materialize_evidence({'checks':[{'evidence_path':'evidence/attempt'}]},SimpleNamespace(path=run),home,direct)
                path=context['checks'][0]['evidence_path']
                self.assertTrue(path.startswith(str(run) if direct else '/tmp/delivery-home'))
                actual=Path(path) if direct else home/Path(path).relative_to('/tmp/delivery-home')
                self.assertEqual((actual/'stdout.log').read_text(),'actionable failing test')

    def test_sandbox_views_count_against_run_capacity_and_direct_uses_reference(self):
        from delivery.context import materialize_evidence
        from delivery.evidence import retained_bytes
        from delivery.config import DeliveryError
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            run=Path(directory)/'run'
            attempt=run/'evidence/attempt';attempt.mkdir(parents=True)
            (attempt/'stdout.log').write_bytes(b'x'*10)
            home=run/'homes/role';home.mkdir(parents=True)
            (home/'existing-context.json').write_bytes(b'y'*5)
            self.assertEqual(retained_bytes(run/'evidence'),15)
            with patch('delivery.evidence.RUN_LIMIT',20):
                with self.assertRaisesRegex(DeliveryError,'EVIDENCE_LIMIT'):
                    materialize_evidence({'evidence_path':'evidence/attempt'},SimpleNamespace(path=run),home,False)
                direct=materialize_evidence({'evidence_path':'evidence/attempt'},SimpleNamespace(path=run),home,True)
            self.assertEqual(direct['evidence_path'],str(attempt))
            self.assertFalse((home/'retained-evidence').exists())
            (home/'existing-context.json').write_bytes(b'y'*30)
            with self.assertRaisesRegex(DeliveryError,'EVIDENCE_LIMIT'):
                Evidence(run/'evidence/new',run_limit=20)

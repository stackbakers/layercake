import importlib.util
from pathlib import Path
import tempfile
import unittest

R = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('platform_check', R / 'skills/delegate-change/scripts/check-platform.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class PlatformTests(unittest.TestCase):
    def test_native_evidence_and_missing_prerequisites(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'SKILL.md';p.write_text('fixture')
            skills={name:str(p) for name in ('commit','review-agent')}
            caps=['spawn_agent','send_message','wait_agent','queue']
            self.assertTrue(m.check('codex',caps,skills)['supported'])
            for provider, evidence, paths in [('claude',caps,skills),('codex',[],skills),('codex',caps,{})]:
                with self.assertRaises(ValueError):m.check(provider,evidence,paths)

    def test_all_package_resources_present_and_no_review_copy(self):
        import json
        for manifest in (R/'packages').glob('*.json'):
            doc=json.loads(manifest.read_text())
            for path in doc['files']:self.assertTrue((R/path).is_file(),path)
        self.assertFalse((R/'skills/review-agent').exists())
        self.assertFalse((R/'skills/template-update').exists())

"""Validate opt-in policy deltas without loading policies or changing host rights."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SECURITY = ROOT / 'infra/security'
spec = importlib.util.spec_from_file_location('prepare_security', SECURITY / 'prepare.py')
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


class ProfileTests(unittest.TestCase):
    def test_generated_profiles_match_sources(self):
        self.assertEqual(json.loads((SECURITY / 'seccomp.json').read_text()), prepare.seccomp())
        self.assertEqual((SECURITY / 'apparmor.profile').read_text(), prepare.apparmor())

    def test_seccomp_retains_every_upstream_rule_and_default(self):
        base = json.loads((SECURITY / 'upstream/seccomp-default.json').read_text())
        effective = prepare.seccomp()
        self.assertEqual(effective['defaultAction'], 'SCMP_ACT_ERRNO')
        self.assertEqual(effective['syscalls'][:len(base['syscalls'])], base['syscalls'])
        self.assertEqual({k:v for k,v in effective.items() if k!='syscalls'}, {k:v for k,v in base.items() if k!='syscalls'})
        extra = effective['syscalls'][len(base['syscalls']):]
        self.assertEqual(set(n for rule in extra for n in rule['names']), {'clone','unshare','mount','umount2','pivot_root'})
        self.assertTrue(all(rule['includes']=={'arches':['amd64']} for rule in extra))

    def test_clone_requires_user_namespace_and_rejects_foreign_flags(self):
        rule=next(r for r in prepare.seccomp()['syscalls'] if r.get('includes')=={'arches':['amd64']} and r['names']==['clone'])
        arg=rule['args'][0]
        def permitted(flags):return flags & arg['value'] == arg['valueTwo']
        newuser=0x10000000
        self.assertTrue(permitted(newuser|0x20000|0x20000000|17))
        self.assertTrue(permitted(newuser|0x20000|0x40000000|17))
        for flags in (17,0x20000|17,newuser|0x2000000,newuser|0x10000):
            self.assertFalse(permitted(flags))

    def test_unshare_does_not_allow_arbitrary_namespace_combinations(self):
        extra=[r for r in prepare.seccomp()['syscalls'] if r.get('includes')=={'arches':['amd64']} and r['names']==['unshare']]
        self.assertEqual({r['args'][0]['value'] for r in extra},{0x10000000,0x20000000})
        self.assertTrue(all(r['args'][0]['op']=='SCMP_CMP_EQ' for r in extra))

    def test_apparmor_preserves_specific_denials(self):
        template=(SECURITY/'upstream/apparmor-template.go').read_text().split('const baseTemplate = `',1)[1].split('`',1)[0]
        profile=prepare.apparmor()
        for line in template.splitlines():
            if line.strip().startswith('deny ') and line.strip()!='deny mount,':
                self.assertIn(line,profile)
        self.assertIn('abi <abi/4.0>',profile)
        self.assertIn('  userns,',profile)
        self.assertNotIn('  mount,',profile)
        self.assertNotIn('flags=(unconfined)',profile)
        self.assertNotIn('{{',profile)

    def test_compose_handles_renamed_project_without_mutating_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);path=root/'docker-compose.yml'
            content='services:\n  renamed-project:\n    image: example\nvolumes:\n  home:\n'
            path.write_text(content)
            overlay=prepare.compose(root)
            self.assertEqual(set(overlay['services']),{'renamed-project'})
            options=overlay['services']['renamed-project']['security_opt']
            self.assertEqual(options[0],'apparmor=devenv-agent-delivery-v1')
            self.assertEqual(path.read_text(),content)
            self.assertNotIn('cap_add',overlay['services']['renamed-project'])
            path.write_text('services:\n  first:\n  second:\n')
            with self.assertRaises(ValueError):prepare.compose(root)


if __name__=='__main__':unittest.main()

"""Copier variants, standalone artifacts and independent template/skill updates."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from tests.test_copier_releases import git,commit,contents,release,REPO

class VariantTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.source=self.root/'source';self.source.mkdir();shutil.copy(REPO/'copier.yml',self.source)
        shutil.copytree(REPO/'template',self.source/'template',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        git(self.source,'init','-q','-b','main');commit(self.source,'fixture A');git(self.source,'tag','v1.0.0')
    def generate(self,variant='debian',**kwargs):
        project=self.root/('project-'+variant)
        release.create_output('generate',str(self.source),'v1.0.0','fixture-'+variant,project,variant=variant,**kwargs)
        return project
    def test_local_project_name_is_forwarded_to_container_namespace(self):
        project=self.generate();(project/'.env').write_text('COMPOSE_PROJECT_NAME=renamed-project\n')
        script="import importlib.util,json; s=importlib.util.spec_from_file_location('runtime','infra/dev-container.py'); m=importlib.util.module_from_spec(s);s.loader.exec_module(m); c,n=m.configuration();print(json.dumps([c['name'],c['services'][n]['environment']['COMPOSE_PROJECT_NAME']]))"
        result=subprocess.run([sys.executable,'-c',script],cwd=project,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(json.loads(result.stdout),['renamed-project','renamed-project'])
    def test_default_debian_alpine_custom_and_invalid_inputs(self):
        for variant in ('debian','alpine','custom'):
            project=self.generate(variant,custom_image='alpine:3.22' if variant=='custom' else '')
            doc=json.loads((project/'.devenv.json').read_text());self.assertEqual(doc['variant'],variant)
            self.assertTrue((project/'.env.example').is_file());self.assertFalse((project/'.devcontainer').exists())
            config=subprocess.run(['docker','compose','config','--quiet'],cwd=project,capture_output=True,text=True)
            self.assertEqual(config.returncode,0,config.stderr)
            if variant=='custom':self.assertFalse((project/'.vendor').exists())
        output=self.root/'untouched';output.mkdir();(output/'own').write_text('keep');before=contents(output)
        for variant in ('unknown','../escape'):
            with self.assertRaises(ValueError):release.create_output('generate',str(self.source),'v1.0.0','fixture',output,variant)
            self.assertEqual(contents(output),before)
    def test_raw_special_secret_only_reaches_dev_and_quiet_validation(self):
        project=self.generate();marker='synthetic $dollars ;$(false) "quotes"'
        (project/'secrets.env').write_text('FIXTURE_SECRET='+marker+'\n')
        config=subprocess.run(['docker','compose','--profile','build','config','--format','json'],cwd=project,capture_output=True,text=True,check=True)
        doc=json.loads(config.stdout);self.assertEqual(doc['services']['dev']['environment']['FIXTURE_SECRET'],marker.replace('$','$$'))
        for name,service in doc['services'].items():
            if name!='dev':self.assertNotIn('FIXTURE_SECRET',service.get('environment',{}));self.assertNotIn('FIXTURE_SECRET',service.get('build',{}).get('args',{}))
        quiet=subprocess.run([sys.executable,'infra/dev-container.py','config'],cwd=project,capture_output=True,text=True)
        self.assertEqual(quiet.returncode,0,quiet.stderr);self.assertNotIn(marker,quiet.stdout+quiet.stderr)
    def test_secret_canaries_excluded_from_render_and_archive(self):
        marker='synthetic-release-secret-canary'
        (self.source/'template/secrets.env').write_text('TOKEN='+marker)
        git(self.source,'add','-f','template/secrets.env');commit(self.source,'canary');git(self.source,'tag','v1.0.1')
        output=self.root/'bundle';release.create_output('release',str(self.source),'v1.0.1','fixture',output)
        archive=next(output.glob('*.tar.gz'))
        with tarfile.open(archive) as tar:
            self.assertNotIn('secrets.env',tar.getnames())
            for member in tar:
                if member.isfile():self.assertNotIn(marker.encode(),tar.extractfile(member).read())
        self.assertNotIn(marker,next(output.glob('*.manifest.json')).read_text())
    def test_two_template_states_preserve_project_ownership_even_upstream_delete(self):
        project=self.generate();git(project,'init','-q','-b','main')
        for name in ('compose.yaml','Dockerfile','project.mk','project/packages.txt','.devenv.json'):
            with (project/name).open('a') as stream:
                if name!='.devenv.json':stream.write('\n# own adjustment\n')
        own=project/'.agents/skills/own/SKILL.md';own.parent.mkdir(parents=True);own.write_text('own skill')
        (project/'secrets.env').write_text('TOKEN=local synthetic')
        commit(project,'own project');before={name:(project/name).read_bytes() for name in ('compose.yaml','Dockerfile','project.mk','project/packages.txt','.devenv.json','.components.lock.json')}
        (self.source/'template/infra/new-managed.txt').write_text('new infra')
        (self.source/'template/project.mk').write_text('upstream change')
        (self.source/'template/project/packages.txt').unlink()
        commit(self.source,'fixture B');git(self.source,'tag','v1.1.0')
        result=subprocess.run([sys.executable,'infra/template-update.py','--ref','v1.1.0'],cwd=project,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        for name,value in before.items():self.assertEqual((project/name).read_bytes(),value,name)
        self.assertEqual(own.read_text(),'own skill');self.assertEqual((project/'secrets.env').read_text(),'TOKEN=local synthetic');self.assertEqual((project/'infra/new-managed.txt').read_text(),'new infra')
    def test_template_then_independent_skill_update_and_complete_fragments(self):
        skills=self.root/'skills-source';skills.mkdir();git(skills,'init','-q');(skills/'packages').mkdir();package=skills/'skills/demo';(package/'integration').mkdir(parents=True);(package/'scripts').mkdir()
        (package/'SKILL.md').write_text('demo one');script=package/'scripts/demo.py';script.write_text('#!/usr/bin/env python3\nprint("demo")\n');script.chmod(0o755)
        (package/'integration/build.json').write_text(json.dumps({'debian':['python3'],'alpine':['python3']}))
        (package/'integration/compose.json').write_text(json.dumps({'services':{'dev':{'environment':{'PACKAGE_FIXTURE':'selected'}}}}))
        manifest=dict(interface=1,kind='skill',name='demo',files=['skills/demo/'+p for p in ['SKILL.md','scripts/demo.py','integration/build.json','integration/compose.json']],build=['skills/demo/integration/build.json'],compose=['skills/demo/integration/compose.json'],commands={'demo-tool':'skills/demo/scripts/demo.py'})
        (skills/'packages/demo.json').write_text(json.dumps(manifest));commit(skills,'skill one');first=git(skills,'rev-parse','HEAD')
        project=self.generate(selections=[dict(kind='skill',name='demo',source=str(skills),ref=first)])
        self.assertEqual((project/'.agents/skills/demo/SKILL.md').read_text(),'demo one');git(project,'init','-q','-b','main');commit(project,'initial project')
        updater=(project/'.agents/skills/template-update/SKILL.md').read_bytes();(project/'secrets.env').write_text('TOKEN=synthetic local')
        (self.source/'template/infra/new-managed.txt').write_text('two');commit(self.source,'template two');git(self.source,'tag','v1.1.0')
        result=subprocess.run([sys.executable,'infra/template-update.py','--ref','v1.1.0'],cwd=project,capture_output=True,text=True);self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads((project/'.components.lock.json').read_text())['components']['skill:demo']['revision'],first)
        (package/'SKILL.md').write_text('demo two');commit(skills,'skill two');second=git(skills,'rev-parse','HEAD')
        result=subprocess.run([sys.executable,'infra/components.py','update','--kind','skill','--name','demo','--source',str(skills),'--ref',second],cwd=project,capture_output=True,text=True);self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual((project/'.agents/skills/demo/SKILL.md').read_text(),'demo two');self.assertEqual((project/'.agents/skills/template-update/SKILL.md').read_bytes(),updater)
        self.assertEqual((project/'secrets.env').read_text(),'TOKEN=synthetic local')
        result=subprocess.run([sys.executable,'infra/dev-container.py','config'],cwd=project,capture_output=True,text=True);self.assertEqual(result.returncode,0,result.stderr)
        lock=json.loads((project/'.components.lock.json').read_text());self.assertEqual(lock['components']['skill:demo']['integration']['packages'],['python3'])
        # Generic installer exposes the executable from this same package revision.
        import importlib.util
        spec=importlib.util.spec_from_file_location('install_test',project/'infra/install-integrations.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        bindir=self.root/'bin';bindir.mkdir();module.install(project/'.components.lock.json',bindir)
        self.assertEqual((bindir/'demo-tool').readlink().as_posix(),'/workspace/.agents/skills/demo/scripts/demo.py')
    def test_release_artifacts_for_every_variant_filter_local_canaries(self):
        marker='synthetic-never-distribute-marker'
        for name in ['.env','secrets.env','.local/state','compose.override.yaml','.vendor/tools/secrets.env']:
            path=self.source/'template'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(marker)
            git(self.source,'add','-f','template/'+name)
        commit(self.source,'local data canaries');git(self.source,'tag','v1.0.1')
        for variant in ['debian','alpine','custom']:
            output=self.root/('bundle-'+variant)
            release.create_output('release',str(self.source),'v1.0.1','release-'+variant,output,variant,custom_image='alpine:3.22' if variant=='custom' else '')
            manifest=json.loads(next(output.glob('*.manifest.json')).read_text());self.assertEqual(manifest['answers']['variant'],variant)
            with tarfile.open(next(output.glob('*.tar.gz'))) as archive:
                self.assertIn('compose.yaml',archive.getnames());self.assertIn('infra/dev-container.py',archive.getnames())
                for member in archive:
                    self.assertFalse(member.name.endswith('secrets.env'));self.assertNotIn('.local',Path(member.name).parts);self.assertNotIn('.git',Path(member.name).parts)
                    if member.isfile():self.assertNotIn(marker.encode(),archive.extractfile(member).read())

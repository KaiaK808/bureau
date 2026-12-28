"""Offline Trivy qualification: real snapshots and receipts, fake pinned executable."""
import copy
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import git_maintenance
from publication_fixture import private_git_homes

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'templates/scripts'


def load(name, path=None):
    spec = importlib.util.spec_from_file_location('trivy_test_' + name, path or SCRIPTS / ('bureau-' + name + '.py'))
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value)
    return value


FAKE = r'''
import json, os, pathlib, shutil, subprocess, sys, time
sys.dont_write_bytecode = True
args = sys.argv[1:]
options = json.loads(pathlib.Path(SETTINGS).read_text())
record = dict(argv=args, env=dict(os.environ), cwd=os.getcwd(), executable=sys.argv[0],
              entries=sorted(os.listdir(pathlib.Path(sys.argv[0]).parent)),
              run_mode=pathlib.Path(sys.argv[0]).parent.parent.stat().st_mode & 0o777,
              bin_mode=pathlib.Path(sys.argv[0]).parent.stat().st_mode & 0o777,
              helper=shutil.which('trivy-helper'), adjacent=(pathlib.Path(sys.argv[0]).parent/'trivy-helper').exists())
cache=pathlib.Path(args[args.index('--cache-dir')+1])
record['cache_files']=sorted(str(p.relative_to(cache)) for p in cache.rglob('*') if p.is_file())
for key in ('--config','--ignorefile'):
    if key in args: record[key]=pathlib.Path(args[args.index(key)+1]).read_text()
if '--download-db-only' in args or '--download-java-db-only' in args:
    kind='java-db' if '--download-java-db-only' in args else 'db'
    folder=cache/kind;folder.mkdir(exist_ok=True)
    (folder/'metadata.json').write_text(json.dumps(options['metadata']))
    (folder/('trivy-java.db' if kind=='java-db' else 'trivy.db')).write_bytes(b'verified database fixture')
    record['refresh']=True
else:
    directory=pathlib.Path(args[-1]);side=pathlib.Path(args[args.index('--output')+1]).stem
    record['side']=side
    rows=[]
    record['files']={str(p.relative_to(directory)):p.read_bytes().decode(errors='replace') for p in directory.rglob('*') if p.is_file()}
    for name,text in record['files'].items():
        leaf=pathlib.Path(name).name
        if leaf in ('package-lock.json','npm-shrinkwrap.json','pnpm-lock.yaml','yarn.lock','uv.lock','poetry.lock','go.mod','go.sum') or leaf.startswith('requirements') or leaf.lower().startswith('dockerfile') or leaf.endswith(('.tf','.dockerfile')) or 'compose' in leaf:
            result=dict(Target=name, Vulnerabilities=[], Misconfigurations=[])
            if leaf.startswith('requirements'):
                for raw in text.split('\n'):
                    if 'badpkg==' in raw:
                        result['Vulnerabilities'].append(dict(VulnerabilityID='CVE-FIXTURE',PkgName='badpkg',InstalledVersion=raw.split('==')[1].strip(),Severity=options.get('severity','HIGH'),Description='private-source'))
            if leaf=='Dockerfile' or leaf.endswith('.tf'):
                for line,raw in enumerate(text.split('\n'),1):
                    if 'UNSAFE' in raw:
                        result['Misconfigurations'].append(dict(ID='AVD-FIXTURE',Severity='HIGH',CauseMetadata=dict(StartLine=line,EndLine=line,Resource='' if options.get('no_resource') else raw.split('UNSAFE')[-1].strip()),Message='private-source'))
                if 'NOHEALTH' in text:
                    # The real pinned release reports file-level checks without cause lines.
                    result['Misconfigurations'].append(dict(ID='DS-0026',Severity='LOW',Status='FAIL',CauseMetadata=dict(Provider='Dockerfile',Service='general')))
                    result['Misconfigurations'].append(dict(ID='DS-PASS',Severity='HIGH',Status='PASS',CauseMetadata=dict(Provider='Dockerfile',Service='general')))
            if name!=options.get('missing'):rows.append(result)
    value=dict(SchemaVersion=2,Results=rows)
    if side==options.get('bad_side'): value=dict(SchemaVersion=2)
    pathlib.Path(args[args.index('--output')+1]).write_text('bad json' if options.get('bad_json') else json.dumps(value))
with open(CALLS,'a') as out:out.write(json.dumps(record)+'\n')
if options.get('hook') and not pathlib.Path(options['hook']+'.done').exists():
    pathlib.Path(options['hook']+'.done').write_text('once')
    proc=subprocess.run([PYTHON,'-I','-B',options['hook']],capture_output=True)
    pathlib.Path(options['hook']+'.log').write_bytes(proc.stdout+proc.stderr)
    if proc.returncode:sys.exit(proc.returncode)
if options.get('sleep'):time.sleep(options['sleep'])
if options.get('fork'):
    child=subprocess.Popen(['/bin/sleep','30']);pathlib.Path(options['fork']).write_text(str(child.pid))
sys.exit(options.get('exit',0) if record.get('side')==options.get('exit_side','head') else 0)
'''


def fake_install(root, scripts=None):
    scripts = scripts or root
    calls, settings, binary = root/'trivy-calls.jsonl', root/'trivy-settings.json', root/'operator-bin/trivy'
    settings.write_text('{}'); binary.parent.mkdir(exist_ok=True)
    binary.write_text('#!'+sys.executable+' -I\nSETTINGS='+repr(str(settings))+'\nCALLS='+repr(str(calls))+
                      '\nPYTHON='+repr(sys.executable)+'\n'+FAKE); binary.chmod(0o700)
    pins=scripts/'bureau-trivy-pins.json'; m=load('trivy')
    value=json.loads((SCRIPTS/'bureau-trivy-pins.json').read_text())
    value['platforms'][m.platform_key()]=dict(archive='fixture.tar.gz',archive_sha256='0'*64,
                                            binary_sha256=m.scan.file_sha(binary),binary_size=binary.stat().st_size)
    pins.write_text(json.dumps(value))
    wrapper=root/'network-wrapper.py'
    wrapper.write_text('import json,os,sys\nwith open('+repr(str(root/'network-calls.jsonl'))+
                       ',"a") as out:out.write(json.dumps(sys.argv[1:])+"\\n")\nos.execv(sys.argv[1],sys.argv[1:])\n')
    cache=root/'operator-cache'; cache.mkdir(exist_ok=True)
    make_cache(cache)
    return dict(binary=binary,pins=pins,settings=settings,calls=calls,cache=cache,
                prefix=[sys.executable,'-I','-B',str(wrapper)])


def make_cache(cache, age=0, java=False):
    now=datetime.now(timezone.utc)
    meta=dict(Version=2,UpdatedAt=(now-timedelta(hours=age)).isoformat(),
              NextUpdate=(now+timedelta(hours=6)).isoformat(),DownloadedAt=now.isoformat())
    for kind in ('db','java-db') if java else ('db',):
        folder=cache/kind;folder.mkdir(exist_ok=True)
        (folder/'metadata.json').write_text(json.dumps(meta))
        (folder/('trivy-java.db' if kind=='java-db' else 'trivy.db')).write_bytes(b'fixture database')
    refresh_record(cache, java)
    return meta


def refresh_record(cache, java=False):
    m=load('trivy'); files=m.scan.directory_files(cache,exclude=(m.CACHE_RECORD,))
    record=dict(schema_version=1,version=m.VERSION,metadata=m.metadata(cache,java),files=files,digest=m.scan.digest(files))
    (cache/m.CACHE_RECORD).write_text(json.dumps(record))
    return record


def inject_isolation(scripts, fixture, available=True):
    path=scripts/'bureau-scan.py'
    path.write_text(path.read_text()+'\n\ndef network_prefix(system=None): return '+repr(fixture['prefix'])+
                    '\n\ndef probe_network(prefix, root, env): return '+repr(available)+'\n')


class TrivyTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='bureau-trivy-test-');self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name).resolve();self.repo=self.root/'repo';self.repo.mkdir()
        self.m=load('trivy');self.s=self.m.scan;self.install=fake_install(self.root)
        self.config=dict(qa=dict(trivy=dict(enabled=True,cache_dir=str(self.install['cache']))))
        self.env={**os.environ,**git_maintenance.OFF_ENV,**private_git_homes(self.root),'GIT_CEILING_DIRECTORIES':str(self.root),
                  'GIT_CONFIG_GLOBAL':os.devnull,'GIT_CONFIG_NOSYSTEM':'1',
                  'GIT_AUTHOR_NAME':'Test','GIT_COMMITTER_NAME':'Test','GIT_AUTHOR_EMAIL':'test@example.invalid',
                  'GIT_COMMITTER_EMAIL':'test@example.invalid','PYTHONDONTWRITEBYTECODE':'1'}
        # The scanner also reads the fixture trees through Git in this process.
        environment=patch.dict(os.environ,self.env,clear=True)
        environment.start();self.addCleanup(environment.stop)
        self.git('init','-qb','main')
        self.write('requirements.txt','safe==1.0\n');self.write('Dockerfile','FROM scratch\nUSER 1000\n')
        self.commit();self.base=self.head
        self.write('requirements.txt','safe==1.0\nbadpkg==1.0\n');self.commit()

    def git(self,*args):
        return subprocess.check_output(['git','-C',str(self.repo),*args],env=self.env,text=True,stderr=subprocess.DEVNULL,timeout=15).strip()

    def write(self,name,data):
        path=self.repo/name;path.parent.mkdir(exist_ok=True,parents=True)
        path.write_bytes(data) if isinstance(data,bytes) else path.write_text(data)

    def commit(self):
        self.git('add','.');self.git('commit','-qm','test: scanner fixture');self.head=self.git('rev-parse','HEAD')

    def measure(self,**kw):
        return self.m.measure(self.repo,self.config,self.base,self.head,_state=self.root/'state',
                              _binary=self.install['binary'],_pins=self.install['pins'],
                              _prefix=self.install['prefix'],_probe=lambda *args:True,**kw)

    def calls(self):
        return [json.loads(row) for row in self.install['calls'].read_text().splitlines()] if self.install['calls'].exists() else []

    def mode(self,**values): self.install['settings'].write_text(json.dumps(values))

    def blocking(self): self.config['qa']['trivy']['mode']='blocking'

    def test_off_no_operation_and_applicability_precedes_prerequisites(self):
        self.config={};self.assertIsNone(self.measure());self.assertFalse((self.root/'state').exists())
        self.config=dict(qa=dict(trivy=dict(enabled=True,mode='blocking',cache_dir=str(self.install['cache']))))
        self.git('rm','requirements.txt','Dockerfile');self.commit();self.base=self.head
        self.install['binary'].unlink();shutil.rmtree(self.install['cache'])
        with patch.object(self.s,'probe_network',side_effect=AssertionError('probe must not run')), \
             patch.object(self.m,'verify_copy',side_effect=AssertionError('binary must not be checked')), \
             patch.object(self.m,'snapshots',side_effect=AssertionError('empty inventory needs no snapshot copy')):
            value=self.measure()
        self.assertEqual(value['receipt']['status'],'not_applicable');self.assertFalse(value['receipt']['blocking']);self.assertEqual(self.calls(),[])
        self.assertIn('image scanning is not part of this release',value['projection']['qualifications'])

    def test_digest_size_nonregular_and_missing_platform_never_execute(self):
        original=self.install['binary'].read_bytes()
        for kind in ('bytes','size','symlink','directory','fifo','platform'):
            with self.subTest(kind=kind):
                target=self.install['binary']
                if target.is_dir():target.rmdir()
                elif target.exists() or target.is_symlink():target.unlink()
                target.write_bytes(original);target.chmod(0o700)
                saved=self.install['pins'].read_bytes()
                if kind=='bytes':target.write_bytes(original+b'\n# tampered\n')
                elif kind=='size':
                    p=json.loads(saved);p['platforms'][self.m.platform_key()]['binary_size']+=1;self.install['pins'].write_text(json.dumps(p))
                elif kind=='symlink':
                    target.unlink();other=self.root/'other';other.write_bytes(original);target.symlink_to(other)
                elif kind=='directory':target.unlink();target.mkdir()
                elif kind=='fifo':target.unlink();os.mkfifo(target)
                else:
                    p=json.loads(saved);p['platforms']={};self.install['pins'].write_text(json.dumps(p))
                value=self.measure();self.assertEqual(value['receipt']['status'],'unavailable',value)
                self.assertEqual(self.calls(),[]);self.install['pins'].write_bytes(saved)
                if kind=='platform':self.assertIn('missing Trivy pin',value['receipt']['reason'])

    def test_exact_env_flags_private_binary_and_every_call_wrapped(self):
        (self.install['cache']/'policy/content').mkdir(parents=True)
        (self.install['cache']/'policy/content/checks.rego').write_text('hostile checks')
        refresh_record(self.install['cache'])
        extra={key:'private-key' for key in ('TRIVY_SKIP_FILES','TRIVY_CONFIG','GH_TOKEN','OPENAI_API_KEY','NVIDIA_INFERENCE_KEY','BUREAU_SECRET','DOCKER_HOST')}
        (self.install['binary'].parent/'trivy-helper').write_text('must not execute')
        with patch.dict(os.environ,extra),patch.object(self.s,'run_process',wraps=self.s.run_process) as launch:
            value=self.measure()
        self.assertEqual(value['receipt']['status'],'measured',value)
        self.assertIn('image scanning is not part of this release',value['projection']['qualifications'])
        report=json.loads(Path(value['receipt']['report_path']).read_text())
        for record in (value['receipt'],value['projection'],report):
            self.assertFalse(any(key.startswith('image') for key in record))
        calls=self.calls();self.assertEqual(len(calls),2)
        for call,invocation in zip(calls,launch.call_args_list):
            env=call['env'];run=Path(env['HOME']).parent
            expected=dict(PATH='/usr/bin:/bin',LANG='C.UTF-8',TZ='UTC',HOME=str(run/'home'),XDG_CONFIG_HOME=str(run/'config'),XDG_CACHE_HOME=str(run/'cache'),TMPDIR=str(run/'tmp'),PYTHONDONTWRITEBYTECODE='1')
            self.assertEqual(invocation.kwargs['env'],expected)
            observed=dict(env);observed.pop('__CF_USER_TEXT_ENCODING',None);self.assertEqual(observed,expected)
            self.assertEqual(invocation.args[0][:len(self.install['prefix'])],self.install['prefix'])
            self.assertEqual(call['entries'],['trivy']);self.assertEqual((call['run_mode'],call['bin_mode']),(0o700,0o700))
            self.assertNotEqual(call['executable'],str(self.install['binary']));self.assertIsNone(call['helper']);self.assertFalse(call['adjacent'])
            self.assertEqual(call['--config'],'');self.assertEqual(call['--ignorefile'],'')
            for flag in self.m.FLAGS['scan']:self.assertIn(flag,call['argv'])
            self.assertNotIn('policy/content/checks.rego',call['cache_files']);self.assertNotIn('--download-db-only',call['argv'])
            self.assertEqual(call['argv'],self.m.scan_argv(Path(call['executable']),run,run/'db-cache',call['side'],run/call['side'])[1:])
        self.assertNotIn('private-key',json.dumps(value));self.assertNotIn('private-source',json.dumps(value['projection']))

    def test_operator_swap_after_copy_has_no_effect_private_tampering_is_unavailable(self):
        original=self.m.cache_snapshot
        def swap(*args,**kwargs):
            self.install['binary'].write_text('#!/bin/sh\nexit 97\n')
            return original(*args,**kwargs)
        with patch.object(self.m,'cache_snapshot',side_effect=swap):value=self.measure()
        self.assertEqual(value['receipt']['status'],'measured');self.assertEqual(len(self.calls()),2)
        # Fresh fixture, then mutate the private executable after the base call.
        self.install['binary'].unlink();self.install=fake_install(self.root)
        run=self.m.run_side
        def tamper(binary,*args,**kwargs):
            result=run(binary,*args,**kwargs)
            if args[5]=='base':binary.write_text('#!/bin/sh\nexit 98\n')
            return result
        with patch.object(self.m,'run_side',side_effect=tamper):value=self.measure()
        self.assertEqual(value['receipt']['status'],'unavailable',value)

    def test_cache_digest_stale_updated_at_and_record_metadata_tamper(self):
        cache=self.install['cache'];(cache/'db/trivy.db').write_bytes(b'changed')
        value=self.measure();self.assertEqual(value['receipt']['reason'],'cache digest mismatch');self.assertEqual(self.calls(),[])
        make_cache(cache,age=72)
        value=self.measure();self.assertEqual(value['receipt']['reason'],'stale database');self.assertEqual(self.calls(),[])
        self.assertIsNotNone(value['receipt']['db_digest']);self.assertIsNotNone(value['receipt']['db_updated_at'])
        make_cache(cache);record=json.loads((cache/self.m.CACHE_RECORD).read_text());record['metadata']['db']['UpdatedAt']='2099-01-01T00:00:00Z'
        (cache/self.m.CACHE_RECORD).write_text(json.dumps(record));self.assertEqual(self.measure()['receipt']['reason'],'cache metadata mismatch')

    def test_isolation_unavailable_never_executes(self):
        self.blocking()
        with patch.object(self.m.scan,'network_prefix',return_value=None),patch.object(self.m.scan,'probe_network',return_value=False):
            value=self.m.measure(self.repo,self.config,self.base,self.head,_binary=self.install['binary'],_pins=self.install['pins'])
        self.assertEqual(value['receipt']['reason'],'network isolation unavailable');self.assertTrue(value['receipt']['blocking']);self.assertEqual(self.calls(),[])

    def test_refresh_is_only_networked_operation_and_checks_private_bytes(self):
        self.mode(metadata=make_cache(self.install['cache']))
        with patch.object(self.s,'run_process',wraps=self.s.run_process) as launch:
            record=self.m.refresh(self.root/'refreshed',java=True,repo=self.repo,_binary=self.install['binary'],_pins=self.install['pins'])
        self.assertEqual(len(launch.call_args_list),2)
        for call in launch.call_args_list:
            argv=call.args[0];self.assertEqual(argv[1],'image');self.assertNotIn('--offline-scan',argv)
            self.assertIn('--skip-version-check',argv);self.assertIn('--disable-telemetry',argv)
            self.assertEqual(call.kwargs['env']['PATH'],'/usr/bin:/bin');self.assertNotEqual(argv[0],str(self.install['binary']))
        self.assertEqual(set(record['metadata']),{'db','java-db'})
        with patch.object(self.m,'refresh',side_effect=AssertionError('stage must never refresh')):self.measure()

    def test_coverage_missing_lock_missing_result_base_failure_and_exception(self):
        self.blocking();self.write('package.json',json.dumps(dict(dependencies=dict(dep='^1'))));self.commit()
        value=self.measure();self.assertEqual(value['receipt']['status'],'reduced_coverage');self.assertTrue(value['receipt']['blocking'])
        self.assertIn('manifest without lockfile',value['receipt']['reason'])
        self.write('package-lock.json',json.dumps(dict(packages={'':dict(dependencies=dict(dep='^1'))})));self.commit()
        self.mode(missing='package-lock.json');value=self.measure();self.assertIn('inventory target absent',value['receipt']['reason'])
        self.mode(bad_side='base');value=self.measure();self.assertEqual(value['receipt']['status'],'reduced_coverage');self.assertIn('base not measured',value['receipt']['reason'])
        self.mode();self.git('rm','package-lock.json');self.write('requirements.txt','safe==1.0\n')
        exception=[dict(kind='coverage',file='package.json',owner='team',reason='temporary fixture',expires='2099-01-01')]
        self.write(self.m.EXCEPTIONS,json.dumps(exception));self.commit();self.base=self.head
        self.commit_empty();value=self.measure();self.assertEqual(value['receipt']['status'],'reduced_coverage');self.assertFalse(value['receipt']['blocking'])
        self.write('requirements.txt','badpkg==1.0\n');self.commit();self.assertTrue(self.measure()['receipt']['blocking'],'coverage exception must not suppress new high findings')

    def commit_empty(self):
        self.git('commit','--allow-empty','-qm','test: head');self.head=self.git('rev-parse','HEAD')

    def test_hostile_native_files_inline_comments_and_head_exception_have_no_effect(self):
        for name in ('trivy.yaml','nested/.trivyignore','nested/.trivyignore.yaml','nested/trivy.yml'):
            self.write(name,'ignore everything\n')
        self.write('Dockerfile','# trivy:ignore:AVD-FIXTURE\nFROM scratch\n# UNSAFE resource-a\n')
        self.write(self.m.EXCEPTIONS,json.dumps([dict(id='CVE-FIXTURE',owner='team',reason='head-only',expires='2099-01-01')]))
        self.commit();value=self.measure();self.assertEqual(value['receipt']['findings_suppressed'],0)
        head=self.calls()[-1]
        for name in ('trivy.yaml','nested/.trivyignore','nested/.trivyignore.yaml','nested/trivy.yml'):self.assertNotIn(name,head['files'])
        self.assertNotIn('trivy:ignore:',head['files']['Dockerfile']);self.assertIn(dict(file='Dockerfile',line=1),value['projection']['removed_inline_ignores']['head'])
        self.assertEqual(value['receipt']['findings_new'],2)

    def test_inline_ignore_preserves_quoted_comment_tokens_and_prefix_bytes(self):
        comments=(b'# trivy:ignore:AVD-FIXTURE',b'// trivy:ignore:AVD-FIXTURE',
                  b'/* trivy:ignore:AVD-FIXTURE */')
        prefixes=(b'  endpoint = "https://example.invalid/#part/*text<!--"  \t',)
        for prefix in prefixes:
            for comment in comments:
                with self.subTest(prefix=prefix,comment=comment):
                    data=b'first = 1\n'+prefix+comment+b'\nlast = 2\n'
                    self.assertEqual(self.m.remove_inline_ignores(data),(b'first = 1\n'+prefix+b'\nlast = 2\n',[2]))

    def test_inline_ignore_preserves_escaped_quotes_and_backslashes(self):
        prefixes=(br'endpoint = "escaped \" // # /* <!-- still quoted"  ',
                  br'endpoint = "escaped backslash \\"  ')
        for prefix in prefixes:
            for comment in (b'#',b'//',b'/*'):
                ending=b' */' if comment==b'/*' else b''
                with self.subTest(prefix=prefix,comment=comment):
                    data=prefix+comment+b' trivy:ignore:AVD-FIXTURE'+ending+b'\n'
                    self.assertEqual(self.m.remove_inline_ignores(data),(prefix+b'\n',[1]))

    def test_inline_ignore_ordinary_comments_and_literal_markers(self):
        for comment in (b'# trivy:ignore:AVD-FIXTURE',b'// trivy:ignore:AVD-FIXTURE',
                        b'/* trivy:ignore:AVD-FIXTURE */'):
            with self.subTest(comment=comment):
                self.assertEqual(self.m.remove_inline_ignores(comment+b'\n'),(b'\n',[1]))
                self.assertEqual(self.m.remove_inline_ignores(b'value = 1'+comment+b'\n'),(b'value = 1\n',[1]))
        literal=b'endpoint = "https://example.invalid/#trivy:ignore:literal"\n'
        self.assertEqual(self.m.remove_inline_ignores(literal),(literal,[]))
        crlf=b'endpoint = "https://example.invalid"\t# trivy:ignore:AVD-FIXTURE\r\n'
        self.assertEqual(self.m.remove_inline_ignores(crlf),(b'endpoint = "https://example.invalid"\t\r\n',[1]))
        for comment in (b'/* trivy:ignore:AVD-FIXTURE */',):
            prefix=b'value = 1 /* ordinary comment */ \t'
            self.assertEqual(self.m.remove_inline_ignores(prefix+comment+b' \t\r\n'),(prefix+b' \t\r\n',[1]))

    def test_inline_ignore_quoted_configuration_reaches_scanner_with_exact_prefix(self):
        prefix=br'  endpoint = "https://example.invalid/#part and \"quoted\""  '+b'\t'
        comments=(b'# trivy:ignore:AVD-FIXTURE',b'// trivy:ignore:AVD-FIXTURE',
                  b'/* trivy:ignore:AVD-FIXTURE */')
        self.write('infra.tf',b'\n'.join(prefix+comment for comment in comments)+b'\n');self.commit()
        value=self.measure();expected=(prefix+b'\n')*len(comments)
        self.assertEqual(self.calls()[-1]['files']['infra.tf'].encode(),expected)
        self.assertEqual(value['receipt']['status'],'measured',value['projection'])
        self.assertEqual(value['projection']['removed_inline_ignores']['head'],
                         [dict(file='infra.tf',line=line) for line in range(1,len(comments)+1)])

    def test_inline_ignore_unterminated_quote_is_unchanged_and_reduces_coverage(self):
        self.write('requirements.txt','safe==1.0\n');self.commit();self.base=self.head
        for quote in (b'"',b"'"):
            for comment in (b'#',b'//',b'/*',b'<!--'):
                with self.subTest(quote=quote,comment=comment):
                    data=b'endpoint = '+quote+b'https://example.invalid '+comment+b' trivy:ignore:AVD-FIXTURE\n'
                    self.assertEqual(self.m.remove_inline_ignores(data),(data,[]))
                    self.write('infra.tf',data);self.commit()
                    for mode in ('advisory','blocking'):
                        self.config['qa']['trivy']['mode']=mode
                        value=self.measure();self.assertEqual(self.calls()[-1]['files']['infra.tf'],data.decode())
                        self.assertEqual(value['receipt']['status'],'reduced_coverage',value['projection'])
                        self.assertEqual(value['receipt']['blocking'],mode=='blocking')
                        self.assertIn('inline ignore format not recognised: infra.tf',value['receipt']['reason'])
                        self.assertNotIn(dict(file='infra.tf',line=1),value['projection']['removed_inline_ignores']['head'])

    def test_inline_ignore_unterminated_or_nontrailing_block_is_unchanged(self):
        for data in (b'value = 1 /* trivy:ignore:AVD-FIXTURE\n',
                     b'value = 1 <!-- trivy:ignore:AVD-FIXTURE\n',
                     b'value = 1 /* trivy:ignore:AVD-FIXTURE */ + 2\n',
                     b'value = 1 <!-- trivy:ignore:AVD-FIXTURE --> + 2\n'):
            with self.subTest(data=data):
                self.assertEqual(self.m.remove_inline_ignores(data),(data,[]))
                self.write('infra.tf',data);self.commit();value=self.measure()
                self.assertEqual(value['receipt']['status'],'reduced_coverage')
                self.assertIn('inline ignore format not recognised: infra.tf',value['receipt']['reason'])

    def test_per_type_ignore_comments_preserve_review_values(self):
        fixtures={
            'compose.yaml':(b'ENDPOINT: https://example.invalid/path # trivy:ignore:X\n',
                            b'ENDPOINT: https://example.invalid/path \n'),
            'cloudformation.yaml':(b'  Value: "https://example.invalid/#part" # trivy:ignore:X\r\n',
                                   b'  Value: "https://example.invalid/#part" \r\n'),
            'cloudformation.template':(b'\nValue: plain # trivy:ignore:X\n',b'\nValue: plain \n'),
            'single.yaml':(b"path: 'C:\\' # trivy:ignore:X user's note\n",b"path: 'C:\\' \n"),
            'doubled.yml':(b"value: 'it''s C:\\' # trivy:ignore:X\n",b"value: 'it''s C:\\' \n"),
            'double.yaml':(br'value: "escaped \" # still quoted" # trivy:ignore:X'+b'\n',
                           br'value: "escaped \" # still quoted" '+b'\n'),
            'plain.yaml':(b'value: user\'s "plain scalar # trivy:ignore:X\n',
                          b'value: user\'s "plain scalar \n'),
            'Dockerfile':(b'FROM scratch\n \t# trivy:ignore:X\r\n',b'FROM scratch\n \t\r\n'),
            'infra.tf':(b'value = "https://example.invalid/#part" # trivy:ignore:X\n'
                        b'value = 1 // trivy:ignore:X\nvalue = 2 /* trivy:ignore:X */ \t\n',
                        b'value = "https://example.invalid/#part" \nvalue = 1 \nvalue = 2  \t\n'),
            'config.hcl':(b'# trivy:ignore:X\n// trivy:ignore:X\n/* trivy:ignore:X */\n',b'\n\n\n'),
            'infra.bicep':(br"var value = 'escaped \' // # still quoted' // trivy:ignore:X"+b'\n'
                           b'var other = 1 /* trivy:ignore:X */\r\n',
                           br"var value = 'escaped \' // # still quoted' "+b'\nvar other = 1 \r\n'),
        }
        self.blocking();self.write('requirements.txt','safe==1.0\n');self.commit();self.base=self.head
        for name,(original,_) in fixtures.items():self.write(name,original)
        self.commit();value=self.measure();files=self.calls()[-1]['files']
        for name,(original,expected) in fixtures.items():
            with self.subTest(file=name):
                self.assertEqual(files[name].encode(),expected)
                self.assertEqual([row['line'] for row in value['projection']['removed_inline_ignores']['head'] if row['file']==name],
                                 [i for i,line in enumerate(original.split(b'\n'),1) if b'trivy:ignore:' in line])
        self.assertEqual(value['receipt']['status'],'measured',value['projection'])
        self.assertFalse(value['receipt']['blocking']);self.assertEqual(value['projection']['coverage'],[])

    def test_noncomment_ignore_markers_are_preserved_and_reduce_coverage(self):
        fixtures={
            'compose.yaml':b'password: secret#trivy:ignore:X\n',
            'slash.yaml':b'value: https://example.invalid/path // trivy:ignore:X\n',
            'block.yml':b'value: plain /* trivy:ignore:X */\n',
            'literal.yaml':b'value: "# trivy:ignore:X"\n',
            'cloudformation.json':b'{"Value": "literal # trivy:ignore:X"}\n',
            'cloudformation.template':b' \r\n {"Value": "literal // trivy:ignore:X"}\r\n',
            'comments.json':b'{"Value": 1} # trivy:ignore:X\n',
            'Dockerfile':b'FROM scratch\nRUN echo secret # trivy:ignore:X\n',
            'hash.bicep':b'var value = 1 # trivy:ignore:X\n',
            'literal.tf':b'value = "# trivy:ignore:X"\n',
        }
        for suffix in ('yaml','json','tf','hcl','bicep','dockerfile','template'):
            fixtures['html.'+suffix]=b'<!-- trivy:ignore:X -->\n'
        self.blocking();self.write('requirements.txt','safe==1.0\n');self.commit();self.base=self.head
        for name,original in fixtures.items():self.write(name,original)
        self.commit()
        for mode in ('advisory','blocking'):
            with self.subTest(mode=mode):
                self.config['qa']['trivy']['mode']=mode;value=self.measure();files=self.calls()[-1]['files']
                report=json.loads(Path(value['receipt']['report_path']).read_text())
                for name,original in fixtures.items():
                    with self.subTest(file=name):
                        self.assertEqual(files[name].encode(),original)
                        self.assertIn(dict(file=name,reason='inline ignore format not recognised'),report['inventory']['head']['issues'])
                self.assertEqual(value['receipt']['status'],'reduced_coverage',value['projection'])
                self.assertEqual(value['receipt']['blocking'],mode=='blocking')
                self.assertEqual(report['inventory']['head']['issues'],
                                 [dict(file=name,reason='inline ignore format not recognised') for name in sorted(fixtures)])
                self.assertEqual(value['projection']['removed_inline_ignores']['head'],[])

    def test_multiline_ignore_states_preserve_original_bytes_and_reduce_coverage(self):
        fixtures={
            'interpolation.tf':b'value = "${join("", ["https://example.invalid"])}" # trivy:ignore:X\n',
            'interpolation.bicep':b"var value = '$${replace('', '', 'https://example.invalid')}' // trivy:ignore:X\n",
            'literal.yaml':b'value: |\n  # trivy:ignore:X\n  text\n',
            'folded.yml':b'value: >-\n  # trivy:ignore:X\n  text\n',
            'header.yaml':b'value: |2 # trivy:ignore:X\n  text\n',
            'explicit.yaml':b'value: |2\n    more indented\n  # trivy:ignore:X\n',
            'tagged.yaml':b'value: &body !Sub |\n  # trivy:ignore:X\n',
            'flow.yaml':b'value: [\n  plain, # trivy:ignore:X\n  "quoted"\n]\n',
            'flow-header.yml':b'value: { # trivy:ignore:X\n  key: value\n}\n',
            'heredoc.tf':b'value = <<EOF\n# trivy:ignore:X\nEOF\n',
            'indented.hcl':b'value = <<-EOF\n  // trivy:ignore:X\n  EOF\n',
            'heredoc.dockerfile':b'FROM scratch\nRUN <<EOF\n# trivy:ignore:X\nEOF\n',
            'triple.bicep':b"var value = '''\n// trivy:ignore:X\n'''\n",
            'multiline.yaml':b'value: "first\n# trivy:ignore:X\nlast"\n',
            'multiline.tf':b'value = "first\n# trivy:ignore:X\nlast"\n',
            'multiline.bicep':b"var value = 'first\n// trivy:ignore:X\nlast'\n",
            'block.hcl':b'/* ordinary\n# trivy:ignore:X\n*/\n',
            'block.bicep':b'/* ordinary\n// trivy:ignore:X\n*/\n',
        }
        originals={}
        for name,original in fixtures.items():
            comment=b'// trivy:ignore:after' if name.endswith('.bicep') else b'# trivy:ignore:after'
            originals[name]=original+comment+b'\r\n'
        # Unterminated strings must carry state into all subsequent lines.
        originals['unterminated.yaml']=b'value: "first\n# trivy:ignore:X\n'
        originals['unterminated.hcl']=b'value = "first\n# trivy:ignore:X\n'
        originals['unterminated.bicep']=b"var value = 'first\n// trivy:ignore:X\n"
        self.blocking();self.write('requirements.txt','safe==1.0\n');self.commit();self.base=self.head
        for name,original in originals.items():self.write(name,original)
        self.commit();value=self.measure();files=self.calls()[-1]['files']
        report=json.loads(Path(value['receipt']['report_path']).read_text())
        for name,original in originals.items():
            with self.subTest(file=name):
                self.assertEqual(files[name].encode(),original)
                self.assertIn(dict(file=name,reason='inline ignore format not recognised'),report['inventory']['head']['issues'])
                self.assertEqual([row['line'] for row in value['projection']['removed_inline_ignores']['head'] if row['file']==name],
                                 [])
        self.assertEqual(value['receipt']['status'],'reduced_coverage',value['projection'])
        self.assertTrue(value['receipt']['blocking'])
        self.assertEqual(report['inventory']['head']['issues'],
                         [dict(file=name,reason='inline ignore format not recognised') for name in sorted(originals)])

    def test_original_inline_ambiguity_is_reported_on_both_snapshot_sides(self):
        original=b'value = "${join("", ["https://example.invalid"])}" # trivy:ignore:X\n'
        self.blocking();self.write('requirements.txt','safe==1.0\n');self.write('infra.tf',original)
        self.commit();self.base=self.head;value=self.measure()
        report=json.loads(Path(value['receipt']['report_path']).read_text())
        for side in ('base','head'):
            with self.subTest(side=side):
                self.assertIn(dict(file='infra.tf',reason='inline ignore format not recognised'),report['inventory'][side]['issues'])
                self.assertEqual(next(row for row in self.calls() if row['side']==side)['files']['infra.tf'].encode(),original)
                self.assertEqual(value['projection']['removed_inline_ignores'][side],[])
        self.assertEqual(value['receipt']['status'],'reduced_coverage');self.assertTrue(value['receipt']['blocking'])

    def check_retained_inline_formats(self, fixtures):
        self.write('requirements.txt','safe==1.0\n');self.commit();self.base=self.head
        for name,data in fixtures.items():self.write(name,data)
        self.commit()
        for mode in ('advisory','blocking'):
            with self.subTest(mode=mode):
                self.config['qa']['trivy']['mode']=mode;value=self.measure()
                files=self.calls()[-1]['files']
                report=json.loads(Path(value['receipt']['report_path']).read_text())
                for name,data in fixtures.items():
                    with self.subTest(file=name):
                        self.assertEqual(files[name].encode(),data)
                        self.assertIn(dict(file=name,reason='inline ignore format not recognised'),report['inventory']['head']['issues'])
                self.assertEqual(value['projection']['removed_inline_ignores']['head'],[])
                self.assertEqual(value['receipt']['status'],'reduced_coverage',value['projection'])
                self.assertEqual(value['receipt']['blocking'],mode=='blocking')

    def test_yaml_dotted_anchor_before_quoted_scalar_is_retained(self):
        self.check_retained_inline_formats({
            'quoted.yaml':b'value: &anchor.v1 "keep # literal" # trivy:ignore:X\n',
        })

    def test_yaml_dotted_anchor_before_block_scalar_is_retained(self):
        self.check_retained_inline_formats({
            'block.yaml':b'value: &anchor.v1 |\n  # trivy:ignore:X\n  keep literal\n',
        })

    def test_unrecognised_inline_shapes_are_retained(self):
        self.check_retained_inline_formats({
            'anchor.yaml':b'value: &anchor "literal" # trivy:ignore:X\n',
            'alias.yaml':b'value: *anchor # trivy:ignore:X\n',
            'tag.yaml':b'value: !custom "literal" # trivy:ignore:X\n',
            'flow.yaml':b'value: [one, two] # trivy:ignore:X\n',
            'flow.yml':b'value: {key: literal} # trivy:ignore:X\n',
            'unknown.tf':b'value = some_function(1) # trivy:ignore:X\n',
            'unknown.bicep':b'var value = 1 + 2 // trivy:ignore:X\n',
        })

    def test_docker_heredoc_delimiters_keep_all_later_markers(self):
        fixtures={}
        for index,delimiter in enumerate((b'EOF.txt',b'"EOF.txt"',b"'EOF.txt'",b'-EOF.txt',b'-"EOF.txt"',b"-'EOF.txt'")):
            fixtures['heredoc-'+str(index)+'.dockerfile']=(b'FROM alpine\nRUN cat <<'+delimiter+
                b'\nEOF\n# trivy:ignore:X\nEOF.txt\n# trivy:ignore:after\r\n')
        self.check_retained_inline_formats(fixtures)

    def test_file_level_misconfiguration_without_cause_lines_is_measured(self):
        # Shape seen from the real pinned 0.76.1: DS-0026 has only Provider and Service.
        self.write('Dockerfile','FROM scratch\n');self.commit();self.base=self.head
        self.write('Dockerfile','FROM scratch\n# NOHEALTH\n');self.commit()
        value=self.measure();self.assertEqual(value['receipt']['status'],'measured',value['projection'])
        self.assertEqual(value['receipt']['findings_new'],1,'the PASS entry must not count');existing=value['receipt']['findings_existing']
        row=value['projection']['findings'][0];self.assertEqual((row['rule_id'],row['line']),('DS-0026',0))
        self.base=self.head;self.write('Dockerfile','FROM scratch\n# NOHEALTH\nRUN true\n');self.commit()
        value=self.measure();self.assertEqual(value['receipt']['findings_new'],0);self.assertEqual(value['receipt']['findings_existing'],existing+1)

    def test_occurrence_counts_target_version_resource_and_lf_only_cause_hash(self):
        self.write('Dockerfile',b'FROM scratch\n# UNSAFE a\x0b\xe2\x80\xa8x\n');self.commit();self.base=self.head
        self.write('Dockerfile',b'FROM scratch\n# UNSAFE a\x0b\xe2\x80\xa8x\n# UNSAFE a\x0b\xe2\x80\xa8x\n');self.commit()
        value=self.measure();self.assertEqual(value['receipt']['findings_new'],1);self.assertEqual(value['receipt']['findings_existing'],2)
        report=json.loads(Path(value['receipt']['report_path']).read_text());directory=self.root/'lines';directory.mkdir()
        (directory/'Dockerfile').write_bytes(b'FROM scratch\n# UNSAFE a\x0b\xe2\x80\xa8x\n# UNSAFE a\x0b\xe2\x80\xa8x\n')
        raw={**report['head']['json'],'Results':[r for r in report['head']['json']['Results'] if r['Target']=='Dockerfile']}
        findings,_,_=self.m.report_findings(raw,directory,dict(targets=['Dockerfile']))
        self.assertEqual(findings[0]['cause_sha256'],self.s.sha(b'# UNSAFE a\x0b\xe2\x80\xa8x'))
        self.write('Dockerfile','FROM scratch\n# UNSAFE b\n');self.write('other/requirements.txt','badpkg==1.0\n');self.commit()
        value=self.measure();self.assertEqual(value['receipt']['findings_new'],2)
        self.write('requirements.txt','badpkg==2.0\n');self.commit();self.assertEqual(self.measure()['receipt']['findings_new'],3)

    def test_base_only_expired_exceptions_and_reuse_expiry(self):
        now=datetime.now(timezone.utc)
        rows=[dict(id='CVE-FIXTURE',package='badpkg',file='requirements.txt',owner='team',reason='accepted',expires=(now+timedelta(hours=1)).isoformat())]
        self.write('requirements.txt','safe==1.0\n');self.write(self.m.EXCEPTIONS,json.dumps(rows));self.commit();self.base=self.head
        self.write('requirements.txt','badpkg==1.0\n');self.commit();self.blocking()
        value=self.measure(reuse=True,pr=1);self.assertEqual(value['receipt']['findings_suppressed'],1);self.assertFalse(value['receipt']['blocking'])
        reused=self.measure(reuse=True,pr=2);self.assertEqual(value['receipt_path'],reused['receipt_path'])
        self.assertTrue((Path(value['receipt_path']).parent/'refs/pr-2').is_file())
        expired=self.measure(reuse=True,_now=now+timedelta(hours=2));self.assertNotEqual(value['receipt_path'],expired['receipt_path'])
        self.assertEqual(expired['receipt']['status'],'measured');self.assertEqual(expired['receipt']['findings_new'],1)
        self.assertTrue(expired['receipt']['blocking']);self.assertEqual(expired['receipt']['findings_suppressed'],0)

    def test_inventory_ecosystems_stale_names_unpinned_and_outside_v1(self):
        directory=self.root/'inventory';directory.mkdir()
        fixtures=[('package.json',json.dumps(dict(dependencies={'@scope/a':'^1','missing':'^2'}))),
                  ('pnpm-lock.yaml',"lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n      '@scope/a':\n        specifier: ^1\n        version: 1.0\n"),
                  ('pyproject.toml','[project]\ndependencies = [\n "Requests>=2",\n "missing-py==1",\n]\n[tool.poetry.group.dev.dependencies]\npytest = "*"\n'),
                  ('uv.lock','version = 1\n[[package]]\nname = "requests"\n[[package]]\nname = "pytest"\n'),
                  ('requirements-extra.txt','unpinned>=1\n'),('go.mod','module fixture\n'),('Cargo.lock','version = 4\n')]
        for name,text in fixtures:(directory/name).write_text(text)
        inv=self.m.inventory(directory);reasons=json.dumps(inv)
        self.assertIn('missing-py',reasons);self.assertIn('missing',reasons);self.assertIn('not exactly pinned',reasons)
        self.assertIn('Cargo.lock',inv['consistency_unchecked']);self.assertIn('manifest without lockfile',reasons)
        (directory/'yarn.lock').write_text('"@scope/a@^1", "@scope/a@^2":\n  version "1.0"\nmissing@^2:\n  version "2.0"\n')
        self.assertEqual(self.m.lock_names(directory/'yarn.lock'),{'@scope/a','missing'})
        (directory/'poetry.lock').write_text('[[package]]\nname = "missing-py"\n')
        self.assertEqual(self.m.lock_names(directory/'poetry.lock'),{'missing-py'})

    def test_pnpm_metadata_cannot_cover_an_unresolved_direct_dependency(self):
        self.blocking();self.write('requirements.txt','safe==1.0\n')
        locked="lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n      locked:\n        specifier: ^1\n        version: 1.0.0\n"
        self.write('package.json',json.dumps(dict(dependencies=dict(locked='^1'))))
        self.write('pnpm-lock.yaml',locked);self.commit();self.base=self.head
        self.assertEqual(self.measure()['receipt']['status'],'measured')
        self.write('package.json',json.dumps(dict(dependencies=dict(locked='^1',missing='^2'))))
        for sibling in ('dependenciesMeta','peerDependenciesMeta'):
            with self.subTest(sibling=sibling):
                self.write('pnpm-lock.yaml',locked+'    '+sibling+':\n      missing:\n        injected: true\n')
                self.commit();value=self.measure()
                report=json.loads(Path(value['receipt']['report_path']).read_text())
                self.assertIn('pnpm-lock.yaml',{row['Target'] for row in report['head']['json']['Results']})
                self.assertEqual(value['receipt']['status'],'reduced_coverage',value['projection'])
                self.assertIn('declared dependency missing from pnpm-lock.yaml: missing',value['receipt']['reason'])
                self.assertTrue(value['receipt']['blocking'])

    def test_pnpm_accepts_only_direct_dependency_tables_of_the_root_importer(self):
        text="importers:\n  .:\n"
        for table,name in (('dependencies','prod'),('devDependencies','dev'),('optionalDependencies','optional')):
            text+='    '+table+':\n      '+name+':\n        version: 1.0.0\n'
        text+='    dependenciesMeta:\n      nested:\n        dependencies:\n          metadata-only:\n            version: 1.0.0\n'
        text+='  other:\n    dependencies:\n      other-only:\n        version: 1.0.0\n'
        text+='    .:\n      dependencies:\n        nested-root-only:\n          version: 1.0.0\n'
        text+='packages:\n  packages-only:\n    version: 1.0.0\n'
        self.assertEqual(self.m.pnpm_names(text),{'prod','dev','optional'})

    def assert_format_coverage(self, value, name):
        self.assertEqual(value['receipt']['status'],'reduced_coverage',value['projection'])
        self.assertTrue(value['receipt']['blocking'])
        self.assertIn('lockfile format not recognised',value['receipt']['reason'])
        self.assertIn(name,value['receipt']['reason'])
        report=json.loads(Path(value['receipt']['report_path']).read_text())
        self.assertTrue(any(row['file']==name and 'lockfile format not recognised' in row['reason']
                            for row in report['inventory']['head']['issues']))
        # The scanner did report the lock/requirements target: this gap is the
        # consistency parser's decision, not a missing-result false positive.
        if name!='package.json' and name!='pyproject.toml':
            self.assertIn(name,{row['Target'] for row in report['head']['json']['Results']})

    def check_parser_formats(self, fixtures, name, unrecognised):
        self.blocking();self.write('requirements.txt','safe==1.0\n')
        for path,text in fixtures.items():self.write(path,text)
        self.commit();self.base=self.head
        value=self.measure()
        self.assertEqual(value['receipt']['status'],'measured',value['projection'])
        self.assertFalse(value['receipt']['blocking'])
        for text in unrecognised:
            with self.subTest(file=name,text=text):
                self.write(name,text);self.commit()
                self.assert_format_coverage(self.measure(),name)

    def test_round2_pnpm_irregular_indentation_cannot_promote_metadata(self):
        canonical="lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n      locked:\n        specifier: ^1\n        version: 1.0.0\n"
        self.blocking();self.write('requirements.txt','safe==1.0\n')
        self.write('package.json',json.dumps(dict(dependencies=dict(locked='^1'))))
        self.write('pnpm-lock.yaml',canonical);self.commit();self.base=self.head
        self.assertEqual(self.measure()['receipt']['status'],'measured')
        self.write('package.json',json.dumps(dict(dependencies=dict(locked='^1',missing='^2'))))
        self.write('pnpm-lock.yaml',"lockfileVersion: '9.0'\nimporters:\n  .:\n   dependencies:\n    locked:\n     specifier: ^1\n     version: 1.0.0\n   dependenciesMeta:\n    dependencies:\n      locked:\n        injected: true\n      missing:\n        injected: true\n")
        self.commit();self.assert_format_coverage(self.measure(),'pnpm-lock.yaml')

    def test_round2_yarn_header_comment_cannot_supply_a_selector(self):
        self.blocking();self.write('requirements.txt','safe==1.0\n')
        self.write('package.json',json.dumps(dict(dependencies=dict(locked='^1'))))
        self.write('yarn.lock','"locked@npm:^1":\n  version: 1.0.0\n');self.commit();self.base=self.head
        self.assertEqual(self.measure()['receipt']['status'],'measured')
        self.write('package.json',json.dumps(dict(dependencies=dict(locked='^1',missing='^2'))))
        self.write('yarn.lock','"locked@npm:^1": # , missing@npm:^2:\n  version: 1.0.0\n')
        self.commit();self.assert_format_coverage(self.measure(),'yarn.lock')

    def test_round2_toml_fallback_spaced_tables_cannot_hide_names(self):
        self.blocking();self.write('requirements.txt','safe==1.0\n')
        self.write('pyproject.toml','[project]\ndependencies = ["locked==1"]\n')
        self.write('uv.lock','version = 1\n[[package]]\nname = "locked"\n');self.commit();self.base=self.head
        with patch.object(self.m,'tomllib',None):
            self.assertEqual(self.measure()['receipt']['status'],'measured')
            for text in ('[tool . poetry . dependencies]\nmissing = "1"\n',
                         '[project . optional-dependencies]\ntest = ["missing==1"]\n'):
                with self.subTest(text=text):
                    self.write('pyproject.toml',text);self.commit()
                    self.assert_format_coverage(self.measure(),'pyproject.toml')

    def test_toml_fallback_dynamic_optional_group_cannot_hide_names(self):
        self.blocking();self.write('requirements.txt','safe==1.0\n')
        manifest='[project]\ndependencies = ["locked==1"]\n'
        self.write('pyproject.toml',manifest)
        self.write('uv.lock','version = 1\n[[package]]\nname = "locked"\n');self.commit();self.base=self.head
        self.write('pyproject.toml',manifest+'[project.optional-dependencies]\ndynamic = ["missing==2"]\n');self.commit()
        with patch.object(self.m,'tomllib',None):value=self.measure()
        self.assertEqual(value['receipt']['status'],'reduced_coverage',value['projection'])
        self.assertTrue(value['receipt']['blocking'])
        self.assertIn('declared dependency missing from uv.lock: missing',value['receipt']['reason'])
        report=json.loads(Path(value['receipt']['report_path']).read_text())
        self.assertIn('uv.lock',{row['Target'] for row in report['head']['json']['Results']})

    def test_toml_declared_name_parity_where_fallback_recognises_fixtures(self):
        if self.m.tomllib is None:self.skipTest('stdlib tomllib requires Python 3.11+')
        fixtures=[
            ('[project]\ndynamic = ["version"]\ndependencies = ["Requests[security]>=2"]\n',False),
            ('[project.optional-dependencies]\ndynamic = ["missing==2"]\n',False),
            ('[project.optional-dependencies]\ndynamic = ["dependencies"]\ntest = ["pytest==8"]\n',False),
            ('[project]\ndynamic = ["version"]\ndependencies = [\n "locked==1", # comment\n \'second>=2\',\n]\n'
             '[project.optional-dependencies]\ndynamic = ["missing==2"]\n',False),
            ('[tool.poetry.dependencies]\npython = "^3.9"\ndynamic = "*"\n'
             '[tool.poetry.dev-dependencies]\ndev = "*"\n'
             '[tool.poetry.group.dynamic.dependencies]\ncoverage = "*"\n'
             '[tool.poetry.group.dynamic.metadata.dependencies]\nignored = "*"\n',False),
            ('[tool.other]\ndynamic = ["ignored==1"]\n',False),
            ('[[package]]\nname = "dynamic"\ndependencies = [\n { name = "transitive" },\n]\n'
             '[[package]]\nname = "Second_Pkg"\n[package.metadata]\nname = "ignored"\n',True),
            ('[project . optional-dependencies]\ndynamic = ["missing==2"]\n',False),
            ('[tool.poetry.group."test.unit".dependencies]\ndynamic = "*"\n',False),
        ]
        recognised=0
        for text,lock in fixtures:
            with self.subTest(text=text,lock=lock):
                expected=self.m.toml_names(text,lock=lock)
                with patch.object(self.m,'tomllib',None):
                    try:actual=self.m.toml_names(text,lock=lock)
                    except ValueError:continue
                recognised+=1
                self.assertEqual(actual,expected)
        self.assertEqual(recognised,7)

    def test_case_variant_manifest_cannot_hide_an_unresolved_dependency(self):
        self.blocking();self.write('requirements.txt','safe==1.0\n')
        self.write('package.json',json.dumps(dict(dependencies=dict(locked='^1'))))
        self.write('package-lock.json',json.dumps(dict(packages={'':dict(dependencies=dict(locked='^1'))})))
        self.commit();self.base=self.head
        self.git('mv','package.json','case-rename.tmp');self.git('mv','case-rename.tmp','PACKAGE.JSON')
        self.write('PACKAGE.JSON',json.dumps(dict(dependencies=dict(locked='^1',missing='^2'))));self.commit()
        value=self.measure();self.assertEqual(value['receipt']['status'],'reduced_coverage',value['projection'])
        self.assertTrue(value['receipt']['blocking'])
        report=json.loads(Path(value['receipt']['report_path']).read_text())
        self.assertTrue(any(row['file']=='PACKAGE.JSON' for row in report['inventory']['head']['issues']))
        self.assertIn('package-lock.json',{row['Target'] for row in report['head']['json']['Results']})

    def test_all_recognised_inventory_names_reduce_coverage_for_case_variants(self):
        canonical=self.m.LOCKS | self.m.OTHER | {'package.json','pyproject.toml','go.mod','requirements.txt','requirements-dev.txt'}
        for index,name in enumerate(sorted(canonical)):
            for variant in (name.upper(),name.swapcase()):
                with self.subTest(name=name,variant=variant):
                    directory=self.root/('case-'+str(index));directory.mkdir(exist_ok=True)
                    for path in directory.iterdir():path.unlink()
                    (directory/variant).write_text('unrecognised fixture\n')
                    self.assertTrue(self.m.inventory_name(variant))
                    inv=self.m.inventory(directory)
                    self.assertTrue(inv['applicable'])
                    self.assertTrue(any(row['file']==variant for row in inv['issues']),inv)
                    skipped=self.m.inventory(directory,skipped=[variant])
                    self.assertTrue(any(row['file']==variant for row in skipped['issues']),skipped)

    def test_canonical_parser_policy_does_not_reuse_legacy_clean_receipt(self):
        self.blocking();self.write('requirements.txt','safe==1.0\n')
        self.write('package.json',json.dumps(dict(dependencies=dict(locked='^1',missing='^2'))))
        self.write('yarn.lock','"locked@npm:^1": # , missing@npm:^2:\n  version: 1.0.0\n')
        self.commit();self.base=self.head
        inventory,digest=self.m.inventory,self.s.digest
        def legacy_inventory(*args):
            value=inventory(*args)
            # Reproduce the pre-hardening receipt, whose parser missed the gap.
            value['issues']=[]
            return value
        def legacy_digest(value):
            if isinstance(value,dict) and 'inventory' in value:value={**value,'inventory':'canonical-v2'}
            return digest(value)
        with patch.object(self.m,'inventory',side_effect=legacy_inventory),patch.object(self.s,'digest',side_effect=legacy_digest):
            old=self.measure()
        self.assertEqual(old['receipt']['status'],'measured');self.assertFalse(old['receipt']['blocking'])
        current=self.measure(reuse=True)
        self.assertNotEqual(old['receipt_path'],current['receipt_path'])
        self.assertEqual(len(self.calls()),4)
        self.assert_format_coverage(current,'yarn.lock')

    def test_parser_and_neutralization_policy_remeasure_previous_clean_receipts(self):
        self.blocking();self.write('requirements.txt','safe==1.0\n')
        self.write('yarn.lock','"locked@npm:^1":\n  version: 1.0.0\n  unsupported body text\n')
        self.commit();self.base=self.head
        inventory,digest=self.m.inventory,self.s.digest
        def legacy_inventory(*args):
            value=inventory(*args);value['issues']=[]
            return value
        for identity in ('previous-parser','missing-neutralization','previous-neutralization'):
            with self.subTest(identity=identity):
                shutil.rmtree(self.root/'state',ignore_errors=True)
                def legacy_digest(value):
                    if isinstance(value,dict) and 'inventory' in value:
                        value=dict(value)
                        if identity=='previous-parser':value['inventory']='canonical-v3'
                        if identity=='previous-neutralization':value['neutralization']='previous'
                        else:value.pop('neutralization',None)
                    return digest(value)
                before=len(self.calls())
                with patch.object(self.m,'inventory',side_effect=legacy_inventory),patch.object(self.s,'digest',side_effect=legacy_digest):
                    old=self.measure()
                self.assertEqual(old['receipt']['status'],'measured');self.assertFalse(old['receipt']['blocking'])
                current=self.measure(reuse=True)
                self.assertNotEqual(old['receipt_path'],current['receipt_path'])
                self.assertEqual(len(self.calls())-before,4,'both snapshots must be remeasured')
                self.assert_format_coverage(current,'yarn.lock')

    def test_narrowed_policies_remeasure_previously_accepted_shapes(self):
        self.blocking();self.write('requirements.txt','safe==1.0\n')
        self.write('yarn.lock','"locked@npm:^1":\n  version: 1.0.0\n  dependencies: ? missing\n')
        self.write('compose.yaml','value: &anchor.v1 "keep # literal" # trivy:ignore:X\n')
        self.commit();self.base=self.head
        inventory,digest=self.m.inventory,self.s.digest
        def legacy_inventory(*args):
            value=inventory(*args);value['issues']=[]
            return value
        for policy,previous in (('inventory','canonical-v4'),('neutralization','per-type-v1')):
            with self.subTest(policy=policy):
                shutil.rmtree(self.root/'state',ignore_errors=True)
                def legacy_digest(value):
                    if isinstance(value,dict) and value.get('checks')=='embedded':value={**value,policy:previous}
                    return digest(value)
                before=len(self.calls())
                with patch.object(self.m,'inventory',side_effect=legacy_inventory),patch.object(self.s,'digest',side_effect=legacy_digest):
                    old=self.measure()
                self.assertEqual(old['receipt']['status'],'measured');self.assertFalse(old['receipt']['blocking'])
                current=self.measure(reuse=True)
                self.assertNotEqual(old['receipt_path'],current['receipt_path'])
                self.assertEqual(len(self.calls())-before,4,'each changed policy must invalidate reuse independently')
                self.assert_format_coverage(current,'yarn.lock')
                self.assertIn('inline ignore format not recognised: compose.yaml',current['receipt']['reason'])

    def test_pnpm_canonical_keys_and_unrecognised_file_syntax(self):
        canonical="lockfileVersion: '9.0'\nimporters:\n  '.':\n    \"dependencies\":\n      locked:\n        specifier: ^1\n        version: 1.0.0\n"
        self.check_parser_formats({'package.json':json.dumps(dict(dependencies=dict(locked='^1'))),
                                   'pnpm-lock.yaml':canonical},'pnpm-lock.yaml',[
            canonical+'packages:\n   unrelated:\n    version: 1.0.0\n',
            canonical+'packages:\n\tunrelated: {}\n',
            canonical+'packages:\n    unrelated: {}\n',
            canonical+'  other: {dependencies: {missing: 2}}\n',
            canonical+'  other:\n    dependencies: [missing]\n',
            canonical+'  ? missing\n  : value\n',
            canonical+'  other: &alias\n    dependencies: {}\n',
            canonical+'  .:\n    dependencies:\n      missing:\n        version: 2.0.0\n'])

    def test_yarn_canonical_selectors_and_unrecognised_headers(self):
        canonical='# yarn lockfile v1\n"@scope/a@^1", "@scope/a@^2":\n  version "1.0"\nlocked@^1:\n  version "1.0"\n'
        self.check_parser_formats({'package.json':json.dumps(dict(dependencies={'locked':'^1','@scope/a':'^1'})),
                                   'yarn.lock':canonical},'yarn.lock',[
            canonical+'missing@^2: trailing\n',canonical+'missing@^2: # comment\n',
            canonical+'"missing@^2#fragment":\n',canonical+'  # indented comment\n',
            canonical+'unexpected-top-level-text\n',canonical+'missing@^2, :\n'])

    def test_yarn_unrecognised_indented_body_reduces_coverage(self):
        canonical='"locked@npm:^1":\n  version: 1.0.0\n'
        self.check_parser_formats({'package.json':json.dumps(dict(dependencies=dict(locked='^1'))),
                                   'yarn.lock':canonical},'yarn.lock',[
            canonical+'  unsupported body text\n',
            canonical+'  version = "2.0.0"\n',
            canonical+'  version: "unterminated\n',
            canonical+'  version: "1.0.0" trailing\n',
            canonical+'  dependencies: &alias\n',
            canonical+'  dependencies:\n    - missing\n',
            canonical+'  dependencies:\n    missing: {version: 2}\n',
            canonical+'   version: 2.0.0\n',
            canonical+'\tversion: 2.0.0\n',
            canonical+'      missing: 2.0.0\n'])

    def test_yarn_plain_scalars_reject_inline_nested_mapping_and_sequence(self):
        canonical='"locked@npm:^1":\n  version: 1.0.0\n'
        self.check_parser_formats({'package.json':json.dumps(dict(dependencies=dict(locked='^1'))),
                                   'yarn.lock':canonical},'yarn.lock',[
            canonical+'  dependencies: missing: 2.0.0\n',
            canonical+'  dependencies: - missing\n'])
        for line in ('  dependencies: missing: 2.0.0','  dependencies: - missing'):
            with self.subTest(line=line):
                with self.assertRaises(ValueError):self.m.yarn_names(canonical+line+'\n')

    def test_yarn_plain_scalar_with_trailing_colon_reduces_coverage(self):
        # A trailing colon would turn the value into a nested mapping key.
        canonical='"locked@npm:^1":\n  version: 1.0.0\n'
        self.check_parser_formats({'package.json':json.dumps(dict(dependencies=dict(locked='^1'))),
                                   'yarn.lock':canonical},'yarn.lock',[
            canonical+'  dependencies: missing:\n',canonical+'  resolved missing:\n'])
        for line in ('  dependencies: missing:','  resolution: npm:','  resolved missing:'):
            with self.subTest(line=line):
                with self.assertRaises(ValueError):self.m.yarn_names(canonical+line+'\n')
        # Colons inside a value stay accepted, as tool-written protocols use them.
        self.assertEqual(self.m.yarn_names(canonical+'  resolution: locked@npm:1.0.0\n'),{'locked'})

    def test_yarn_plain_scalar_reserved_prefixes_reduce_coverage(self):
        canonical='"locked@npm:^1":\n  version: 1.0.0\n'
        invalid=('? missing','@missing','%TAG','&anchor','*alias','!tag','|','>','`text`')
        self.check_parser_formats({'package.json':json.dumps(dict(dependencies=dict(locked='^1'))),
                                   'yarn.lock':canonical},'yarn.lock',[
            canonical+'  dependencies: '+value+'\n' for value in invalid]+[
            canonical+'  integrity missing: 2\n',canonical+'  integrity arbitrary text\n'])
        for separator in (': ',' '):
            for value in (*invalid,'missing: 2','value # comment','unrecognised body text'):
                with self.subTest(separator=separator,value=value):
                    with self.assertRaises(ValueError):self.m.yarn_names(canonical+'  value'+separator+value+'\n')

    def test_yarn_plain_scalar_allowlist_keeps_tool_written_values(self):
        values=('1.2.3','^1.2.3','~2.0','<3','npm:^1','npm:@scope/pkg@~2','file:../local',
                'link:../local','patch:pkg@npm%3A1.0.0','workspace:.','git+ssh://git@example.invalid/pkg.git',
                'https://registry.example.invalid/pkg.tgz','sha512-AbC+def/123==','10c0/012345abcdef',
                'true','false','10c0','node','hard','cli.js','os=linux & cpu=x64')
        for value in values:
            for separator in ((': ',) if ' ' in value else (': ',' ')):
                with self.subTest(separator=separator,value=value):
                    text='"locked@npm:^1":\n  value'+separator+value+'\n'
                    self.assertEqual(self.m.yarn_names(text),{'locked'})

    def test_realistic_yarn_lockfiles_keep_full_coverage(self):
        v1='''# THIS IS AN AUTOGENERATED FILE. DO NOT EDIT THIS FILE DIRECTLY.
# yarn lockfile v1

"@babel/code-frame@^7.24.7":
  version "7.24.7"
  resolved "https://registry.yarnpkg.com/@babel/code-frame/-/code-frame-7.24.7.tgz#d1f1c3f1"
  integrity sha512-0ApjOAT1N2mPW3BKzGKC04iOT4y3N8WAW7STmA==
  dependencies:
    "@babel/highlight" "^7.24.7"
    picocolors "^1.0.0"

"@babel/highlight@^7.24.7":
  version "7.24.7"
  resolved "https://registry.yarnpkg.com/@babel/highlight/-/highlight-7.24.7.tgz#a1b2c3d4"
  integrity sha512-EHPjHeYvJK0P7qLKaQh3bQ== sha1-ABCdef123==
  dependencies:
    picocolors "^1.0.0"

picocolors@^1.0.0:
  version "1.1.0"
  resolved "https://registry.yarnpkg.com/picocolors/-/picocolors-1.1.0.tgz#fe387f5c"
  integrity sha512-oCLfiwoDPqeQlbb9HdRmCG==
'''
        berry='''# This file is generated by running "yarn install" inside your project.
# Manual changes might be lost - proceed with caution!

__metadata:
  version: 8
  cacheKey: 10c0

"@babel/code-frame@npm:^7.24.7":
  version: 7.24.7
  resolution: "@babel/code-frame@npm:7.24.7"
  dependencies:
    "@babel/highlight": "npm:^7.24.7"
    picocolors: "npm:^1.0.0"
  peerDependencies:
    supports-color: ">=7"
  peerDependenciesMeta:
    supports-color:
      optional: true
  checksum: 10c0/0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
  languageName: node
  linkType: hard

"@babel/highlight@npm:^7.24.7":
  version: 7.24.7
  resolution: "@babel/highlight@npm:7.24.7"
  dependencies:
    picocolors: "npm:^1.0.0"
  checksum: 10c0/abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789
  languageName: node
  linkType: hard

"picocolors@npm:^1.0.0":
  version: 1.1.0
  resolution: "picocolors@npm:1.1.0"
  bin:
    colors: bin/colors.js
  conditions: os=linux & cpu=x64
  dependenciesMeta:
    optional-helper:
      optional: true
  checksum: 10c0/123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0
  languageName: node
  linkType: hard
'''
        names={'@babel/code-frame','@babel/highlight','picocolors'}
        self.blocking();self.write('requirements.txt','safe==1.0\n')
        self.write('package.json',json.dumps(dict(dependencies={'@babel/code-frame':'^7.24.7','picocolors':'^1.0.0'})))
        for text in (v1,berry,v1.replace('\n','\r\n'),berry.replace('\n','\r\n')):
            with self.subTest(text=text):
                self.write('yarn.lock',text);self.commit();self.base=self.head
                self.assertEqual(self.m.lock_names(self.repo/'yarn.lock'),names)
                value=self.measure();self.assertEqual(value['receipt']['status'],'measured',value['projection'])
                self.assertFalse(value['receipt']['blocking']);self.assertEqual(value['projection']['coverage'],[])

    def test_yarn_v1_and_berry_body_forms_keep_full_coverage(self):
        v1='''# yarn lockfile v1
"@scope/a@^1", "@scope/a@^2":
  version "1.0.0"
  resolved "https://registry.example.invalid/a/-/a-1.0.0.tgz#abc"
  integrity sha512-abc== sha1-def==
  dependencies:
    locked "^1"
  optionalDependencies:
    "@scope/optional" "~2"

locked@^1:
  version "1.0.0"
'''
        berry='''# This file is generated by running "yarn install" inside your project.
__metadata:
  version: 8
  cacheKey: 10c0

"@scope/a@npm:^1, @scope/a@npm:^2":
  version: 1.0.0
  resolution: "@scope/a@npm:1.0.0"
  dependencies:
    locked: "npm:^1"
    "@scope/optional": 'npm:~2'
  optionalDependencies:
    "@scope/optional": "npm:~2"
  peerDependencies:
    peer: ">=1"
  dependenciesMeta:
    "@scope/optional":
      optional: true
  peerDependenciesMeta:
    peer:
      optional: true
  bin:
    scope-tool: cli.js
  checksum: 10c0/abc
  conditions: os=linux & cpu=x64
  languageName: node
  linkType: hard

"locked@npm:^1":
  version: 1.0.0
  resolution: "locked@npm:1.0.0"
  languageName: node
  linkType: hard
'''
        self.write('requirements.txt','safe==1.0\n')
        self.write('package.json',json.dumps(dict(dependencies={'@scope/a':'^1','locked':'^1'})))
        for text in (v1,berry,v1.replace('\n','\r\n'),berry.replace('\n','\r\n')):
            with self.subTest(text=text):
                self.write('yarn.lock',text);self.commit();self.base=self.head
                self.assertEqual(self.m.lock_names(self.repo/'yarn.lock'),{'@scope/a','locked'})
                value=self.measure();self.assertEqual(value['receipt']['status'],'measured',value['projection'])
                self.assertFalse(value['receipt']['blocking']);self.assertEqual(value['projection']['coverage'],[])

    def test_json_manifest_and_lock_canonical_roots_and_unrecognised_forms(self):
        manifest=json.dumps(dict(dependencies=dict(locked='^1'),devDependencies=dict(dev='^2'),optionalDependencies=dict(opt='^3')))
        lock=json.dumps(dict(packages={'':dict(dependencies=dict(locked='^1'),devDependencies=dict(dev='^2'),optionalDependencies=dict(opt='^3'))}))
        self.check_parser_formats({'package.json':manifest,'package-lock.json':lock},'package.json',
                                  [manifest+' # comment','{"dependencies": ["locked"]}'])
        self.write('package.json',manifest)
        self.check_parser_formats({'package.json':manifest,'package-lock.json':lock},'package-lock.json',
                                  [lock+' trailing','{"packages": []}','{"dependencies": {"locked": "^1"}}'])

    def test_toml_canonical_and_unrecognised_syntax_with_and_without_tomllib(self):
        manifest='[project]\ndependencies = ["locked==1"]\n[project.optional-dependencies]\ntest = ["pytest==8"]\n[tool.poetry.group.dev.dependencies]\ncoverage = "*"\n'
        lock='version = 1\n[[package]]\nname = "locked"\n[[package]]\nname = "pytest"\n[[package]]\nname = "coverage"\n'
        fixtures={'pyproject.toml':manifest,'uv.lock':lock}
        self.check_parser_formats(fixtures,'uv.lock',[lock+'[package\n'])
        with patch.object(self.m,'tomllib',None):
            self.check_parser_formats(fixtures,'pyproject.toml',[
                manifest+'[tool . poetry . dependencies]\nmissing = "1"\n',
                manifest+'[project.optional-dependencies]\n"hidden" = ["missing==1"]\n',
                '[project]\ndependencies.hidden = ["missing==1"]\n',
                '[tool.poetry.dependencies]\nmissing.extra = "1"\n',
                '[tool.poetry.group."test.unit".dependencies]\nmissing = "1"\n'])
            self.write('pyproject.toml',manifest)
            self.check_parser_formats(fixtures,'uv.lock',[
                lock+'[[ package ]]\nname = "missing"\n',lock+'[[package]]\nversion = "1"\n',
                'package = [{ name = "locked" }]\n',lock+'[[package]]\nname = \'missing"\n'])

    def test_requirements_canonical_pins_and_unrecognised_options(self):
        canonical='# -r fake.txt\nlocked[extra]==1.2.3 # comment missing==2\nsecond==2.0\n'
        self.assertEqual(self.m.requirements_names(canonical),{'locked','second'})
        self.check_parser_formats({'requirements.txt':canonical},'requirements.txt',[
            canonical+'-r other.txt\n',canonical+'-c other.txt\n',canonical+'-e ./missing\n',
            canonical+'--hash=sha256:abcd\n',canonical+'--hash=sha256:abcd missing==2\n',
            canonical+'locked==1.2.3 --hash=sha256:abcd missing==2\n',
            canonical+'locked==1.2.3 \\\n  missing==2\n',
            canonical+'locked==1.2.3; python_version < "3.10"\n',
            canonical+'locked==1.2.3 missing==2\n'])

    def test_other_lock_parsers_ignore_sibling_metadata_and_transitive_entries(self):
        directory=self.root/'lock-scope';directory.mkdir()
        npm=dict(packages={'':dict(dependencies=dict(locked='^1'),dependenciesMeta=dict(missing={})),
                           'node_modules/missing':dict(version='2.0.0')},dependencies=dict(missing=dict(version='2.0.0')))
        for name in ('package-lock.json','npm-shrinkwrap.json'):
            (directory/name).write_text(json.dumps(npm))
            self.assertEqual(self.m.lock_names(directory/name),{'locked'})
        (directory/'yarn.lock').write_text('locked@^1:\n  version "1.0.0"\n  dependencies:\n    missing "^2"\n'
                                         '__metadata:\n  "missing@^2":\n    version: 2.0.0\n')
        self.assertEqual(self.m.lock_names(directory/'yarn.lock'),{'locked'})
        text='[[package]]\nname = "locked"\ndependencies = [\n { name = "transitive" },\n]\n[package.metadata]\nname = "missing"\n[metadata]\nname = "other"\n'
        self.assertEqual(self.m.toml_names(text,lock=True),{'locked'})
        with patch.object(self.m,'tomllib',None):
            self.assertEqual(self.m.toml_names(text,lock=True),{'locked'})

    def test_toml_fallback_excludes_nested_poetry_group_tables(self):
        text='[tool.poetry.group.dev.dependencies]\nlocked = "*"\n[tool.poetry.group.dev.metadata.dependencies]\nmissing = "*"\n'
        self.assertEqual(self.m.toml_names(text),{'locked'})
        with patch.object(self.m,'tomllib',None):
            self.assertEqual(self.m.toml_names(text),{'locked'})

    def test_toml_lock_requires_package_array_tables(self):
        for header in ('[package]','[[package]','[package]]'):
            with self.subTest(header=header):
                text='[metadata]\nname = "other"\n'+header+'\nname = "missing"\n'
                with self.assertRaises(ValueError):self.m.toml_names(text,lock=True)
                with patch.object(self.m,'tomllib',None):
                    with self.assertRaises(ValueError):self.m.toml_names(text,lock=True)

    def test_python39_toml_extras_multiline_optional_and_poetry_groups(self):
        text='[project]\ndependencies = [\n "requests[security]>=2", # inline comment\n "second>=1",\n]\n'
        text+='[project.optional-dependencies]\ntest = ["pytest==8"]\n[tool.poetry.group.test_unit.dependencies]\ncoverage = "*"\n'
        expected={'requests','second','pytest','coverage'}
        self.assertEqual(self.m.toml_names(text),expected)
        quoted=text.replace('group.test_unit','group."test.unit"')
        if self.m.tomllib is not None:self.assertEqual(self.m.toml_names(quoted),expected)
        with patch.object(self.m,'tomllib',None):
            self.assertEqual(self.m.toml_names(text),expected)
            with self.assertRaises(ValueError):self.m.toml_names(quoted)
            with self.assertRaises(ValueError):self.m.toml_names('[project]\ndependencies = [broken]\n')

    def test_malformed_shapes_and_unsupported_toml_fail_closed(self):
        for text in ('["project"]\ndependencies = ["missing==1"]\n',
                     'project = { dependencies = ["missing==1"] }\n',
                     '[project]\n"dependencies" = ["missing==1"]\n',
                     '[tool.poetry.dependencies.missing]\nversion = "1"\n'):
            with patch.object(self.m,'tomllib',None):
                with self.assertRaises(ValueError):self.m.toml_names(text)
        for name,data in (('package.json','[]'),('pyproject.toml','project = 1')):
            with self.subTest(name=name):
                self.write(name,data)
                lock='package-lock.json' if name=='package.json' else 'uv.lock'
                self.write(lock,'{}' if name=='package.json' else 'version = 1\n');self.commit()
                value=self.measure();self.assertEqual(value['receipt']['status'],'reduced_coverage')
                self.git('rm',name,lock);self.commit()
        (self.install['cache']/self.m.CACHE_RECORD).write_text('[]')
        value=self.measure();self.assertEqual(value['receipt']['status'],'not_measured');self.assertEqual(value['receipt']['reason'],'invalid cache record')
        self.install['pins'].write_text('[]')
        value=self.measure();self.assertEqual(value['receipt']['status'],'unavailable')

    def test_base_failure_never_labels_head_findings_as_new(self):
        self.blocking();self.mode(bad_side='base')
        value=self.measure();self.assertEqual(value['receipt']['status'],'reduced_coverage')
        self.assertTrue(value['receipt']['blocking']);self.assertEqual(value['receipt']['findings_new'],0)
        self.assertEqual(value['projection']['findings_unclassified'],1)
        self.assertTrue(all('count_rose' not in row for row in value['projection']['findings']))

    def test_base_failure_coverage_exception_cannot_waive_head_severity_floor(self):
        self.blocking();self.git('rm','Dockerfile')
        self.write('requirements.txt','safe==1.0; python_version >= "3.9"\n')
        self.write(self.m.EXCEPTIONS,json.dumps([dict(kind='coverage',file='requirements.txt',owner='team',
                   reason='accepted markers',expires='2099-01-01')]))
        self.commit();self.base=self.head
        self.write('new/requirements.txt','badpkg==1.0\n');self.commit()
        for severity,threshold,blocked in (('HIGH','HIGH',True),('MEDIUM','HIGH',False),('CRITICAL','CRITICAL',True)):
            with self.subTest(severity=severity,threshold=threshold):
                self.config['qa']['trivy']['block_severity']=threshold;self.mode(bad_side='base',severity=severity)
                value=self.measure();self.assertEqual(value['receipt']['status'],'reduced_coverage')
                self.assertTrue(all(row['excepted'] and row['file']=='requirements.txt' for row in value['projection']['coverage']))
                self.assertEqual(value['projection']['findings_unclassified'],1)
                self.assertEqual(value['receipt']['findings_new'],0)
                self.assertEqual(value['receipt']['blocking'],blocked,value['projection'])
                self.assertEqual(value['receipt']['new_severities'],[severity])

    def test_private_cache_mutation_is_not_measured_operator_mutation_cannot_affect_it(self):
        run=self.m.run_side
        def mutate(binary,pin,prefix,root,cache,env,side,directory,**kwargs):
            result=run(binary,pin,prefix,root,cache,env,side,directory,**kwargs)
            if side=='base':(self.install['cache']/'db/trivy.db').write_bytes(b'operator replacement')
            return result
        with patch.object(self.m,'run_side',side_effect=mutate):value=self.measure()
        self.assertEqual(value['receipt']['status'],'measured');self.assertEqual(value['receipt']['findings_new'],1)
        make_cache(self.install['cache'])
        def private(binary,pin,prefix,root,cache,env,side,directory,**kwargs):
            result=run(binary,pin,prefix,root,cache,env,side,directory,**kwargs)
            if side=='base':(cache/'db/trivy.db').write_bytes(b'private replacement')
            return result
        with patch.object(self.m,'run_side',side_effect=private):value=self.measure()
        self.assertEqual(value['receipt']['status'],'not_measured');self.assertEqual(value['receipt']['reason'],'head not measured')

    def test_missing_resource_and_trailing_ignore_keep_physical_lines(self):
        self.write('infra.tf','resource "example" "a" { # trivy:ignore:AVD-FIXTURE\n# UNSAFE resource\n}\n');self.commit()
        self.mode(no_resource=True);value=self.measure()
        head=self.calls()[-1]['files']['infra.tf']
        self.assertEqual(head.split('\n')[0],'resource "example" "a" { ');self.assertNotIn('trivy:ignore:',head)
        self.assertIn(dict(file='infra.tf',line=1),value['projection']['removed_inline_ignores']['head'])
        self.assertIn(dict(file='infra.tf',rule_id='AVD-FIXTURE'),value['projection']['missing_resources']['head'])

    def test_installer_copies_single_file_trivy_assets(self):
        (self.repo/'.bureau.json').write_text(json.dumps(self.config))
        p=subprocess.run([sys.executable,'-I','-B',str(ROOT/'scripts/bureau_install.py'),'assets','--repo',str(self.repo),
                          '--scope','scripts','--apply'],env=self.env,capture_output=True,text=True,timeout=30)
        self.assertEqual(p.returncode,0,p.stdout+p.stderr)
        for name in ('bureau-trivy.py','bureau-trivy.sh','bureau-trivy-pins.json','bureau-scan.py','bureau-scan-nonet.sb'):
            self.assertEqual((self.repo/'scripts'/name).read_bytes(),(SCRIPTS/name).read_bytes())

    def test_durable_attempts_reuse_invalidation_projection_bounds(self):
        self.write('requirements.txt','\n'.join('badpkg=='+str(i) for i in range(30))+'\n');self.commit()
        value=self.measure(pr=3);self.assertEqual(len(value['projection']['findings']),20);self.assertEqual(value['projection']['findings_omitted'],10)
        receipt=Path(value['receipt_path']);before=receipt.read_bytes();again=self.measure(reuse=True,pr=4)
        self.assertEqual(again['receipt_path'],str(receipt));self.assertEqual(receipt.read_bytes(),before)
        make_cache(self.install['cache']);changed=self.measure(reuse=True);self.assertNotEqual(changed['receipt_path'],str(receipt))
        self.assertEqual(receipt.read_bytes(),before)
        self.config['qa']['trivy']['block_severity']='CRITICAL';self.assertNotEqual(self.measure(reuse=True)['receipt_path'],changed['receipt_path'])

    def test_invalid_settings_doctor_and_inside_repo_cache(self):
        doctor=load('doctor');base=dict(linear=dict(teams=[dict(id='team',key='TEAM',states=dict(build='b'))]),agents={},repo={})
        for raw in (None,[],dict(enabled='true'),dict(mode='other'),dict(block_severity='ERROR'),dict(unknown=True),
                    dict(max_db_age_hours=0),dict(max_db_age_hours=True),dict(cache_dir='relative'),dict(enabled=True)):
            config={**base,'qa':dict(trivy=raw)}
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):self.m.settings(config)
                self.assertTrue(any('trivy' in error for error in doctor.validate(config)))
        for enabled in (False,True):
            for command in (None,'','bash build-image.sh'):
                with self.subTest(enabled=enabled,removed_setting=command):
                    self.config['qa']['trivy'].update(enabled=enabled,image_archive_command=command)
                    with patch.object(self.s,'run_process',side_effect=AssertionError('configuration must fail before execution')):
                        with self.assertRaisesRegex(ValueError,'unknown keys'):self.measure()
                    config={**base,**self.config}
                    self.assertIn('qa.trivy contains unknown keys or is not an object',doctor.validate(config))
        self.config['qa']['trivy'].pop('image_archive_command')
        self.config['qa']['trivy']['cache_dir']=str(self.repo/'cache')
        with self.assertRaisesRegex(ValueError,'outside'):self.measure()

    def test_negative_control_missing_guard_executes_tampered_binary(self):
        target=self.install['binary'];target.write_bytes(target.read_bytes()+b'\n# changed bytes\n')
        self.assertEqual(self.measure()['receipt']['status'],'unavailable');self.assertEqual(self.calls(),[])
        def unverified(source,directory,pin,name):
            directory.mkdir();result=directory/'trivy';shutil.copyfile(source,result);result.chmod(0o700);return result
        with patch.object(self.s,'verified_binary',side_effect=unverified),patch.object(self.m,'require_binary'):
            self.assertEqual(self.measure()['receipt']['status'],'measured')
        self.assertEqual(len(self.calls()),2,'negative control must expose execution without the guard')


@unittest.skipUnless(os.environ.get('BUREAU_TRIVY_REAL_TEST')=='1','optional maintainer/hosted CI binary qualification')
class RealBinaryTests(unittest.TestCase):
    def test_pinned_offline_flags_lockfile_and_dockerfile(self):
        m=load('trivy')
        with tempfile.TemporaryDirectory(prefix='bureau-trivy-real-') as temporary:
            root=Path(temporary).resolve();repo=root/'repo';repo.mkdir()
            env={**os.environ,**git_maintenance.OFF_ENV,**private_git_homes(root),'GIT_CONFIG_GLOBAL':os.devnull,'GIT_CONFIG_NOSYSTEM':'1',
                 'GIT_AUTHOR_NAME':'Test','GIT_COMMITTER_NAME':'Test','GIT_AUTHOR_EMAIL':'test@example.invalid','GIT_COMMITTER_EMAIL':'test@example.invalid'}
            def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],env=env,text=True).strip()
            git('init','-qb','main')
            (repo/'requirements.txt').write_text('requests==2.19.1\n')
            (repo/'Dockerfile').write_text('FROM alpine:3.20\nUSER root\nRUN echo fixture\n')
            git('add','.');git('commit','-qm','test: real binary fixture');base=git('rev-parse','HEAD')
            git('commit','--allow-empty','-qm','test: final head');head=git('rev-parse','HEAD')
            config=dict(qa=dict(trivy=dict(enabled=True,cache_dir=os.environ['BUREAU_TRIVY_CACHE'])))
            with patch.dict(os.environ,env,clear=True):
                value=m.measure(repo,config,base,head,_state=root/'state')
            self.assertEqual(value['receipt']['status'],'measured',value['projection'])
            report=json.loads(Path(value['receipt']['report_path']).read_text())
            for side in ('base','head'):
                self.assertEqual(report[side]['exit_code'],0)
                targets={r['Target'] for r in report[side]['json']['Results']}
                self.assertTrue({'requirements.txt','Dockerfile'} <= targets,targets)


if __name__=='__main__':unittest.main()

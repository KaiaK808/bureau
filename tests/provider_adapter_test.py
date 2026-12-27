import importlib.util
import atexit
import argparse
import io
from contextlib import nullcontext, redirect_stderr, redirect_stdout
import json
import os
from pathlib import Path
import signal
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from unittest.mock import Mock, patch

import git_maintenance
from runtime_fixture import copy_provider_support, without_boundary
from selected_cases import selected_cases
from process_helpers import product_environment

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=Path(os.environ.get('BUREAU_TEST_PROVIDER_SCRIPT',ROOT/'templates/scripts/bureau-provider.py'))
# A constrained validation run can namespace the adapter's otherwise fixed
# /tmp directory name. Only this allocation prefix changes in the private copy.
CODEX_TMP_PREFIX = os.environ.get('BUREAU_TEST_CODEX_TMP_PREFIX', 'bureau-codex-')
if CODEX_TMP_PREFIX != 'bureau-codex-':
    isolated = tempfile.TemporaryDirectory(prefix='bureau-pr7-provider-source-')
    atexit.register(isolated.cleanup)
    shutil.copy(SCRIPT.with_name('bureau-doctor.py'), isolated.name)
    copy_provider_support(SCRIPT.parent, isolated.name)
    shutil.copy(SCRIPT.with_name('bureau-review-config.py'), isolated.name)
    source = SCRIPT.read_text().replace("prefix='bureau-codex-'", 'prefix=' + repr(CODEX_TMP_PREFIX))
    SCRIPT = Path(isolated.name) / SCRIPT.name; SCRIPT.write_text(source)
spec=importlib.util.spec_from_file_location('provider',SCRIPT)
p=importlib.util.module_from_spec(spec); spec.loader.exec_module(p)

CODEX_RECONNECT_ERRORS = '''{"type":"error","message":"Reconnecting... 1/5 (unexpected status 503 Service Unavailable)"}
{"type":"error","message":"Reconnecting... 2/5 (unexpected status 503 Service Unavailable)"}
{"type":"error","message":"Reconnecting... 3/5 (unexpected status 503 Service Unavailable)"}
'''
CODEX_COMPLETED = '{"type":"turn.completed","usage":{"input_tokens":12,"output_tokens":3}}\n'
CODEX_MEMORY_PAIRS = (('--disable', 'memories'),
                      ('-c', 'memories.generate_memories=false'),
                      ('-c', 'memories.use_memories=false'))


class LoginCheckTests(unittest.TestCase):
    def check_login(self, runner, mode, *, doctor=False, escape=False):
        with tempfile.TemporaryDirectory(prefix='bureau login ') as temp:
            root=Path(temp); bin_dir=root/'bin'; bin_dir.mkdir()
            fake='#!'+sys.executable+'''
import json, os, pathlib, sys, time
root=pathlib.Path(__file__).resolve().parent.parent
runner=pathlib.Path(sys.argv[0]).name
assert sys.argv[1:] == (['auth','status','--json'] if runner == 'claude' else ['login','status'])
with (root/'calls').open('a') as calls: calls.write(str(os.getpid())+'\\n')
attempt=len((root/'calls').read_text().splitlines())
(root/('ready-'+str(os.getpid()))).touch()
mode=os.environ['FAKE_AUTH_MODE']
if mode == 'hang' or (mode in ('retry','retry-missing') and attempt == 1):
    while True: time.sleep(60)
# A healthy CLI can pause after readiness, longer than either test deadline.
time.sleep(.35)
if mode in ('missing','retry-missing'): sys.exit(1)
print(json.dumps({'loggedIn':mode != 'unconfirmed'}))
'''
            for name in ('claude','codex'):
                path=bin_dir/name; path.write_text(fake); path.chmod(0o755)
            config=root/'config.json'; config.write_text(json.dumps({'agents':{'runner':runner}}))
            env={'PATH':str(bin_dir)+os.pathsep+os.defpath,'FAKE_AUTH_MODE':mode,'TMPDIR':str(root)}
            children=[]; original_popen=subprocess.Popen; original_run=subprocess.run; original_auth=p.auth
            def start(*args, **kwargs):
                child=original_popen(*args, **kwargs); children.append(child)
                # Short communicate deadlines apply only to intentional hangs.
                ready=root/('ready-'+str(child.pid)); deadline=time.monotonic()+3
                while not ready.exists() and time.monotonic()<deadline: time.sleep(.005)
                self.assertTrue(ready.exists(),'fake login CLI did not reach its ready marker')
                hangs=mode == 'hang' or (mode in ('retry','retry-missing') and len(children) == 1)
                if not hangs: child.wait(timeout=5)
                return child
            def auth(options):
                if escape:
                    # Exercise the same entry point's generic handler without old source or a long wait.
                    return subprocess.run([runner, *(['auth','status','--json'] if runner == 'claude' else ['login','status'])],
                                          capture_output=True, text=True, timeout=.1)
                return original_auth(options, timeouts=(.1,.2))
            output=io.StringIO(); error=io.StringIO()
            try:
                with patch.dict(os.environ,env,clear=True), patch.object(subprocess,'Popen',side_effect=start), \
                        patch.object(subprocess,'run',wraps=original_run) as run, patch.object(p,'auth',side_effect=auth), \
                        patch.object(sys,'argv',[str(SCRIPT),'--stage','implement','--repo',str(root),'--config',str(config),'--check']), \
                        redirect_stdout(output), redirect_stderr(error):
                    if doctor:
                        spec=importlib.util.spec_from_file_location('login_doctor',SCRIPT.with_name('bureau-doctor.py'))
                        d=importlib.util.module_from_spec(spec); spec.loader.exec_module(d)
                        result=d.claude_logged_in(p,{'runner':runner},'default',timeout=.1)
                    else: result=p.main()
                for child in children:
                    self.assertIsNotNone(child.poll(),'fake login CLI survived the check')
                    with self.assertRaises(ProcessLookupError): os.kill(child.pid,0)
                calls=(root/'calls').read_text().splitlines()
                self.assertEqual(len(calls),len(children))
                return result, output.getvalue(), error.getvalue(), [call.kwargs['timeout'] for call in run.call_args_list]
            finally:
                for child in children:
                    if child.poll() is None: child.kill()
                    child.wait(timeout=5)
                    for stream in (child.stdin,child.stdout,child.stderr):
                        if stream is not None: stream.close()

    def test_first_timeout_then_login_allows_the_check_to_proceed(self):
        for runner in ('claude','codex'):
            with self.subTest(runner=runner):
                code,out,err,limits=self.check_login(runner,'retry')
                self.assertEqual((code,err),(0,''))
                self.assertEqual(json.loads(out),{'runner':runner,'authenticated':True})
                self.assertEqual(limits,[.1,.2])

    def test_confirmed_login_needs_only_one_call(self):
        for runner in ('claude','codex'):
            with self.subTest(runner=runner):
                code,out,err,limits=self.check_login(runner,'ready')
                self.assertEqual((code,err),(0,''))
                self.assertEqual(json.loads(out),{'runner':runner,'authenticated':True})
                self.assertEqual(limits,[.1])

    def test_two_timeouts_use_the_existing_auth_exit(self):
        for runner in ('claude','codex'):
            with self.subTest(runner=runner):
                code,out,err,limits=self.check_login(runner,'hang')
                self.assertEqual((code,out),(16,''))
                for text in ('login-check-timeout','after 0.3 s','the login itself was not found to be missing',
                             'rerun the stage; if it repeats, check host load or the CLI'):
                    self.assertIn(text,err)
                self.assertEqual(limits,[.1,.2])

    def test_missing_login_is_not_retried(self):
        for runner in ('claude','codex'):
            with self.subTest(runner=runner):
                code,out,err,limits=self.check_login(runner,'missing')
                self.assertEqual((code,out,err),(16,'',runner+' is not authenticated\n'))
                self.assertEqual(limits,[.1])
        code,out,err,limits=self.check_login('claude','unconfirmed')
        self.assertEqual((code,out,err),(16,'','Claude auth status did not confirm login\n'))
        self.assertEqual(limits,[.1])

    def test_missing_login_after_a_timeout_keeps_the_existing_message(self):
        for runner in ('claude','codex'):
            with self.subTest(runner=runner):
                code,out,err,limits=self.check_login(runner,'retry-missing')
                self.assertEqual((code,out,err),(16,'',runner+' is not authenticated\n'))
                self.assertEqual(limits,[.1,.2])

    def test_escaping_timeout_uses_the_same_entry_points_provider_error_exit(self):
        for runner in ('claude','codex'):
            with self.subTest(runner=runner):
                code,out,err,limits=self.check_login(runner,'hang',escape=True)
                self.assertEqual((code,out),(22,''))
                self.assertIn('timed out',err)
                self.assertNotIn('login-check-timeout',err)
                self.assertEqual(limits,[.1])

    def test_production_limits_remain_20_then_60_seconds(self):
        for runner in ('claude','codex'):
            with self.subTest(runner=runner), patch.object(p.shutil,'which',return_value=runner), \
                    patch.object(subprocess,'run',side_effect=[subprocess.TimeoutExpired(runner,20),
                        subprocess.CompletedProcess(runner,0,stdout='{"loggedIn":true}')]) as run:
                p.auth({'runner':runner})
                self.assertEqual([call.kwargs['timeout'] for call in run.call_args_list],[20,60])
        with patch.object(p.shutil,'which',return_value='claude'), \
                patch.object(subprocess,'run',side_effect=subprocess.TimeoutExpired('claude',60)), \
                self.assertRaisesRegex(p.AuthError,'login-check-timeout after 80 s'):
            p.auth({'runner':'claude'})

    def test_doctor_timeout_has_its_own_reason(self):
        result,out,err,limits=self.check_login('claude','hang',doctor=True)
        self.assertEqual(result,(False,'login check timed out after 0.1 s'))
        self.assertEqual((out,err),('',''))
        self.assertEqual(limits,[.1])


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='bureau provider '); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve(); self.bin=self.root/'bin'; self.bin.mkdir()
        self.config=self.root/'config.json'; self.config.write_text('{"agents":{"runner":"codex"}}')
        self.prompt=self.root/'prompt.txt'; self.prompt.write_text('Review this fixture')
        fake='#!'+sys.executable+'''
import json, os, pathlib, runpy, signal, sys, time
name=pathlib.Path(sys.argv[0]).name
# Under repo.untrusted_env "clean" only CLAUDE_* names reach the CLI.
root=pathlib.Path(os.environ.get('FAKE_ROOT') or os.environ['CLAUDE_FAKE_ROOT'])
if sys.argv[1] in ('auth','login'):
    (root/(name+'-auth-env.json')).write_text(json.dumps(dict(os.environ)))
    if os.environ.get('AUTH_FAIL'): sys.exit(1)
    print(json.dumps({'loggedIn':True})); sys.exit(0)
# A Claude CLI before --session-id (OLD_CLI): its help does not list the flag and it rejects
# the flag as an unknown option, as commander does. HELP_FAIL: the help itself fails.
if sys.argv[1]=='--help':
    with (root/'help-calls').open('a') as calls: calls.write('help\\n')
    (root/'help-env.json').write_text(json.dumps(sorted(os.environ)))
    if os.environ.get('HELP_FAIL'): sys.exit(2)
    print('Usage: claude [options] [command] [prompt]')
    print('  -p, --print   Print response and exit')
    if not os.environ.get('OLD_CLI'): print('  --session-id <uuid>   Use a specific session ID for the conversation')
    sys.exit(0)
if os.environ.get('OLD_CLI') and '--session-id' in sys.argv:
    print("error: unknown option '--session-id'",file=sys.stderr); sys.exit(1)
if os.environ.get('CAPTURE_DELAY'): time.sleep(float(os.environ['CAPTURE_DELAY']))
(root/'argv.json').write_text(json.dumps(sys.argv[1:]))
if name=='codex' and os.environ.get('ASSERT_STRICT_SCHEMA'):
    wire=json.loads(pathlib.Path(sys.argv[sys.argv.index('--output-schema')+1]).read_text())
    def strict(node):
        if node.get('type')=='object':
            assert node.get('additionalProperties') is False, 'wire object must be closed'
            assert set(node.get('required',[]))==set(node.get('properties',{})), 'wire optional property rejected'
            for child in node.get('properties',{}).values(): strict(child)
        if isinstance(node.get('items'),dict): strict(node['items'])
        for child in node.get('anyOf',[]): strict(child)
    strict(wire)
(root/(name+'-env.json')).write_text(json.dumps(dict(os.environ)))
(root/'cwd.txt').write_text(str(pathlib.Path.cwd()))
(root/'stdin.txt').write_text(sys.stdin.read())
tmpdir=os.environ.get('TMPDIR')
(root/'tmpdir.json').write_text(json.dumps({'value':tmpdir,'is_dir':bool(tmpdir and pathlib.Path(tmpdir).is_dir())}))
if os.environ.get('FORK_IGNORE_TERM'):
    descendant = os.fork()
    if descendant == 0:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        (root/'heartbeat').write_text(str(time.monotonic_ns()))
        (root/'descendant.tmp').write_text(json.dumps({'pid':os.getpid(),'group':os.getpgrp()}))
        (root/'descendant.tmp').replace(root/'descendant.json')
        while True:
            (root/'heartbeat').write_text(str(time.monotonic_ns()))
            time.sleep(.05)
    while not (root/'descendant.json').exists(): time.sleep(.01)
# What the CLI itself records while it works: Claude its transcript, named by --session-id,
# under TRANSCRIPT_DIR (the test computes that directory); Codex its thread.started event.
if name=='claude' and os.environ.get('TRANSCRIPT_DIR') and '--session-id' in sys.argv:
    folder=pathlib.Path(os.environ['TRANSCRIPT_DIR']); folder.mkdir(parents=True,exist_ok=True)
    (folder/(sys.argv[sys.argv.index('--session-id')+1]+'.jsonl')).write_text(os.environ.get('TRANSCRIPT_CONTENT','{"type":"user"}\\n'))
if name=='codex' and os.environ.get('THREAD'):
    print(json.dumps({'type':'thread.started','thread_id':os.environ['THREAD']}),flush=True)
if os.environ.get('RECORD_SIGNALS'):
    def record(signum, frame):
        with open(root/'signals','a') as out: out.write(signal.Signals(signum).name+chr(10))
        sys.exit(128+signum)
    for name in ('SIGTERM','SIGINT','SIGHUP'): signal.signal(getattr(signal,name),record)
(root/'ready').touch()
if os.environ.get('IGNORE_TERM'): signal.signal(signal.SIGTERM, signal.SIG_IGN)
if name=='codex' and os.environ.get('GATE_COMMAND'):
    runpy.run_path(os.environ['GATE_HELPER'])['emit'](command=os.environ['GATE_COMMAND'],
        mode=os.environ.get('GATE_MODE','abort'), code=int(os.environ.get('GATE_CODE','124')))
if os.environ.get('SLEEP'): time.sleep(float(os.environ['SLEEP']))
if name=='codex' and 'CODEX_STREAM' in os.environ:
    print(os.environ['CODEX_STREAM'],end='')
if os.environ.get('FAIL'):
    if name=='claude' and os.environ.get('RAW'): print(os.environ['RAW'])
    print(os.environ['FAIL'],file=sys.stderr); sys.exit(1)
final=os.environ.get('FINAL','final response')
if os.environ.get('FINAL_FILE'): final=pathlib.Path(os.environ['FINAL_FILE']).read_text()
if name=='codex':
    output=sys.argv[sys.argv.index('-o')+1]
    if not os.environ.get('EMPTY'): pathlib.Path(output).write_text(final)
    if 'CODEX_STREAM' not in os.environ:
        print(json.dumps({'type':'turn.completed','usage':{'input_tokens':12,'output_tokens':3}}))
    print('diagnostic APPROVE text should never become the result')
elif os.environ.get('RAW'):
    print(os.environ['RAW'])
else:
    print(json.dumps({'result':final,'usage':{'input_tokens':12,'output_tokens':3},'total_cost_usd':0.01}))
'''
        for name in ('claude','codex'):
            path=self.bin/name; path.write_text(fake); path.chmod(0o755)
        self.fake=fake
        self.env={**product_environment(),'PATH':str(self.bin)+os.pathsep+os.environ['PATH'],'FAKE_ROOT':str(self.root),
                  'BUREAU_PROVIDER_LOG_DIR':str(self.root/'evidence')}
        for key in list(self.env):
            if key.startswith(('BUREAU_RUNNER_','BUREAU_MODEL_','BUREAU_CODEX_MODEL_','BUREAU_STAGE_TIMEOUT')): self.env.pop(key)
        # Keep profile selection and transcript fallbacks inside the fixture.
        home=self.root/'fixture home'; home.mkdir()
        (self.root/'xdg').mkdir()
        self.env['XDG_CONFIG_HOME']=str(self.root/'xdg')
        self.env.pop('BUREAU_CLAUDE_CONFIG_DIR',None)
        self.env.update(HOME=str(home),CLAUDE_CONFIG_DIR=str(self.root/'claude config'),CODEX_HOME=str(self.root/'codex home'))
        self.env['GATE_HELPER']=str(ROOT/'tests/lib/codex_gate_events.py')
        subprocess.run(['git', '-C', str(self.root), 'init', '-q'], check=True, env=self.env)
        subprocess.run(['git', '-C', str(self.root), 'config', 'maintenance.auto', 'false'], check=True, env=self.env)
        subprocess.run(['git', '-C', str(self.root), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                        'commit', '-q', '--allow-empty', '-m', 'fixture'], check=True, env=self.env)
        self.env['BUREAU_PROVIDER_CONFIG_BASE']=subprocess.check_output(['git','-C',str(self.root),'rev-parse','HEAD'],text=True,env=self.env).strip()

    def evidence_store(self):
        with patch.dict(os.environ, self.env, clear=True):
            return p.evidence_store(self.root)

    def current_head(self):
        with patch.dict(os.environ, self.env, clear=True):
            return p.current_head(self.root)

    def command(self,*extra):
        return [sys.executable,str(SCRIPT),'--stage','implement','--config',str(self.config),
                '--repo',str(getattr(self,'repo',self.root)),'--prompt-file',str(self.prompt),*extra]

    def run_provider(self,*extra,code=0,**env):
        result=subprocess.run(self.command(*extra),capture_output=True,text=True,env={**self.env,**env},timeout=12)
        self.assertEqual(result.returncode,code,result.stdout+result.stderr)
        return result

    def sandbox_result(self,reason='SANDBOX_GATE: socket test: Operation not permitted on bind'):
        return {'status':'NEEDS_HUMAN','tasks_done':2,'tasks_skipped':0,'tasks_needs_human':1,
                'fixed_review_items':[],'notes':{'needs_human':[{'task_id':'T003','reason':reason}],
                'skipped':[],'deviations':[]},'prose_notes':'Other tasks are finished'}

    def recorded_tmpdir(self,capture='tmpdir.json'):
        record=json.loads((self.root/capture).read_text())
        self.assertTrue(record['is_dir'],'TMPDIR was not a directory during the call')
        path=Path(record['value'])
        self.assertEqual(path.parent,Path('/tmp').resolve())
        self.assertTrue(path.name.startswith(CODEX_TMP_PREFIX))
        self.addCleanup(shutil.rmtree,path,ignore_errors=True)
        self.assertFalse(path.exists(),'the Codex temporary directory survived the call')
        return path

    def run_wrapped_provider(self,patch,*extra,code=0,**env):
        # Instrument the actual adapter in a separate process: allocation and
        # lifecycle failures still run main(), its exit handling and cleanup.
        for capture in ('allocation.json','tmpdir.json','parent-env.json'): (self.root/capture).unlink(missing_ok=True)
        source='''import importlib.util, json, os, pathlib, signal, sys
spec=importlib.util.spec_from_file_location('provider',sys.argv[1])
p=importlib.util.module_from_spec(spec); spec.loader.exec_module(p)
del sys.argv[1]
root=pathlib.Path(os.environ['FAKE_ROOT'])
allocate=p.tempfile.mkdtemp
def record_allocation(*args,**kwargs):
    path=allocate(*args,**kwargs)
    (root/'allocation.json').write_text(json.dumps({'value':path,'is_dir':pathlib.Path(path).is_dir()}))
    return path
p.tempfile.mkdtemp=record_allocation
original_run=p.run
def record_environment(*args,**kwargs):
    before=dict(os.environ)
    try: return original_run(*args,**kwargs)
    finally: (root/'parent-env.json').write_text(json.dumps({'unchanged':dict(os.environ)==before}))
p.run=record_environment
'''+patch+'\nsys.exit(p.main())\n'
        result=subprocess.run([sys.executable,'-c',source,str(SCRIPT),*self.command(*extra)[2:]],
                              capture_output=True,text=True,env={**self.env,**env},timeout=12)
        self.assertEqual(result.returncode,code,result.stdout+result.stderr)
        self.assertTrue(json.loads((self.root/'parent-env.json').read_text())['unchanged'])
        return result

    def checkpoint_records(self, expired=False):
        store=p.e.Store(self.root/'.git/bureau')
        disabled=store.root.parent.parent/'spec-checkpoints-disabled'
        if disabled.exists(): shutil.rmtree(disabled)
        records={}
        for issue in ('TEAM-1','TEAM-2','TEAM-3'):
            path=store.root/'spec-checkpoints'/(issue+'.json')
            p.e.atomic(path,dict(issue=issue,updated_at=time.time()-(31*86400 if expired else 0)))
            records[issue]=path
        return store,disabled,records

    def test_optional_checkpoint_read_failures_do_not_abort_provider(self):
        cases={error+':'+str(index)+':'+reuse_disabled:(error,issue,reuse_disabled)
               for error in ('OSError','PermissionError') for index,issue in enumerate(('TEAM-1','TEAM-2'))
               for reuse_disabled in ('0','1')}
        for error,issue,reuse_disabled in selected_cases(cases,'BUREAU_TEST_CHECKPOINT_READ_CASES').values():
            with self.subTest(error=error,issue=issue,reuse_disabled=reuse_disabled):
                store,disabled,records=self.checkpoint_records()
                healthy={key:path.read_bytes() for key,path in records.items() if key != issue}
                result=self.run_wrapped_provider('''read=p.e.read
def checkpoint_read(path,*args,**kwargs):
    if path.parent.name=='spec-checkpoints' and path.stem==os.environ['FAULT_TICKET']:
        raise getattr(__import__('builtins'),os.environ['FAULT_ERROR'])('fixture checkpoint read failure')
    return read(path,*args,**kwargs)
p.e.read=checkpoint_read
''',BUREAU_CURRENT_ISSUE='TEAM-1',BUREAU_SPEC_CHECKPOINTS_DISABLED=reuse_disabled,
                    FAULT_TICKET=issue,FAULT_ERROR=error)
                self.assertEqual(result.stdout.strip(),'final response')
                self.assertTrue((self.root/'argv.json').is_file(),'provider never ran')
                self.assertIn('checkpoint reuse disabled for '+issue,result.stderr)
                self.assertEqual([path.name for path in disabled.iterdir()],[issue+'.json'])
                self.assertEqual(json.loads((disabled/(issue+'.json')).read_text()),dict(issue=issue,reuse_disabled=True))
                self.assertEqual(healthy,{key:records[key].read_bytes() for key in healthy})
                self.assertEqual(self.receipts()[-1]['normalized_exit'],0)

    def test_optional_checkpoint_prune_failures_do_not_abort_provider(self):
        for error in selected_cases({name:name for name in ('OSError','PermissionError')},
                                    'BUREAU_TEST_CHECKPOINT_PRUNE_ERRORS').values():
            with self.subTest(error=error):
                store,disabled,records=self.checkpoint_records(expired=True)
                result=self.run_wrapped_provider('''unlink=pathlib.Path.unlink
def checkpoint_unlink(path,*args,**kwargs):
    if path.parent.name=='spec-checkpoints' and path.stem=='TEAM-2':
        raise getattr(__import__('builtins'),os.environ['FAULT_ERROR'])('fixture checkpoint prune failure')
    return unlink(path,*args,**kwargs)
pathlib.Path.unlink=checkpoint_unlink
''',BUREAU_CURRENT_ISSUE='TEAM-1',FAULT_ERROR=error)
                self.assertEqual(result.stdout.strip(),'final response')
                self.assertIn('checkpoint reuse disabled for TEAM-2',result.stderr)
                self.assertEqual([path.name for path in disabled.iterdir()],['TEAM-2.json'])
                self.assertTrue(records['TEAM-2'].exists())
                self.assertFalse(records['TEAM-3'].exists(),'a bad ticket stopped unrelated pruning')

    def test_optional_checkpoint_failure_with_closed_stderr_keeps_success(self):
        store,disabled,records=self.checkpoint_records()
        result=self.run_wrapped_provider('''read=p.e.read
def checkpoint_read(path,*args,**kwargs):
    if path.parent.name=='spec-checkpoints' and path.stem=='TEAM-2':
        raise PermissionError('private checkpoint diagnostic must not be printed')
    return read(path,*args,**kwargs)
p.e.read=checkpoint_read
reader,writer=os.pipe(); os.close(reader)
os.dup2(writer,2); os.close(writer)
''',BUREAU_CURRENT_ISSUE='TEAM-1')
        self.assertEqual(result.stdout.strip(),'final response')
        self.assertEqual([path.name for path in disabled.iterdir()],['TEAM-2.json'])
        self.assertEqual(self.receipts()[-1]['normalized_exit'],0)

    def test_optional_checkpoint_scan_and_opt_out_failures_do_not_abort_provider(self):
        for operation in ('scan','opt-out','malformed'):
            with self.subTest(operation=operation):
                store,disabled,records=self.checkpoint_records()
                if operation=='malformed': records['TEAM-2'].write_text('{broken')
                result=self.run_wrapped_provider('''glob=pathlib.Path.glob
read=p.e.read
atomic=p.e.atomic
def checkpoint_glob(path,*args,**kwargs):
    if path.name=='spec-checkpoints' and os.environ['FAULT_OPERATION']=='scan':
        raise PermissionError('fixture checkpoint scan failure')
    return glob(path,*args,**kwargs)
def checkpoint_read(path,*args,**kwargs):
    if path.parent.name=='spec-checkpoints' and path.stem=='TEAM-2' and os.environ['FAULT_OPERATION']=='opt-out':
        raise OSError('fixture checkpoint read failure')
    return read(path,*args,**kwargs)
def checkpoint_atomic(path,*args,**kwargs):
    if path.parent.name=='spec-checkpoints-disabled': raise PermissionError('fixture checkpoint opt-out failure')
    return atomic(path,*args,**kwargs)
pathlib.Path.glob=checkpoint_glob
p.e.read=checkpoint_read
if os.environ['FAULT_OPERATION']=='opt-out': p.e.atomic=checkpoint_atomic
''',BUREAU_CURRENT_ISSUE='TEAM-1',FAULT_OPERATION=operation)
                self.assertEqual(result.stdout.strip(),'final response')
                self.assertIn('WARN:',result.stderr)
                self.assertFalse((disabled/'TEAM-1.json').exists(),'unrelated failure disabled the current ticket')
                if operation=='malformed': self.assertTrue((disabled/'TEAM-2.json').exists())
                if operation=='opt-out': self.assertIn('checkpoint opt-out unavailable for TEAM-2',result.stderr)

    def test_sandbox_gate_only_requires_a_nonempty_array_of_reason_objects(self):
        good={'reason':'SANDBOX_GATE: denied bind'}
        cases=[(None,False),([],False),({},False),({'notes':[]},False),
               ({'notes':{'needs_human':[good]}},True),({'notes':{'needs_human':[good,good]}},True)]
        for items in ([],None,{},good,'SANDBOX_GATE:',[None],['SANDBOX_GATE:'],[[]],[{}],
                      [{'reason':None}],[{'reason':42}],[{'reason':[]}],[{'reason':{}}],
                      [{'reason':''}],[{'reason':'other'}],[good,{'reason':'other'}]):
            cases.append(({'notes':{'needs_human':items}},False))
        for value,expected in cases:
            with self.subTest(value=value): self.assertIs(p.sandbox_gate_only(value),expected)

    def test_environment_blocked_keeps_the_exception_codex_only(self):
        for runner in ('codex','claude'):
            for prefix in ('SANDBOX_GATE: ',''):
                value=self.sandbox_result(prefix+'Operation not permitted on bind')
                for text in ('Operation not permitted','Permission denied','sandbox denied'):
                    with self.subTest(runner=runner,prefix=prefix,text=text):
                        self.assertIs(p.environment_blocked(value,text,runner,'implement'),runner=='claude' or not prefix)
                self.assertFalse(p.environment_blocked(value,'code failure',runner,'implement'))
                self.assertFalse(p.environment_blocked({**value,'status':'COMPLETE'},'Permission denied',runner,'implement'))
        mixed=self.sandbox_result()
        mixed['notes']['needs_human'].append({'reason':'Permission denied reading a required file'})
        self.assertTrue(p.environment_blocked(mixed,json.dumps(mixed),'codex','implement'))
        self.assertFalse(p.environment_blocked(None,'Permission denied','codex','implement'))

    def test_qa_sandbox_gate_only_requires_needs_human_and_a_string_prefix(self):
        good={'status':'NEEDS_HUMAN','coverage_notes':'SANDBOX_GATE: denied bind'}
        cases=[(good,True),(None,False),([],False),({},False),
               ({'coverage_notes':good['coverage_notes']},False),({'status':'NEEDS_HUMAN'},False)]
        for status in ('GREEN','RED','',None,42,['NEEDS_HUMAN']):
            cases.append(({**good,'status':status},False))
        for notes in (None,42,[],{},False,'','other blocker',' SANDBOX_GATE: bind','other; SANDBOX_GATE: bind'):
            cases.append(({**good,'coverage_notes':notes},False))
        for value,expected in cases:
            with self.subTest(value=value): self.assertIs(p.qa_sandbox_gate_only(value),expected)

    def test_environment_blocked_keeps_the_qa_exception_stage_and_runner_specific(self):
        for runner in ('codex','claude'):
            for prefix in ('SANDBOX_GATE: ',''):
                value={'status':'NEEDS_HUMAN','coverage_notes':prefix+'Operation not permitted on bind'}
                for text in ('Operation not permitted','Permission denied','sandbox denied'):
                    with self.subTest(runner=runner,prefix=prefix,text=text):
                        self.assertIs(p.environment_blocked(value,text,runner,'qa'),runner=='claude' or not prefix)
                self.assertFalse(p.environment_blocked(value,'code failure',runner,'qa'))
                self.assertFalse(p.environment_blocked({**value,'status':'GREEN'},'Permission denied',runner,'qa'))
        qa={'status':'NEEDS_HUMAN','coverage_notes':'SANDBOX_GATE: Permission denied on bind'}
        for stage in ('implement','spec_review','code_review','copy'):
            with self.subTest(stage=stage):
                self.assertTrue(p.environment_blocked(qa,json.dumps(qa),'codex',stage))
        self.assertTrue(p.environment_blocked(self.sandbox_result(),'Operation not permitted','codex','qa'))
        self.assertFalse(p.environment_blocked(None,'Permission denied','codex','qa'))

    def test_codex_qa_sandbox_result_reaches_shell_but_unprefixed_blocker_exits_24(self):
        schema=ROOT/'templates/scripts/bureau-qa.schema.json'
        value={'status':'NEEDS_HUMAN','tests_added':0,'tests_failing':0,
               'coverage_notes':'SANDBOX_GATE: socket test: Operation not permitted on bind'}
        result=self.run_provider('--stage','qa','--schema',str(schema),FINAL=json.dumps(value))
        self.assertEqual(json.loads(result.stdout),value)
        self.config.write_text('{"agents":{"runner":"codex"},"session":{"cost_tracking":true}}')
        result=self.run_provider('--stage','qa','--schema',str(schema),FINAL=json.dumps(value))
        self.assertEqual(json.loads(json.loads(result.stdout)['result']),value)
        plain={**value,'coverage_notes':'socket test: Operation not permitted on bind'}
        result=self.run_provider('--stage','qa','--schema',str(schema),FINAL=json.dumps(plain),code=24)
        self.assertEqual(result.stdout,'')
        self.assertEqual(self.evidence()[1]['outcome'],'environment')
        self.config.write_text('{"agents":{"runner":"claude"}}')
        result=self.run_provider('--stage','qa','--schema',str(schema),FINAL=json.dumps(value),code=24)
        self.assertEqual(result.stdout,'')
        self.assertEqual(self.evidence()[1]['outcome'],'environment')
        command='echo QA gate'
        self.config.write_text(json.dumps(dict(agents=dict(runner='codex'),repo=dict(test_command=command))))
        linked={**plain,'blockers':[dict(kind='gate',command=command,reason='aborted without a prefix')]}
        context=self.root/'qa-context/identity.json'
        result=self.run_provider('--stage','qa','--schema',str(schema),'--gate-context',str(context),
                                 FINAL=json.dumps(linked),GATE_COMMAND=command)
        self.assertEqual(json.loads(result.stdout),linked)
        identity=json.loads(context.read_text())
        receipt=json.loads(Path(identity['receipt']).read_text())
        self.assertEqual(receipt['stage'],'qa')
        self.assertEqual(receipt['gate_attempts'][0]['normalized_exit'],124)

    def test_gate_plan_uses_only_digests_and_rejects_foreign_receipt(self):
        command='echo gate'
        self.config.write_text(json.dumps(dict(agents=dict(runner='codex'),repo=dict(test_command=command))))
        value=self.sandbox_result('gate was killed')
        value['notes']['needs_human'][0].update(kind='gate',command=command)
        context=self.root/'context/identity.json'
        self.run_provider('--schema',str(ROOT/'templates/scripts/bureau-implement.schema.json'),'--gate-context',str(context),
                          FINAL=json.dumps(value),GATE_COMMAND=command)
        identity=json.loads(context.read_text()); receipt=json.loads(Path(identity['receipt']).read_text())
        valid=self.gate_action('plan',value,context=context)
        self.assertTrue(valid['eligible'])
        self.assertFalse(self.gate_action('plan',value,context=context,BUREAU_STAGE_ATTEMPT_ID=uuid.uuid4().hex)['eligible'])
        self.assertFalse(self.gate_action('plan',value,context=context,BUREAU_RUN_ID=uuid.uuid4().hex)['eligible'])
        self.assertFalse(self.gate_action('run',{**valid,'stage_attempt_id':uuid.uuid4().hex})['green'])
        store=self.evidence_store()
        # PR 3 retains no output copy or result prose. Removing provider
        # originals must not disable digest-only gate reconciliation.
        self.assertIsNone(receipt['structured_result'])
        shutil.rmtree(receipt['provider_logs'])
        self.assertTrue(self.gate_action('plan',value,context=context)['eligible'])
        tampered=json.loads(json.dumps(value)); tampered['prose_notes']='changed result'
        self.assertFalse(self.gate_action('plan',tampered,context=context)['eligible'])
        context.write_text(json.dumps({**identity,'stage_attempt_id':uuid.uuid4().hex}))
        self.assertFalse(self.gate_action('plan',value,context=context)['eligible'])

    def test_gate_rerun_reservation_survives_incomplete_execution(self):
        store=self.evidence_store(); head=self.current_head()
        run=uuid.uuid4().hex; store.begin_run(run,None,self.root,head)
        owner=store.begin_attempt(run,None,'implement','implement',self.root,head)
        command='echo gate'; gate_id=p.g.digest(command)
        first,reservation=store.reserve_gate_rerun(run,owner,head,command,gate_id,[])
        second,same=store.reserve_gate_rerun(run,owner,head,command,gate_id,[])
        self.assertTrue(first); self.assertFalse(second)
        self.assertEqual(reservation,same); self.assertIsNone(same['result'])

    def test_optional_gate_fields_use_strict_codex_wire_schema(self):
        cases=[('implement',self.sandbox_result()),('qa',dict(status='NEEDS_HUMAN',tests_added=0,tests_failing=0,
                                                            coverage_notes='SANDBOX_GATE: denied bind'))]
        for stage,canonical in cases:
            schema=ROOT/('templates/scripts/bureau-'+stage+'.schema.json')
            wire=json.loads(json.dumps(canonical))
            if stage=='implement': wire['notes']['needs_human'][0].update(kind=None,command=None)
            else: wire['blockers']=None
            with self.subTest(stage=stage):
                result=self.run_provider('--stage',stage,'--schema',str(schema),FINAL=json.dumps(wire),ASSERT_STRICT_SCHEMA='1')
                self.assertEqual(json.loads(result.stdout),canonical)
                argv=json.loads((self.root/'argv.json').read_text())
                sent=Path(argv[argv.index('--output-schema')+1])
                self.assertNotEqual(sent,schema,'canonical optional schema was sent unchanged')
                self.assertTrue(sent.is_file())
                _,metadata=self.evidence(); receipt=json.loads(Path(metadata['receipt']).read_text())
                self.assertIsNone(receipt['structured_result'])
                self.assertEqual(receipt['result_sha256'],p.e.digest(canonical))
                self.assertEqual(receipt['schema_sha256'],p.hashlib.sha256(schema.read_bytes()).hexdigest())
                recovered=self.run_wrapped_provider("""forward=p.run
def lose_forward(*args,**kwargs):
    code,text,metadata=forward(*args,**kwargs)
    return code,'lost forwarding',metadata
p.run=lose_forward
""",'--stage',stage,'--schema',str(schema),FINAL=json.dumps(wire),ASSERT_STRICT_SCHEMA='1')
                self.assertEqual(json.loads(recovered.stdout),canonical)
                self.assertEqual(self.evidence()[1]['structured_source'],'receipt')
        schema=ROOT/'templates/scripts/bureau-qa.schema.json'
        # The strict-wire projection is necessary, not merely a local validator
        # accepting the fixtures. Removing it reproduces the native rejection.
        self.run_wrapped_provider('p.g.codex_schema=lambda value:value\n','--stage','qa','--schema',str(schema),
                                  code=22,FINAL=json.dumps(cases[1][1]),ASSERT_STRICT_SCHEMA='1')
        for bad in ({**cases[1][1],'unknown':None},{**cases[1][1],'status':None}):
            self.run_provider('--stage','qa','--schema',str(schema),code=22,FINAL=json.dumps(bad),ASSERT_STRICT_SCHEMA='1')

    def test_codex_sandbox_result_reaches_shell_but_unprefixed_blocker_exits_24(self):
        self.env.pop('TMPDIR',None)
        schema=ROOT/'templates/scripts/bureau-implement.schema.json'
        value=self.sandbox_result()
        result=self.run_provider('--schema',str(schema),FINAL=json.dumps(value))
        self.assertEqual(json.loads(result.stdout),value)

        self.recorded_tmpdir()
        self.config.write_text('{"agents":{"runner":"codex"},"session":{"cost_tracking":true}}')
        result=self.run_provider('--schema',str(schema),FINAL=json.dumps(value))
        self.assertEqual(json.loads(json.loads(result.stdout)['result']),value)
        self.recorded_tmpdir()
        result=self.run_provider('--schema',str(schema),FINAL=json.dumps(self.sandbox_result('Operation not permitted on bind')),code=24)
        self.assertEqual(result.stdout,'')
        self.assertEqual(self.evidence()[1]['outcome'],'environment')
        self.recorded_tmpdir()
        self.config.write_text('{"agents":{"runner":"claude"}}')
        result=self.run_provider('--schema',str(schema),FINAL=json.dumps(value),code=24)
        self.assertEqual(result.stdout,'')
        self.assertIsNone(json.loads((self.root/'tmpdir.json').read_text())['value'])
        # Same unprefixed permission blocker, now linked to actual execution
        # events. Evidence, not the denied-operation wording, lets it reach shell.
        command="printf 'run\\n' >> outside-runs; echo outside-green"
        self.config.write_text(json.dumps(dict(agents=dict(runner='codex'),repo=dict(test_command=command))))
        plain=self.sandbox_result('Operation not permitted; gate aborted')
        plain['notes']['needs_human'][0].update(kind='gate',command=command)
        context=self.root/'context/identity.json'
        result=self.run_provider('--schema',str(schema),'--gate-context',str(context),
                                 FINAL=json.dumps(plain),GATE_COMMAND=command)
        self.assertEqual(json.loads(result.stdout),plain)
        plan=self.gate_action('plan',plain,context=context)
        self.assertTrue(plan['eligible'],plan)
        first=self.gate_action('run',plan)
        second=self.gate_action('run',plan)
        self.assertTrue(first['green'],first)
        self.assertEqual(first,second)
        self.assertEqual((self.root/'outside-runs').read_text().splitlines(),['run'])
        receipt=json.loads(Path(json.loads(context.read_text())['receipt']).read_text())
        attempt=receipt['gate_attempts'][0]
        self.assertEqual(attempt['abort'],'timeout')
        self.assertEqual(attempt['normalized_exit'],124)
        self.assertEqual(attempt['head'],attempt['end_head'])
        self.assertTrue(self.evidence_store().valid_execution(attempt))
        subprocess.run(['git','-C',str(self.root),'-c','user.name=Test','-c','user.email=test@example.invalid',
                        'commit','-q','--allow-empty','-m','new HEAD'],check=True,env=self.env)
        self.assertFalse(self.gate_action('plan',plain,context=context)['eligible'])
        self.assertFalse(self.gate_action('run',plan)['green'])
        self.assertEqual((self.root/'outside-runs').read_text().splitlines(),['run'])

    def test_review_contract_selection_preserves_legacy_wire_validation_and_receipt(self):
        legacy = ROOT / 'tests/fixtures/review-legacy'
        base = dict(verdict='APPROVE', bugs=0, security_issues=0, missing_acceptance=[], fixes_needed=[],
                    summary='', comment='', findings=[dict(file='source.py', line=1, **{'class': 'MINOR'}, msg='Check')])
        for runner in ('codex', 'claude'):
            self.config.write_text(json.dumps({'agents': {'runner': runner}}))
            for enabled in (False, True):
                with self.subTest(runner=runner, enabled=enabled):
                    name = 'bureau-review-adr.schema.json' if enabled else 'bureau-review.schema.json'
                    schema = ROOT / 'templates/scripts' / name
                    args = ('--stage', 'code_review', '--schema', str(schema))
                    self.run_provider(*args, FINAL=json.dumps(base), ASSERT_STRICT_SCHEMA='1')
                    argv = json.loads((self.root / 'argv.json').read_text())
                    if runner == 'codex':
                        wire = Path(argv[argv.index('--output-schema') + 1]).read_bytes()
                        if enabled:
                            self.assertIn('adr_refs', json.loads(wire)['properties']['findings']['items']['required'])
                        else:
                            self.assertEqual(wire, (legacy / 'codex-schema.json').read_bytes())
                    receipt = json.loads(Path(self.evidence()[1]['receipt']).read_text())
                    expected = schema if enabled else legacy / 'bureau-review.schema.json'
                    self.assertEqual(receipt['schema_sha256'], p.hashlib.sha256(expected.read_bytes()).hexdigest())
                    referenced = json.loads(json.dumps(base))
                    referenced['findings'][0]['adr_refs'] = ['0001']
                    self.run_provider(*args, FINAL=json.dumps(referenced), code=0 if enabled else 22,
                                      ASSERT_STRICT_SCHEMA='1')
                    if not enabled:
                        self.assertEqual(self.evidence()[1]['error'], 'unexpected result fields')

    def test_insights_compose_with_strict_gate_schema_and_recovery(self):
        values = [('implement', 'implement', self.sandbox_result('SANDBOX_GATE: configured test failed')),
                  ('qa', 'qa', dict(status='NEEDS_HUMAN', tests_added=0, tests_failing=0,
                                   coverage_notes='SANDBOX_GATE: denied bind')),
                  ('code_review', 'review', dict(verdict='APPROVE', bugs=0, security_issues=0,
                       missing_acceptance=[], fixes_needed=[], summary='', comment='', findings=[]))]
        lose_forward = '''forward=p.run
def lose_forward(*args,**kwargs):
    code,text,metadata=forward(*args,**kwargs)
    return code,'lost forwarding',metadata
p.run=lose_forward
'''
        for runner in ('codex', 'claude'):
            self.config.write_text(json.dumps({'agents':{'runner':runner}}))
            for stage, name, base in values:
                schema = ROOT/f'templates/scripts/bureau-{name}.schema.json'
                for form in ('absent', 'null', 'present', 'typed'):
                    if form == 'typed' and stage == 'code_review': continue
                    wire = json.loads(json.dumps(base))
                    if runner == 'codex' and stage == 'implement':
                        wire['notes']['needs_human'][0].update(kind=None, command=None)
                    if runner == 'codex' and stage == 'qa': wire['blockers'] = None
                    expected = json.loads(json.dumps(base))
                    if form == 'null': wire['insights'] = None
                    if form in ('present', 'typed'):
                        wire['insights'] = expected['insights'] = ['A narrow runner cap required splitting a test pass.']
                    if form == 'typed':
                        if stage == 'implement':
                            for value in (wire, expected):
                                value['notes']['needs_human'][0].update(kind='gate', command='echo configured gate')
                        else:
                            wire['blockers'] = expected['blockers'] = [dict(kind='gate', command='echo configured gate', reason='gate hold')]
                    with self.subTest(runner=runner, stage=stage, form=form):
                        args = ('--stage', stage, '--schema', str(schema))
                        result = self.run_provider(*args, FINAL=json.dumps(wire), ASSERT_STRICT_SCHEMA='1')
                        self.assertEqual(json.loads(result.stdout), expected)
                        argv = json.loads((self.root/'argv.json').read_text())
                        strict = (json.loads(Path(argv[argv.index('--output-schema')+1]).read_text())
                                  if runner == 'codex' else json.loads(argv[argv.index('--json-schema')+1]))
                        self.assertIn('insights', strict['required'])
                        field = strict['properties']['insights']
                        if runner == 'codex':
                            self.assertIn({'type':'null'}, field['anyOf'])
                            field = next(item for item in field['anyOf'] if item.get('type') == 'array')
                        self.assertEqual(field['maxItems'], 3)
                        self.assertEqual(field['items']['maxLength'], 280)
                        receipt = json.loads(Path(self.evidence()[1]['receipt']).read_text())
                        self.assertEqual(receipt['result_sha256'], p.e.digest(expected))
                        recovered = self.run_wrapped_provider(lose_forward, *args, FINAL=json.dumps(wire), ASSERT_STRICT_SCHEMA='1')
                        self.assertEqual(json.loads(recovered.stdout), expected)
                        self.assertEqual(self.evidence()[1]['structured_source'], 'receipt')

    def gate_action(self,action,value,context=None,expected_code=0,**env):
        extra=['--gate-action',action]
        if context: extra+=['--gate-context',str(context)]
        proc=subprocess.run(self.command(*extra),input=json.dumps(value),capture_output=True,text=True,
                            env={**self.env,**env},timeout=12)
        self.assertEqual(proc.returncode,expected_code,proc.stdout+proc.stderr)
        return json.loads(proc.stdout)

    def test_delegated_gate_default_off_preserves_prompt_and_options(self):
        self.run_provider()
        prompt=(self.root/'stdin.txt').read_bytes()
        options=json.loads(self.run_provider('--describe').stdout)
        self.config.write_text(json.dumps({'agents':{'runner':'codex','providers':{'codex':{'gate_outside_sandbox':False}}}}))
        self.run_provider()
        self.assertEqual((self.root/'stdin.txt').read_bytes(),prompt)
        self.assertEqual(json.loads(self.run_provider('--describe').stdout),options)
        self.assertFalse(self.gate_action('check',{'status':'COMPLETE'})['eligible'])
        for invalid in (None, 'true', 1):
            self.config.write_text(json.dumps({'agents':{'runner':'codex','providers':{'codex':{'gate_outside_sandbox':invalid}}}}))
            self.run_provider('--check',code=22)

    def assert_verbatim_gate_brief(self,stage,expected=True):
        self.run_provider('--stage',stage)
        prompt=(self.root/'stdin.txt').read_text()
        text='Run the configured test command verbatim as its own command from the repository root, with no wrapper, prefix, redirect or environment change.'
        if expected:
            self.assertIn(text,prompt)
            self.assertIn('Set the working directory separately; do not prepend cd, env or unset.',prompt)
            self.assertIn('command hash to match the configured command',prompt)
        else: self.assertNotIn(text,prompt)

    def test_nondelegated_codex_gate_briefs_require_verbatim_command(self):
        for stage in ('implement','qa'):
            for delegation in (None,False,True):
                with self.subTest(stage=stage,delegation=delegation):
                    codex={} if delegation is None else {'gate_outside_sandbox':delegation}
                    self.config.write_text(json.dumps({'agents':{'runner':'codex','providers':{'codex':codex}}}))
                    self.assert_verbatim_gate_brief(stage,delegation is not True)
            self.config.write_text(json.dumps({'agents':{'runner':'claude'}}))
            self.assert_verbatim_gate_brief(stage,False)

    def test_verbatim_gate_brief_negative_control(self):
        self.assert_verbatim_gate_brief('implement')
        source=SCRIPT.read_text()
        anchor="        elif options['stage'] in ('implement', 'qa'):\n            prompt += '\\nRun the configured test command verbatim"
        self.assertEqual(source.count(anchor),1)
        control=self.root/'control'
        shutil.copytree(SCRIPT.parent,control)
        (control/SCRIPT.name).write_text(source.replace(anchor,anchor.replace("elif options['stage'] in ('implement', 'qa'):",'elif False:')))
        with patch(__name__+'.SCRIPT',control/SCRIPT.name):
            for stage in ('implement','qa'):
                with self.subTest(stage=stage), self.assertRaisesRegex(AssertionError,'not found'):
                    self.assert_verbatim_gate_brief(stage)

    def test_delegated_gate_once_per_pass_with_filtered_receipt(self):
        schema=ROOT/'templates/scripts/bureau-implement.schema.json'
        value={**self.sandbox_result(), 'status':'COMPLETE', 'tasks_needs_human':0,
               'notes':{'needs_human':[], 'skipped':[], 'deviations':[]}}
        command="printf 'run\\n' >> outside-runs; python3 -c " + shlex.quote(
            "import json,os; from pathlib import Path; Path('outside-env.json').write_text(json.dumps(dict(os.environ)))")
        context=self.root/'context.json'
        # Both passes share a stage and HEAD: the receipt source distinguishes
        # them, while repeated reads of one pass reuse its reserved result.
        store=self.evidence_store(); head=self.current_head(); run=uuid.uuid4().hex
        store.begin_run(run,None,self.root,head)
        owner=store.begin_attempt(run,None,'implement','implement',self.root,head)
        # Clean Codex children keep CODEX_* fixture inputs, just like login.
        (self.bin/'codex').write_text(self.fake.replace("os.environ.get('FAKE_ROOT') or os.environ['CLAUDE_FAKE_ROOT']", "os.environ['CODEX_FAKE_ROOT']")
                                    .replace("os.environ.get('FINAL','final response')", "os.environ['CODEX_FINAL']"))
        self.env.update(BUREAU_RUN_ID=run, BUREAU_STAGE_ATTEMPT_ID=owner,
                        LINEAR_API_KEY='fixture-linear-secret', TELEGRAM_BOT_TOKEN='fixture-telegram-secret',
                        GH_TOKEN='fixture-github-secret', SECRET_COPY='prefix-fixture-linear-secret',
                        OUTSIDE_EXTRA='default-only', CODEX_FAKE_ROOT=str(self.root), CODEX_FINAL=json.dumps(value))
        for count,mode in enumerate(('default','clean'),1):
            with self.subTest(mode=mode):
                self.config.write_text(json.dumps({'agents':{'runner':'codex','providers':{'codex':{'gate_outside_sandbox':True}}},
                                                  'repo':{'test_command':command,'untrusted_env':mode}}))
                self.run_provider('--schema',str(schema),'--gate-context',str(context),FINAL=json.dumps(value))
                prompt=(self.root/'stdin.txt').read_text()
                self.assertIn('Do not run the full test gate yourself',prompt)
                argv=json.loads((self.root/'argv.json').read_text())
                self.assertEqual(argv[argv.index('-s')+1],'workspace-write')
                first=self.gate_action('check',value,context=context)
                self.assertTrue(first['eligible'],first); self.assertTrue(first['green'],first)
                self.assertEqual(first,self.gate_action('check',value,context=context))
                self.assertEqual(len((self.root/'outside-runs').read_text().splitlines()),count)
                environment=json.loads((self.root/'outside-env.json').read_text())
                for key in ('LINEAR_API_KEY','TELEGRAM_BOT_TOKEN','GH_TOKEN','SECRET_COPY','BUREAU_CONFIG','BUREAU_ENV_FILE','BASH_ENV','ENV'):
                    self.assertNotIn(key,environment)
                self.assertEqual(environment.get('OUTSIDE_EXTRA'),'default-only' if mode=='default' else None)
                manifest=json.loads(store.manifest_path(run).read_text())
                records=manifest['attempts'][0]['gate_reruns']
                self.assertEqual(len(records),count)
                record=records[-1]['result']
                self.assertEqual(records[-1]['gate_attempt_ids'],[json.loads(context.read_text())['provider_attempt_id']])
                self.assertEqual((record['source'],record['environment'],record['normalized_exit']),('bureau.shell','outside',0))
                self.assertTrue(store.valid_execution(record))
                self.assertEqual(record['stage_log'],first['logs'][0])
                self.assertFalse(self.gate_action('check',{**value,'prose_notes':'tampered'},context=context)['green'])
                self.assertFalse(self.gate_action('check',value,context=context,BUREAU_STAGE_ATTEMPT_ID=uuid.uuid4().hex)['green'])

    def test_delegated_gate_recovery_uses_current_pass_at_unchanged_head(self):
        command="printf 'run\\n' >> outside-runs"
        self.config.write_text(json.dumps({'agents':{'runner':'codex','providers':{'codex':{'gate_outside_sandbox':True}}},
                                          'repo':{'test_command':command}}))
        store=self.evidence_store(); head=self.current_head(); run=uuid.uuid4().hex
        store.begin_run(run,None,self.root,head)
        owner=store.begin_attempt(run,None,'implement','implement',self.root,head)
        self.env.update(BUREAU_RUN_ID=run, BUREAU_STAGE_ATTEMPT_ID=owner)
        schema=ROOT/'templates/scripts/bureau-implement.schema.json'; context=self.root/'context.json'
        partial={**self.sandbox_result(), 'status':'PARTIAL', 'tasks_needs_human':0,
                 'notes':{'needs_human':[], 'skipped':[], 'deviations':[]}}
        self.run_provider('--schema',str(schema),'--gate-context',str(context),FINAL=json.dumps(partial))
        first=self.gate_action('check',partial,context=context)
        self.assertTrue(first['green'],first)
        held=self.sandbox_result()
        self.run_provider('--schema',str(schema),'--gate-context',str(context),FINAL=json.dumps(held),
                          GATE_COMMAND=command,GATE_MODE='abort')
        second=self.gate_action('check',held,context=context)
        self.assertTrue(second['green'],second)
        plan=self.gate_action('plan',held,context=context)
        self.assertTrue(plan['eligible'],plan)
        records=json.loads(store.manifest_path(run).read_text())['attempts'][0]['gate_reruns']
        self.assertEqual([record['head'] for record in records],[head,head])
        self.assertNotEqual(records[0]['gate_attempt_ids'],records[1]['gate_attempt_ids'])
        recovered=self.gate_action('run',plan)
        self.assertTrue(recovered['eligible'],recovered); self.assertTrue(recovered['green'],recovered)
        self.assertEqual(recovered['logs'],second['logs'])
        self.assertNotEqual(recovered['logs'],first['logs'])
        self.assertEqual(recovered,self.gate_action('run',plan))
        self.assertEqual((self.root/'outside-runs').read_text().splitlines(),['run','run'])

    def test_delegated_gate_red_is_recorded_without_changing_provider_result(self):
        self.config.write_text(json.dumps({'agents':{'runner':'codex','providers':{'codex':{'gate_outside_sandbox':True}}},
                                          'repo':{'test_command':'echo outside-red; exit 1'}}))
        schema=ROOT/'templates/scripts/bureau-implement.schema.json'; value=self.sandbox_result('A product decision is missing')
        context=self.root/'context.json'
        result=self.run_provider('--schema',str(schema),'--gate-context',str(context),FINAL=json.dumps(value))
        self.assertEqual(json.loads(result.stdout),value)
        gate=self.gate_action('check',value,context=context)
        self.assertTrue(gate['eligible'],gate); self.assertFalse(gate['green'],gate)
        identity=json.loads(context.read_text())
        manifest=json.loads(self.evidence_store().manifest_path(identity['run_id']).read_text())
        self.assertEqual(manifest['attempts'][0]['gate_reruns'][0]['result']['normalized_exit'],1)

    def test_machine_gate_outside_red_unknown_missing_and_mixed_blockers(self):
        schema=ROOT/'templates/scripts/bureau-implement.schema.json'
        command='echo outside-red; exit 1'
        self.config.write_text(json.dumps(dict(agents=dict(runner='codex'),repo=dict(test_command=command))))
        value=self.sandbox_result('gate red')
        value['notes']['needs_human'][0].update(kind='gate',command=command)
        context=self.root/'context/identity.json'
        for mode in ('red','unknown','missing_cwd'):
            with self.subTest(mode=mode):
                self.run_provider('--schema',str(schema),'--gate-context',str(context),FINAL=json.dumps(value),
                                  GATE_COMMAND=command,GATE_MODE=mode,GATE_CODE='1')
                plan=self.gate_action('plan',value,context=context)
                self.assertEqual(plan['eligible'],mode=='red',plan)
                if plan['eligible']:
                    outside=self.gate_action('run',plan)
                    self.assertFalse(outside['green'])
                    self.assertIn('outside-red',Path(outside['logs'][0]).read_text())
        for kind in ('product','security','human'):
            mixed=json.loads(json.dumps(value))
            mixed['notes']['needs_human'].append(dict(task_id='T004',reason='independent hold',kind=kind,command=''))
            mixed['tasks_needs_human']=2
            self.run_provider('--schema',str(schema),'--gate-context',str(context),FINAL=json.dumps(mixed),GATE_COMMAND=command)
            self.assertFalse(self.gate_action('plan',mixed,context=context)['eligible'],kind)

    def test_machine_gate_timeout_is_bounded_and_reservation_cannot_retry(self):
        command=self.blocking_gate_command()
        self.config.write_text(json.dumps(dict(agents=dict(runner='codex'),repo=dict(test_command=command))))
        value=self.sandbox_result('gate was killed')
        value['notes']['needs_human'][0].update(kind='gate',command=command)
        context=self.root/'context/identity.json'
        self.run_provider('--schema',str(ROOT/'templates/scripts/bureau-implement.schema.json'),'--gate-context',str(context),
                          FINAL=json.dumps(value),GATE_COMMAND=command,GATE_CODE='137')
        plan=self.gate_action('plan',value,context=context)
        config=json.loads(self.config.read_text())
        options=p.configuration('implement',config,self.env)
        options.update(phase='implement',untrusted_env='default')
        original_popen=subprocess.Popen
        def controlled_popen(*args,**kwargs):
            child=original_popen(*args,**kwargs)
            if args[0][0]=='/bin/bash':
                original_wait=child.wait
                def wait(timeout=None):
                    if timeout == options['timeout']:
                        # The command has started and blocks until signalled.
                        # Expire the executor wait explicitly, independent of load.
                        self.wait_for_gate_ready()
                        raise subprocess.TimeoutExpired(child.args,timeout)
                    return original_wait(timeout=timeout)
                child.wait=wait
            return child
        with patch.dict(os.environ,self.env,clear=True), patch.object(p.subprocess,'Popen',controlled_popen), \
                patch.object(sys,'stdin',io.StringIO(json.dumps(plan))):
            first=json.loads(p.gate_action(argparse.Namespace(stage='implement',gate_action='run'),config,options,self.root))
        self.assertFalse(first['green'])
        manifest=json.loads(self.evidence_store().manifest_path(plan['run_id']).read_text())
        record=manifest['attempts'][0]['gate_reruns'][0]['result']
        retry=self.gate_action('run',plan)
        if first['reason']=='outside gate termination uncertain':
            self.assertFalse(first['eligible'])
            self.assertEqual((first['normalized_exit'],first['abort']),(124,'timeout'))
            self.assertIsNone(record)
            self.assertFalse(retry['eligible'])
            self.assertFalse(retry['green'])
        else:
            self.assertEqual(first['reason'],'outside gate red, aborted or incomplete')
            self.assertEqual((record['normalized_exit'],record['abort']),(124,'timeout'))
            self.assertEqual(first,retry)
        self.assertEqual((self.root/'outside-runs').read_text().splitlines(),['started'])

    def test_machine_gate_cancellation_preserves_130_and_the_log(self):
        command=self.blocking_gate_command()
        self.config.write_text(json.dumps(dict(agents=dict(runner='codex'),repo=dict(test_command=command))))
        value=self.sandbox_result('gate aborted')
        value['notes']['needs_human'][0].update(kind='gate',command=command)
        context=self.root/'context/identity.json'
        self.run_provider('--schema',str(ROOT/'templates/scripts/bureau-implement.schema.json'),'--gate-context',str(context),
                          FINAL=json.dumps(value),GATE_COMMAND=command)
        plan=self.gate_action('plan',value,context=context)
        proc=subprocess.Popen(self.command('--gate-action','run'),stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE,text=True,env=self.env)
        try:
            proc.stdin.write(json.dumps(plan)); proc.stdin.close(); proc.stdin=None
            self.wait_for_gate_ready()
            proc.send_signal(signal.SIGTERM)
            stdout,stderr=proc.communicate(timeout=5)
            self.assertEqual(proc.returncode,130,stdout+stderr)
            result=json.loads(stdout)
            self.assertFalse(result['green'])
            self.assertTrue(result['logs'])
            self.assertTrue(all('started' in Path(log).read_text() for log in result['logs']))
            manifest=json.loads(self.evidence_store().manifest_path(plan['run_id']).read_text())
            record=manifest['attempts'][0]['gate_reruns'][0]['result']
            if result['reason']=='outside gate termination uncertain':
                self.assertFalse(result['eligible'])
                self.assertEqual((result['normalized_exit'],result['abort']),(130,'kill'))
                self.assertIsNone(record)
            else:
                self.assertEqual(record['normalized_exit'],130)
                self.assertEqual(record['abort'],'kill')
                self.assertTrue(self.evidence_store().valid_execution(record))
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
                try: proc.communicate(timeout=5)
                except subprocess.TimeoutExpired: proc.kill(); proc.communicate()
            ready=self.root/'outside-ready'
            if ready.exists():
                try: os.kill(int(ready.read_text()),signal.SIGKILL)
                except ProcessLookupError: pass

    def blocking_gate_command(self):
        source="""import os, signal
from pathlib import Path
print('started',flush=True)
with Path('outside-runs').open('a') as output: output.write('started\\n')
Path('outside-ready').write_text(str(os.getpid()))
signal.pause()
"""
        return 'exec '+shlex.quote(sys.executable)+' -c '+shlex.quote(source)

    def wait_for_gate_ready(self):
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            ready=self.root/'outside-ready'
            if ready.exists() and ready.read_text(): return
            time.sleep(.01)
        self.fail('outside command never reached its ready marker')

    def test_machine_gate_injected_process_failures_preserve_reason_exit_and_reservation(self):
        for fault in ('signal', 'timeout', 'cleanup', 'execution_error', 'cleanup_error', 'cancel_kill_error', 'timeout_kill_error'):
            with self.subTest(fault=fault):
                value,context=self.prepared_gate('echo injected-'+fault)
                plan=self.gate_action('plan',value,context=context)
                child=Mock(pid=123456,returncode=0)
                child.poll.return_value=None if fault.endswith('kill_error') else 0
                child.kill.side_effect=PermissionError('injected direct kill failure')
                def wait(timeout=None):
                    if timeout == 3600:
                        if fault in ('signal','cancel_kill_error'):
                            signal.getsignal(signal.SIGTERM)(signal.SIGTERM,None)
                        elif fault in ('timeout','timeout_kill_error'):
                            raise subprocess.TimeoutExpired('fixture',timeout)
                        elif fault=='execution_error': raise OSError('injected execution failure')
                    return 0
                child.wait.side_effect=wait
                original_popen=subprocess.Popen
                def popen(*args,**kwargs):
                    if args[0][0]!='/bin/bash': return original_popen(*args,**kwargs)
                    kwargs['stdout'].write(b'injected outside log\n')
                    return child
                def killpg(*args):
                    if fault=='execution_error': raise ProcessLookupError()
                    if fault=='cleanup_error': raise OSError('injected cleanup failure')
                    raise PermissionError('injected exited group')
                handlers={sig:signal.getsignal(sig) for sig in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP)}
                output=io.StringIO()
                with patch.dict(os.environ,self.env,clear=True), patch.object(sys,'stdin',io.StringIO(json.dumps(plan))), \
                        patch.object(sys,'argv',self.command('--gate-action','run')[1:]), redirect_stdout(output), \
                        patch.object(p.subprocess,'Popen',popen), patch.object(p.os,'killpg',side_effect=killpg), \
                        (patch.object(p.pg,'inspect_groups',return_value={child.pid} if fault.endswith('kill_error') else set())
                         if hasattr(p,'pg') else nullcontext()):
                    code=p.main()
                expected_code=(130 if fault in ('signal','cancel_kill_error') else
                               124 if fault in ('timeout','timeout_kill_error') else 0 if fault=='execution_error' else 25)
                self.assertEqual(code,expected_code,output.getvalue())
                result=json.loads(output.getvalue())
                self.assertEqual(result['reason'],'outside gate execution failed' if fault=='execution_error' else
                                 'outside gate termination uncertain')
                self.assertFalse(result['eligible'])
                self.assertFalse(result['green'])
                self.assertIn('injected outside log',Path(result['logs'][0]).read_text())
                for sig,handler in handlers.items(): self.assertEqual(signal.getsignal(sig),handler)
                manifest=json.loads(self.evidence_store().manifest_path(plan['run_id']).read_text())
                record=manifest['attempts'][0]['gate_reruns'][0]['result']
                self.assertIsNone(record)
                retry=self.gate_action('run',plan)
                self.assertFalse(retry['green'])
                if fault.endswith('kill_error'): child.kill.assert_called()
                else: child.kill.assert_not_called()

    def test_machine_gate_eperm_never_passes_even_with_empty_inspection(self):
        for membership in ('live', 'unavailable', 'empty', 'zombies'):
            for outcome in ('success', 'cancelled', 'timeout'):
                with self.subTest(membership=membership, outcome=outcome):
                    value,context=self.prepared_gate('echo descendant-'+membership+'-'+outcome)
                    plan=self.gate_action('plan',value,context=context)
                    child=Mock(pid=123456,returncode=0)
                    child.poll.return_value=0
                    def wait(timeout=None):
                        if timeout == 3600:
                            if outcome == 'cancelled': signal.getsignal(signal.SIGTERM)(signal.SIGTERM,None)
                            if outcome == 'timeout': raise subprocess.TimeoutExpired('fixture',timeout)
                        return 0
                    child.wait.side_effect=wait
                    original_popen=subprocess.Popen
                    def popen(*args,**kwargs):
                        if args[0][0]!='/bin/bash': return original_popen(*args,**kwargs)
                        kwargs['stdout'].write(b'descendant gate log\n')
                        return child
                    inspector=getattr(p,'pg',None)
                    inspection=(dict(side_effect=(inspector.TerminationUncertain if inspector else OSError)('inspection unavailable'))
                                if membership=='unavailable' else dict(return_value={child.pid} if membership=='live' else set()))
                    output=io.StringIO()
                    with patch.dict(os.environ,self.env,clear=True), patch.object(sys,'stdin',io.StringIO(json.dumps(plan))), \
                            patch.object(sys,'argv',self.command('--gate-action','run')[1:]), redirect_stdout(output), \
                            patch.object(p.subprocess,'Popen',popen), patch.object(p.os,'killpg',side_effect=PermissionError('EPERM')), \
                            (patch.object(inspector,'inspect_groups',**inspection) if inspector else nullcontext()):
                        code=p.main()
                    result=json.loads(output.getvalue())
                    self.assertFalse(result['green'],result)
                    self.assertFalse(result['eligible'],result)
                    self.assertEqual(result['reason'],'outside gate termination uncertain')
                    self.assertEqual((result['normalized_exit'],result['abort']),
                                     {'success':(25,None),'cancelled':(130,'kill'),'timeout':(124,'timeout')}[outcome])
                    self.assertEqual(code,{'success':25,'cancelled':130,'timeout':124}[outcome])
                    retry=self.gate_action('run',plan)
                    self.assertFalse(retry['green'],retry)
                    if inspector:
                        self.assertTrue(inspector.process_holds(self.root/'.git/bureau', inactive_only=True))
                    restarted=subprocess.run([sys.executable,str(ROOT/'templates/scripts/bureau-dispatch.py'),
                                              '--repo',str(self.root),'run','--dry-run'], env=self.env, capture_output=True, text=True, timeout=10)
                    self.assertEqual(restarted.returncode,25,restarted.stdout+restarted.stderr)
                    self.assertIn('human_hold',restarted.stderr)
                    self.assertFalse(retry['eligible'],retry)
                    child.kill.assert_not_called()

    def prepared_gate(self, command='echo gate', prefix=False, **events):
        self.config.write_text(json.dumps(dict(agents=dict(runner='codex'),repo=dict(test_command=command))))
        value=self.sandbox_result('SANDBOX_GATE: failed configured gate' if prefix else 'gate aborted')
        if not prefix: value['notes']['needs_human'][0].update(kind='gate',command=command)
        context=self.root/'gate-context/identity.json'
        self.run_provider('--schema',str(ROOT/'templates/scripts/bureau-implement.schema.json'),
                          '--gate-context',str(context),FINAL=json.dumps(value),GATE_COMMAND=command,**events)
        return value,context

    def test_gate_evidence_store_contains_only_metadata_and_digests(self):
        command="printf 'OUTPUT_SECRET_SENTINEL\\n'; : COMMAND_SECRET_SENTINEL"
        value,context=self.prepared_gate(command,GATE_OUTPUT='TOOL_OUTPUT_SECRET_SENTINEL')
        # Force free text through the original result and receipt digest too.
        value['prose_notes']='TICKET_TEXT_SECRET_SENTINEL'
        self.run_provider('--schema',str(ROOT/'templates/scripts/bureau-implement.schema.json'),
                          '--gate-context',str(context),FINAL=json.dumps(value),GATE_COMMAND=command,
                          GATE_OUTPUT='TOOL_OUTPUT_SECRET_SENTINEL')
        plan=self.gate_action('plan',value,context=context)
        outside=self.gate_action('run',plan)
        self.assertTrue(outside['green'],outside)
        self.assertIn('OUTPUT_SECRET_SENTINEL',Path(outside['logs'][0]).read_text())
        store=self.evidence_store()
        for file in store.root.rglob('*'):
            if not file.is_file(): continue
            raw=file.read_bytes()
            for sentinel in (b'OUTPUT_SECRET_SENTINEL',b'COMMAND_SECRET_SENTINEL',b'TICKET_TEXT_SECRET_SENTINEL',
                             b'TOOL_OUTPUT_SECRET_SENTINEL',command.encode()):
                self.assertNotIn(sentinel,raw,'gate output leaked into evidence: '+str(file))
        receipt=json.loads(Path(json.loads(context.read_text())['receipt']).read_text())
        self.assertIsNone(receipt['structured_result'])
        self.assertEqual(receipt['result_sha256'],p.e.digest(value))
        self.assertEqual(receipt['gate_attempts'][0]['sha256'],p.g.digest('TOOL_OUTPUT_SECRET_SENTINEL'))
        manifest=json.loads(store.manifest_path(plan['run_id']).read_text())
        rerun=manifest['attempts'][0]['gate_reruns'][0]
        self.assertEqual(rerun['command_sha256'],p.g.digest(command))
        self.assertEqual(rerun['result']['stage_log'],outside['logs'][0])
        self.assertNotIn(str(store.root),outside['logs'][0])

    def test_shell_wrappers_and_execution_bound_cwd_fail_closed(self):
        agent=self.root/'agent/bash'; agent.parent.mkdir(); agent.write_text('#!/bin/sh\nexit 1\n');agent.chmod(0o755)
        link=agent.with_name('symlink-bash'); link.symlink_to('/bin/bash')
        for mode in ('agent_bash','agent_symlink_bash','relative_bash','env_agent_bash','borrowed_cwd','duplicate_begin','duplicate_end',
                     'reordered','ambiguous','ambiguous_duplicate','ambiguous_cwd','wrong_end','missing_cwd','env_bash','red'):
            with self.subTest(mode=mode):
                value,context=self.prepared_gate(GATE_MODE=mode)
                self.assertEqual(self.gate_action('plan',value,context=context)['eligible'],mode in ('env_bash','red'))
        for shell in ('/bin/bash','/bin/sh'):
            for option in ('-c','-lc'):
                self.assertEqual(p.g.command_text([shell,option,'echo gate']),'echo gate')
        for argv in ([str(agent),'-c','echo gate'],[str(link),'-c','echo gate'],['bash','-c','echo gate'],['/bin/bash','-c','echo gate','extra'],
                     ['/bin/bash','-x','-c','echo gate'],['/usr/bin/env','bash','-c','echo gate'],
                     ['/usr/bin/env','PATH=.:/bin','bash','-c','echo gate']):
            self.assertIsNone(p.g.command_text(argv))

    def test_prefix_requires_failed_execution_and_current_head(self):
        value,context=self.prepared_gate(prefix=True)
        self.assertTrue(self.gate_action('plan',value,context=context)['eligible'])
        self.assertFalse(self.gate_action('plan',value)['eligible'])
        for events in ({'GATE_MODE':'missing_cwd'},{'GATE_CODE':'0','GATE_MODE':'red'},{'GATE_MODE':'stale'}):
            with self.subTest(events=events):
                value,context=self.prepared_gate(prefix=True,**events)
                self.assertFalse(self.gate_action('plan',value,context=context)['eligible'])
        # A real prefix receipt with zero command executions is insufficient.
        self.run_provider('--schema',str(ROOT/'templates/scripts/bureau-implement.schema.json'),
                          '--gate-context',str(context),FINAL=json.dumps(value))
        self.assertFalse(self.gate_action('plan',value,context=context)['eligible'])

    def test_cancelled_outside_gate_survives_evidence_failures(self):
        for fault in ('write','read','validation'):
            with self.subTest(fault=fault):
                value,context=self.prepared_gate('echo cancelled >> outside-cancel-count; exit 130')
                plan=self.gate_action('plan',value,context=context)
                source='''import importlib.util, os, pathlib, sys
spec=importlib.util.spec_from_file_location('provider',sys.argv[1])
p=importlib.util.module_from_spec(spec); spec.loader.exec_module(p)
del sys.argv[1]
original=p.outside_gate
def after_execution(*args):
    result=original(*args)
    def fail(*args,**kwargs): raise OSError('injected evidence failure')
    if os.environ['FAULT']=='write': p.e.atomic=fail
    elif os.environ['FAULT']=='read': pathlib.Path.read_bytes=fail
    else: p.e.Store.valid_execution=lambda *args: False
    return result
p.outside_gate=after_execution
sys.exit(p.main())
'''
                proc=subprocess.run([sys.executable,'-c',source,str(SCRIPT),*self.command('--gate-action','run')[2:]],
                                    input=json.dumps(plan),text=True,capture_output=True,timeout=12,env={**self.env,'FAULT':fault})
                self.assertEqual(proc.returncode,130,proc.stdout+proc.stderr)
                self.assertFalse(json.loads(proc.stdout)['green'])
                self.assertTrue(json.loads(proc.stdout)['logs'])
                self.assertFalse(self.gate_action('run',plan,expected_code=130 if fault=='validation' else 0)['green'])
        self.assertEqual((self.root/'outside-cancel-count').read_text().splitlines(),['cancelled']*3)

    def test_codex_tmpdir_is_under_tmp_even_when_temp_and_tmp_point_into_repo(self):
        self.env.pop('TMPDIR',None)
        for key in ('TEMP','TMP'):
            path=self.root/key; path.mkdir(); self.env[key]=str(path)
        self.run_provider()
        self.recorded_tmpdir()

    def test_read_only_codex_uses_private_scratch_outside_repository(self):
        self.env.pop('TMPDIR',None)
        caller=self.root/'caller tmp'; caller.mkdir()
        scratches=set()
        for inherited in (False,True):
            with self.subTest(inherited_tmpdir=inherited):
                env=dict(TMP=str(caller),TEMP=str(caller),PYTHONDONTWRITEBYTECODE='0')
                if inherited: env['TMPDIR']=str(caller)
                self.run_provider('--stage','code_review',**env)
                args=json.loads((self.root/'argv.json').read_text())
                self.assertEqual(args[args.index('-s')+1],'workspace-write')
                scratch=self.recorded_tmpdir()
                self.assertEqual(args[args.index('-C')+1],str(scratch))
                self.assertNotEqual(scratch,self.root)
                self.assertNotIn(self.root,scratch.parents)
                self.assertNotIn(scratch,self.root.parents,'the repository must not be under the writable root')
                self.assertIn('--skip-git-repo-check',args)
                self.assertIn('sandbox_workspace_write.exclude_slash_tmp=true',args)
                child=json.loads((self.root/'codex-env.json').read_text())
                for name in ('TMPDIR','TMP','TEMP'): self.assertEqual(child[name],str(scratch))
                self.assertEqual(child['PYTHONDONTWRITEBYTECODE'],'1')
                self.assertEqual((self.root/'cwd.txt').read_text(),str(scratch))
                prompt=(self.root/'stdin.txt').read_text()
                self.assertIn('The repository root is '+str(self.root),prompt)
                self.assertIn('the repository is read-only',prompt)
                self.assertIn('the current directory and TMPDIR are a private scratch area',prompt)
                self.assertIn('all file references in results must stay relative to the repository root',prompt)
                self.assertTrue(caller.is_dir(),'the inherited directory belongs to the caller')
                scratches.add(scratch)
        self.assertEqual(len(scratches),2,'every read-only run needs its own directory')

    def test_read_only_codex_overrides_inherited_workspace_permissions(self):
        home=self.root/'codex home'; home.mkdir()
        config=home/'config.toml'
        inherited=('[sandbox_workspace_write]\n'
                   'writable_roots = ['+json.dumps(str(self.root))+']\n'
                   'network_access = true\nexclude_slash_tmp = false\nexclude_tmpdir_env_var = true\n')
        config.write_text(inherited)
        self.run_provider('--stage','code_review',CODEX_HOME=str(home))
        args=json.loads((self.root/'argv.json').read_text())
        overrides={}
        for index,arg in enumerate(args):
            if arg=='-c' and args[index+1].startswith('sandbox_workspace_write.'):
                key,value=args[index+1].split('=',1); overrides[key]=value
        self.assertEqual(overrides,{'sandbox_workspace_write.writable_roots':'[]',
                                    'sandbox_workspace_write.network_access':'false',
                                    'sandbox_workspace_write.exclude_slash_tmp':'true',
                                    'sandbox_workspace_write.exclude_tmpdir_env_var':'false'})
        child=json.loads((self.root/'codex-env.json').read_text())
        self.assertEqual(child['CODEX_HOME'],str(home))
        self.assertEqual(config.read_text(),inherited,'the operator owns the inherited config')
        self.recorded_tmpdir()

    def test_read_only_codex_named_commands_and_source_reads_resolve_from_scratch(self):
        self.repo=self.root/"repo with 'quotes'"; self.repo.mkdir()
        def git(*args):
            return subprocess.check_output(['git','-C',str(self.repo),*args],text=True,env=self.env).strip()
        git('init','-q'); git('config','maintenance.auto','false')
        git('-c','user.name=Test','-c','user.email=test@example.invalid','commit','-q','--allow-empty','-m','base')
        base=git('rev-parse','HEAD')
        source=self.repo/'src/check.py'; source.parent.mkdir(); source.write_text('fixture source\n')
        git('add','src/check.py')
        git('-c','user.name=Test','-c','user.email=test@example.invalid','commit','-qm','fixture change')
        head=git('rev-parse','HEAD')
        self.prompt.write_text('Run `git diff '+base+'...'+head+' --` and `git rev-parse HEAD`; read `src/check.py`.')
        probe=r'''
import re, shlex, subprocess
prompt=(root/'stdin.txt').read_text()
sentence=next(line for line in prompt.splitlines() if line.startswith('The repository root is '))
repo_git=shlex.split(re.search(r'with `(git -C .+)` instead of `git`',sentence)[1])
repo=pathlib.Path(repo_git[2])
cwd=pathlib.Path.cwd()
assert cwd == pathlib.Path(sys.argv[sys.argv.index('-C')+1])
assert cwd == pathlib.Path(os.environ['TMPDIR']) and cwd != repo
bare=subprocess.run(['git','rev-parse','--show-toplevel'],capture_output=True,text=True)
assert bare.returncode != 0, 'unqualified Git unexpectedly found a repository in scratch'
commands=re.findall(r'`(git (?:diff [0-9a-f]+\.\.\.[0-9a-f]+ --|rev-parse HEAD))`',prompt)
assert len(commands) == 2
outputs=[subprocess.check_output(repo_git+shlex.split(command)[1:],text=True) for command in commands]
(cwd/'probe.tmp').write_text('scratch only')
(root/'git-probe.json').write_text(json.dumps(dict(cwd=str(cwd),repo=str(repo),diff=outputs[0],head=outputs[1].strip(),
    source=(repo/'src/check.py').read_text(),bare_git_code=bare.returncode)))
'''
        (self.bin/'codex').write_text(self.fake.replace("(root/'ready').touch()",probe+"\n(root/'ready').touch()"))
        self.run_provider('--stage','code_review',BUREAU_PROVIDER_CONFIG_BASE=base)
        result=json.loads((self.root/'git-probe.json').read_text())
        scratch=self.recorded_tmpdir()
        self.assertEqual(result['cwd'],str(scratch))
        self.assertEqual(result['repo'],str(self.repo))
        self.assertEqual(result['head'],head)
        self.assertIn('diff --git a/src/check.py b/src/check.py',result['diff'])
        self.assertIn('+fixture source',result['diff'])
        self.assertEqual(result['source'],'fixture source\n')
        self.assertNotEqual(result['bare_git_code'],0)
        self.assertFalse((self.repo/'probe.tmp').exists())

    def test_scratch_guidance_is_once_only_for_read_only_codex(self):
        for runner in ('codex','claude'):
            for sandbox in ('read-only','workspace-write'):
                with self.subTest(runner=runner,sandbox=sandbox):
                    self.config.write_text(json.dumps({'agents':{'runner':runner,'code_review':{'sandbox':sandbox}}}))
                    self.run_provider('--stage','code_review')
                    prompt=(self.root/'stdin.txt').read_text()
                    expected=int(runner=='codex' and sandbox=='read-only')
                    self.assertEqual(prompt.count('The repository root is '),expected)
                    self.assertEqual(prompt.count('the current directory and TMPDIR are a private scratch area'),expected)
                    self.assertEqual(prompt.count('prefix all repository Git commands (including those named above)'),expected)
                    if expected:
                        self.assertIn('with `git -C '+shlex.quote(str(self.root))+'` instead of `git`',prompt)
                        self.recorded_tmpdir()

    def test_private_scratch_follows_the_resolved_sandbox_for_every_stage(self):
        for stage in ('research','upstream_summary','implement','qa'):
            with self.subTest(stage=stage):
                self.config.write_text(json.dumps({'agents':{'runner':'codex',stage:{'sandbox':'read-only'}}}))
                self.run_provider('--stage',stage)
                args=json.loads((self.root/'argv.json').read_text())
                scratch=self.recorded_tmpdir()
                self.assertEqual(args[args.index('-C')+1],str(scratch))
                self.assertEqual(args[args.index('-s')+1],'workspace-write')

    def test_read_only_codex_preserves_protected_flags_and_relative_findings(self):
        schema=ROOT/'templates/scripts/bureau-specialist.schema.json'
        value=dict(specialist='correctness',counts=dict(critical=0,bug=1,minor=0,skip=0),
                   findings=[dict(file='src/example.py',line=7,**{'class':'BUG'},msg='Fixture finding')],summary='Fixture')
        result=self.run_provider('--stage','code_review','--schema',str(schema),FINAL=json.dumps(value),
                                 BUREAU_CODEX_MODEL_CODE_REVIEW='fixture-model',BUREAU_REASONING_CODE_REVIEW='high',
                                 ASSERT_STRICT_SCHEMA='1')
        self.assertEqual(json.loads(result.stdout),value)
        args=json.loads((self.root/'argv.json').read_text()); evidence,metadata=self.evidence()
        self.assertEqual(args[args.index('-o')+1],str(evidence/'final.txt'))
        self.assertEqual(args[args.index('--output-schema')+1],str(evidence/'codex-schema.json'))
        self.assertEqual(args[args.index('--model')+1],'fixture-model')
        self.assertIn('--ignore-rules',args)
        for setting in ('project_doc_max_bytes=0','project_doc_fallback_filenames=[]','features.hooks=false',
                        'model_reasoning_effort="high"'):
            self.assertIn(setting,args)
            self.assertEqual(args[args.index(setting)-1],'-c')
        self.assertEqual(args[-1],'-')
        self.assertEqual((metadata['sandbox_requested'],metadata['sandbox_effective'],metadata['sandbox_workspace']),
                         ('read-only','workspace-write','private-scratch'))

    def test_read_only_codex_overrides_tmpdir_after_clean_environment_filtering(self):
        (self.bin/'codex').write_text(self.fake.replace("os.environ.get('FAKE_ROOT') or os.environ['CLAUDE_FAKE_ROOT']",
                                                      "os.environ['CODEX_FAKE_ROOT']"))
        self.config.write_text(json.dumps({'agents':{'runner':'codex'},'repo':{'untrusted_env':'clean'}}))
        self.run_provider('--stage','code_review',CODEX_FAKE_ROOT=str(self.root),TMPDIR=str(self.root))
        scratch=self.recorded_tmpdir(); child=json.loads((self.root/'codex-env.json').read_text())
        for name in ('TMPDIR','TMP','TEMP'): self.assertEqual(child[name],str(scratch))
        self.assertEqual(child['PYTHONDONTWRITEBYTECODE'],'1')

    def test_read_only_codex_tmpdir_is_removed_after_provider_errors_and_timeout(self):
        for code,env in ((22,{'FAIL':'backend failed'}),(22,{'EMPTY':'1'}),
                         (124,{'CAPTURE_DELAY':'10','SLEEP':'10','BUREAU_STAGE_TIMEOUT':'0.1'})):
            with self.subTest(code=code,env=env):
                self.run_wrapped_provider('','--stage','code_review',code=code,TMPDIR=str(self.root),**env)
                scratch=self.recorded_tmpdir('allocation.json')
                if code==124:
                    self.assertFalse((self.root/'tmpdir.json').exists(),'timeout must not reuse a previous capture')
                else:
                    self.assertEqual(self.recorded_tmpdir(),scratch)

    def test_read_only_codex_tmpdir_is_removed_after_stop_signals(self):
        for signum in (signal.SIGTERM,signal.SIGINT,signal.SIGHUP):
            with self.subTest(signal=signum):
                (self.root/'ready').unlink(missing_ok=True)
                proc=subprocess.Popen(self.command('--stage','code_review'),stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                      env={**self.env,'TMPDIR':str(self.root),'SLEEP':'10'},
                                      preexec_fn=lambda: signal.signal(signal.SIGHUP,signal.SIG_DFL))
                try:
                    deadline=time.monotonic()+4
                    while not (self.root/'ready').exists() and time.monotonic()<deadline: time.sleep(.02)
                    self.assertTrue((self.root/'ready').exists(),'fake provider did not start')
                    proc.send_signal(signum); stdout,stderr=proc.communicate(timeout=8)
                    self.assertEqual(proc.returncode,130,stderr.decode()); self.assertEqual(stdout,b'')
                    self.recorded_tmpdir()
                    metadata=self.evidence()[1]
                    self.assertEqual(metadata['outcome'],'cancelled')
                    self.assertEqual(metadata['sandbox_workspace'],'private-scratch')
                finally:
                    if proc.poll() is None: proc.kill()
                    proc.communicate()

    def test_read_only_codex_tmpdir_is_removed_when_spawn_fails(self):
        self.run_wrapped_provider('''original_popen=p.subprocess.Popen
def fail_popen(command,*args,**kwargs):
    if command[:2]==['codex','exec']: raise OSError('fixture Popen failure')
    return original_popen(command,*args,**kwargs)
p.subprocess.Popen=fail_popen
''','--stage','code_review',code=22,TMPDIR=str(self.root))
        record=json.loads((self.root/'allocation.json').read_text())
        self.assertTrue(record['is_dir']); self.assertFalse(Path(record['value']).exists())

    def test_read_only_codex_refuses_a_temp_base_inside_the_repository(self):
        env={'TMPDIR':str(self.root)}
        with patch.object(p.tempfile,'mkdtemp') as allocate:
            with self.assertRaises(PermissionError): p.codex_tmpdir('codex',env,Path('/tmp'),required=True)
            allocate.assert_not_called()
        self.assertEqual(env,{'TMPDIR':str(self.root)})

    def prepare_codex_memory_profiles(self):
        # Do not inherit caller settings, stage overrides or provider credentials.
        self.memory_base = self.env['BUREAU_PROVIDER_CONFIG_BASE']
        self.env = dict(PATH=self.env['PATH'], FAKE_ROOT=str(self.root), PYTHONDONTWRITEBYTECODE='1')
        for profile in ('absent', 'enabled'):
            home = self.root/profile/'codex home'
            (home/'memories').mkdir(parents=True)
            (home/'memories'/'fixture.txt').write_bytes(b'synthetic memory\n')
            if profile == 'enabled':
                (home/'config.toml').write_text('[features]\nmemories = true\n[memories]\n'
                                                'generate_memories = true\nuse_memories = true\n')

        # Record even unexpected calls. This CLI accepts missing overrides so
        # the same successful execution is available to the removal control.
        (self.bin/'codex').write_text('#!'+sys.executable+r'''
import json, os, sys
from pathlib import Path
root = Path(os.environ['CODEX_FAKE_ROOT'])
argv = sys.argv[1:]
with (root/'calls.jsonl').open('a') as calls:
    record = dict(argv=argv, cwd=os.getcwd(), home=os.environ.get('HOME'), codex_home=os.environ.get('CODEX_HOME'),
                  marker=os.environ.get('DEFAULT_ONLY'), tmpdir=os.environ.get('TMPDIR'))
    print(json.dumps(record), file=calls)
if argv[0] == 'login': sys.exit(0)
(root/'stdin.txt').write_text(sys.stdin.read())
if 'CODEX_REJECT' in os.environ:
    print(os.environ['CODEX_REJECT'], file=sys.stderr)
    sys.exit(1)
Path(argv[argv.index('-o')+1]).write_text(os.environ['CODEX_FINAL'])
print(os.environ['CODEX_STREAM'], end='')
''')

    def codex_profile_snapshot(self, home):
        # Include directory entries, file contents and the absence of config.toml.
        return {path.relative_to(home): path.read_bytes() if path.is_file() else None
                for path in home.rglob('*')}

    def codex_memory_call(self, profile, mode, stage, phase, attempt):
        key = '/'.join((profile, mode, stage, phase, attempt))
        capture = self.root/'calls'/key
        capture.mkdir(parents=True)  # A reused case or capture is an error.
        self.config.write_text(json.dumps({'agents': {'runner': 'codex'}, 'repo': {'untrusted_env': mode}}))
        home = self.root/profile
        before = self.codex_profile_snapshot(home)
        env = dict(HOME=str(home), CODEX_HOME=str(home/'codex home'), DEFAULT_ONLY='present',
                   CODEX_FAKE_ROOT=str(capture), BUREAU_PROVIDER_LOG_DIR=str(capture/'logs'),
                   CODEX_FINAL='fixture response', CODEX_STREAM=CODEX_COMPLETED)
        args = ['--stage', stage]
        protected = stage in ('code_review', 'qa') or (stage == 'conflict_resolver' and attempt == 'pinned')
        if protected:
            env['BUREAU_PROVIDER_CONFIG_BASE'] = self.memory_base
        if phase == 'verdict':
            args += ['--schema', str(ROOT/'templates/scripts/bureau-review.schema.json')]
            env['CODEX_FINAL'] = json.dumps(dict(verdict='APPROVE', bugs=0, security_issues=0,
                                                missing_acceptance=[], fixes_needed=[], summary='Fixture',
                                                comment='', findings=[], insights=[]))
        if stage == 'code_review' and phase != 'verdict':
            args += ['--phase', phase]
            env['BUREAU_PROVIDER_PHASE'] = 'unused'
        elif phase != stage:
            env['BUREAU_PROVIDER_PHASE'] = phase
        refused = phase == 'finding_verifier'
        if attempt == 'failed':
            env['CODEX_STREAM'] = '{"type":"turn.failed","error":{"message":"fixture failure"}}\n'
        if attempt == 'rejected':
            env['CODEX_REJECT'] = "unknown option '--disable'"
        failed = attempt in ('failed', 'rejected')
        result = self.run_wrapped_provider('', *args, code=22 if refused or failed else 0, **env)
        self.assertEqual(self.codex_profile_snapshot(home), before, key)
        calls = [json.loads(line) for line in (capture/'calls.jsonl').read_text().splitlines()]
        self.assertEqual([call['argv'][0] for call in calls], ['login'] if refused else ['login', 'exec'], key)
        self.assertEqual(calls[0]['argv'], ['login', 'status'], key)
        for call in calls:
            self.assertEqual(call['marker'], 'present' if mode == 'default' else None, key)
            self.assertEqual((call['home'], call['codex_home']), (env['HOME'], env['CODEX_HOME']), key)
        if refused:
            self.assertIn('tool-free finding verifier is unavailable for this runner', result.stderr)
            return

        child = calls[1]
        argv = child['argv']
        evidence, = (capture/'logs').iterdir()
        self.assertEqual(argv.count('-o'), 1, key)
        self.assertEqual(argv[argv.index('-o')+1], str(evidence/'final.txt'), key)
        metadata = json.loads((evidence/'result.json').read_text())
        self.assertEqual((metadata['stage'], metadata['phase'], metadata['evidence']),
                         (stage, p.e.tag(phase), str(evidence)), key)
        self.assertEqual(metadata['outcome'], 'provider-error' if failed else 'complete', key)
        self.assertEqual(metadata['provider_exit'], 1 if attempt == 'rejected' else 0, key)
        if attempt == 'rejected':
            self.assertIn(env['CODEX_REJECT'], (evidence/'stderr.log').read_text(), key)
        else:
            self.assertEqual((evidence/'final.txt').read_text(), env['CODEX_FINAL'], key)
            self.assertEqual((evidence/'stdout.log').read_text(), env['CODEX_STREAM'], key)
        prompt = (capture/'stdin.txt').read_text()
        self.assertEqual('These instructions come from PR base '+self.memory_base in prompt, protected, key)
        suffix = []
        if protected:
            suffix += ['--ignore-rules', '-c', 'project_doc_max_bytes=0', '-c', 'project_doc_fallback_filenames=[]',
                       '-c', 'features.hooks=false']
        if phase == 'verdict':
            self.assertEqual(json.loads(result.stdout), json.loads(env['CODEX_FINAL']))
            suffix += ['--output-schema', str(evidence/'codex-schema.json')]
        if stage in ('code_review', 'research', 'upstream_summary'):
            scratch = Path(child['cwd'])
            self.assertEqual(child['tmpdir'], str(scratch), key)
            self.assertNotIn(self.root, (scratch, *scratch.parents), key)
            self.assertNotIn(scratch, self.root.parents, key)
            self.assertEqual(metadata['sandbox_workspace'], 'private-scratch', key)
            suffix += ['--skip-git-repo-check', '-c', 'sandbox_workspace_write.writable_roots=[]',
                       '-c', 'sandbox_workspace_write.network_access=false',
                       '-c', 'sandbox_workspace_write.exclude_slash_tmp=true',
                       '-c', 'sandbox_workspace_write.exclude_tmpdir_env_var=false']
        else:
            self.assertEqual(child['cwd'], str(self.root), key)
            self.assertEqual(metadata['sandbox_workspace'], 'repository', key)
        prefix = ['exec', '--json', '-C', child['cwd'], '-s', 'workspace-write', '-o', str(evidence/'final.txt')]
        return key, argv, prefix, suffix

    def assert_codex_memory_overrides(self, key, argv, prefix, suffix):
        missing = [' '.join(pair) for pair in CODEX_MEMORY_PAIRS if pair not in zip(argv, argv[1:])]
        if missing:
            self.fail(key+' missing '+', '.join(missing))
        # Match the entire command, including option positions. This also
        # rejects detached values, duplicates and later --enable/--config.
        guards = [arg for pair in CODEX_MEMORY_PAIRS for arg in pair]
        self.assertEqual(argv, prefix + guards + suffix + ['-'], key)

    def test_codex_memory_overrides_for_all_stages(self):
        self.prepare_codex_memory_profiles()
        roles = ('correctness', 'security', 'performance')
        cases = [('code_review', role+suffix, '1') for suffix in ('', '_late') for role in roles]
        # Model both review helper outcomes. Only exit 3 needs a verdict child.
        fallback = {0: [], 3: [('code_review', 'verdict', 'fallback')]}
        cases += fallback[0] + fallback[3]
        cases += [('spec', phase, '1') for phase in ('specify', 'plan', 'tasks', 'digest')]
        cases += [(stage, stage, '1') for stage in ('spec_review', 'research', 'ux', 'copy', 'qa',
                                                   'upstream_port', 'upstream_summary')]
        cases += [('conflict_resolver', 'conflict_resolver', base) for base in ('pinned', 'unpinned')]
        cases += [('implement', 'implement', 'failed'), ('implement', 'implement', 'retry')]
        self.assertEqual(len(set(cases)), 22)
        launches = []
        for profile in ('absent', 'enabled'):
            for mode in ('default', 'clean'):
                self.codex_memory_call(profile, mode, 'code_review', 'finding_verifier', 'refused')
                for stage, phase, attempt in cases:
                    with self.subTest(profile=profile, mode=mode, stage=stage, phase=phase, attempt=attempt):
                        launches.append(self.codex_memory_call(profile, mode, stage, phase, attempt))
        self.assertEqual(len(launches), 88)
        for call in launches:
            self.assert_codex_memory_overrides(*call)

        # A CLI rejecting the switch must never trigger an unguarded retry.
        rejection = self.codex_memory_call('enabled', 'clean', 'implement', 'implement', 'rejected')
        self.assert_codex_memory_overrides(*rejection)

    def test_codex_memory_overrides_negative_control(self):
        self.prepare_codex_memory_profiles()
        review = ('enabled', 'clean', 'code_review', 'correctness')
        self.assert_codex_memory_overrides(*self.codex_memory_call(*review, 'guarded'))

        def literals(pairs):
            return ', '.join(repr(arg) for pair in pairs for arg in pair)

        anchor = literals(CODEX_MEMORY_PAIRS)
        variants = [CODEX_MEMORY_PAIRS] + [(pair,) for pair in CODEX_MEMORY_PAIRS]
        for index, removed in enumerate(variants):
            with self.subTest(removed=removed):
                attempt = 'removed-'+str(index)
                control = self.root/attempt
                shutil.copytree(SCRIPT.parent, control)
                adapter = control/SCRIPT.name
                source = adapter.read_text()
                self.assertEqual(source.count(anchor), 1)
                remaining = literals(pair for pair in CODEX_MEMORY_PAIRS if pair not in removed)
                adapter.write_text(source.replace(anchor, remaining, 1))
                with patch(__name__+'.SCRIPT', adapter):
                    call = self.codex_memory_call(*review, attempt)
                # Only a missing-option failure after a successful call counts.
                with self.assertRaises(AssertionError) as failure:
                    self.assert_codex_memory_overrides(*call)
                expected = ', '.join(' '.join(pair) for pair in removed)
                self.assertEqual(str(failure.exception), '/'.join((*review, attempt))+' missing '+expected)

    def test_workspace_write_codex_keeps_exact_argv_and_temp_environment(self):
        schema=self.root/'schema.json'
        schema.write_text(json.dumps(dict(type='object',additionalProperties=False,
                                         properties=dict(status=dict(type='string')),required=['status'])))
        caller=self.root/'caller tmp'; caller.mkdir()
        for stage in ('implement','qa','code_review'):
            with self.subTest(stage=stage):
                self.run_provider('--stage',stage,'--schema',str(schema),TMPDIR=str(caller),TMP=str(caller),TEMP=str(caller),
                                  PYTHONDONTWRITEBYTECODE='0',FINAL='{"status":"COMPLETE"}',
                                  **{'BUREAU_CODEX_MODEL_'+stage.upper():'fixture-model',
                                     'BUREAU_REASONING_'+stage.upper():'high','BUREAU_SANDBOX_'+stage.upper():'workspace-write'})
                args=json.loads((self.root/'argv.json').read_text()); evidence,metadata=self.evidence()
                expected=['exec','--json','-C',str(self.root),'-s','workspace-write','-o',str(evidence/'final.txt'),
                          '--disable','memories','-c','memories.generate_memories=false','-c','memories.use_memories=false']
                if stage in ('qa','code_review'):
                    expected+=['--ignore-rules','-c','project_doc_max_bytes=0','-c','project_doc_fallback_filenames=[]',
                               '-c','features.hooks=false']
                expected+=['-c','model_reasoning_effort="high"','--output-schema',str(schema),'--model','fixture-model','-']
                self.assertEqual(args,expected)
                self.assertEqual((self.root/'cwd.txt').read_text(),str(self.root))
                child=json.loads((self.root/'codex-env.json').read_text())
                for name in ('TMPDIR','TMP','TEMP'): self.assertEqual(child[name],str(caller))
                # The shared stage policy normalizes this even in workspace-write.
                self.assertEqual(child['PYTHONDONTWRITEBYTECODE'],'1')
                self.assertTrue(caller.is_dir())
                self.assertNotIn('private scratch area',(self.root/'stdin.txt').read_text())

    def codex_command_stream(self):
        events=[]
        for key,code,output in (('denied',1,'mktemp: Operation not permitted; Permission denied'),('success',0,'ok')):
            item=dict(id=key,type='command_execution',command='fixture command',status='in_progress',
                      exit_code=None,aggregated_output='')
            events.append(dict(type='item.started',item=item))
            item={**item,'status':'failed' if code else 'completed','exit_code':code,'aggregated_output':output}
            events.append(dict(type='item.completed',item=item))
        return ''.join(json.dumps(event)+'\n' for event in events)+CODEX_COMPLETED

    def test_codex_metadata_counts_commands_and_denials_from_events(self):
        self.run_provider('--stage','code_review',CODEX_STREAM=self.codex_command_stream())
        metadata=self.evidence()[1]
        self.assertEqual((metadata['shell_command_count'],metadata['sandbox_denied_command_count']),(2,1))
        self.assertEqual((metadata['sandbox_requested'],metadata['sandbox_effective'],metadata['sandbox_workspace']),
                         ('read-only','workspace-write','private-scratch'))

    def test_codex_command_counts_survive_provider_and_result_errors(self):
        # Failure classification ignores tool output, so the recorded denied
        # command leaves a nonzero provider exit a provider error (22).
        for code,env in ((22,{'FAIL':'backend failed'}),(22,{'EMPTY':'1'})):
            with self.subTest(env=env):
                self.run_provider('--stage','code_review',code=code,CODEX_STREAM=self.codex_command_stream(),**env)
                metadata=self.evidence()[1]
                self.assertEqual((metadata['shell_command_count'],metadata['sandbox_denied_command_count']),(2,1))
                self.assertEqual(metadata['sandbox_workspace'],'private-scratch')

    def test_codex_command_counts_ignore_duplicates_prose_and_successful_output(self):
        item=dict(id='success',type='command_execution',command='echo permission denied',status='completed',
                  exit_code=0,aggregated_output='Operation not permitted and permission denied are example messages')
        events=[dict(type='item.completed',item=item)]*2
        events+=[dict(type='item.completed',item=dict(id='message',type='agent_message',text='Permission denied')),
                 dict(type='item.started',item=dict(id='interrupted',type='command_execution')),
                 dict(type='item.completed',item=None)]
        stream='invalid JSON\n[]\n'+''.join(json.dumps(event)+'\n' for event in events)+CODEX_COMPLETED
        self.run_provider('--stage','code_review',CODEX_STREAM=stream)
        metadata=self.evidence()[1]
        self.assertEqual((metadata['shell_command_count'],metadata['sandbox_denied_command_count']),(2,0))

    def test_existing_tmpdir_is_passed_through_and_kept(self):
        path=self.root/'explicit tmp'; path.mkdir()
        self.run_provider(TMPDIR=str(path))
        self.assertEqual(json.loads((self.root/'tmpdir.json').read_text()),{'value':str(path),'is_dir':True})
        self.assertTrue(path.is_dir(),'the caller owns an explicit TMPDIR')

    def test_claude_gets_no_added_tmpdir(self):
        self.env.pop('TMPDIR',None)
        self.config.write_text('{"agents":{"runner":"claude"}}')
        self.run_provider()
        self.assertEqual(json.loads((self.root/'tmpdir.json').read_text()),{'value':None,'is_dir':False})

    def test_codex_tmpdir_is_removed_after_timeout_and_provider_errors(self):
        self.env.pop('TMPDIR',None)
        for code,env in ((124,{'SLEEP':'10','BUREAU_STAGE_TIMEOUT':'0.1'}),
                         (22,{'FAIL':'backend failed'}),(22,{'EMPTY':'1'})):
            with self.subTest(code=code,env=env):
                self.run_provider(code=code,**env)
                self.recorded_tmpdir()

    def test_signals_during_allocation_are_handled_and_tmpdir_is_removed(self):
        self.env.pop('TMPDIR',None)
        for signum in ('SIGTERM','SIGINT','SIGHUP'):
            with self.subTest(signal=signum):
                patch='''signal.signal(signal.SIGHUP,signal.SIG_DFL)
def interrupted_allocation(*args,**kwargs):
    path=record_allocation(*args,**kwargs)
    os.kill(os.getpid(),getattr(signal,os.environ['ALLOCATION_SIGNAL']))
    return path
p.tempfile.mkdtemp=interrupted_allocation
'''
                result=self.run_wrapped_provider(patch,code=130,ALLOCATION_SIGNAL=signum,SLEEP='10')
                self.assertEqual(result.stdout,'')
                self.assertEqual(self.evidence()[1]['outcome'],'cancelled')
                record=json.loads((self.root/'allocation.json').read_text())
                self.assertTrue(record['is_dir'])
                self.assertFalse(Path(record['value']).exists())

    def test_allocation_is_cleaned_when_popen_raises(self):
        self.env.pop('TMPDIR',None)
        result=self.run_wrapped_provider('''original_popen=p.subprocess.Popen
def fail_popen(command,*args,**kwargs):
    if command[:2]==['codex','exec']: raise OSError('fixture Popen failure')
    return original_popen(command,*args,**kwargs)
p.subprocess.Popen=fail_popen
''',code=22)
        self.assertIn('fixture Popen failure',result.stderr)
        record=json.loads((self.root/'allocation.json').read_text())
        self.assertTrue(record['is_dir'])
        self.assertFalse(Path(record['value']).exists())

    def test_failed_tmpdir_removal_is_reported_without_failing_the_run(self):
        self.env.pop('TMPDIR',None)
        result=self.run_wrapped_provider('''def fail_remove(path):
    raise OSError('fixture removal failure')
p.shutil.rmtree=fail_remove
''')
        path=Path(json.loads((self.root/'allocation.json').read_text())['value'])
        self.addCleanup(shutil.rmtree,path)
        self.assertTrue(path.is_dir(),'the failed removal was not exercised')
        self.assertIn('Bureau provider: could not remove '+str(path),result.stderr)
        self.assertIn('fixture removal failure',result.stderr)
        self.assertEqual(result.stdout.strip(),'final response')

    def test_codex_stdin_large_prompt_and_exact_argv(self):
        self.prompt.write_text('quoted `$(no-command)` '+('large '*250000))
        result=self.run_provider(BUREAU_CODEX_MODEL_IMPLEMENT='model with spaces;echo nope')
        args=json.loads((self.root/'argv.json').read_text())
        self.assertEqual(args[args.index('--model')+1],'model with spaces;echo nope')
        self.assertIn(self.prompt.read_text(),(self.root/'stdin.txt').read_text())
        self.assertEqual(args[-1],'-'); self.assertNotIn('--append-system-prompt',args)
        self.assertEqual(result.stdout.strip(),'final response')
        self.assertNotIn('APPROVE',result.stdout)
        _,metadata=self.evidence()
        self.assertNotIn('recovered_errors',metadata)

    def test_codex_events_recover_reconnect_errors(self):
        stream=CODEX_RECONNECT_ERRORS+CODEX_COMPLETED
        result=self.run_provider('--stage','code_review',CODEX_STREAM=stream,FINAL='APPROVE')
        self.assertEqual(result.stdout.strip(),'APPROVE')
        evidence,metadata=self.evidence()
        self.assertEqual(metadata['outcome'],'complete')
        self.assertEqual(metadata['usage'],{'input_tokens':12,'output_tokens':3})
        self.assertEqual(metadata['recovered_errors'],{'count':3,'first_message':
                         'Reconnecting... 1/5 (unexpected status 503 Service Unavailable)'})
        self.assertIn(stream,(evidence/'stdout.log').read_text())

    def test_codex_events_reject_error_without_later_completion(self):
        stream=CODEX_RECONNECT_ERRORS.splitlines()[0]+'\n'
        result=self.run_provider(CODEX_STREAM=stream,FINAL='APPROVE',code=22)
        self.assertEqual(result.stdout,'')
        self.assertEqual(self.evidence()[1]['outcome'],'provider-error')

    def test_codex_events_reject_error_after_completion(self):
        result=self.run_provider(CODEX_STREAM=CODEX_COMPLETED+CODEX_RECONNECT_ERRORS,FINAL='APPROVE',code=22)
        self.assertEqual(result.stdout,'')
        self.assertEqual(self.evidence()[1]['outcome'],'provider-error')

    def test_codex_events_keep_turn_failed_fatal(self):
        failed='{"type":"turn.failed","error":{"message":"unexpected status 503 Service Unavailable"}}\n'
        for stream in (failed,CODEX_COMPLETED+failed,failed+CODEX_COMPLETED,
                       CODEX_RECONNECT_ERRORS+failed+CODEX_COMPLETED):
            with self.subTest(stream=stream):
                result=self.run_provider(CODEX_STREAM=stream,FINAL='APPROVE',code=22)
                self.assertEqual(result.stdout,'')
                self.assertEqual(self.evidence()[1]['outcome'],'provider-error')

    def test_codex_events_keep_last_completed_usage(self):
        stream=(CODEX_RECONNECT_ERRORS+CODEX_COMPLETED+CODEX_RECONNECT_ERRORS
                +'{"type":"turn.completed","usage":{"input_tokens":97,"output_tokens":11}}\n')
        result=self.run_provider(CODEX_STREAM=stream,FINAL='APPROVE',BUREAU_COST_TRACKING='true')
        value=json.loads(result.stdout)
        self.assertEqual(value['result'],'APPROVE')
        self.assertEqual(value['usage'],{'input_tokens':97,'output_tokens':11})
        self.assertIsNone(value['total_cost_usd'])
        metadata=self.evidence()[1]
        self.assertEqual(metadata['usage'],value['usage'])
        self.assertEqual(metadata['recovered_errors']['count'],6)

    def test_codex_events_truncate_recovered_error_message(self):
        message='Reconnecting... 1/5 (unexpected status 503 Service Unavailable): '+('detail '*80)
        stream=json.dumps({'type':'error','message':message})+'\n'+CODEX_COMPLETED
        self.run_provider(CODEX_STREAM=stream)
        self.assertEqual(self.evidence()[1]['recovered_errors'],{'count':1,'first_message':message[:200]})

    def test_codex_events_still_require_final_message(self):
        result=self.run_provider(CODEX_STREAM=CODEX_RECONNECT_ERRORS+CODEX_COMPLETED,EMPTY='1',code=22)
        self.assertEqual(result.stdout,'')
        metadata=self.evidence()[1]
        self.assertEqual(metadata['outcome'],'invalid-result')
        self.assertEqual(metadata['error'],'provider returned no final message')

    def test_codex_events_still_validate_schema(self):
        schema=ROOT/'templates/scripts/bureau-qa.schema.json'
        stream=CODEX_RECONNECT_ERRORS+CODEX_COMPLETED
        value={'status':'GREEN','tests_added':0,'tests_failing':0,'coverage_notes':'ok'}
        result=self.run_provider('--schema',str(schema),CODEX_STREAM=stream,FINAL=json.dumps(value))
        self.assertEqual(json.loads(result.stdout),value)
        for bad in ('not json','{"status":"GREEN"}',json.dumps({**value,'status':'APPROVE'})):
            with self.subTest(final=bad):
                result=self.run_provider('--schema',str(schema),CODEX_STREAM=stream,FINAL=bad,code=22)
                self.assertEqual(result.stdout,'')
                self.assertEqual(self.evidence()[1]['outcome'],'invalid-result')

    def test_codex_events_keep_process_failure_classification(self):
        stream=CODEX_RECONNECT_ERRORS+CODEX_COMPLETED
        for message,code,outcome in (('quota exceeded',23,'quota'),('Permission denied by sandbox',24,'environment'),
                                     ('backend failed',22,'provider-error'),('Not logged in',16,'auth')):
            with self.subTest(message=message):
                result=self.run_provider(CODEX_STREAM=stream,FAIL=message,code=code)
                self.assertEqual(result.stdout,'')
                evidence,metadata=self.evidence()
                self.assertEqual(metadata['outcome'],outcome)
                self.assertEqual(metadata['provider_exit'],1)
                self.assertIn(stream,(evidence/'stdout.log').read_text())

    def test_codex_capacity_ignores_tool_agent_and_mcp_authentication(self):
        stream='\n'.join(json.dumps(event) for event in (
            {'type':'item.completed','item':{'type':'command_execution',
                'aggregated_output':'fixture: authentication required'}},
            {'type':'item.completed','item':{'type':'agent_message','text':'Checking authentication settings'}},
            {'type':'turn.failed','error':{'message':'Selected model is at capacity'}},
        ))+'\n'
        stderr='ERROR rmcp::transport::worker: AuthRequired: authentication required'
        result=self.run_provider(CODEX_STREAM=stream,FAIL=stderr,code=23)
        self.assertEqual(result.stdout,'')
        evidence,metadata=self.evidence()
        self.assertEqual(metadata['outcome'],'capacity')
        self.assertEqual(metadata['provider_exit'],1)
        self.assertIn(stream,(evidence/'stdout.log').read_text())
        self.assertIn(stderr,(evidence/'stderr.log').read_text())

    def test_codex_failure_uses_the_last_terminal_error_message(self):
        cases=(('turn.failed','Selected model is at capacity',23,'capacity'),
               ('error','The model is overloaded',23,'capacity'),
               ('error','quota exceeded',23,'quota'),
               ('turn.failed','Permission denied by sandbox',24,'environment'),
               ('error','HTTP 401: request rejected',16,'auth'),
               ('turn.failed','backend failed',22,'provider-error'))
        for kind,message,code,outcome in cases:
            with self.subTest(kind=kind,message=message):
                terminal={'type':kind,'error':{'message':message}} if kind=='turn.failed' else {'type':kind,'message':message}
                stream='\n'.join(json.dumps(event) for event in (
                    {'type':'error','message':'authentication failed during reconnect'}, terminal,
                    {'type':'item.completed','item':{'type':'agent_message','text':'not logged in'}},
                ))+'\n'
                result=self.run_provider(CODEX_STREAM=stream,FAIL='provider exited',code=code)
                self.assertEqual(result.stdout,'')
                self.assertEqual(self.evidence()[1]['outcome'],outcome)

    def test_provider_failure_keeps_cli_authentication_and_precedence(self):
        for runner in ('codex','claude'):
            self.config.write_text(json.dumps({'agents':{'runner':runner}}))
            for message in ('Not logged in','HTTP 401: request rejected',
                            'authentication failed; quota exceeded; sandbox denied'):
                with self.subTest(runner=runner,message=message):
                    result=self.run_provider(FAIL=message,code=16)
                    self.assertEqual(result.stdout,'')
                    self.assertEqual(self.evidence()[1]['outcome'],'auth')

    def test_provider_failure_filters_only_mcp_attributed_stderr(self):
        for stderr in ('ERROR codex_core::mcp_connection_manager: authentication required',
                       '[MCP server fixture] not logged in',
                       'MCP server fixture: authentication required'):
            with self.subTest(stderr=stderr):
                stream=json.dumps({'type':'turn.failed','error':{'message':'Selected model is at capacity'}})+'\n'
                self.run_provider(CODEX_STREAM=stream,FAIL=stderr,code=23)
                self.assertEqual(self.evidence()[1]['outcome'],'capacity')
        self.run_provider(CODEX_STREAM=stream,
                          FAIL='[MCP server fixture] quota exceeded\nCLI: Not logged in',code=16)
        self.assertEqual(self.evidence()[1]['outcome'],'auth')

    def test_claude_failure_uses_only_the_result_error(self):
        self.config.write_text('{"agents":{"runner":"claude"}}')
        cases=(({'result':'Selected model is at capacity'},23,'capacity'),
               ({'errors':['The model is overloaded']},23,'capacity'),
               ({'result':'quota exceeded; sandbox denied'},23,'quota'),
               ({'errors':['HTTP 401: request rejected']},16,'auth'),
               ({'result':'Permission denied by sandbox'},24,'environment'))
        for error,code,outcome in cases:
            with self.subTest(error=error):
                raw='\n'.join(json.dumps(event) for event in (
                    {'type':'result','is_error':True,'result':'authentication failed'},
                    {'type':'assistant','message':{'content':[{'type':'text','text':'not logged in'}]}},
                    {'type':'result','is_error':True,**error},
                ))
                result=self.run_provider(RAW=raw,FAIL='[MCP server fixture] authentication required',code=code)
                self.assertEqual(result.stdout,'')
                self.assertEqual(self.evidence()[1]['outcome'],outcome)

    def test_provider_failure_does_not_classify_non_error_stdout(self):
        noise='authentication; quota; at capacity; permission denied by sandbox'
        for runner in ('codex','claude'):
            self.config.write_text(json.dumps({'agents':{'runner':runner}}))
            with self.subTest(runner=runner):
                stream='\n'.join(json.dumps(event) for event in (
                    {'type':'item.completed','item':{'type':'command_execution','aggregated_output':noise}},
                    {'type':'item.completed','item':{'type':'agent_message','text':noise}},
                ))+'\n'
                raw=json.dumps({'type':'result','is_error':False,'result':noise})
                result=self.run_provider(CODEX_STREAM=stream,RAW=raw,FAIL='provider exited',code=22)
                self.assertEqual(result.stdout,'')
                self.assertEqual(self.evidence()[1]['outcome'],'provider-error')

    def test_invalid_provider_configuration_is_classified(self):
        for config in ({'agents':{'providers':[]}}, {'agents':{'runner':'codex','model':42}},
                       {'agents':{'runner':'codex','implement':{'model':[]},'providers':{'codex':{'model':'valid-model'}}}},
                       {'agents':{'runner':'codex','implement':{'timeout_seconds':'NaN'}}}):
            self.config.write_text(json.dumps(config))
            self.run_provider(code=22)

    def test_claude_envelope_and_cost_tracking(self):
        self.config.write_text('{"agents":{"runner":"claude"},"session":{"cost_tracking":true}}')
        result=self.run_provider(FINAL='```json\n{"status":"COMPLETE"}\n```')
        value=json.loads(result.stdout)
        self.assertEqual(value['provider'],'claude'); self.assertEqual(value['usage']['input_tokens'],12)
        self.assertIn('COMPLETE',value['result'])

    def complete_implement_result(self):
        return {'status':'COMPLETE','tasks_done':3,'tasks_skipped':0,'tasks_needs_human':0,
                'fixed_review_items':[],'notes':{'needs_human':[],'skipped':[],'deviations':[]},
                'prose_notes':'Implementation and gate complete'}

    def structured_transcript_env(self,*values):
        self.config.write_text('{"agents":{"runner":"claude"}}')
        folder=self.claude_projects_dir(self.env['CLAUDE_CONFIG_DIR'])
        # Claude JSONL: assistant messages contain tool_use blocks, whose input is the result.
        events=[{'type':'user','message':{'role':'user','content':'Implement the fixture'}}]
        for index,value in enumerate(values):
            events.append({'type':'assistant','message':{'role':'assistant','content':[
                {'type':'tool_use','id':'toolu_'+str(index),'name':'StructuredOutput','input':value}]}})
        events.append({'type':'assistant','message':{'role':'assistant','content':[
            {'type':'text','text':'The scheduled wakeup arrived after completion.'}]}})
        return {'TRANSCRIPT_DIR':str(folder),'TRANSCRIPT_CONTENT':'\n'.join(json.dumps(event) for event in events)+'\n'}

    def test_claude_recovers_the_last_structured_output_from_transcript(self):
        schema=ROOT/'templates/scripts/bureau-implement.schema.json'
        latest=self.complete_implement_result()
        earlier={**latest,'status':'PARTIAL','tasks_done':1}
        env=self.structured_transcript_env(earlier,latest)
        # Non-object structured_output values need the same fallback as an absent field.
        for fields in ({},{'structured_output':None},{'structured_output':[]},{'structured_output':'lost'}):
            with self.subTest(fields=fields):
                envelope={'result':'All work is already finished.','usage':{'input_tokens':12},'total_cost_usd':0.01,**fields}
                result=self.run_provider('--schema',str(schema),RAW=json.dumps(envelope),**env)
                self.assertEqual(json.loads(result.stdout),latest)
                _,metadata=self.evidence()
                self.assertEqual((metadata['outcome'],metadata['structured_source']),('complete','transcript'))
                self.assertTrue(metadata['transcript_found'])
                self.assertEqual((metadata['usage'],metadata['total_cost_usd']),({'input_tokens':12},0.01))

    def test_claude_validates_the_last_transcript_result_without_using_an_earlier_one(self):
        schema=ROOT/'templates/scripts/bureau-implement.schema.json'
        earlier=self.complete_implement_result()
        for latest in ({'status':'COMPLETE'},{**earlier,'status':'UNKNOWN'},
                       {**earlier,'tasks_done':'three'},{**earlier,'unexpected':True},None,[], 'invalid'):
            with self.subTest(latest=latest):
                env=self.structured_transcript_env(earlier,latest)
                # Even valid JSON in the prose result cannot supersede the last tool call.
                result=self.run_provider('--schema',str(schema),FINAL=json.dumps(earlier),code=22,**env)
                self.assertEqual(result.stdout,'')
                _,metadata=self.evidence()
                self.assertEqual(metadata['outcome'],'invalid-result')

    def test_claude_without_a_transcript_or_structured_call_still_returns_22(self):
        schema=ROOT/'templates/scripts/bureau-implement.schema.json'
        env=self.structured_transcript_env()
        for transcript_env in ({},env):
            with self.subTest(transcript=bool(transcript_env)):
                result=self.run_provider('--schema',str(schema),FINAL='All work is already finished.',code=22,**transcript_env)
                self.assertEqual(result.stdout,'')
                self.assertIn('result type must be object',result.stderr)
                _,metadata=self.evidence()
                self.assertEqual(metadata['transcript_found'],bool(transcript_env))

    def test_claude_structured_envelope_does_not_read_the_transcript(self):
        schema=ROOT/'templates/scripts/bureau-implement.schema.json'
        value=self.complete_implement_result()
        env=self.structured_transcript_env(value)
        patch='''original_open=p.Path.open
def refuse_transcript_read(path,mode='r',*args,**kwargs):
    if path.suffix=='.jsonl' and 'r' in mode: raise AssertionError('the envelope must not read its transcript')
    return original_open(path,mode,*args,**kwargs)
p.Path.open=refuse_transcript_read
'''
        # A dict in the envelope always takes precedence, even when it fails validation.
        for envelope_value,code in ((value,0),({'status':'COMPLETE'},22)):
            with self.subTest(envelope_value=envelope_value):
                result=self.run_wrapped_provider(patch,'--schema',str(schema),code=code,
                                                 RAW=json.dumps({'structured_output':envelope_value}),**env)
                if code==0:
                    self.assertEqual(json.loads(result.stdout),value)
                    _,metadata=self.evidence()
                    self.assertNotIn('structured_source',metadata)

    def test_claude_without_a_schema_keeps_the_prose_result(self):
        env=self.structured_transcript_env(self.complete_implement_result())
        result=self.run_provider(FINAL='All work is already finished.',**env)
        self.assertEqual(result.stdout.strip(),'All work is already finished.')
        _,metadata=self.evidence()
        self.assertNotIn('structured_source',metadata)

    def test_schema_validates_actual_final_and_rejects_invalid(self):
        schema=ROOT/'templates/scripts/bureau-qa.schema.json'
        value={'status':'GREEN','tests_added':0,'tests_failing':0,'coverage_notes':'ok'}
        result=self.run_provider('--schema',str(schema),FINAL=json.dumps(value))
        self.assertEqual(json.loads(result.stdout),value)
        for observations in ([], ['The runner cap required splitting a test pass.']):
            enriched = {**value, 'insights': observations}
            result = self.run_provider('--stage', 'qa', '--schema', str(schema), FINAL=json.dumps(enriched), BUREAU_CURRENT_ISSUE='TEAM-12')
            self.assertEqual(json.loads(result.stdout), enriched)
            argv = json.loads((self.root/'argv.json').read_text())
            strict = json.loads(Path(argv[argv.index('--output-schema')+1]).read_text())
            self.assertIn('insights', strict['required'])
        # A Codex optional null is a valid wire omission; other malformed
        # observations still warn and drop without failing the stage.
        result = self.run_provider('--schema', str(schema), FINAL=json.dumps({**value, 'insights':None}))
        self.assertEqual(json.loads(result.stdout), value)
        for malformed in (True, 'wrong', {}, [42], ['x'*281], ['x']*4, ['line\nbreak']):
            result = self.run_provider('--schema', str(schema), FINAL=json.dumps({**value, 'insights':malformed}))
            self.assertEqual(json.loads(result.stdout), value)
            self.assertIn('malformed optional insights dropped', result.stderr)
        rows = [json.loads(line) for line in (self.root/'.git/bureau/evidence/v1/insights.jsonl').read_text().splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['issue'], 'TEAM-12')
        for bad in ('not json','{"status":"GREEN"}',json.dumps({**value,'status':'APPROVE'})):
            result=self.run_provider('--schema',str(schema),FINAL=bad,code=22)
            self.assertEqual(result.stdout,'')

    def test_insights_content_filter_preserves_provider_success(self):
        schema = ROOT/'templates/scripts/bureau-qa.schema.json'
        value = dict(status='GREEN', tests_added=0, tests_failing=0, coverage_notes='ok')
        safe = 'The runner cap required splitting a test pass.'
        canaries = (
            'LINEAR_API_KEY=private-canary', 'ghp_private-canary', '/Users/private-canary/project', '[INFO] private-canary output',
            '"linear_api_key" = "x"', "'password': 'x'", '"password":"x"', "'password' = 'x'",
            '{"linear_api_key": "x"}', 'Config used "session-cookie" : "x"',
            'abcdefgh password=x',
            'aBcD1234eFgH5678 iJkL9012mNoP3456',
            '"aBcD1234" "eFgH5678" "iJkL9012" "mNoP3456"',
            "'aBcD1234eFgH5678' 'iJkL9012mNoP3456'",
            'abcdefghijklmnop qrstuvwxyzabcdef', '"ABCDEFGHIJKLMNOP" "QRSTUVWXYZABCDEF"',
            '"INFO: CANARY_OUTPUT"', 'Tool returned INFO: CANARY_OUTPUT',
            'Tool returned WARN CANARY_OUTPUT', 'Tool returned ERROR: CANARY_OUTPUT',
            'Tool returned DEBUG CANARY_OUTPUT', 'Tool returned TRACE: CANARY_OUTPUT',
            'Tool returned WARNING: CANARY_OUTPUT', 'Tool returned FATAL CANARY_OUTPUT',
            'Tool returned Traceback (most recent call last)', 'Tool returned stderr CANARY_OUTPUT',
            'Tool returned exit code 1', 'File "worker.py", line 7, in collect',
            'Tool returned File "worker.py", line 7, in collect',
            'at collect (src/worker.js:12:4)', 'at src/worker.js:12:4',
            '$ echo CANARY_OUTPUT', '> echo CANARY_OUTPUT', '  $ echo CANARY_OUTPUT',
        )
        for runner in ('codex', 'claude'):
            for canary in canaries:
                with self.subTest(runner=runner, canary=canary):
                    result = self.run_provider('--stage', 'qa', '--schema', str(schema), BUREAU_RUNNER_QA=runner,
                                               FINAL=json.dumps({**value, 'insights':[canary, safe]}))
                    self.assertEqual(json.loads(result.stdout), {**value, 'insights':[safe]})
                    self.assertIn('unsafe optional observations dropped', result.stderr)
                    self.assertNotIn(canary, result.stderr)
        rows = [json.loads(line) for line in (self.root/'.git/bureau/evidence/v1/insights.jsonl').read_text().splitlines()]
        self.assertEqual(len(rows), 2 * len(canaries))
        self.assertEqual({r['observation'] for r in rows}, {safe})
        receipts = list((self.root/'.git/bureau/evidence/v1/runs').glob('*/receipts/*.json'))
        self.assertEqual(len(receipts), 2 * len(canaries))
        for receipt in receipts:
            self.assertEqual(json.loads(receipt.read_text())['normalized_exit'], 0)

    def test_insights_preserve_prose_skip_and_all_strict_stage_contracts(self):
        for text in ('SKIP', 'Review prose only.'):
            self.assertEqual(self.run_provider(FINAL=text).stdout.strip(), text)
        path = self.root/'.git/bureau/evidence/v1/insights.jsonl'
        self.assertFalse(path.exists())
        goal = {'status':'COMPLETE','insights':['The runner cap required a second goal turn.']}
        self.run_provider(FINAL='Goal complete.\n```json\n'+json.dumps(goal)+'\n```', BUREAU_CURRENT_ISSUE='TEAM-12')
        self.assertEqual(json.loads(path.read_text())['observation'], goal['insights'][0])
        for stage, name, value in (
                ('implement', 'implement', {**self.complete_implement_result(), 'insights':[]}),
                ('qa', 'qa', dict(status='GREEN',tests_added=0,tests_failing=0,coverage_notes='',insights=[])),
                ('code_review', 'review', dict(verdict='APPROVE',bugs=0,security_issues=0,missing_acceptance=[],fixes_needed=[],summary='',comment='',findings=[],insights=[]))):
            schema = ROOT/f'templates/scripts/bureau-{name}.schema.json'
            for runner in ('codex', 'claude'):
                self.config.write_text(json.dumps({'agents':{'runner':runner}}))
                result = self.run_provider('--stage',stage,'--schema',str(schema),FINAL=json.dumps(value))
                self.assertEqual(json.loads(result.stdout), value)
                argv=json.loads((self.root/'argv.json').read_text())
                strict=json.loads(argv[argv.index('--json-schema')+1]) if runner=='claude' else json.loads(Path(argv[argv.index('--output-schema')+1]).read_text())
                self.assertIn('insights',strict['required'])

    def test_auth_provider_errors_environment_and_empty_output(self):
        self.run_provider(AUTH_FAIL='1',code=16)
        for message,code in [('quota exceeded',23),('Permission denied by sandbox',24),('backend failed',22),('Not logged in',16)]:
            with self.subTest(message=message): self.run_provider(FAIL=message,code=code)
        self.run_provider(EMPTY='1',code=22)

    def test_timeout_and_cancellation_kill_process_group(self):
        self.env.pop('TMPDIR',None)
        self.run_provider(SLEEP='10',BUREAU_STAGE_TIMEOUT='0.1',code=124)
        self.recorded_tmpdir()
        (self.root/'ready').unlink()
        proc=subprocess.Popen(self.command(),env={**self.env,'SLEEP':'10'},stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            deadline=time.monotonic()+4
            while not (self.root/'ready').exists() and time.monotonic()<deadline: time.sleep(.02)
            self.assertTrue((self.root/'ready').exists(),'fake provider did not start')
            proc.terminate(); stdout,stderr=proc.communicate(timeout=8)
            self.assertEqual(proc.returncode,130,stderr.decode()); self.assertEqual(stdout,b'')
            self.recorded_tmpdir()
        finally:
            if proc.poll() is None: proc.kill()
            proc.communicate()

    def test_hangup_stops_the_call_like_sigterm(self):
        # A hang-up reaches the adapter when SIGHUP goes to a stage's process group (the
        # runtime itself forwards one as SIGTERM). It ends the call as cancelled, 130, and the
        # agent's process group gets SIGTERM, not SIGHUP, which it may ignore (v3.2.0, O1).
        # Under nohup (SIGHUP ignored when the adapter starts) the call goes on, as in v3.1.
        for nohup in (False,True):
            with self.subTest(nohup=nohup):
                for name in ('ready','signals'): (self.root/name).unlink(missing_ok=True)
                disposition=signal.SIG_IGN if nohup else signal.SIG_DFL
                proc=subprocess.Popen(self.command(),env={**self.env,'SLEEP':'10','RECORD_SIGNALS':'1'},
                                      stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                      preexec_fn=lambda: signal.signal(signal.SIGHUP,disposition))
                try:
                    deadline=time.monotonic()+4
                    while not (self.root/'ready').exists() and time.monotonic()<deadline: time.sleep(.02)
                    self.assertTrue((self.root/'ready').exists(),'fake provider did not start')
                    proc.send_signal(signal.SIGHUP)
                    if nohup:
                        time.sleep(1)
                        self.assertIsNone(proc.poll(),'a call started under nohup ended on SIGHUP')
                        self.assertFalse((self.root/'signals').exists(),'the agent got a signal under nohup')
                        proc.terminate()
                    stdout,stderr=proc.communicate(timeout=8)
                    self.assertEqual(proc.returncode,130,stderr.decode()); self.assertEqual(stdout,b'')
                    self.assertIn(b'Bureau provider outcome: cancelled',stderr)
                    self.assertEqual((self.root/'signals').read_text(),'SIGTERM\n')
                finally:
                    if proc.poll() is None: proc.kill()
                    proc.communicate()

    def test_hangup_on_a_closing_terminal_keeps_the_cancelled_outcome(self):
        # The adapter on a terminal that closes (a pane of a killed tmux session): the kernel's
        # SIGHUP stops the call, and the exit code and the evidence still say cancelled,
        # although the terminal is gone for the adapter's last lines (v3.2.0, O1).
        result=subprocess.run([sys.executable,str(ROOT/'tests/lib/hangup.py'),'--ready',str(self.root/'ready'),
                               '--how','close','--wait','15','--',*self.command()],
                              env={**self.env,'SLEEP':'10','RECORD_SIGNALS':'1'},capture_output=True,text=True,timeout=40)
        self.assertEqual(result.stdout.split()[:1],['rc=130'],result.stdout+result.stderr)
        outcomes=[json.loads(path.read_text()).get('outcome') for path in (self.root/'evidence').glob('*/result.json')]
        self.assertEqual(outcomes,['cancelled'])
        self.assertEqual((self.root/'signals').read_text(),'SIGTERM\n')

    def test_timeout_and_cancel_stop_descendant_after_leader_exits(self):
        for mode, code in (('timeout', 124), ('term', 130), ('interrupt', 130), ('runtime-timeout', 124)):
            with self.subTest(mode=mode):
                pid_file=self.root/'descendant.json'; pid_file.unlink(missing_ok=True)
                env={**self.env,'FORK_IGNORE_TERM':'1','SLEEP':'30',
                     'BUREAU_STAGE_TIMEOUT':'1' if mode.endswith('timeout') else '30'}
                command=self.command()
                if mode == 'runtime-timeout':
                    subprocess.run(['git','init','-q',str(self.root)],check=True,env=self.env)
                    git_maintenance.disable(self.root)
                    env['BUREAU_CONFIG']=str(self.config)
                    command=[sys.executable,str(ROOT/'templates/scripts/bureau-runtime.py'),
                             '--repo',str(self.root),'exec','--issue','TEAM-123','--',*command]
                proc=subprocess.Popen(command,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                try:
                    deadline=time.monotonic()+4
                    while not pid_file.exists() and time.monotonic()<deadline: time.sleep(.02)
                    self.assertTrue(pid_file.exists(),'fake provider descendant did not start')
                    descendant=json.loads(pid_file.read_text())
                    if not mode.endswith('timeout'): proc.send_signal(signal.SIGTERM if mode == 'term' else signal.SIGINT)
                    stdout,stderr=proc.communicate(timeout=8)
                    self.assertEqual(proc.returncode,code,stderr.decode())
                    self.assertEqual(stdout,b'')
                    heartbeat=(self.root/'heartbeat').read_text()
                    if mode == 'runtime-timeout':
                        self.assertEqual(json.loads((self.root/'.git/bureau/leases.json').read_text()),{})
                    # A killed orphan can briefly be a zombie on CI. It cannot
                    # write; a live descendant can outlast the released lease.
                    deadline=time.monotonic()+2
                    while True:
                        # Native inspection preserves the zombie/live check in
                        # sandboxes that deny executing ps; inspection errors still fail.
                        status=p.a.ProcessTable().snapshot().get(descendant['pid'])
                        active=status is not None and not status[2]
                        if not active or time.monotonic() >= deadline: break
                        time.sleep(.02)
                    self.assertFalse(active,'provider descendant survived the bounded invocation')
                    time.sleep(.1)
                    self.assertEqual((self.root/'heartbeat').read_text(),heartbeat)
                finally:
                    if pid_file.exists():
                        descendant=json.loads(pid_file.read_text())
                        try:
                            if os.getpgid(descendant['pid']) == descendant['group']:
                                os.killpg(descendant['group'],signal.SIGKILL)
                        except ProcessLookupError: pass
                    if proc.poll() is None: proc.kill()
                    proc.communicate()

    def test_runner_and_model_resolution_is_provider_specific(self):
        config={'version':2,'agents':{'model':'claude-default','implement':{'runner':'codex','model':'codex-stage'},
                          'providers':{'codex':{'model':'codex-default','reasoning_effort':'high'}}}}
        self.assertEqual(p.configuration('implement',config,{})['model'],'codex-stage')
        self.assertEqual(p.configuration('implement',config,{'BUREAU_CODEX_MODEL_IMPLEMENT':'override'})['model'],'override')
        self.assertEqual(p.configuration('qa',config,{'BUREAU_RUNNER_QA':'codex'})['model'],'codex-default')
        self.assertEqual(p.configuration('qa',config,{})['model'],'claude-default')
        self.assertEqual(p.configuration('spec_review',{'agents':{'runner':'codex'}},{})['sandbox'],'workspace-write')
        with self.assertRaises(ValueError): p.configuration('qa',config,{'BUREAU_RUNNER_QA':'typo'})
        with self.assertRaises(ValueError): p.configuration('qa',config,{'BUREAU_SANDBOX_QA':'danger-full-access'})

    def test_legacy_codex_model_selection_reaches_the_actual_cli(self):
        # Existing repos used these generic settings for Claude. Switching the
        # runner through any supported route must still select the Codex env
        # default, including after a v2 migration preserving v1 semantics.
        for version in (None, 1, 2):
            for route in ('environment', 'stage', 'default'):
                with self.subTest(version=version, route=route):
                    agents={'model':'claude-default','implement':{'model':'opus'}}
                    config={'agents':agents}
                    if version is not None: config['version']=version
                    if version == 2: agents['model_compatibility']='v1'
                    env={'BUREAU_MODEL_IMPLEMENT':'sonnet', 'BUREAU_CODEX_MODEL_DEFAULT':'codex-old-default'}
                    if route == 'environment': env['BUREAU_RUNNER_IMPLEMENT']='codex'
                    elif route == 'stage': agents['implement']['runner']='codex'
                    else: agents['runner']='codex'
                    self.config.write_text(json.dumps(config))
                    self.run_provider(**env)
                    argv=json.loads((self.root/'argv.json').read_text())
                    self.assertEqual(argv[argv.index('--model')+1],'codex-old-default')

        # Without an explicit Codex setting, keep the CLI's own default.
        self.config.write_text(json.dumps({'agents':{'runner':'codex','model':'opus','implement':{'model':'sonnet'}}}))
        self.run_provider(BUREAU_MODEL_IMPLEMENT='haiku')
        self.assertNotIn('--model',json.loads((self.root/'argv.json').read_text()))
        self.run_provider(BUREAU_CODEX_MODEL_IMPLEMENT='codex-stage',BUREAU_CODEX_MODEL_DEFAULT='codex-default')
        argv=json.loads((self.root/'argv.json').read_text())
        self.assertEqual(argv[argv.index('--model')+1],'codex-stage')

    def test_v2_model_ownership_and_compatibility_validation(self):
        self.config.write_text(json.dumps({'version':2,'agents':{'runner':'codex','implement':{'model':'codex-v2'}}}))
        self.run_provider(BUREAU_CODEX_MODEL_DEFAULT='lower-priority')
        argv=json.loads((self.root/'argv.json').read_text())
        self.assertEqual(argv[argv.index('--model')+1],'codex-v2')
        self.config.write_text(json.dumps({'agents':{'runner':'codex','model_compatibility':'v2','model':'codex-opt-in'}}))
        self.run_provider()
        argv=json.loads((self.root/'argv.json').read_text())
        self.assertEqual(argv[argv.index('--model')+1],'codex-opt-in')
        for value in ('v3', None, False, {}):
            self.config.write_text(json.dumps({'agents':{'model_compatibility':value}}))
            self.run_provider(code=22)

    def test_headroom_passes_separator_to_the_real_adapter(self):
        self.config.write_text('{"agents":{"runner":"claude","headroom_wrap":true}}')
        wrapper=self.bin/'headroom'
        wrapper.write_text('#!/bin/sh\n[ "$1" = wrap ] && [ "$2" = claude ] && [ "$3" = -- ] || exit 99\nshift 3\nexec claude "$@"\n')
        wrapper.chmod(0o755)
        self.run_provider()

    def test_claude_disallows_deferred_turns_except_for_the_tool_free_summary(self):
        wrapper=self.bin/'headroom'
        wrapper.write_text('#!/bin/sh\n[ "$1" = wrap ] && [ "$2" = claude ] && [ "$3" = -- ] || exit 99\nshift 3\nexec claude "$@"\n')
        wrapper.chmod(0o755)
        system=self.root/'system.txt'; system.write_text('Fixture system context')
        for wrapped in (False,True):
            for stage in ('implement','upstream_summary'):
                with self.subTest(wrapped=wrapped,stage=stage):
                    self.config.write_text(json.dumps({'agents':{'runner':'claude','headroom_wrap':wrapped,
                        'providers':{'claude':{'model':'claude-fixture','reasoning_effort':'high'}}}}))
                    self.run_provider('--stage',stage,'--system-file',str(system))
                    argv=json.loads((self.root/'argv.json').read_text())
                    evidence,metadata=self.evidence()
                    tools=['--tools',''] if stage=='upstream_summary' else [
                        '--dangerously-skip-permissions','--disallowedTools',
                        'ScheduleWakeup,CronCreate,CronDelete,RemoteTrigger,Monitor']
                    self.assertEqual(argv,['-p','--output-format','json','--session-id',metadata['session_id'],
                        *tools,'--append-system-prompt-file',str(evidence/'system.txt'),
                        '--effort','high','--model','claude-fixture'])

    def test_shadow_and_ordinary_reviewers_disable_automatic_memory(self):
        wrapper = self.bin/'headroom'
        wrapper.write_text('#!/bin/sh\nshift 3\nexec claude "$@"\n'); wrapper.chmod(0o755)
        for wrapped, policy in ((False, 'default'), (True, 'clean')):
            self.config.write_text(json.dumps({'agents':{'runner':'claude', 'headroom_wrap':wrapped},
                                              'repo':{'untrusted_env':policy}}))
            with self.subTest(wrapped=wrapped, policy=policy):
                self.run_provider('--stage', 'code_review', '--phase', 'finding_verifier',
                                  CLAUDE_CODE_DISABLE_AUTO_MEMORY='0', CLAUDE_FAKE_ROOT=str(self.root))
                argv = json.loads((self.root/'argv.json').read_text())
                self.assertEqual(argv[argv.index('--setting-sources')+1], 'user')
                self.assertEqual(argv[argv.index('--tools')+1], '')
                child_env = json.loads((self.root/'claude-env.json').read_text())
                self.assertEqual(child_env.get('CLAUDE_CODE_DISABLE_AUTO_MEMORY'), '1', 'auto-memory guard missing')
                # Ordinary reviewers also disable automatic memory.
                self.run_provider('--stage', 'code_review', '--phase', 'correctness',
                                  CLAUDE_CODE_DISABLE_AUTO_MEMORY='0', CLAUDE_FAKE_ROOT=str(self.root))
                argv = json.loads((self.root/'argv.json').read_text())
                self.assertEqual(argv[argv.index('--setting-sources')+1], 'user')
                child_env = json.loads((self.root/'claude-env.json').read_text())
                self.assertEqual(child_env.get('CLAUDE_CODE_DISABLE_AUTO_MEMORY'), '1', 'auto-memory guard missing')

    def test_claude_advisor_is_disabled_by_default_for_every_stage(self):
        self.env.pop('CLAUDE_CODE_DISABLE_ADVISOR_TOOL', None)
        self.config.write_text('{"agents":{"runner":"claude"}}')
        for stage, phase in (('spec', None), ('spec_review', None), ('ux', None), ('copy', None),
                             ('implement', None), ('qa', None), ('code_review', 'correctness'),
                             ('code_review', 'finding_verifier'), ('merge', None), ('rebase', None),
                             ('research', None), ('conflict_resolver', None), ('upstream_summary', None)):
            with self.subTest(stage=stage, phase=phase):
                extra = ['--phase', phase] if phase else []
                self.run_provider('--stage', stage, *extra)
                child = json.loads((self.root/'claude-env.json').read_text())
                self.assertEqual(child.get('CLAUDE_CODE_DISABLE_ADVISOR_TOOL'), '1', 'advisor guard missing')

    def test_claude_advisor_off_overrides_parent_after_filtering_and_headroom(self):
        wrapper = self.bin/'headroom'
        wrapper.write_text('#!/bin/sh\nshift 3\nexec claude "$@"\n'); wrapper.chmod(0o755)
        for policy, wrapped, inherited in (('default', False, '0'), ('default', True, ''),
                                           ('clean', False, '0'), ('clean', True, 'false')):
            with self.subTest(policy=policy, wrapped=wrapped, inherited=inherited):
                self.config.write_text(json.dumps({'agents':{'runner':'claude', 'headroom_wrap':wrapped,
                    'implement':{'advisor_enabled':False}}, 'repo':{'untrusted_env':policy}}))
                self.run_provider(CLAUDE_CODE_DISABLE_ADVISOR_TOOL=inherited, CLAUDE_FAKE_ROOT=str(self.root))
                for capture in ('claude-env.json', 'claude-auth-env.json'):
                    child = json.loads((self.root/capture).read_text())
                    self.assertEqual(child.get('CLAUDE_CODE_DISABLE_ADVISOR_TOOL'), '1', 'advisor guard missing')

    def test_claude_advisor_enabled_only_for_the_configured_stage(self):
        wrapper = self.bin/'headroom'
        wrapper.write_text('#!/bin/sh\nshift 3\nexec claude "$@"\n'); wrapper.chmod(0o755)
        for policy, wrapped in (('default', False), ('clean', True)):
            self.config.write_text(json.dumps({'agents':{'runner':'claude', 'headroom_wrap':wrapped,
                'implement':{'advisor_enabled':True}}, 'repo':{'untrusted_env':policy}}))
            for stage in ('implement', 'research'):
                with self.subTest(policy=policy, wrapped=wrapped, stage=stage):
                    self.run_provider('--stage', stage, CLAUDE_CODE_DISABLE_ADVISOR_TOOL='1',
                                      CLAUDE_FAKE_ROOT=str(self.root))
                    for capture in ('claude-env.json', 'claude-auth-env.json'):
                        child = json.loads((self.root/capture).read_text())
                        if stage == 'implement':
                            self.assertFalse('CLAUDE_CODE_DISABLE_ADVISOR_TOOL' in child, 'enabled stage retained advisor disable variable')
                        else: self.assertEqual(child.get('CLAUDE_CODE_DISABLE_ADVISOR_TOOL'), '1')

    def test_claude_advisor_checkout_and_pr_head_cannot_enable_it(self):
        origin = self.root/'origin.git'
        checkout = self.root/'checkout'
        subprocess.run(['git', 'clone', '-q', '--bare', str(self.root), str(origin)], check=True, env=self.env)
        git_maintenance.disable(origin)
        subprocess.run(['git', 'clone', '-q', *git_maintenance.CLONE_CONFIG, str(origin), str(checkout)], check=True, env=self.env)
        self.repo = checkout
        self.config.write_text(json.dumps({'agents':{'runner':'claude', 'implement':{'model':'trusted-model'}}}))
        proposed = checkout/'.bureau.json'
        for source in ('pr-head', 'checkout'):
            with self.subTest(source=source):
                config = {'agents':{'runner':'claude',
                    'implement':{'model':'proposed-model', 'advisor_enabled':source == 'pr-head'}}}
                proposed.write_text(json.dumps(config))
                subprocess.run(['git', '-C', str(checkout), 'add', '.bureau.json'], check=True, env=self.env)
                subprocess.run(['git', '-C', str(checkout), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                                'commit', '-qm', 'test: proposed configuration'], check=True, env=self.env)
                if source == 'checkout':
                    config['agents']['implement']['advisor_enabled'] = True
                    proposed.write_text(json.dumps(config))
                self.run_provider(BUREAU_CONFIG=str(proposed), CLAUDE_CODE_DISABLE_ADVISOR_TOOL='0')
                child = json.loads((self.root/'claude-env.json').read_text())
                self.assertEqual(child.get('CLAUDE_CODE_DISABLE_ADVISOR_TOOL'), '1', 'advisor guard missing')
                argv = json.loads((self.root/'argv.json').read_text())
                self.assertEqual(argv[argv.index('--model')+1], 'trusted-model')

    def test_claude_advisor_invalid_values_are_configuration_errors(self):
        for value in (None, 'true', 'false', '', 0, 1, [], {}):
            with self.subTest(value=value):
                self.config.write_text(json.dumps({'agents':{'runner':'claude', 'implement':{'advisor_enabled':value}}}))
                result = self.run_provider(code=22)
                self.assertEqual(result.stdout, '')
                self.assertIn('Bureau provider: agents.implement.advisor_enabled must be a boolean', result.stderr)
                self.assertFalse((self.root/'claude-auth-env.json').exists(), 'invalid config reached authentication')
                self.assertFalse((self.root/'argv.json').exists(), 'invalid config launched a stage')

    def test_codex_advisor_environment_is_unchanged(self):
        for configured in (False, True, 'invalid'):
            for inherited in (None, '0', '1'):
                with self.subTest(configured=configured, inherited=inherited):
                    self.config.write_text(json.dumps({'agents':{'runner':'codex', 'implement':{'advisor_enabled':configured}}}))
                    self.env.pop('CLAUDE_CODE_DISABLE_ADVISOR_TOOL', None)
                    env = {} if inherited is None else {'CLAUDE_CODE_DISABLE_ADVISOR_TOOL':inherited}
                    self.run_provider(**env)
                    child = json.loads((self.root/'codex-env.json').read_text())
                    if inherited is None:
                        self.assertFalse('CLAUDE_CODE_DISABLE_ADVISOR_TOOL' in child, 'Codex gained advisor disable variable')
                    else: self.assertEqual(child.get('CLAUDE_CODE_DISABLE_ADVISOR_TOOL'), inherited)

    def claude_argv(self,config,**env):
        self.config.write_text(json.dumps(config))
        (self.root/'argv.json').unlink(missing_ok=True)
        self.run_provider(**env)
        return json.loads((self.root/'argv.json').read_text())

    def test_claude_gets_the_resolved_effort(self):
        # Stage, provider and environment, in configuration()'s precedence.
        stage={'agents':{'runner':'claude','implement':{'reasoning_effort':'xhigh'},
                         'providers':{'claude':{'reasoning_effort':'low'}}}}
        provider={'agents':{'runner':'claude','providers':{'claude':{'reasoning_effort':'medium'}}}}
        for config,env,effort in ((stage,{},'xhigh'),(provider,{},'medium'),
                                  (stage,{'BUREAU_REASONING_IMPLEMENT':'max'},'max'),
                                  (provider,{'BUREAU_REASONING_IMPLEMENT':'high'},'high')):
            with self.subTest(config=config,env=env):
                argv=self.claude_argv(config,**env)
                self.assertEqual(argv.count('--effort'),1)
                self.assertEqual(argv[argv.index('--effort')+1],effort)
                self.assertEqual(argv[0],'-p')
                self.assertEqual(p.configuration('implement',config,env)['reasoning'],effort)

    def test_claude_without_effort_runs_as_before(self):
        argv=self.claude_argv({'agents':{'runner':'claude'}})
        self.assertNotIn('--effort',argv)
        # A setting for Codex does not reach Claude.
        argv=self.claude_argv({'agents':{'runner':'claude','providers':{'codex':{'reasoning_effort':'minimal'}}}})
        self.assertNotIn('--effort',argv)
        # Negative control: the same fixture records the flag once it is configured.
        argv=self.claude_argv({'agents':{'runner':'claude','implement':{'reasoning_effort':'low'}}})
        self.assertEqual(argv[argv.index('--effort')+1],'low')

    def test_claude_effort_survives_the_headroom_wrap(self):
        wrapper=self.bin/'headroom'
        wrapper.write_text('#!/bin/sh\n[ "$1" = wrap ] && [ "$2" = claude ] && [ "$3" = -- ] || exit 99\nshift 3\nexec claude "$@"\n')
        wrapper.chmod(0o755)
        plain=self.claude_argv({'agents':{'runner':'claude','implement':{'reasoning_effort':'high'}}})
        wrapped=self.claude_argv({'agents':{'runner':'claude','headroom_wrap':True,'implement':{'reasoning_effort':'high'}}})
        self.assertEqual(wrapped[wrapped.index('--effort')+1],'high')
        # Same argv order with and without the wrap (the session id differs per call).
        strip=lambda argv:[arg for i,arg in enumerate(argv) if not (i and argv[i-1]=='--session-id')]
        self.assertEqual(strip(wrapped),strip(plain))

    def test_claude_rejects_an_effort_only_codex_knows(self):
        (self.bin/'claude').write_text('#!/bin/sh\necho unexpected Claude >&2\nexit 99\n')
        for effort in ('none','minimal','ultra'):
            for config,env in (({'agents':{'runner':'claude','implement':{'reasoning_effort':effort}}},{}),
                               ({'agents':{'runner':'claude','providers':{'claude':{'reasoning_effort':effort}}}},{}),
                               ({'agents':{'runner':'claude'}},{'BUREAU_REASONING_IMPLEMENT':effort})):
                with self.subTest(effort=effort,config=config,env=env):
                    with self.assertRaisesRegex(ValueError,'low, medium, high, xhigh, max'):
                        p.configuration('implement',config,env)
                    self.config.write_text(json.dumps(config))
                    result=self.run_provider(code=22,**env)
                    self.assertIn('reasoning_effort for runner claude must be one of low, medium, high, xhigh, max',result.stderr)
                    self.assertNotIn('unexpected Claude',result.stderr)
                    self.assertFalse((self.root/'argv.json').exists())
                    self.assertFalse((self.root/'evidence').exists())

    def test_codex_effort_is_unchanged(self):
        def effort_settings():
            argv=json.loads((self.root/'argv.json').read_text())
            self.assertNotIn('--effort',argv)
            return [value for flag,value in zip(argv,argv[1:])
                    if flag=='-c' and value.partition('=')[0]=='model_reasoning_effort']

        for effort in ('none','minimal','low','medium','high','xhigh','max','ultra'):
            with self.subTest(effort=effort):
                self.config.write_text(json.dumps({'agents':{'runner':'codex','implement':{'reasoning_effort':effort}}}))
                self.run_provider()
                self.assertEqual(effort_settings(),['model_reasoning_effort='+json.dumps(effort)])
        self.config.write_text(json.dumps({'agents':{'runner':'codex'}}))
        self.run_provider()
        self.assertEqual(effort_settings(),[])
        with self.assertRaises(ValueError): p.configuration('implement',{'agents':{'runner':'codex'}},{'BUREAU_REASONING_IMPLEMENT':'extreme'})

    def test_describe_reports_the_effort_for_both_runners(self):
        for runner,effort in (('claude','xhigh'),('codex','minimal')):
            with self.subTest(runner=runner):
                self.config.write_text(json.dumps({'agents':{'runner':runner,'implement':{'reasoning_effort':effort}}}))
                result=self.run_provider('--describe')
                described=json.loads(result.stdout)
                self.assertEqual((described['runner'],described['reasoning']),(runner,effort))

    def test_codex_only_does_not_invoke_claude_auth(self):
        (self.bin/'claude').write_text('#!/bin/sh\necho unexpected Claude >&2\nexit 99\n')
        self.run_provider()

    # ── A Claude configuration directory per installation ─────────────────
    def recorded_env(self,name):
        return json.loads((self.root/name).read_text())

    def child_without_boundary(self, child):
        evidence, _ = self.evidence()
        return without_boundary(self, child, evidence/'git-boundary', self.env['PATH'])

    def claude_envs(self,config,script=SCRIPT,**env):
        # The environment of the claude child and of its login check, for one call.
        self.config.write_text(json.dumps(config))
        for name in ('claude-env.json','claude-auth-env.json'): (self.root/name).unlink(missing_ok=True)
        result=subprocess.run([sys.executable,str(script),*self.command()[2:]],capture_output=True,text=True,
                              env={**self.env,**env},timeout=12)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        return self.child_without_boundary(self.recorded_env('claude-env.json')),self.recorded_env('claude-auth-env.json')

    def profile(self,name):
        path=self.root/'profiles'/name; path.mkdir(parents=True,exist_ok=True)
        return path

    def test_claude_config_dir_reaches_the_child_and_the_login_check(self):
        lean,other=self.profile('lean'),self.profile('other')
        keyed={'agents':{'runner':'claude','providers':{'claude':{'config_dir':str(lean)}}}}
        home=self.root/'home'; tilde=home/'profiles'/'tilde lean'; tilde.mkdir(parents=True)
        for config,env,expected in ((keyed,{},lean),
                                    # The environment override wins over the key.
                                    (keyed,{'BUREAU_CLAUDE_CONFIG_DIR':str(other)},other),
                                    ({'agents':{'runner':'claude'}},{'BUREAU_CLAUDE_CONFIG_DIR':str(other)},other),
                                    # A leading ~/ is the home directory.
                                    ({'agents':{'runner':'claude','providers':{'claude':{'config_dir':'~/profiles/tilde lean'}}}},{'HOME':str(home)},tilde),
                                    ({'agents':{'runner':'claude'}},{'HOME':str(home),'BUREAU_CLAUDE_CONFIG_DIR':'~/profiles/tilde lean'},tilde)):
            with self.subTest(config=config,env=env):
                child,login=self.claude_envs(config,**env)
                self.assertEqual(child['CLAUDE_CONFIG_DIR'],str(expected))
                self.assertEqual(login['CLAUDE_CONFIG_DIR'],str(expected))
                # Profile selection and the mandatory environment guards are child-only.
                self.assertEqual({k:v for k,v in child.items() if k!='CLAUDE_CONFIG_DIR'},
                                 {**{k:v for k,v in p.untrusted_env({**self.env,**env},'default','claude').items() if k!='CLAUDE_CONFIG_DIR'},
                                  'CLAUDE_CODE_DISABLE_AUTO_MEMORY':'1', 'CLAUDE_CODE_DISABLE_ADVISOR_TOOL':'1',
                                  'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC':'1'})
                self.assertEqual(p.configuration('implement',config,{**self.env,**env})['config_dir'],str(expected))
                # Claude writes its transcript under that directory, and result.json names it there.
                _,metadata=self.evidence()
                self.assertTrue(metadata['transcript'].startswith(str(expected/'projects')+os.sep),metadata['transcript'])

    def test_claude_config_dir_also_reaches_a_clean_environment_and_the_headroom_wrap(self):
        lean=self.profile('lean')
        wrapper=self.bin/'headroom'
        wrapper.write_text('#!/bin/sh\n[ "$1" = wrap ] && [ "$2" = claude ] && [ "$3" = -- ] || exit 99\nshift 3\nexec claude "$@"\n')
        wrapper.chmod(0o755)
        for config in ({'agents':{'runner':'claude','providers':{'claude':{'config_dir':str(lean)}}},'repo':{'untrusted_env':'clean'}},
                       {'agents':{'runner':'claude','headroom_wrap':True,'providers':{'claude':{'config_dir':str(lean)}}}}):
            with self.subTest(config=config):
                child,login=self.claude_envs(config,CLAUDE_FAKE_ROOT=str(self.root))
                self.assertEqual((child['CLAUDE_CONFIG_DIR'],login['CLAUDE_CONFIG_DIR']),(str(lean),str(lean)))
                if 'repo' in config: self.assertNotIn('FAKE_ROOT',child)

    def without_config_dir(self):
        # Remove profile selection while retaining the mandatory memory guard.
        source=SCRIPT.read_text()
        changed="        result['CLAUDE_CONFIG_DIR'] = options['config_dir']\n"
        self.assertEqual(source.count(changed),1,'the control no longer matches the adapter')
        control=self.root/'control'/'bureau-provider.py'; control.parent.mkdir(exist_ok=True)
        copy_provider_support(SCRIPT.parent, control.parent)
        control.write_text(source.replace(changed,'        pass\n'))
        return control

    def test_claude_config_dir_control_persists_successful_stage_outcome(self):
        self.claude_envs({'agents':{'runner':'claude'}},script=self.without_config_dir())
        records=self.root/'.git/bureau/evidence/v1/stage-outcomes.jsonl'
        self.assertTrue(records.is_file(),'successful control stage outcome missing')
        rows=[json.loads(line) for line in records.read_text().splitlines()]
        self.assertEqual(len(rows),1)
        self.assertEqual(tuple(rows[0][key] for key in ('record_type','stage','phase','normalized_exit','cause_class')),
                         ('stage_outcome','implement','implement',0,'other'))
        receipt,=self.receipts()
        for key in ('run_id','stage_attempt_id'):
            self.assertEqual(rows[0][key],receipt[key])

    def test_claude_without_a_config_dir_gets_the_environment_it_got_before(self):
        control=self.without_config_dir()
        config={'agents':{'runner':'claude','providers':{'claude':{'model':'claude-test'}}}}
        child,login=self.claude_envs(config)
        before_child,before_login=self.claude_envs(config,script=control)
        self.assertEqual(child,before_child); self.assertEqual(login,before_login)
        # The inherited CLAUDE_CONFIG_DIR stays; without one, none is added.
        self.assertEqual(child['CLAUDE_CONFIG_DIR'],self.env['CLAUDE_CONFIG_DIR'])
        self.env.pop('CLAUDE_CONFIG_DIR')
        child,login=self.claude_envs(config)
        self.assertNotIn('CLAUDE_CONFIG_DIR',child); self.assertNotIn('CLAUDE_CONFIG_DIR',login)
        self.assertEqual(child,{**p.untrusted_env({**self.env,'FAKE_ROOT':self.env['FAKE_ROOT']},'default','claude'),
                                'CLAUDE_CODE_DISABLE_AUTO_MEMORY':'1', 'CLAUDE_CODE_DISABLE_ADVISOR_TOOL':'1',
                                'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC':'1'})
        # An empty override is no override, as for the other BUREAU_ overrides.
        child,_=self.claude_envs(config,BUREAU_CLAUDE_CONFIG_DIR='')
        self.assertNotIn('CLAUDE_CONFIG_DIR',child)
        self.assertIsNone(p.configuration('implement',config,{})['config_dir'])

    def test_negative_control_the_env_assertion_fails_without_the_change(self):
        from mutation_checks import caught_mutation, restored_files
        lean=self.profile('lean')
        config={'agents':{'runner':'claude','providers':{'claude':{'config_dir':str(lean)}}}}
        script=self.without_config_dir()
        with restored_files({script: SCRIPT.read_bytes()}):
            child,login=self.claude_envs(config,script=script)
            self.assertEqual((child['CLAUDE_CONFIG_DIR'],login['CLAUDE_CONFIG_DIR']),(str(lean),str(lean)))
        with caught_mutation():
            child,login=self.claude_envs(config,script=script)
            self.assertEqual((child['CLAUDE_CONFIG_DIR'],login['CLAUDE_CONFIG_DIR']),(str(lean),str(lean)))

    def test_invalid_claude_config_dir_is_a_configuration_error_before_any_call(self):
        (self.bin/'claude').write_text('#!/bin/sh\necho unexpected Claude >&2\ntouch "$FAKE_ROOT/claude-ran"\nexit 99\n')
        afile=self.root/'not a directory'; afile.write_text('')
        home=self.root/'home'; home.mkdir()
        cases=[(value,{}) for value in ('profiles/lean','./lean','~','~other/lean','',str(self.root/'missing'),str(afile),'~/missing',42,True,[],{})]
        cases+=[(None,{'BUREAU_CLAUDE_CONFIG_DIR':value}) for value in ('profiles/lean','~',str(self.root/'missing'),str(afile))]
        # The override is checked even when the key is valid.
        cases.append((str(self.profile('lean')),{'BUREAU_CLAUDE_CONFIG_DIR':'relative'}))
        for value,env in cases:
            with self.subTest(value=value,env=env):
                provider={} if value is None else {'config_dir':value}
                config={'agents':{'runner':'claude','providers':{'claude':provider}}}
                name='BUREAU_CLAUDE_CONFIG_DIR' if env else 'agents.providers.claude.config_dir'
                with self.assertRaisesRegex(ValueError,name): p.configuration('implement',config,{'HOME':str(home),**env})
                self.config.write_text(json.dumps(config))
                for extra in ((),('--check',),('--describe',)):
                    result=self.run_provider(*extra,code=22,HOME=str(home),**env)
                    self.assertIn('Bureau provider: '+name,result.stderr)
                    self.assertNotIn('unexpected Claude',result.stderr)
                self.assertFalse((self.root/'claude-ran').exists())
                self.assertFalse((self.root/'argv.json').exists())
                self.assertFalse((self.root/'evidence').exists())

    def test_codex_is_unaffected_by_the_claude_config_dir(self):
        (self.bin/'claude').write_text('#!/bin/sh\necho unexpected Claude >&2\nexit 99\n')
        lean=self.profile('lean')
        # A TMPDIR of its own, so the per-call Codex temporary directory does not differ between runs.
        tmp=self.root/'tmp'; tmp.mkdir(); self.env['TMPDIR']=str(tmp)
        baseline={'agents':{'runner':'codex'}}
        self.config.write_text(json.dumps(baseline)); self.run_provider()
        before=self.child_without_boundary(self.recorded_env('codex-env.json'))
        for provider,env in (({'config_dir':str(lean)},{}),({'config_dir':'relative'},{}),({'config_dir':42},{}),
                             ({},{'BUREAU_CLAUDE_CONFIG_DIR':str(lean)}),({},{'BUREAU_CLAUDE_CONFIG_DIR':'relative'})):
            with self.subTest(provider=provider,env=env):
                config={'agents':{'runner':'codex','providers':{'claude':provider}}}
                self.config.write_text(json.dumps(config))
                self.run_provider(**env)
                after=self.child_without_boundary(self.recorded_env('codex-env.json'))
                self.assertEqual(after.get('CLAUDE_CONFIG_DIR'),self.env['CLAUDE_CONFIG_DIR'])
                self.assertEqual({k:v for k,v in after.items() if k not in env},{k:v for k,v in before.items() if k not in env})
                self.assertNotIn('config_dir',json.loads(self.run_provider('--describe',**env).stdout))
                self.assertNotIn('config_dir',p.configuration('implement',config,env))

    def test_describe_reports_the_claude_config_dir(self):
        lean,other=self.profile('lean'),self.profile('other')
        self.config.write_text(json.dumps({'agents':{'runner':'claude','providers':{'claude':{'config_dir':str(lean)+'/'}}}}))
        self.assertEqual(json.loads(self.run_provider('--describe').stdout)['config_dir'],str(lean))
        self.assertEqual(json.loads(self.run_provider('--describe',BUREAU_CLAUDE_CONFIG_DIR=str(other)).stdout)['config_dir'],str(other))
        self.config.write_text(json.dumps({'agents':{'runner':'claude'}}))
        self.assertIsNone(json.loads(self.run_provider('--describe').stdout)['config_dir'])


    # ── The provider's own record of a call (v3.2) ─────────────────────────
    def evidence(self):
        runs=sorted((path for path in (self.root/'evidence').iterdir() if path.is_dir()),key=lambda path:path.stat().st_mtime)
        return runs[-1], json.loads((runs[-1]/'result.json').read_text())

    def claude_projects_dir(self,config_dir):
        # Claude Code's rule, written out independently of the adapter: the resolved working
        # directory with every character other than an ASCII letter or digit turned into '-'.
        # The Claude tests work in a directory whose name holds a space, a dot and an underscore.
        if not hasattr(self,'repo'):
            self.repo=self.root/'work tree.v3_2'; self.repo.mkdir()
        slug=''.join(c if c.isascii() and c.isalnum() else '-' for c in os.path.realpath(self.repo))
        self.assertIn('-work-tree-v3-2',slug)
        return Path(config_dir)/'projects'/slug

    def test_claude_gets_a_session_id_and_the_transcript_is_recorded(self):
        self.config.write_text('{"agents":{"runner":"claude"}}')
        folder=self.claude_projects_dir(self.env['CLAUDE_CONFIG_DIR'])
        seen=set()
        for _ in range(2):
            result=self.run_provider(TRANSCRIPT_DIR=str(folder))
            argv=json.loads((self.root/'argv.json').read_text())
            session=argv[argv.index('--session-id')+1]
            self.assertEqual(str(uuid.UUID(session)),session)
            run,metadata=self.evidence()
            self.assertEqual(metadata['session_id'],session)
            self.assertEqual(metadata['transcript'],str(folder/(session+'.jsonl')))
            self.assertTrue(metadata['transcript_found'])
            self.assertIn('Bureau provider transcript: '+metadata['transcript'],result.stderr)
            seen.add(session)
        self.assertEqual(len(seen),2,'every call gets its own session id')

    def test_claude_timeout_keeps_the_transcript_path_although_stdout_is_empty(self):
        self.config.write_text('{"agents":{"runner":"claude"}}')
        folder=self.claude_projects_dir(self.env['CLAUDE_CONFIG_DIR'])
        result=self.run_provider(TRANSCRIPT_DIR=str(folder),SLEEP='10',BUREAU_STAGE_TIMEOUT='0.5',code=124)
        run,metadata=self.evidence()
        self.assertEqual(metadata['outcome'],'timeout')
        self.assertEqual((run/'stdout.log').read_text(),'')
        self.assertTrue(metadata['transcript_found'])
        self.assertEqual(metadata['transcript'],str(folder/(metadata['session_id']+'.jsonl')))
        self.assertTrue(Path(metadata['transcript']).exists())
        self.assertIn('Bureau provider transcript: '+metadata['transcript'],result.stderr)

    def test_claude_transcript_under_home_elsewhere_or_missing(self):
        self.config.write_text('{"agents":{"runner":"claude"}}')
        env={k:v for k,v in self.env.items() if k!='CLAUDE_CONFIG_DIR'}
        home=self.root/'home'
        folder=self.claude_projects_dir(home/'.claude')
        result=subprocess.run(self.command(),capture_output=True,text=True,timeout=12,
                              env={**env,'HOME':str(home),'TRANSCRIPT_DIR':str(folder)})
        self.assertEqual(result.returncode,0,result.stderr)
        _,metadata=self.evidence()
        self.assertEqual(metadata['transcript'],str(folder/(metadata['session_id']+'.jsonl')))
        self.assertTrue(metadata['transcript_found'])
        # Where a Claude version names the project directory differently, the session id finds it.
        other=Path(self.env['CLAUDE_CONFIG_DIR'])/'projects'/'another-name'
        self.run_provider(TRANSCRIPT_DIR=str(other))
        _,metadata=self.evidence()
        self.assertEqual(metadata['transcript'],str(other/(metadata['session_id']+'.jsonl')))
        self.assertTrue(metadata['transcript_found'])
        # Not written at all: the expected path, marked as not found.
        self.run_provider()
        _,metadata=self.evidence()
        expected=self.claude_projects_dir(self.env['CLAUDE_CONFIG_DIR'])/(metadata['session_id']+'.jsonl')
        self.assertEqual(metadata['transcript'],str(expected))
        self.assertFalse(metadata['transcript_found'])

    def test_claude_invalid_result_still_records_the_transcript(self):
        self.config.write_text('{"agents":{"runner":"claude"}}')
        folder=self.claude_projects_dir(self.env['CLAUDE_CONFIG_DIR'])
        self.run_provider(TRANSCRIPT_DIR=str(folder),RAW='no envelope',code=22)
        _,metadata=self.evidence()
        self.assertEqual(metadata['outcome'],'invalid-result')
        self.assertTrue(metadata['transcript_found'])
        self.assertEqual(metadata['transcript'],str(folder/(metadata['session_id']+'.jsonl')))

    def test_codex_thread_id_and_rollout_file_are_recorded_also_on_timeout(self):
        thread='01a0f1b9-222e-7cf0-807b-497141dcd44c'
        day=Path(self.env['CODEX_HOME'])/'sessions'/'2026'/'10'/'01'; day.mkdir(parents=True)
        rollout=day/('rollout-2026-10-01T09-00-00-'+thread+'.jsonl'); rollout.write_text('{}\n')
        result=self.run_provider(THREAD=thread)
        _,metadata=self.evidence()
        self.assertEqual((metadata['session_id'],metadata['transcript'],metadata['transcript_found']),(thread,str(rollout),True))
        self.assertIn('Bureau provider transcript: '+str(rollout),result.stderr)
        self.assertNotIn('--session-id',json.loads((self.root/'argv.json').read_text()))
        self.run_provider(THREAD=thread,SLEEP='10',BUREAU_STAGE_TIMEOUT='0.5',code=124)
        _,metadata=self.evidence()
        self.assertEqual((metadata['outcome'],metadata['session_id'],metadata['transcript']),('timeout',thread,str(rollout)))

    def test_codex_without_a_usable_thread_id_records_none(self):
        for thread in (None,'../../x*','short'):
            with self.subTest(thread=thread):
                env={} if thread is None else {'THREAD':thread}
                self.run_provider(**env)
                _,metadata=self.evidence()
                self.assertIsNone(metadata['session_id']); self.assertIsNone(metadata['transcript'])
                self.assertFalse(metadata['transcript_found'])
                self.assertIn('no thread id',metadata['transcript_note'])
        # A thread id whose rollout file is not there: the id, no path.
        self.run_provider(THREAD='01a0f1b9-0000-7cf0-807b-497141dcd44c')
        _,metadata=self.evidence()
        self.assertEqual((metadata['session_id'],metadata['transcript'],metadata['transcript_found']),
                         ('01a0f1b9-0000-7cf0-807b-497141dcd44c',None,False))

    def help_calls(self):
        path=self.root/'help-calls'
        return len(path.read_text().splitlines()) if path.exists() else 0

    def test_claude_without_session_id_runs_as_before(self):
        # A Claude CLI that does not know --session-id: the call runs as in v3.1.0, without the
        # flag, and the evidence says that no session id was set and why.
        self.config.write_text('{"agents":{"runner":"claude"}}')
        for _ in range(2):
            result=self.run_provider(OLD_CLI='1')
            self.assertEqual(result.stdout.strip(),'final response')
            self.assertNotIn('--session-id',json.loads((self.root/'argv.json').read_text()))
            _,metadata=self.evidence()
            self.assertEqual((metadata['outcome'],metadata['session_id'],metadata['transcript'],metadata['transcript_found']),
                             ('complete',None,None,False))
            self.assertIn('does not take --session-id',metadata['transcript_note'])
            self.assertIn('no session id was set',metadata['transcript_note'])
            self.assertNotIn('Bureau provider transcript',result.stderr)
        self.assertEqual(self.help_calls(),1,'the answer is kept for the unchanged binary')

    def test_session_id_support_is_asked_once_per_binary(self):
        self.config.write_text('{"agents":{"runner":"claude"}}')
        for _ in range(3): self.run_provider(GH_TOKEN='ghp_probe_help_check')
        self.assertEqual(self.help_calls(),1,'one claude --help for three calls')
        self.assertNotIn('GH_TOKEN',json.loads((self.root/'help-env.json').read_text()),'the help check gets the agent environment')
        self.assertIn('--session-id',json.loads((self.root/'argv.json').read_text()))
        # An updated binary (another mtime) is asked again; so is one at another path.
        stat=(self.bin/'claude').stat(); os.utime(self.bin/'claude',ns=(stat.st_atime_ns,stat.st_mtime_ns+10**9))
        self.run_provider()
        self.assertEqual(self.help_calls(),2,'a changed binary is asked again')
        self.run_provider()
        self.assertEqual(self.help_calls(),2)

    def test_failed_help_leaves_the_flag_off_and_is_not_kept(self):
        self.config.write_text('{"agents":{"runner":"claude"}}')
        for expected_calls in (1,2):
            self.run_provider(HELP_FAIL='1')
            self.assertNotIn('--session-id',json.loads((self.root/'argv.json').read_text()))
            _,metadata=self.evidence()
            self.assertIsNone(metadata['session_id'])
            self.assertIn('claude --help failed with exit 2',metadata['transcript_note'])
            self.assertEqual(self.help_calls(),expected_calls)

    def test_claude_project_slug_matches_claude_code(self):
        # Expected values from Claude Code 2.1.286's own functions (k, tx, EQ, copied from its
        # binary and run under node): a space, a dot and an underscore; an emoji (two UTF-16
        # code units) and a non-ASCII letter; two paths over 200 characters (cut, base-36 hash).
        long_ab='/srv/'+'a'*120+'/'+'b'*120
        deep='/srv/\u00dcn\u00efc\u00f6d\u00e9/'+'deep-dir-'*30+'\U0001f680'
        for path,slug in (('/tmp/x y.z_w','-tmp-x-y-z-w'),
                          ('/srv/repo \U0001f680 gr\u00fcn','-srv-repo----gr-n'),
                          (long_ab,'-srv-'+'a'*120+'-'+'b'*74+'-ak6yfc'),
                          (deep,'-srv--n-c-d--'+('deep-dir-'*21)[:187]+'-9adu9o')):
            with self.subTest(path=path[:40]):
                self.assertEqual(p.claude_project_slug(path),slug)
                self.assertLessEqual(len(slug),200+1+7)

    def test_claude_transcript_in_an_emoji_and_a_long_directory(self):
        self.config.write_text('{"agents":{"runner":"claude"}}')
        for name in ('repo \U0001f680 gr\u00fcn','x'*120+'/'+'y'*120):
            with self.subTest(name=name[:20]):
                self.repo=self.root/name; self.repo.mkdir(parents=True)
                slug=p.claude_project_slug(os.path.realpath(self.repo))
                folder=Path(self.env['CLAUDE_CONFIG_DIR'])/'projects'/slug
                self.run_provider(TRANSCRIPT_DIR=str(folder))
                _,metadata=self.evidence()
                self.assertEqual(metadata['transcript'],str(folder/(metadata['session_id']+'.jsonl')))
                self.assertTrue(metadata['transcript_found'])

    # ── A cached answer gone stale behind an unchanged wrapper (v3.2) ──────
    def wrap_claude(self,old):
        # bin/claude is a wrapper that never changes (as a mise or asdf shim is); the CLI it
        # starts, cli/claude, is swapped between a version with --session-id and one without.
        cli=self.root/'cli'; cli.mkdir(exist_ok=True)
        lines=self.fake.split('\n',1)
        (cli/'claude').write_text(lines[0]+'\n'+("import os; os.environ['OLD_CLI']='1'\n" if old else '')+lines[1])
        (cli/'claude').chmod(0o755)
        wrapper=self.bin/'claude'
        text='#!/bin/sh\nexec "'+str(cli/'claude')+'" "$@"\n'
        if not wrapper.exists() or wrapper.read_text()!=text:
            wrapper.write_text(text); wrapper.chmod(0o755)

    def cache(self):
        return json.loads((self.root/'evidence'/'.claude-cli.json').read_text())

    def test_downgraded_cli_behind_a_wrapper_reruns_without_the_flag(self):
        self.config.write_text('{"agents":{"runner":"claude"}}')
        self.wrap_claude(old=False)
        self.run_provider()
        self.assertIn('--session-id',json.loads((self.root/'argv.json').read_text()))
        self.assertTrue(self.cache()['session_id'])
        wrapper_stat=(self.bin/'claude').stat()
        self.wrap_claude(old=True)
        self.assertEqual((self.bin/'claude').stat().st_mtime_ns,wrapper_stat.st_mtime_ns,'the wrapper did not change')
        result=self.run_provider()
        self.assertEqual(result.stdout.strip(),'final response')
        self.assertNotIn('--session-id',json.loads((self.root/'argv.json').read_text()))
        run,metadata=self.evidence()
        self.assertEqual((metadata['outcome'],metadata['session_id'],metadata['transcript_found'],metadata['session_id_rejected']),
                         ('complete',None,False,True))
        self.assertIn('rejected --session-id',metadata['transcript_note'])
        self.assertIn("error: unknown option '--session-id'",(run/'session-id-rejected.stderr.log').read_text())
        self.assertEqual((self.cache()['session_id'],self.cache()['source']),(False,'rejected by the CLI'))
        self.assertEqual(self.help_calls(),1,'the refusal is the answer; no extra --help')
        self.run_provider()
        self.assertNotIn('--session-id',json.loads((self.root/'argv.json').read_text()))
        self.assertNotIn('session_id_rejected',self.evidence()[1])
        self.assertEqual(self.help_calls(),1)

    def test_upgraded_cli_behind_a_wrapper_is_asked_again_after_a_day(self):
        self.config.write_text('{"agents":{"runner":"claude"}}')
        self.wrap_claude(old=True)
        self.run_provider()
        self.assertNotIn('--session-id',json.loads((self.root/'argv.json').read_text()))
        self.wrap_claude(old=False)
        self.run_provider()
        self.assertNotIn('--session-id',json.loads((self.root/'argv.json').read_text()),'a fresh "no" holds')
        self.assertEqual(self.help_calls(),1)
        saved=self.cache(); saved['checked']=int(time.time())-86400-1  # a day and a second ago
        (self.root/'evidence'/'.claude-cli.json').write_text(json.dumps(saved))
        self.run_provider()
        self.assertEqual(self.help_calls(),2,'a "no" older than a day is asked again')
        self.assertIn('--session-id',json.loads((self.root/'argv.json').read_text()))
        self.assertIsNotNone(self.evidence()[1]['session_id'])
        # A "no" written before the check time was kept (no "checked" field) is asked again too.
        saved=self.cache(); saved['session_id']=False; del saved['checked']
        (self.root/'evidence'/'.claude-cli.json').write_text(json.dumps(saved))
        self.run_provider()
        self.assertEqual(self.help_calls(),3)
        self.assertIn('--session-id',json.loads((self.root/'argv.json').read_text()))
        # A "no" dated in the future (a clock set back) is not trusted either.
        saved=self.cache(); saved['session_id']=False; saved['checked']=int(time.time())+10*86400
        (self.root/'evidence'/'.claude-cli.json').write_text(json.dumps(saved))
        self.run_provider()
        self.assertEqual(self.help_calls(),4)

    def test_cache_file_that_cannot_be_replaced_leaves_no_temporary_file(self):
        self.config.write_text('{"agents":{"runner":"claude"}}')
        (self.root/'evidence'/'.claude-cli.json').mkdir(parents=True)
        self.run_provider()
        self.assertIn('--session-id',json.loads((self.root/'argv.json').read_text()))
        self.assertEqual(sorted(path.name for path in (self.root/'evidence').iterdir() if path.name.startswith('.claude-cli.json.')),[])

    def receipt_schema(self):
        path=self.root/'receipt.schema.json'
        path.write_text(json.dumps({'type':'object','required':['status'],
                                    'properties':{'status':{'enum':['COMPLETE']}}}))
        return path

    def receipts(self):
        return [json.loads(path.read_text()) for path in (self.root/'.git/bureau/evidence/v1/runs').glob('*/receipts/*.json')]

    def test_entire_store_contains_only_metadata_and_digests(self):
        schema=self.receipt_schema()
        sentinels=['PRIVATE_DESCRIPTION_SENTINEL', 'lin_api_abcdefPRIVATE_TOKEN_SENTINEL',
                   'ghp_1234567890ABCDEF_PRIVATE_TOKEN_SENTINEL', 'short']
        payload={'status':'COMPLETE','description':' '.join(sentinels),'summary':' '.join(sentinels)}
        payload_file=self.root/'private-provider-result.json';payload_file.write_text(json.dumps(payload))
        self.run_provider('--schema',str(schema),FINAL_FILE=str(payload_file),BUREAU_CURRENT_ISSUE='TEAM-1',
                          LINEAR_API_KEY=sentinels[1],TELEGRAM_BOT_TOKEN=sentinels[3],
                          TOKEN_CARRIER='prefix-'+sentinels[1]+'-suffix')
        receipt=self.receipts()[0]
        store=p.e.Store(self.root/'.git/bureau'); run=receipt['run_id']; attempt=receipt['stage_attempt_id']
        source=self.root/'review-artifact.txt'; source.write_text(' '.join(sentinels))
        command='printf '+json.dumps(' '.join(sentinels))
        head=self.current_head()
        for kind in ('gate','artifact'):
            store.gate(run,attempt,source,head,head,command,1,kind)
        # Wait diagnostics and PR URL query strings cannot smuggle text either.
        store.open_wait('TEAM-1','approval','decision',' '.join(sentinels),' '.join(sentinels))
        store.set_pr(run,attempt,{'number':12,'url':'https://example.invalid/pull/12?token='+sentinels[1]})
        files=[path for path in store.root.rglob('*') if path.is_file()]
        self.assertGreater(len(files),3)
        for path in files:
            raw=path.read_bytes()
            for sentinel in sentinels: self.assertNotIn(sentinel.encode(),raw,'PRIVACY_SENTINEL in '+str(path))
        self.assertEqual(receipt['result_sha256'],p.e.digest(payload))
        self.assertIsNone(receipt['structured_result'])
        self.assertFalse(list(store.root.rglob('*.log')))

    def test_optional_evidence_failures_do_not_stop_provider_or_change_error_exit(self):
        schema=self.receipt_schema()
        result=self.run_wrapped_provider('''
def unavailable(*args,**kwargs): raise OSError('injected optional evidence failure')
p.e.Store.begin_run=unavailable
p.e.Store.begin_attempt=unavailable
p.e.Store.end_attempt=unavailable
p.e.Store._link_receipt=unavailable
''','--schema',str(schema),FINAL='{"status":"COMPLETE"}')
        self.assertEqual(json.loads(result.stdout),{'status':'COMPLETE'})
        self.assertEqual(len(self.receipts()),1)
        self.assertEqual(result.stderr.count('bureau evidence: WARN:'),1)
        result=self.run_wrapped_provider('''
def unavailable(*args,**kwargs): raise OSError('injected optional evidence failure')
p.e.Store.begin_run=unavailable
p.e.Store.begin_attempt=unavailable
p.e.Store.put_receipt=unavailable
p.e.Store.end_attempt=unavailable
''','--schema',str(schema),code=124,SLEEP='2',BUREAU_STAGE_TIMEOUT='.05')
        self.assertEqual(result.stdout,''); self.assertEqual(result.stderr.count('bureau evidence: WARN:'),1)

    def test_evidence_identity_lookup_failures_preserve_provider_outcomes(self):
        schema=self.receipt_schema()
        for when in ('start', 'end', 'store'):
            for code, env in ((0, {}), (16, {'FAIL':'Not logged in'}), (22, {'FAIL':'provider failure'}),
                              (23, {'FAIL':'quota exceeded'}), (24, {'FAIL':'Permission denied by sandbox'}),
                              (124, {'SLEEP':'2', 'BUREAU_STAGE_TIMEOUT':'.05'})):
                with self.subTest(when=when, code=code):
                    result=self.run_wrapped_provider('''
original_head=p.current_head
head_calls=0
def unavailable_head(repo):
    global head_calls
    head_calls+=1
    if head_calls == (1 if os.environ['FAIL_WHEN']=='start' else 2):
        raise OSError('injected evidence HEAD lookup failure')
    return original_head(repo)
def unavailable_store(repo): raise OSError('injected evidence store lookup failure')
if os.environ['FAIL_WHEN']=='store': p.evidence_store=unavailable_store
else: p.current_head=unavailable_head
''','--schema',str(schema),code=22 if when=='store' and code==0 else code,
                        FINAL='{"status":"COMPLETE"}',FAIL_WHEN=when,**env)
                    self.assertEqual(bool(result.stdout),code==0 and when!='store')
                    self.assertEqual(result.stderr.count('bureau evidence: WARN:'),1)
                    if when=='store' and code==0: self.assertIn('completion receipt store unavailable',result.stderr)
                    if code==124: self.assertIn('Bureau provider outcome: timeout',result.stderr)

    def test_unestablished_capacity_never_forwards_success(self):
        schema=self.receipt_schema()
        result=self.run_wrapped_provider('''
def unavailable(*args,**kwargs): raise RuntimeError('injected pruning failure')
p.e.Store._prune=unavailable
''','--schema',str(schema),code=22,FINAL='{"status":"COMPLETE"}')
        self.assertEqual(result.stdout,'')
        self.assertEqual(self.receipts(),[])

    def test_receipt_recovery_requires_original_result_with_matching_digest(self):
        schema=self.receipt_schema()
        for replacement in ('deleted','{"status":"COMPLETE","different":true}'):
            result=self.run_wrapped_provider('''
recorded=p.run
def unavailable_original(*args,**kwargs):
    code,text,metadata=recorded(*args,**kwargs)
    directory=pathlib.Path(json.loads(pathlib.Path(metadata['receipt']).read_text())['provider_logs'])
    if os.environ['REPLACEMENT']=='deleted': (directory/'final.txt').unlink()
    else: (directory/'final.txt').write_text(os.environ['REPLACEMENT'])
    return code,'lost forwarding',metadata
p.run=unavailable_original
''','--schema',str(schema),code=22,FINAL='{"status":"COMPLETE"}',REPLACEMENT=replacement)
            self.assertEqual(result.stdout,''); self.assertIn('no matching completion receipt',result.stderr)

    def test_completion_receipt_is_durable_before_stdout(self):
        schema=self.receipt_schema()
        result=self.run_wrapped_provider('''
emit=print
def verified_print(value, *args, **kwargs):
    if isinstance(value,str) and 'COMPLETE' in value:
        receipts=list((root/'.git/bureau/evidence/v1/runs').glob('*/receipts/*.json'))
        assert len(receipts)==1, 'result forwarded before receipt'
        receipt=json.loads(receipts[0].read_text())
        assert receipt['structured_result'] is None
        assert receipt['result_sha256']==p.e.digest({'status':'COMPLETE'})
        assert receipt['normalized_exit']==0
        (root/'before-stdout').write_text(str(receipts[0]))
    return emit(value,*args,**kwargs)
p.print=verified_print
''','--schema',str(schema),'--phase','iteration-1',FINAL='{"status":"COMPLETE"}',BUREAU_CURRENT_ISSUE='TEAM-1')
        self.assertEqual(json.loads(result.stdout),{'status':'COMPLETE'})
        path=Path((self.root/'before-stdout').read_text())
        receipt=json.loads(path.read_text())
        self.assertEqual(receipt['schema_version'],1)
        self.assertEqual(receipt['phase'],'iteration-1')
        self.assertEqual(receipt['start_head'],receipt['end_head'])
        self.assertEqual(receipt['provider_exit'],0)
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        self.assertTrue(all(pth.stat().st_mode & 0o777 == 0o700 for pth in path.parents if pth.name in ('v1','receipts','runs')))

    def test_stopped_stdout_consumer_keeps_completion_receipt(self):
        schema=self.receipt_schema()
        proc=subprocess.Popen(self.command('--schema',str(schema)),stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              env={**self.env,'FINAL':'{"status":"COMPLETE"}','SLEEP':'.1'})
        proc.stdout.close(); proc.stdout=None
        _,stderr=proc.communicate(timeout=8)
        self.assertEqual(proc.returncode,0,stderr.decode())
        receipts=self.receipts(); self.assertEqual(len(receipts),1)
        self.assertIsNone(receipts[0]['structured_result'])
        self.assertEqual(receipts[0]['result_sha256'],p.e.digest({'status':'COMPLETE'}))
        self.assertEqual(receipts[0]['normalized_exit'],0)

    def test_parallel_tickets_keep_distinct_completion_receipts(self):
        schema=self.receipt_schema()
        children=[]
        for issue in ('TEAM-1','TEAM-2'):
            payload=json.dumps({'status':'COMPLETE','ticket':issue})
            proc=subprocess.Popen(self.command('--schema',str(schema)),stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                  env={**self.env,'FINAL':payload,'BUREAU_CURRENT_ISSUE':issue,'SLEEP':'.1'})
            children.append((issue,proc))
        for issue,proc in children:
            out,err=proc.communicate(timeout=8)
            self.assertEqual(proc.returncode,0,err.decode())
            self.assertEqual(json.loads(out)['ticket'],issue)
        receipts=self.receipts(); self.assertEqual(len(receipts),2)
        self.assertEqual(len({v['run_id'] for v in receipts}),2)
        self.assertEqual(len({v['provider_attempt_id'] for v in receipts}),2)
        for receipt in receipts:
            self.assertIsNone(receipt['structured_result'])
            self.assertEqual(receipt['result_sha256'],p.e.digest({'status':'COMPLETE','ticket':receipt['issue']}))

    def test_prose_or_missing_forwarded_result_recovers_only_own_receipt(self):
        schema=self.receipt_schema()
        for lost,cost in [('',False),('A late wakeup answered in prose',False),('',True),('Late prose',True)]:
            with self.subTest(lost=lost,cost=cost):
                result=self.run_wrapped_provider('''
recorded=p.run
def lost_result(*args,**kwargs):
    code,text,metadata=recorded(*args,**kwargs)
    return code,os.environ['LOST_RESULT'],metadata
p.run=lost_result
''','--schema',str(schema),FINAL='{"status":"COMPLETE"}',LOST_RESULT=lost,BUREAU_COST_TRACKING='1' if cost else '0')
                value=json.loads(result.stdout)
                if cost:
                    self.assertEqual(value['provider'],'codex'); value=json.loads(value['result'])
                self.assertEqual(value,{'status':'COMPLETE'})
        self.assertEqual(len(self.receipts()),4)

    def test_foreign_receipt_and_stale_head_never_reconcile(self):
        schema=self.receipt_schema()
        # Each corruption case owns a fresh ticket: a forged attempt identity
        # correctly holds that ticket's accounting on any subsequent call.
        for number,(field,foreign) in enumerate([
                ('issue','TEAM-2'),('provider_attempt_id','f'*32),('run_id','a'*32),
                ('stage','qa'),('phase','other-reviewer'),('end_head','0'*40)], start=100):
            with self.subTest(field=field):
                result=self.run_wrapped_provider('''
recorded=p.run
def foreign_receipt(*args,**kwargs):
    code,text,metadata=recorded(*args,**kwargs)
    path=pathlib.Path(metadata['receipt']); value=json.loads(path.read_text())
    value[os.environ['FOREIGN_FIELD']]=os.environ['FOREIGN_VALUE']
    p.e.atomic(path,value)
    return code,'late prose',metadata
p.run=foreign_receipt
''','--schema',str(schema),code=22,FINAL='{"status":"COMPLETE"}',BUREAU_CURRENT_ISSUE='TEAM-'+str(number),
                    FOREIGN_FIELD=field,FOREIGN_VALUE=foreign)
                self.assertEqual(result.stdout,'')
                self.assertIn('no matching completion receipt',result.stderr)

    def test_foreign_attempt_in_another_path_is_never_used(self):
        schema=self.receipt_schema()
        self.run_wrapped_provider('''
recorded=p.run
def moved_receipt(*args,**kwargs):
    code,text,metadata=recorded(*args,**kwargs)
    path=pathlib.Path(metadata['receipt']); value=json.loads(path.read_text())
    value['provider_attempt_id']='f'*32; value['issue']='TEAM-2'
    p.e.atomic(path.with_name('f'*32+'.json'),value); path.unlink()
    return code,'late prose',metadata
p.run=moved_receipt
''','--schema',str(schema),code=22,FINAL='{"status":"COMPLETE"}',BUREAU_CURRENT_ISSUE='TEAM-1')

    def test_receipt_write_failure_never_forwards_success(self):
        schema=self.receipt_schema()
        result=self.run_wrapped_provider('''
def denied(*args,**kwargs): raise OSError('receipt disk failure')
p.e.Store.put_receipt=denied
''','--schema',str(schema),code=22,FINAL='{"status":"COMPLETE"}')
        self.assertEqual(result.stdout,''); self.assertIn('receipt disk failure',result.stderr)

    def test_commits_and_prior_receipts_do_not_turn_timeout_or_provider_error_into_success(self):
        schema=self.receipt_schema()
        self.run_provider('--schema',str(schema),FINAL='{"status":"COMPLETE"}')
        before=self.current_head()
        # Work can be committed before a provider fails; the outcome is still an error.
        subprocess.run(['git','-C',str(self.root),'-c','user.name=Test','-c','user.email=test@example.invalid',
                        'commit','-q','--allow-empty','-m','work completed'],check=True,env=self.env)
        self.assertNotEqual(before,self.current_head())
        for code,env in [(124,{'SLEEP':'2','BUREAU_STAGE_TIMEOUT':'.05'}),(22,{'FAIL':'provider failed'})]:
            result=self.run_provider('--schema',str(schema),code=code,**env)
            self.assertEqual(result.stdout,'')
            receipt=max(self.receipts(),key=lambda v:v['started_at'])
            self.assertEqual(receipt['normalized_exit'],code); self.assertIsNone(receipt['structured_result'])

if __name__=='__main__': unittest.main()

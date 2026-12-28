#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
python3 -B "$ROOT/scripts/changelog.py" check
python3 -B - "$ROOT" "$@" <<'PY'
import ast, contextlib, importlib.util, io, os, pathlib, re, shutil, subprocess, sys, tempfile
from functools import lru_cache
from html.parser import HTMLParser
from unittest.mock import patch
from urllib.parse import parse_qsl, unquote, urlsplit
root=pathlib.Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root/'tests'))
import git_maintenance
from publication_fixture import private_git_homes


def in_ci(env):
    return env.get('GITHUB_ACTIONS')=='true' or env.get('CI','') not in ('','false','0')


have_pandoc=shutil.which('pandoc') is not None
if not have_pandoc:
    if in_ci(os.environ):
        sys.exit('The docs check requires Pandoc on PATH to render the manual.')
    print('SKIP fresh manual and fixture renders, Markdown links and anchors, release pin comparison '
          'and CLI renders for staged, unstaged and intent-to-add paths (Pandoc missing from PATH)')


def git(repository,*args):
    return subprocess.check_output(['git','--no-optional-locks','-C',str(repository),*args],timeout=10).decode(errors='replace').rstrip('\n')


version=r'v[0-9]+\.[0-9]+\.[0-9]+(?:-rc\.[0-9]+)?'
maintenance_line=r'v[0-9]+\.[0-9]+\.x'


def is_release_branch(branch):
    return branch.startswith('release/') or re.fullmatch(maintenance_line,branch) is not None


def release_target(branch):
    if is_release_branch(branch):
        return branch.removeprefix('release/')
    record=re.fullmatch(rf'docs/({version})-release-record',branch)
    return record[1] if record else None


def snapshot_policy(repository,env):
    """Guard feature changes and select the snapshot checks for a release."""
    ref=env.get('GITHUB_REF','')
    head=env.get('GITHUB_HEAD_REF')
    base=env.get('GITHUB_BASE_REF','')
    if is_release_branch(base) and env.get('GITHUB_EVENT_NAME','pull_request') in ('pull_request','pull_request_target'):
        branch=base
    elif head:
        branch=head
    elif ref.startswith('refs/tags/'):
        tag=ref.removeprefix('refs/tags/')
        return (True,tag) if re.fullmatch(version,tag) else (False,None)
    elif ref.startswith('refs/heads/'):
        branch=ref.removeprefix('refs/heads/')
    else:
        branch=git(repository,'branch','--show-current')
        if not branch:
            for tag in git(repository,'tag','--points-at','HEAD').splitlines():
                if re.fullmatch(version,tag):
                    return True,tag
    target=release_target(branch)
    if target is not None:
        return True,target
    if branch!='main' or head:
        check_feature_site(repository,ref,env)
    return False,None


def check_feature_site(repository,ref,env):
    # Check committed changes separately so an unstaged reversal cannot hide one.
    message='Only release PRs and publication records may change the docs/site snapshot. Submit Markdown changes without regenerated pages.'
    status=git(repository,'status','--porcelain','-z','--no-renames','--untracked-files=all','--','docs/site')
    paths={entry[3:] for entry in status.split('\0') if entry}
    if ref.startswith('refs/pull/') and ref.endswith('/merge'):
        # actions/checkout fetches both parents of the synthetic PR merge.
        base='HEAD^1'
    else:
        candidates=['refs/remotes/origin/main','refs/heads/main']
        available=git(repository,'for-each-ref','--format=%(refname)',*candidates).splitlines()
        main=next((name for name in candidates if name in available),None)
        if not main and not in_ci(env):
            # A checkout of one commit, such as a bundle, has no base to compare; CI keeps the full check.
            print('SKIP committed docs/site changes since main (no origin/main or main ref)')
            base=None
        else:
            assert main,'Need origin/main or main to check the branch for docs/site changes'
            base=git(repository,'merge-base',main,'HEAD')
    if base:
        changed=git(repository,'diff','--no-ext-diff','--no-textconv','--no-renames','--name-only','-z',base,'HEAD','--','docs/site')
        paths.update(path for path in changed.split('\0') if path)
    paths.discard('docs/site/README.md')  # Hand-written contributor instructions.
    assert not paths,message+'\n'+'\n'.join(sorted(paths))

# Read exact index paths, including staged additions and their parent directories.
def index_tree(repository):
    # Comparing with the empty tree keeps all real entries, while Git reads the intent-to-add flag rather than guessing from an empty blob or HEAD membership.
    empty_tree=subprocess.check_output(['git','-C',str(repository),'hash-object','-t','tree','--stdin'],input=b'',timeout=10).strip()
    publishable=set(subprocess.check_output(['git','-C',str(repository),'diff','--cached','--name-only','-z','--diff-filter=A','--ita-invisible-in-index',empty_tree.decode('ascii')],timeout=10).split(b'\0'))
    tracked={'.':'tree'}
    for record in subprocess.check_output(['git','-C',str(repository),'ls-files','-s','-z'],timeout=10).split(b'\0'):
        if record:
            metadata,path=record.split(b'\t',1)
            mode,_,stage=metadata.split()
            assert stage==b'0','Unmerged Git index entry'
            if path not in publishable:continue
            path=pathlib.Path(os.fsdecode(path))
            tracked[path.as_posix()]='commit' if mode==b'160000' else 'blob'
            for parent in path.parents:
                tracked[parent.as_posix()]='tree'
    return tracked

tracked=index_tree(root)

class Page(HTMLParser):
    def __init__(self,content):
        super().__init__();self.links=[];self.anchors=set();self.feed(content)
    def handle_starttag(self,tag,attrs):
        for name,value in attrs:
            if value is None:continue
            if name in ('id','name'):self.anchors.add(value)
            if name in ('href','src'):self.links.append((name,value))
    handle_startendtag=handle_starttag


@lru_cache(maxsize=None)
def valid_ref(ref):
    return subprocess.run(['git','check-ref-format','--allow-onelevel',ref],capture_output=True,timeout=10).returncode==0


def check_site(directory,tree,inputs=None):
    directory=directory.resolve()
    parsed={target:Page(target.read_text()) for target in directory.rglob('*.html')}
    for target,page in parsed.items():
        for attribute,link in page.links:
            url=urlsplit(link)
            if url.netloc.lower()=='github.com' and url.path.lower().startswith('/kaiak808/bureau/'):
                route=url.path.split('/')[3].lower()
                # Release, PR and other GitHub navigation links are not file links.
                navigation=('actions','activity','archive','branches','commit','commits','compare','deployments',
                            'discussions','forks','graphs','issues','labels','milestones','network','projects',
                            'pull','pulls','releases','security','settings','stargazers','tags','watchers','wiki')
                if route and route not in navigation:
                    match=re.fullmatch(r'/KaiaK808/bureau/(blob|tree)/([^/]+)/(.+)',url.path)
                    assert url.scheme=='https' and match,(target,link,'expected pinned-ref repository link')
                    kind,ref,path=match.groups()
                    assert re.fullmatch(r'[A-Za-z0-9._-]+',ref) and ref not in ('.','..'),(target,link,'invalid ref')
                    assert valid_ref(ref),(target,link,'invalid Git ref')
                    assert tree.get(unquote(path))==kind,(target,link,'missing exact tracked path or wrong repository link kind')
                    if attribute=='src':
                        assert kind=='blob' and [value for key,value in parse_qsl(url.query,keep_blank_values=True) if key=='raw']==['true'],(target,link,'repository embeds require raw=true')
                        if inputs is not None:inputs.add(unquote(path))
            if url.scheme or url.netloc:continue
            resolved=(target.parent/unquote(url.path)).resolve() if url.path else target
            assert resolved.is_relative_to(directory),(target,link,'relative link leaves docs/site')
            if resolved.is_dir():resolved=resolved/'index.html'
            assert resolved.is_file(),(target,link,'missing site file or directory index.html')
            if url.fragment:
                assert resolved in parsed and unquote(url.fragment) in parsed[resolved].anchors,(target,link,'missing site anchor')
    return parsed


def check_pages(repository,site,tree,inputs=None):
    pages={repository/'README.md':site/'index.html',**{p:site/(p.stem.lower()+'.html') for p in (repository/'docs').glob('*.md') if p.name!='CODEX-SUPPORT-PLAN.md'}}
    difference=set(pages.values())^set(site.glob('*.html'))
    assert not difference,('Missing or obsolete manual pages',difference)
    for source,target in pages.items():
        digest=renderer.source_hash(repository,source)
        assert f'name="bureau-source-sha256" content="{digest}"' in target.read_text(),f'Stale {target.name} for {source.relative_to(repository)}, template or renderer'
    assert '<td><code>25</code></td>' in (site/'exit-codes.html').read_text()
    parsed=check_site(site,tree,inputs)
    # Compare repository links separately from Pandoc's version-dependent HTML.
    return {path.name:[link for _,link in page.links if link.startswith(renderer.REPOSITORY+'/')]
            for path,page in parsed.items()}


# Observe files opened by the real renderer, including copies and the inputs
# hashed for Pandoc. Linked paths only need an entry in the Git index.
trace_inputs='''
import pathlib, runpy, sys
sys.argv=sys.argv[1:]
root=pathlib.Path(sys.argv[0]).resolve().parents[1]
def record(event,args):
    if event=='open' and isinstance(args[0],str):
        path=pathlib.Path(args[0]).resolve()
        if path.is_relative_to(root):
            print('INPUT '+path.relative_to(root).as_posix())
sys.addaudithook(record)
runpy.run_path(sys.argv[0],run_name='__main__')
'''


def render_manual(repository,ref,tree):
    with tempfile.TemporaryDirectory(prefix='bureau-manual-') as temporary:
        output=pathlib.Path(temporary).resolve()/'fresh site'
        if repository==root:output.mkdir()  # Pages supplies an empty directory.
        trace=['-c',trace_inputs] if repository==root else []
        result=subprocess.run([sys.executable,'-B',*trace,str(repository/'scripts/render_docs.py'),
                               '--ref',ref,'--output-dir',str(output)],
                              capture_output=True,text=True,timeout=30)
        assert result.returncode==0,result.stderr
        inputs={line.removeprefix('INPUT ') for line in result.stdout.splitlines() if line.startswith('INPUT ')}
        links=check_pages(repository,output,tree,inputs)
        if repository==root:
            assert renderer.REPOSITORY+'/tree/'+ref+'/docs/site' in links['index.html'],'Missing offline manual directory link'
            expected={p.relative_to(root).as_posix() for p in renderer.sources()}
            expected.update('docs/site/'+sheet for sheet in renderer.STYLESHEETS)
            expected.update(('scripts/render_docs.py','scripts/docs-page.html'))
            assert expected<=inputs,('Missing manual input trace',sorted(expected-inputs))
            check_workflow(workflow,inputs)
        return links


def check_manual(repository,env):
    release,target=snapshot_policy(repository,env)
    tree=index_tree(repository)
    tag='main'
    if release:
        snapshot=check_pages(repository,repository/'docs/site',tree)
        # The offline copy always uses the render ref. Historical links may
        # deliberately cite other tags, so compare those against a fresh render.
        route=re.escape(renderer.REPOSITORY)+r'/tree/([^/]+)/docs/site'
        pins={m[1] for link in snapshot['index.html'] if (m:=re.fullmatch(route,link))}
        assert len(pins)==1,'Expected one pinned offline manual directory'
        tag=pins.pop()
        assert re.fullmatch(version,tag),f'Pin the offline manual to a release tag, got {tag}'
        # A versioned PR into a maintenance line must satisfy both branches.
        for expected in {target,release_target(env.get('GITHUB_HEAD_REF',''))} - {None}:
            if re.fullmatch(maintenance_line,expected):
                assert re.fullmatch(re.escape(expected[:-1])+r'[0-9]+',tag),f'Expected a patch tag for {expected}, got {tag}'
            elif re.fullmatch(version,expected):
                assert tag==expected,f'Regenerate docs/site with --ref {expected} to pin the release links'
    if have_pandoc:
        fresh=render_manual(repository,tag,tree)
        if release:
            assert snapshot==fresh,f'Regenerate docs/site with --ref {tag} to pin the release links'


def check_workflow(content,inputs=()):
    push=re.search(r'^  push:\n    branches: \[main\]\n    paths: (\[.*\])$',content,re.M)
    assert push,'Pages must follow manual sources on main'
    paths=set(ast.literal_eval(push[1]))
    required={'README.md','docs/**','scripts/render_docs.py','scripts/docs-page.html'}
    required.update(path for path in inputs if not path.startswith('docs/'))
    assert required<=paths,('Missing Pages triggers',sorted(required-paths))
    assert re.search(r"^  deploy:\n    if: github.ref == 'refs/heads/main'$",content,re.M),'Pages job must refuse non-main dispatch'
    checkout=re.search(r'^        uses: actions/checkout@[^\n]+\n        with:\n((?:          [^\n]+\n)+)',content,re.M)
    assert checkout and re.search(r'^          ref: refs/heads/main$',checkout[1],re.M),'Pages checkout must select main'
    assert re.search(r'^  workflow_dispatch:',content,re.M),'Main manual dispatch must remain available'
    render='''        id: render
        run: |
          site="$(mktemp -d "$RUNNER_TEMP/manual.XXXXXX")"
          python3 -B scripts/render_docs.py --ref main --output-dir "$site"
          echo "path=$site" >> "$GITHUB_OUTPUT"
'''
    upload=re.search(r'^        uses: actions/upload-pages-artifact@[^\n]+\n        with:\n          path: \$\{\{ steps.render.outputs.path \}\}$',content,re.M)
    assert upload and checkout.end()<content.find(render)<upload.start(),'Render main into a fresh directory before uploading that directory'


def rejects(label,call,reason=None):
    try:call()
    except (AssertionError,ValueError) as error:
        if reason and reason not in str(error):raise
        return
    raise AssertionError('Negative control accepted: '+label)

workflow=(root/'.github/workflows/pages.yml').read_text()
check_workflow(workflow)
rejects('missing workflow_dispatch',lambda:check_workflow(re.sub(r'^  workflow_dispatch:.*\n','',workflow,flags=re.M)),'Main manual dispatch must remain available')
rejects('non-main dispatch',lambda:check_workflow(workflow.replace("    if: github.ref == 'refs/heads/main'\n",'')))
rejects('dispatched-ref checkout',lambda:check_workflow(workflow.replace('          ref: refs/heads/main\n','')))
rejects('snapshot-only trigger',lambda:check_workflow(re.sub(r'    paths: .*',"    paths: ['docs/site/**']",workflow)),'Missing Pages triggers')
rejects('missing template trigger',lambda:check_workflow(workflow.replace(", 'scripts/docs-page.html'",'')),'Missing Pages triggers')
rejects('new renderer input without trigger',lambda:check_workflow(workflow,{'scripts/extra.css'}),'scripts/extra.css')
rejects('missing render',lambda:check_workflow(workflow.replace('python3 -B scripts/render_docs.py','true')))
rejects('snapshot upload',lambda:check_workflow(workflow.replace('${{ steps.render.outputs.path }}','docs/site')))
before,render,after=re.split(r'(?=^      - name: (?:Render|Upload) field manual$)',workflow,flags=re.M)
rejects('render after upload',lambda:check_workflow(before+after+render))

spec=importlib.util.spec_from_file_location('render_docs',root/'scripts/render_docs.py')
renderer=importlib.util.module_from_spec(spec);spec.loader.exec_module(renderer)
check_manual(root,os.environ)
if have_pandoc:
    print('PASS fresh manual, release snapshot policy and main-only Pages render before upload')
else:
    print('PASS release snapshot policy and main-only Pages workflow')
assert renderer.tracked_tree()==tracked,'Renderer must read the exact index inventory'
for ref in ('main','v3.10.0'):renderer.validate_ref(ref)
for ref in ('..','.','release/../main','release//main','feature/topic','release candidate','main?view=1','main%2Fother','main..next','main.lock','-main',''):
    rejects('invalid renderer ref '+repr(ref),lambda ref=ref:renderer.validate_ref(ref))

# Every fixture is temporary; no synthetic source or page enters the repository.
with tempfile.TemporaryDirectory(prefix='bureau-docs-') as temporary:
    fixture=pathlib.Path(temporary).resolve();fixture_site=fixture/'docs/site';fixture_site.mkdir(parents=True)
    # A regressed CLI must not overwrite real pages while this control fails.
    (fixture/'scripts').mkdir()
    cli=fixture/'scripts/render_docs.py';cli.write_text((root/'scripts/render_docs.py').read_text())
    result=subprocess.run([sys.executable,'-B',str(cli),'--ref','..'],capture_output=True,text=True,timeout=10)
    assert result.returncode==2 and '--ref must be' in result.stderr,'Invalid CLI refs must fail clearly before rendering'
    target=fixture_site/'index.html'
    (fixture_site/'other.html').write_text('<h1 id="other">Other</h1><a name="legacy"></a>')
    (fixture_site/'assets').mkdir()
    (fixture_site/'guide').mkdir();(fixture_site/'guide/index.html').write_text('<h1 id="guide">Guide</h1>')
    (fixture/'untracked.png').write_bytes(b'fixture')
    (fixture/'docs/configuration.md').write_text('Tracked source fixture')
    def fixture_link(link,attribute='href'):
        element='<img src="'+link+'">' if attribute=='src' else '<a href="'+link+'">Link</a>'
        target.write_text('<h1 id="home">Home</h1><a name="legacy"></a>'+element)
        check_site(fixture_site,tracked)
    for link in ('#home','#legacy','?view=1#home','other.html#other','other.html#legacy','guide/#guide',renderer.REPOSITORY+'/blob/main/LICENSE',renderer.REPOSITORY+'/tree/main/docs'):
        fixture_link(link)
    for link in ('#missing','other.html#missing','?view=1#missing','assets/',renderer.REPOSITORY+'/blob/../LICENSE',renderer.REPOSITORY+'/blob/main/docs/CONFIGURATION.md',renderer.REPOSITORY+'/blob/main/untracked.png',renderer.REPOSITORY+'/tree/main/LICENSE',renderer.REPOSITORY+'/blob/main/docs'):
        rejects('invalid site link '+link,lambda link=link:fixture_link(link))
    # Use an actual tracked blob for both positive and negative embed controls.
    raw=renderer.REPOSITORY+'/blob/main/docs/assets/workflow.svg?raw=true'
    fixture_link(raw,'src')
    rejects('repository image without raw=true',lambda:fixture_link(raw.removesuffix('?raw=true'),'src'))
    rejects('repository image with false raw',lambda:fixture_link(raw.replace('raw=true','raw=false'),'src'))
    # Exercise the renderer against the real index inventory with a temporary root.
    renderer.ROOT=fixture;renderer.SITE=fixture_site
    source=fixture/'docs/source.md'
    mapped={fixture/'docs/configuration.md':fixture_site/'configuration.html'}
    def check_query(original,rewritten):
        assert rewritten==original,'Query-only and fragment-only links must stay on the current page'
    for link in ('?view=1','?view=1#home','#home'):
        check_query(link,renderer.rewrite_link(link,source,target,mapped,'main',tree=tracked))
    rejects('query rewritten to repository',lambda:check_query('?view=1#home',renderer.REPOSITORY+'/tree/main/docs?view=1#home'))
    for link in ('../untracked.png','CONFIGURATION.md',renderer.REPOSITORY+'/blob/main/untracked.png',renderer.REPOSITORY+'/tree/main/LICENSE',renderer.REPOSITORY+'/blob/main/docs',renderer.REPOSITORY+'/blob/main'):
        rejects('invalid renderer target '+link,lambda link=link:renderer.rewrite_link(link,source,target,mapped,'main',tree=tracked))
    assert renderer.rewrite_link('configuration.md',source,target,mapped,'main',tree=tracked)=='configuration.html'
    assert renderer.rewrite_link('docs/site/index.html',fixture/'README.md',target,mapped,'v1.2.3',tree=tracked)==renderer.REPOSITORY+'/tree/v1.2.3/docs/site'
    assert renderer.rewrite_link('../LICENSE',source,target,mapped,'main',tree=tracked)==renderer.REPOSITORY+'/blob/main/LICENSE'
    assert renderer.rewrite_link('assets/workflow.svg',source,target,mapped,'main','src',tracked)==raw
    assert renderer.rewrite_link(raw.removesuffix('?raw=true'),source,target,mapped,'main','src',tracked)==raw
    if not have_pandoc:
        print('PASS renderer refs, invalid CLI ref, site links and link rewriting')

# A small real repository keeps the branch and clone tests independent of the
# last published pages, which may refer to sources removed since the release.
with tempfile.TemporaryDirectory(prefix='bureau-docs-index-') as temporary, \
        patch.dict(os.environ,GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM='1',
                   **git_maintenance.OFF_ENV,**private_git_homes(temporary)):
    seed=pathlib.Path(temporary).resolve()/'manual'
    seed.mkdir()
    def fixture_git(*args):
        subprocess.run(['git','-C',str(seed),'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',*args],
                       check=True,capture_output=True,timeout=10)
    fixture_git('init','--template=','-q','-b','main')
    git_maintenance.disable(seed)
    (seed/'scripts').mkdir()
    cli=seed/'scripts/render_docs.py'
    shutil.copyfile(root/'scripts/render_docs.py',cli)
    (seed/'scripts/docs-page.html').write_text('<meta name="bureau-source-sha256" content="$sourcehash$">\n'
        '<link href="assets/docs.css"><link href="assets/colors_and_type.css">\n$body$\n')
    site=seed/'docs/site'
    shutil.copytree(root/'docs/site/assets',site/'assets')
    (seed/'README.md').write_text('[Codes](docs/exit-codes.md#codes)\n\n![Example](image.svg)\n\n[Offline](docs/site/index.html)\n')
    (seed/'image.svg').write_text('<svg/>')
    codes=seed/'docs/exit-codes.md'
    original='# Codes\n\n| Code |\n| --- |\n| `25` |\n'
    codes.write_text(original)
    fixture_git('add','.')
    tag='v1.2.3-rc.1'
    if have_pandoc:
        subprocess.run([sys.executable,'-B',str(cli),'--ref',tag],check=True,capture_output=True,timeout=10)
    else:
        # Two static pages keep the snapshot and clone checks independent of rendering.
        template=(seed/'scripts/docs-page.html').read_text()
        for source,target,body in (
            (seed/'README.md',site/'index.html',f'<a href="exit-codes.html#codes">Codes</a><img src="{renderer.REPOSITORY}/blob/{tag}/image.svg?raw=true"><a href="{renderer.REPOSITORY}/tree/{tag}/docs/site">Offline</a>'),
            (codes,site/'exit-codes.html','<h1 id="codes">Codes</h1><table><tr><td><code>25</code></td></tr></table>')):
            digest=renderer.source_hash(seed,source)
            target.write_text(template.replace('$sourcehash$',digest).replace('$body$',body))
    fixture_git('add','docs/site')
    fixture_git('commit','-qm','Baseline manual')
    fixture_git('tag','-a',tag,'-m','Candidate')
    clone=seed.parent/'clone'
    fixture_git('clone','-q','--no-hardlinks',*git_maintenance.CLONE_CONFIG,str(seed),str(clone))

    # Refusals must leave even the first stylesheet and existing HTML untouched.
    used=seed.parent/'used'
    used.mkdir()
    (used/'index.html').write_text('Keep this page')
    empty=seed.parent/'empty'
    empty.mkdir()
    alias=seed.parent/'alias'
    alias.symlink_to(empty,target_is_directory=True)
    missing=seed.parent/'missing'
    checkout=seed.parent/'checkout'
    checkout.symlink_to(seed,target_is_directory=True)
    # Only resolution exposes the checkout ancestor above this link's target.
    docs_alias=seed.parent/'docs-alias'
    docs_alias.symlink_to(seed/'docs',target_is_directory=True)
    # A dangling link that spells a climb must not reach a symlink beyond it.
    jump=seed.parent/'jump'
    jump.symlink_to('missing/..',target_is_directory=True)
    alternate=seed.parent/'MANUAL'
    if not alternate.exists():alternate.symlink_to(seed,target_is_directory=True)
    file_alias=seed.parent/'file-alias'
    file_alias.symlink_to(used/'index.html')
    outside='must be outside the repository checkout'
    climb="must not contain '..'"
    unresolved='parent directory must exist'
    for path,reason in (('/','must name a directory'),('.',outside),('docs/site',outside),
                        (checkout/'preview',outside),(docs_alias/'preview',outside),(alternate/'preview',outside),
                        (missing/'..'/'manual/docs/preview',climb),(missing/'..'/'alias',climb),(alias/'..'/'preview',climb),
                        (used,'directory must be empty'),(used/'index.html','must be a directory'),
                        (alias,'must not be a symlink'),(file_alias/'preview','parent must be a directory'),
                        (jump/'alias',unresolved),(missing/'preview',unresolved)):
        result=subprocess.run([sys.executable,'-B',str(cli),'--output-dir',str(path)],cwd=seed,
                              capture_output=True,text=True,timeout=10)
        expected='render_docs.py: error: argument --output-dir: '+reason
        suffix=r': .+' if reason==unresolved else ''
        diagnostic=result.stderr.splitlines()[-1] if result.stderr else ''
        assert result.returncode==2 and re.fullmatch(re.escape(expected)+suffix,diagnostic),(path,expected,result)
    assert not git(seed,'status','--porcelain'),'Refused output changed the checkout'
    # A linked ancestor is allowed when the resolved target is a new directory outside the checkout.
    linked=subprocess.run([sys.executable,'-B',str(cli),'--output-dir',str(alias/'preview')],cwd=seed,
                          capture_output=True,text=True,timeout=10)
    assert linked.returncode!=2 or '--output-dir' not in linked.stderr,linked
    if (empty/'preview').exists():shutil.rmtree(empty/'preview')
    assert not missing.exists() and not (seed/'docs/preview').exists() and not (seed.parent/'preview').exists()
    assert not list(empty.iterdir()) and list(used.iterdir())==[used/'index.html']
    assert (used/'index.html').read_text()=='Keep this page'
    print('PASS explicit output refuses checkout paths, non-empty directories, files and symlinks before writing')

    fixture_git('checkout','-qb','feat/manual')
    codes.write_text(original+'\nA clarification.\n')
    check_manual(seed,{})
    check_manual(seed,{'GITHUB_REF':'refs/heads/main'})
    assert not git(seed,'status','--porcelain','--','docs/site'),'A docs check modified the release snapshot'
    if have_pandoc:
        for link,reason in [('missing.md','Invalid repository link'),('#missing','missing site anchor')]:
            codes.write_text(original+'\n[Broken]('+link+')\n')
            rejects('fresh Markdown '+link,lambda:check_manual(seed,{}),reason)
        codes.write_text(original+'\nA clarification.\n')
    fixture_git('checkout','-qb','release/'+tag)
    fixture_git('commit','-qam','Edit source without refreshing the release snapshot')
    rejects('stale release branch',lambda:check_manual(seed,{}),'Stale exit-codes.html')
    pr={'GITHUB_EVENT_NAME':'pull_request','GITHUB_REF':'refs/pull/1/merge','GITHUB_HEAD_REF':'release/'+tag,'GITHUB_BASE_REF':'main'}
    rejects('stale release PR',lambda:check_manual(seed,pr),'Stale exit-codes.html')
    maintenance={'GITHUB_REF':'refs/heads/release/v1.2.x'}
    rejects('stale maintenance line',lambda:check_manual(seed,maintenance),'Stale exit-codes.html')
    feature_pr=dict(pr,GITHUB_HEAD_REF='feat/manual')
    version_pr=dict(feature_pr,GITHUB_BASE_REF='release/v1.2.3')
    maintenance_pr=dict(feature_pr,GITHUB_BASE_REF='release/v1.2.x')
    maintenance_prs=(maintenance_pr,dict(feature_pr,GITHUB_BASE_REF='v1.2.x'),dict(pr,GITHUB_HEAD_REF='v1.2.x'))
    for event in (version_pr,*maintenance_prs):
        label=event['GITHUB_HEAD_REF']+' -> '+event['GITHUB_BASE_REF']
        rejects('stale PR '+label,lambda:check_manual(seed,event),'Stale exit-codes.html')
    fixture_git('tag','-a','v1.2.3','-m','Stale release')
    fixture_git('checkout','-qb','feat/tag-event')
    push={'GITHUB_EVENT_NAME':'push','GITHUB_REF':'refs/tags/v1.2.3'}
    assert snapshot_policy(seed,push)==(True,'v1.2.3'),'Tag push must select the pushed tag on a feature branch'
    rejects('stale tag push',lambda:check_manual(seed,push),'Stale exit-codes.html')
    fixture_git('checkout','-q','--detach','v1.2.3')
    rejects('stale detached release tag',lambda:check_manual(seed,{}),'Stale exit-codes.html')
    fixture_git('checkout','-q','--detach',tag)
    check_manual(seed,{})
    record={'GITHUB_HEAD_REF':'docs/'+tag+'-release-record','GITHUB_REF':'refs/pull/2/merge'}
    page=site/'index.html'
    pinned=page.read_text()
    for path in (seed/'scripts/docs-page.html',cli):
        saved=path.read_text()
        path.write_text(saved+('\n<header>New navigation</header>\n' if path!=cli else '\n# Renderer revision\n'))
        rejects('stale '+path.name,lambda:check_manual(seed,{}),'Stale ')
        path.write_text(saved)
    for ref,reason in (('main','release tag'),('candidate','release tag'),('v1.3.4','patch tag'),(tag,'patch tag')):
        page.write_text(pinned.replace('/'+tag+'/','/'+ref+'/'))
        for event in (maintenance,*maintenance_prs):
            rejects('maintenance pin '+ref+' for '+str(event),lambda:check_manual(seed,event),reason)
    page.write_text(pinned.replace('/'+tag+'/','/v1.2.4/'))
    rejects('wrong version for release base',lambda:check_manual(seed,version_pr),'--ref v1.2.3')
    check_manual(seed,maintenance)
    release_page=pinned.replace('/'+tag+'/','/v1.2.3/')
    page.write_text(release_page)
    check_manual(seed,version_pr)
    for event in maintenance_prs:
        check_manual(seed,event)
    rejects('wrong release head into maintenance',lambda:check_manual(seed,dict(maintenance_pr,GITHUB_HEAD_REF='release/v1.2.4')),'--ref v1.2.4')
    if have_pandoc:
        page.write_text(release_page.replace('/blob/v1.2.3/','/blob/main/'))
        rejects('mixed maintenance pins',lambda:check_manual(seed,maintenance),'pin the release links')
        page.write_text(pinned.replace('/blob/'+tag+'/','/blob/main/'))
        rejects('publication record pinned to main',lambda:check_manual(seed,record),'pin the release links')
    page.write_text(pinned)
    check_manual(seed,record)
    print('PASS release PR bases, maintenance patch pins, template and renderer hashes and tag selection')
    if have_pandoc:
        print('PASS editing Markdown alone, broken links and anchors, stale release PR/branch/tag and publication record pins')
    else:
        print('PASS editing Markdown alone and stale release PR/branch/tag checks')

    fixture_git('checkout','-q','feat/manual')
    def rejects_site_edit(label,env):
        rejects(label,lambda:check_manual(seed,env),'Only release PRs and publication records')
    (site/'README.md').write_text('Contributor instructions\n')
    check_manual(seed,{})
    neighbor=site/'assets/README.md'
    neighbor.write_text('Untracked asset\n')
    rejects_site_edit('nested README in site assets',{})
    neighbor.unlink()
    extra=site/'extra.html'
    extra.write_text('Extra page')
    check_manual(seed,{'GITHUB_REF':'refs/heads/main'})
    rejects_site_edit('untracked feature page',{})
    extra.unlink()
    page.write_text(pinned+'\n')
    rejects_site_edit('unstaged feature edit',{})
    fixture_git('add','docs/site')
    rejects_site_edit('staged feature edit',{})
    fixture_git('commit','-qm','Edit snapshot')
    fixture_git('commit','-q','--allow-empty','-m','Unrelated follow-up')
    rejects_site_edit('committed feature edit before tip',{})
    fixture_git('checkout','-q','main')
    fixture_git('merge','--no-ff','-qm','PR merge','feat/manual')
    rejects_site_edit('feature PR merge against main',feature_pr)
    # A clone without main keeps the worktree check and skips only history outside CI.
    lone=seed.parent/'lone'
    fixture_git('clone','-q','--no-hardlinks','--single-branch','--branch','feat/manual',*git_maintenance.CLONE_CONFIG,str(seed),str(lone))
    git_maintenance.disable(lone)
    assert not git(lone,'for-each-ref','refs/heads/main','refs/remotes/origin/main'),'Fixture clone must lack main'
    ci_flags=({'CI':'true'},{'CI':'1'},{'CI':'yes'},{'GITHUB_ACTIONS':'true'},{'CI':'0','GITHUB_ACTIONS':'true'})
    for flags in ci_flags:
        rejects('missing main in '+str(flags),lambda:check_manual(lone,flags),'Need origin/main or main')
    for value in ('','0','false'):
        assert not in_ci({'CI':value}),value
    out=io.StringIO()
    with contextlib.redirect_stdout(out):
        check_manual(lone,{})
    assert out.getvalue()=='SKIP committed docs/site changes since main (no origin/main or main ref)\n',out.getvalue()
    (lone/'docs/site/extra.html').write_text('Extra page')
    with contextlib.redirect_stdout(io.StringIO()):
        rejects('untracked page without main',lambda:check_manual(lone,{}),'Only release PRs and publication records')
    print('PASS feature snapshot changes rejected in worktree, index, history and PR merge')

    # Exercise exact index additions on a clean clone of the original release.
    renderer.ROOT=clone;renderer.SITE=clone/'docs/site'
    source=clone/'README.md';target=renderer.SITE/'index.html'
    original_page=target.read_text()
    guide=clone/'docs/new-guide.md';guide.write_text('# New guide\n')
    unstaged=clone/'docs/unstaged-guide.md';unstaged.write_text('# Unstaged guide\n')
    asset=clone/'docs/new-assets/note.txt';asset.parent.mkdir();asset.write_text('Staged asset\n')
    empty=clone/'docs/new-assets/empty.txt';empty.touch()
    pending=clone/'docs/pending-assets/note.txt';pending.parent.mkdir();pending.write_text('Pending asset\n')
    source.write_text(source.read_text()+'\n[New guide](docs/new-guide.md)\n[New assets](docs/new-assets/)\n')
    subprocess.run(['git','-C',str(clone),'add','README.md','docs/new-guide.md','docs/new-assets/note.txt','docs/new-assets/empty.txt'],check=True,capture_output=True,timeout=10)
    subprocess.run(['git','-C',str(clone),'add','-N','docs/pending-assets/note.txt'],check=True,capture_output=True,timeout=10)
    tracked=index_tree(clone)
    assert renderer.tracked_tree()==tracked,'Renderer must include staged additions and implied directories'
    mapped=renderer.sources()
    (renderer.SITE/'new-guide.html').write_text('<h1 id="new-guide">New guide</h1>')
    def render_index_link(link):
        return renderer.rewrite_link(link,source,target,mapped,'main')
    assert render_index_link('docs/new-guide.md')=='new-guide.html','A staged new page must render before commit'
    assert render_index_link('docs/new-assets/note.txt')==renderer.REPOSITORY+'/blob/main/docs/new-assets/note.txt'
    assert render_index_link('docs/new-assets/empty.txt')==renderer.REPOSITORY+'/blob/main/docs/new-assets/empty.txt','A staged empty file must remain publishable'
    assert render_index_link('docs/new-assets/')==renderer.REPOSITORY+'/tree/main/docs/new-assets'
    target.write_text(original_page+'<a href="'+render_index_link('docs/new-guide.md')+'">New guide</a><a href="'+render_index_link('docs/new-assets/')+'">New assets</a>')
    check_site(renderer.SITE,tracked)
    for link in ('docs/unstaged-guide.md','docs/New-guide.md','docs/New-assets/'):
        rejects('invalid index target '+link,lambda link=link:render_index_link(link))
    for kind,path in (('blob','docs/pending-assets/note.txt'),('tree','docs/pending-assets')):
        rejects('intent-to-add renderer target '+path,lambda path=path:render_index_link(path))
        target.write_text(original_page+'<a href="'+renderer.REPOSITORY+'/'+kind+'/main/'+path+'">Pending asset</a>')
        rejects('intent-to-add site target '+path,lambda:check_site(renderer.SITE,tracked))
    target.write_text(original_page+'<a href="'+renderer.REPOSITORY+'/blob/main/docs/new-assets/note.txt">Staged asset</a>')
    check_site(renderer.SITE,tracked)
    target.write_text(original_page+'<a href="'+renderer.REPOSITORY+'/blob/main/docs/unstaged-guide.md">Unstaged guide</a>')
    rejects('untracked site target',lambda:check_site(renderer.SITE,tracked))
    if have_pandoc:
        cli=clone/'scripts/render_docs.py'
        result=subprocess.run([sys.executable,'-B',str(cli)],capture_output=True,text=True,timeout=20)
        assert result.returncode==0,result.stderr
        assert 'href="new-guide.html"' in target.read_text(),'CLI must render a link to a staged new page'
        check_site(renderer.SITE,tracked)
        staged_source=source.read_text()
        for path in ('docs/pending-assets/note.txt','docs/pending-assets/','docs/unstaged-guide.md'):
            source.write_text(staged_source+'\n[Pending asset]('+path+')\n')
            result=subprocess.run([sys.executable,'-B',str(cli)],capture_output=True,text=True,timeout=20)
            assert result.returncode!=0 and 'Invalid repository link in README.md: '+path in result.stderr,'CLI must reject unstaged and intent-to-add paths'
        print('PASS real renderer CLI renders a staged page and rejects unstaged and intent-to-add targets')

    print('PASS source hashes, exact index paths/kinds, site anchors/indexes, raw embeds and negative controls')

# Run the controls on every host. Only the probes themselves omit the recursive call.
if sys.argv[2:]!=['--pandoc-probe']:
    with tempfile.TemporaryDirectory(prefix='bureau-no-pandoc-') as tools:
        # Pandoc can share a directory with Git or Python.
        for name in ('bash','dirname','git'):
            (pathlib.Path(tools)/name).symlink_to(os.path.abspath(shutil.which(name)))
        (pathlib.Path(tools)/'python3').symlink_to(sys.executable)
        env=dict(os.environ,PATH=tools)
        env.pop('CI',None)
        env.pop('GITHUB_ACTIONS',None)
        def without_pandoc(**flags):
            return subprocess.run(['bash',str(root/'tests/test_docs.sh'),'--pandoc-probe'],
                                  env=dict(env,**flags),capture_output=True,text=True,timeout=60)
        for flags in ci_flags:
            result=without_pandoc(**flags)
            assert result.returncode==1,(flags,result)
            assert result.stderr.strip()=='The docs check requires Pandoc on PATH to render the manual.',(flags,result)
            assert 'SKIP' not in result.stdout,(flags,result.stdout)
        result=without_pandoc()
        assert result.returncode==0,result
        lines=result.stdout.splitlines()
        # A checkout without main adds the history skip; nothing else may be skipped.
        history='SKIP committed docs/site changes since main (no origin/main or main ref)'
        skips=[line for line in lines if line.startswith('SKIP') and line!=history]
        assert len(skips)==1,lines
        for part in ('fresh manual','fixture renders','Markdown links and anchors','release pin comparison',
                     'CLI renders','Pandoc missing from PATH'):
            assert part in skips[0],skips
        for check in ('changelog','release snapshot policy','renderer refs','editing Markdown alone and stale release',
                      'feature snapshot changes','source hashes, exact index paths'):
            assert any(line.startswith('PASS '+check) for line in lines),(check,lines)
        assert not any(line.startswith(('PASS fresh manual','PASS real renderer CLI')) for line in lines),lines
PY

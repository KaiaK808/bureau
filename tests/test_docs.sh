#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
python3 -B "$ROOT/scripts/changelog.py" check
python3 -B - "$ROOT" <<'PY'
import hashlib, importlib.util, os, pathlib, re, shutil, subprocess, sys, tempfile
from html.parser import HTMLParser
from urllib.parse import parse_qsl, unquote, urlsplit
root=pathlib.Path(sys.argv[1]).resolve();site=root/'docs/site'
pages={root/'README.md':site/'index.html',**{p:site/(p.stem.lower()+'.html') for p in (root/'docs').glob('*.md') if p.name!='CODEX-SUPPORT-PLAN.md'}}
for source,target in pages.items():
    content=target.read_text()
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    assert f'name="bureau-source-sha256" content="{digest}"' in content, f'Render docs after editing {source.relative_to(root)}'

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


def check_site(directory):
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
                    assert subprocess.run(['git','check-ref-format','--allow-onelevel',ref],capture_output=True,timeout=10).returncode==0,(target,link,'invalid Git ref')
                    assert tracked.get(unquote(path))==kind,(target,link,'missing exact tracked path or wrong repository link kind')
                    if attribute=='src':
                        assert kind=='blob' and [value for key,value in parse_qsl(url.query,keep_blank_values=True) if key=='raw']==['true'],(target,link,'repository embeds require raw=true')
            if url.scheme or url.netloc:continue
            resolved=(target.parent/unquote(url.path)).resolve() if url.path else target
            assert resolved.is_relative_to(directory),(target,link,'relative link leaves docs/site')
            if resolved.is_dir():resolved=resolved/'index.html'
            assert resolved.is_file(),(target,link,'missing site file or directory index.html')
            if url.fragment:
                assert resolved in parsed and unquote(url.fragment) in parsed[resolved].anchors,(target,link,'missing site anchor')


def check_workflow(content):
    assert re.search(r"^  deploy:\n    if: github.ref == 'refs/heads/main'$",content,re.M),'Pages job must refuse non-main dispatch'
    checkout=re.search(r'^        uses: actions/checkout@[^\n]+\n        with:\n((?:          [^\n]+\n)+)',content,re.M)
    assert checkout and re.search(r'^          ref: refs/heads/main$',checkout[1],re.M),'Pages checkout must select main'
    assert re.search(r'^  workflow_dispatch:',content,re.M),'Main manual dispatch must remain available'


def rejects(label,call):
    try:call()
    except (AssertionError,ValueError):return
    raise AssertionError('Negative control accepted: '+label)

check_site(site)
workflow=(root/'.github/workflows/pages.yml').read_text()
check_workflow(workflow)
rejects('non-main dispatch',lambda:check_workflow(workflow.replace("    if: github.ref == 'refs/heads/main'\n",'')))
rejects('dispatched-ref checkout',lambda:check_workflow(workflow.replace('          ref: refs/heads/main\n','')))

spec=importlib.util.spec_from_file_location('render_docs',root/'scripts/render_docs.py')
renderer=importlib.util.module_from_spec(spec);spec.loader.exec_module(renderer)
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
        check_site(fixture_site)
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
    assert renderer.rewrite_link('../LICENSE',source,target,mapped,'main',tree=tracked)==renderer.REPOSITORY+'/blob/main/LICENSE'
    assert renderer.rewrite_link('assets/workflow.svg',source,target,mapped,'main','src',tracked)==raw
    assert renderer.rewrite_link(raw.removesuffix('?raw=true'),source,target,mapped,'main','src',tracked)==raw

# A temporary clone exercises index changes without staging the real checkout.
with tempfile.TemporaryDirectory(prefix='bureau-docs-index-') as temporary:
    clone=pathlib.Path(temporary)/'clone'
    subprocess.run(['git','clone','--quiet','--no-hardlinks',str(root),str(clone)],check=True,capture_output=True,timeout=20)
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
    check_site(renderer.SITE)
    for link in ('docs/unstaged-guide.md','docs/New-guide.md','docs/New-assets/'):
        rejects('invalid index target '+link,lambda link=link:render_index_link(link))
    for kind,path in (('blob','docs/pending-assets/note.txt'),('tree','docs/pending-assets')):
        rejects('intent-to-add renderer target '+path,lambda path=path:render_index_link(path))
        target.write_text(original_page+'<a href="'+renderer.REPOSITORY+'/'+kind+'/main/'+path+'">Pending asset</a>')
        rejects('intent-to-add site target '+path,lambda:check_site(renderer.SITE))
    target.write_text(original_page+'<a href="'+renderer.REPOSITORY+'/blob/main/docs/new-assets/note.txt">Staged asset</a>')
    check_site(renderer.SITE)
    target.write_text(original_page+'<a href="'+renderer.REPOSITORY+'/blob/main/docs/unstaged-guide.md">Unstaged guide</a>')
    rejects('untracked site target',lambda:check_site(renderer.SITE))
    # Keep link checks dependency-light; also exercise the real CLI when available.
    if shutil.which('pandoc'):
        cli=clone/'scripts/render_docs.py';cli.write_text((root/'scripts/render_docs.py').read_text())
        result=subprocess.run([sys.executable,'-B',str(cli)],capture_output=True,text=True,timeout=20)
        assert result.returncode==0,result.stderr
        assert 'href="new-guide.html"' in target.read_text(),'CLI must render a link to a staged new page'
        check_site(renderer.SITE)
        staged_source=source.read_text()
        for path in ('docs/pending-assets/note.txt','docs/pending-assets/'):
            source.write_text(staged_source+'\n[Pending asset]('+path+')\n')
            result=subprocess.run([sys.executable,'-B',str(cli)],capture_output=True,text=True,timeout=20)
            assert result.returncode!=0 and 'Invalid repository link in README.md: '+path in result.stderr,'CLI must reject an intent-to-add file and its absent parent directory'
        source.write_text(staged_source)
        source.write_text(source.read_text()+'\n[Unstaged guide](docs/unstaged-guide.md)\n')
        result=subprocess.run([sys.executable,'-B',str(cli)],capture_output=True,text=True,timeout=20)
        assert result.returncode!=0 and 'Invalid repository link in README.md: docs/unstaged-guide.md' in result.stderr,'CLI must reject an unstaged target'
        print('PASS real renderer CLI: staged new page renders; unstaged and intent-to-add targets rejected')
    else:
        print('NOTE Pandoc unavailable; staged-addition regression checked link rendering without the CLI')

assert '<td><code>25</code></td>' in (site/'exit-codes.html').read_text()
print('PASS rendered source hashes, main-only deployment, exact index paths/kinds, staged-addition clone regression, site anchors/indexes and raw embeds; all negative controls rejected')
PY

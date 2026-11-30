#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
python3 "$ROOT/scripts/changelog.py" check
python3 - "$ROOT" <<'PY'
import hashlib, pathlib, re, sys
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit
root=pathlib.Path(sys.argv[1]).resolve();site=root/'docs/site'
pages={root/'README.md':site/'index.html',**{p:site/(p.stem.lower()+'.html') for p in (root/'docs').glob('*.md') if p.name!='CODEX-SUPPORT-PLAN.md'}}
for source,target in pages.items():
    content=target.read_text()
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    assert f'name="bureau-source-sha256" content="{digest}"' in content, f'Render docs after editing {source}'

class Links(HTMLParser):
    def handle_starttag(self, tag, attrs):
        for name,link in attrs:
            if name not in ('href','src') or link is None:continue
            url=urlsplit(link)
            if url.netloc.lower()=='github.com' and url.path.lower().startswith('/kaiak808/bureau/'):
                route=url.path.split('/')[3].lower()
                # Release, PR and other GitHub navigation links are not file links.
                navigation=('actions','activity','archive','branches','commit','commits','compare','deployments',
                            'discussions','forks','graphs','issues','labels','milestones','network','projects',
                            'pull','pulls','releases','security','settings','stargazers','tags','watchers','wiki')
                if route and route not in navigation:
                    match=re.fullmatch(r'/KaiaK808/bureau/(blob|tree)/([^/]+)/(.+)',url.path,re.I)
                    assert url.scheme=='https' and match,(target,link,'expected pinned-ref repository link')
                    kind,ref,path=match.groups()
                    assert unquote(ref).strip(),(target,link,'missing ref')
                    resolved=(root/unquote(path)).resolve()
                    assert resolved.is_relative_to(root) and resolved.exists(),(target,link,'missing repository path')
                    assert (resolved.is_dir() if kind.lower()=='tree' else resolved.is_file()),(target,link,'wrong repository link kind')
            if url.scheme or url.netloc or link.startswith('#'):continue
            resolved=(target.parent/unquote(url.path)).resolve()
            assert resolved.is_relative_to(site),(target,link,'relative link leaves docs/site')
            assert resolved.exists(),(target,link)

for target in sorted(site.rglob('*.html')):
    Links().feed(target.read_text())
assert '<td><code>25</code></td>' in (site/'exit-codes.html').read_text()
print('PASS rendered docs match canonical sources, site links stay inside docs/site and pinned repository paths resolve')
PY

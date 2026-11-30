#!/usr/bin/env python3
"""Regenerate the static field manual from canonical Markdown (requires Pandoc)."""
import argparse
import hashlib
import html
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

ROOT=Path(__file__).resolve().parents[1]
SITE=ROOT/'docs/site'
REPOSITORY='https://github.com/KaiaK808/bureau'


def sources():
    return {ROOT/'README.md':SITE/'index.html', **{p:SITE/(p.stem.lower()+'.html') for p in (ROOT/'docs').glob('*.md') if p.name != 'CODEX-SUPPORT-PLAN.md'}}


def rewrite_link(value, source, target, pages, ref, attribute='href'):
    url=urlsplit(value)
    if not value or url.scheme or url.netloc or value.startswith(('#','/')):
        return value
    path=unquote(url.path)
    query=url.query
    # Template navigation/assets are already site-relative.
    if path in ('assets/colors_and_type.css','assets/docs.css') or path in {p.name for p in pages.values()}:
        destination=target.parent/path
        if not destination.exists() and destination not in pages.values():
            raise ValueError('Missing site link: '+value)
    else:
        resolved=(source.parent/path).resolve()
        if not resolved.exists() or not resolved.is_relative_to(ROOT):
            raise ValueError('Invalid repository link in '+str(source.relative_to(ROOT))+': '+value)
        destination=pages.get(resolved,resolved)
    if destination.is_relative_to(SITE):
        rewritten=quote(os.path.relpath(destination,target.parent),safe='/')
    else:
        kind='tree' if destination.is_dir() else 'blob'
        rewritten=REPOSITORY+'/'+kind+'/'+quote(ref,safe='')+'/'+quote(destination.relative_to(ROOT).as_posix(),safe='/')
        if kind=='blob' and attribute=='src':
            # Embedded files need the file bytes rather than GitHub's HTML viewer.
            query=urlencode([(key,value) for key,value in parse_qsl(query,keep_blank_values=True) if key!='raw']+[('raw','true')])
    return urlunsplit(('', '', rewritten, query, url.fragment))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ref',default='main',help='GitHub ref for repository links (default: main)')
    args=parser.parse_args()
    if not args.ref or args.ref.strip()!=args.ref:
        parser.error('--ref must be non-empty and have no surrounding whitespace')
    pages=sources()
    for source, target in pages.items():
        rendered=subprocess.check_output(['pandoc',str(source),'--from=gfm','--to=html5','--standalone',
            '--template',str(ROOT/'scripts/docs-page.html'),'--metadata','pagetitle='+source.stem,
            '--metadata','sourcehash='+hashlib.sha256(source.read_bytes()).hexdigest()],text=True)
        def link(match):
            attribute, raw=match.groups(); value=html.unescape(raw)
            rewritten=rewrite_link(value,source,target,pages,args.ref,attribute)
            return attribute+'="'+html.escape(rewritten,quote=True)+'"'
        rendered=re.sub(r'(href|src)="([^"]+)"',link,rendered)
        target.write_text(rendered)
        print(target.relative_to(ROOT))


if __name__=='__main__': main()

#!/usr/bin/env python3
"""Regenerate the static field manual from canonical Markdown (requires Pandoc)."""
import argparse
import hashlib
import html
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

ROOT=Path(__file__).resolve().parents[1]
SITE=ROOT/'docs/site'
STYLESHEETS=('assets/colors_and_type.css','assets/docs.css')
REPOSITORY='https://github.com/KaiaK808/bureau'


def sources():
    return {ROOT/'README.md':SITE/'index.html', **{p:SITE/(p.stem.lower()+'.html') for p in (ROOT/'docs').glob('*.md') if p.name != 'CODEX-SUPPORT-PLAN.md'}}


def source_hash(repository,source):
    # Hash each input separately so the boundaries between files are unambiguous.
    inputs=(source,repository/'scripts/docs-page.html',repository/'scripts/render_docs.py')
    return hashlib.sha256(b''.join(hashlib.sha256(path.read_bytes()).digest() for path in inputs)).hexdigest()


def preview_directory(value):
    given=Path(value)
    # A '..' after a missing or linked component can hide a symlink from lstat,
    # so the spelled path may not climb at all.
    if '..' in given.parts:
        raise argparse.ArgumentTypeError("must not contain '..'")
    # Without '..', abspath only drops '.' components and trailing slashes.
    spelled=Path(os.path.abspath(given))
    if not spelled.name:
        raise argparse.ArgumentTypeError('must name a directory')
    try:
        # Ancestors may be symlinks (macOS /tmp and /var are), but they must
        # resolve to an existing directory; a dangling link cannot hide a climb.
        parent=spelled.parent.resolve(strict=True)
    except (OSError,RuntimeError) as error:
        raise argparse.ArgumentTypeError(f'parent directory must exist: {error}') from error
    if not parent.is_dir():
        raise argparse.ArgumentTypeError('parent must be a directory')
    path=parent/spelled.name
    if path.is_symlink():
        raise argparse.ArgumentTypeError('must not be a symlink')
    try:
        # A case-insensitive filesystem can spell the same checkout several ways.
        for parent in (path,*path.parents):
            try:
                if parent.samefile(ROOT):
                    raise argparse.ArgumentTypeError('must be outside the repository checkout')
            except FileNotFoundError:
                continue
        if path.exists():
            if not path.is_dir():
                raise argparse.ArgumentTypeError('must be a directory')
            if any(path.iterdir()):
                raise argparse.ArgumentTypeError('directory must be empty')
    except (OSError,RuntimeError) as error:
        raise argparse.ArgumentTypeError(str(error)) from error
    return path


def validate_ref(ref):
    # One URL segment avoids ambiguous GitHub routes and encoded separators.
    if (not re.fullmatch(r'[A-Za-z0-9._-]+', ref) or ref in ('.', '..')
            or subprocess.run(['git', 'check-ref-format', '--allow-onelevel', ref],
                              capture_output=True, timeout=10).returncode):
        raise ValueError('--ref must be a URL-safe single-component Git ref (letters, digits, dot, underscore or hyphen; no dot segments)')


def tracked_tree():
    records=subprocess.check_output(['git', '-C', str(ROOT), 'ls-files', '-s', '-z'], timeout=10)
    # Against the empty tree, every real index entry is an addition; Git hides intent-to-add entries by their flag, including those with the same blob as staged empty files.
    empty_tree=subprocess.check_output(['git', '-C', str(ROOT), 'hash-object', '-t', 'tree', '--stdin'], input=b'', timeout=10).strip()
    publishable=set(subprocess.check_output(['git', '-C', str(ROOT), 'diff', '--cached', '--name-only', '-z', '--diff-filter=A', '--ita-invisible-in-index', empty_tree.decode('ascii')], timeout=10).split(b'\0'))
    tree={'.':'tree'}
    for record in records.split(b'\0'):
        if record:
            metadata, path=record.split(b'\t',1)
            mode, _, stage=metadata.split()
            if stage!=b'0':
                raise ValueError('Unmerged Git index entry: '+os.fsdecode(path))
            if path not in publishable:
                continue
            path=Path(os.fsdecode(path))
            tree[path.as_posix()]='commit' if mode==b'160000' else 'blob'
            for parent in path.parents:
                tree[parent.as_posix()]='tree'
    return tree


def rewrite_link(value, source, target, pages, ref, attribute='href', tree=None):
    url=urlsplit(value)
    if url.netloc.lower()=='github.com' and url.path.lower().startswith('/kaiak808/bureau/'):
        match=re.fullmatch(r'/KaiaK808/bureau/(blob|tree)/([^/]+)/(.+)',url.path)
        if url.path.split('/')[3].lower() in ('blob','tree') and not match:
            raise ValueError('Expected a pinned-ref repository file or directory link: '+value)
        if match:
            kind, pinned_ref, path=match.groups()
            validate_ref(pinned_ref)
            tree=tracked_tree() if tree is None else tree
            if url.scheme!='https' or tree.get(unquote(path))!=kind:
                raise ValueError('Invalid tracked repository target: '+value)
            if attribute=='src':
                if kind!='blob':
                    raise ValueError('Embedded repository target must be a blob: '+value)
                query=urlencode([(key,value) for key,value in parse_qsl(url.query,keep_blank_values=True) if key!='raw']+[('raw','true')])
                return urlunsplit((url.scheme,url.netloc,url.path,query,url.fragment))
    if not value or url.scheme or url.netloc or not url.path or value.startswith('/'):
        return value
    path=unquote(url.path)
    query=url.query
    # Template navigation/assets are already site-relative.
    if path in STYLESHEETS or path in {p.name for p in pages.values()}:
        destination=target.parent/path
        if not destination.exists() and destination not in pages.values():
            raise ValueError('Missing site link: '+value)
    else:
        # Normalize dot components without following filesystem aliases or symlinks.
        resolved=Path(os.path.abspath(source.parent/path))
        # The offline copy lives in the repository. Site navigation uses index.html.
        if resolved==SITE/'index.html' and attribute=='href':
            resolved=SITE
        tree=tracked_tree() if tree is None else tree
        kind=tree.get(resolved.relative_to(ROOT).as_posix()) if resolved.is_relative_to(ROOT) else None
        if kind not in ('blob','tree'):
            raise ValueError('Invalid repository link in '+str(source.relative_to(ROOT))+': '+value)
        destination=pages.get(resolved,resolved)
    if destination!=SITE and destination.is_relative_to(SITE):
        rewritten=quote(os.path.relpath(destination,target.parent),safe='/')
    else:
        rewritten=REPOSITORY+'/'+kind+'/'+quote(ref,safe='')+'/'+quote(destination.relative_to(ROOT).as_posix(),safe='/')
        if kind=='blob' and attribute=='src':
            # Embedded files need the file bytes rather than GitHub's HTML viewer.
            query=urlencode([(key,value) for key,value in parse_qsl(query,keep_blank_values=True) if key!='raw']+[('raw','true')])
        elif attribute=='src':
            raise ValueError('Embedded repository target must be a blob: '+value)
    return urlunsplit(('', '', rewritten, query, url.fragment))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ref',default='main',help='GitHub ref for repository links (default: main)')
    parser.add_argument('--output-dir',type=preview_directory,default=SITE,
                        help="New or empty directory outside the checkout under an existing parent; the path may not contain '..' or end in a symlink (default: docs/site)")
    args=parser.parse_args()
    try:
        validate_ref(args.ref)
    except ValueError as error:
        parser.error(str(error))
    pages=sources()
    tree=tracked_tree()
    # Only the write destination changes for a preview or Pages deployment.
    output=args.output_dir
    if output!=SITE:
        (output/'assets').mkdir(parents=True)
        for sheet in STYLESHEETS:
            shutil.copyfile(SITE/sheet,output/sheet)
    for source, target in pages.items():
        rendered=subprocess.check_output(['pandoc',str(source),'--from=gfm','--to=html5','--standalone',
            '--template',str(ROOT/'scripts/docs-page.html'),'--metadata','pagetitle='+source.stem,
            '--metadata','sourcehash='+source_hash(ROOT,source)],text=True)
        def link(match):
            attribute, raw=match.groups(); value=html.unescape(raw)
            rewritten=rewrite_link(value,source,target,pages,args.ref,attribute,tree)
            return attribute+'="'+html.escape(rewritten,quote=True)+'"'
        rendered=re.sub(r'(href|src)="([^"]+)"',link,rendered)
        destination=output/target.name
        destination.write_text(rendered)
        print(destination.relative_to(ROOT) if destination.is_relative_to(ROOT) else destination)


if __name__=='__main__': main()

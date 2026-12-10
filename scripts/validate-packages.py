#!/usr/bin/env python3
"""Validate module/boot namespaces before artifacts are uploaded or installed."""
import pathlib, re, subprocess, sys

def tar(*args):
    return subprocess.check_output(['bsdtar',*map(str,args)],text=True)

def check(ok,msg):
    if not ok: raise SystemExit(msg)

def read_pkg(path):
    entries=tar('-tf',path).splitlines()
    lookup={s.removeprefix('./'):s for s in entries}
    metadata={}
    for line in tar('-xOf',path,lookup['.PKGINFO']).splitlines():
        if ' = ' in line:
            k,v=line.split(' = ',1);metadata.setdefault(k,[]).append(v)
    return lookup,metadata

def main(folder):
    files=sorted(folder.glob('*.pkg.tar.zst'))
    check(len(files)==2,'expected exactly two packages')
    pkgs={}
    for f in files:
        paths,m=read_pkg(f)
        name=m['pkgname'][0]
        check(name not in pkgs and name in ('linux618-hasee','linux618-hasee-headers'),'unexpected package '+name)
        check(m.get('arch')==['x86_64'],'wrong package architecture')
        check(not m.get('replaces') and not m.get('conflict'),'unexpected replaces/conflicts')
        for p in paths:
            check(not p.startswith('/') and '..' not in p.split('/'),'unsafe file '+p)
            if p.endswith('/'):continue
            if p.startswith(('boot/','etc/mkinitcpio.d/','usr/src/')):
                check('hasee' in p,'possible stock file collision '+p)
        pkgs[name]=(f,paths,m)
    k,kpaths,km=pkgs['linux618-hasee']; h,hpaths,hm=pkgs['linux618-hasee-headers']
    check(km['pkgver']==hm['pkgver'],'version mismatch')
    bases=[p for p in kpaths if re.fullmatch(r'usr/lib/modules/[^/]+/pkgbase',p)]
    check(len(bases)==1,'module release is ambiguous')
    base=bases[0].removesuffix('/pkgbase'); release=base.split('/')[-1]
    check(re.fullmatch(r'6\.18\.\d+[-A-Za-z0-9._]*-hasee',release) is not None,'unexpected release '+release)
    check(tar('-xOf',k,kpaths[base+'/pkgbase']).strip()=='linux618-hasee','wrong pkgbase')
    check(tar('-xOf',k,kpaths[base+'/kernelbase']).strip()=='6.18-hasee-x86_64','wrong kernelbase')
    check(base+'/vmlinuz' in kpaths,'vmlinuz missing')
    for suffix in ('Makefile','.config','Module.symvers','arch/x86/Makefile'):
        check(base+'/build/'+suffix in hpaths,'headers missing '+suffix)
    makefile=tar('-xOf',h,hpaths[base+'/build/arch/x86/Makefile'])
    check('-march=sandybridge -mtune=sandybridge' in makefile,'wrong compiler CPU target in packaged headers')
    for paths in (kpaths,hpaths):
        for p in paths:
            if p.startswith('usr/lib/modules/') and not p.endswith('/'):
                check(p.startswith(base+'/'),'foreign modules path '+p)
    print(release)

if __name__=='__main__': main(pathlib.Path(sys.argv[1]))

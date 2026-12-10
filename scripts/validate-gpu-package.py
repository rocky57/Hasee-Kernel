#!/usr/bin/env python3
"""Check both physical graphics drivers are present in the finished custom kernel package."""
import pathlib
import re
import subprocess
import sys


def missing_drivers(entries,builtin):
    missing=[]
    for driver in ('i915','nouveau'):
        pattern=re.compile(r'(?:^|/)'+driver+r'\.ko(?:\.(?:zst|xz|gz))?$')
        if not any(pattern.search(p) and '/kernel/drivers/gpu/drm/' in '/'+p.lstrip('./') for p in entries) and not any(pattern.search(p) and '/drivers/gpu/drm/' in '/'+p for p in builtin):
            missing.append(driver)
    return missing


def main(folder):
    files=list(folder.glob('linux618-hasee-[0-9]*.pkg.tar.zst'))
    if len(files)!=1:
        raise SystemExit('Expected one custom kernel package (not headers)')
    path=files[0]
    entries=subprocess.check_output(['bsdtar','-tf',str(path)],text=True).splitlines()
    builtin=[]
    names=[p for p in entries if re.fullmatch(r'(?:\./)?usr/lib/modules/[^/]+/modules\.builtin',p)]
    if len(names)==1:
        builtin=subprocess.check_output(['bsdtar','-xOf',str(path),names[0]],text=True).splitlines()
    missing=missing_drivers(entries,builtin)
    if missing:
        raise SystemExit('GPU drivers missing from package: '+', '.join(missing))
    print('PASS: i915 and nouveau present in packaged kernel (not a hardware test)')


if __name__=='__main__':
    main(pathlib.Path(sys.argv[1]))

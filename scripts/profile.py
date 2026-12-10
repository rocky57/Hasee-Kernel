#!/usr/bin/env python3
"""Apply an explicit CPU target and audited config changes to upstream recipe."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PROFILE = json.loads((ROOT / 'config/performance.json').read_text())
CUSTOM = 'linux618-hasee'


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def config_dict(text):
    result = {}
    for line in text.splitlines():
        if m := re.fullmatch(r'CONFIG_(\w+)=(.*)', line):
            result[m[1]] = m[2]
        elif m := re.fullmatch(r'# CONFIG_(\w+) is not set', line):
            result[m[1]] = 'n'
    return result


def apply_config(text):
    for k, v in PROFILE.items():
        line = f'# CONFIG_{k} is not set' if v == 'n' else f'CONFIG_{k}={v}'
        text, count = re.subn(rf'(?m)^(?:CONFIG_{k}=.*|# CONFIG_{k} is not set)$', lambda m: line, text)
        require(count <= 1, f'duplicate config {k}')
        if count == 0 and v != 'n':
            text = text.rstrip('\n') + '\n' + line + '\n'
    return text


def once(text, regex, replacement):
    text, count = re.subn(regex, lambda m: replacement, text)
    require(count == 1, f'upstream recipe changed: {regex}, matches={count}')
    return text


def recipe_text(text, old, new):
    text = once(text, r'(?m)^_kernelname=.*$', '_kernelname=-hasee')
    text = once(text, r'(?m)^pkgbase=.*$', 'pkgbase=linux618-hasee')
    require('${_basekernel}-${CARCH}' in text, 'upstream kernelbase name changed')
    text = text.replace('${_basekernel}-${CARCH}', '${_basekernel}-hasee-${CARCH}')
    # Do not let a custom kernel supersede any pre-existing package.
    text = re.sub(r'(?ms)^[ \t]*replaces=\([^)]*\)', '  replaces=()', text)
    updated = 0
    for algorithm in ('md5','sha1','sha224','sha256','sha384','sha512','blake2b'):
        a, b = [hashlib.new(algorithm, x).hexdigest() for x in (old,new)]
        text, count = re.subn(r'(?<![0-9a-fA-F])'+a+r'(?![0-9a-fA-F])', b, text, flags=re.I)
        updated += count
    require(updated > 0, 'original local config checksum not found; no bypass')
    return text


def srcinfo(text):
    """Parse makepkg metadata, including blank values and repeated keys.

    Never silently discard malformed metadata or split a value containing '='.
    Empty optional values are preserved; validators decide whether they are valid.
    """
    result = {}
    for lineno,line in enumerate(text.splitlines(),1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        m = re.fullmatch(r'[ \t]*([A-Za-z0-9_]+)[ \t]*=[ \t]*(.*)',line)
        require(m is not None, f'malformed SRCINFO line {lineno}: {line[:160]!r}')
        k,v = m.groups()
        result.setdefault(k,[]).append(v.rstrip(' \t'))
    return result


def check_srcinfo(p):
    a,b = [srcinfo((p/f).read_text()) for f in ('.SRCINFO.original','.SRCINFO.hasee')]
    require(b.get('pkgbase') == [CUSTOM], 'wrong pkgbase')
    require(set(b.get('pkgname',[])) == {CUSTOM,CUSTOM+'-headers'}, 'wrong package names')
    for key in ('pkgver','pkgrel'):
        require(len(a.get(key,[])) == 1 and len(b.get(key,[])) == 1
                and bool(a[key][0]) and a[key] == b[key], f'invalid or changed {key}')
    require(re.fullmatch(r'6\.18\.\d+', b['pkgver'][0]), 'not 6.18 stable')
    require(len(b.get('pkgname',[])) == 2, 'duplicate package name')
    old,new = [(p/f).read_bytes() for f in ('config.original','config')]
    # Compare in both directions. New keys are not permitted to sneak in new
    # sources, signing keys or checksum arrays. Existing upstream SKIP entries
    # are preserved, never introduced by the adapter.
    for k in sorted(a.keys() | b.keys()):
        v = a.get(k,[])
        if k == 'source' or k.startswith('source_') or k == 'validpgpkeys':
            require(b.get(k,[]) == v, f'upstream sources/keys changed: {k}')
            require(all(v), f'empty source/signing-key value: {k}')
        if re.match(r'^(md5|sha1|sha224|sha256|sha384|sha512|b2)sums(?:_|$)',k):
            algo=k.split('sums')[0]; algo='blake2b' if algo=='b2' else algo
            x,y=[hashlib.new(algo,z).hexdigest() for z in (old,new)]
            require(all(v), f'empty checksum: {k}')
            require(b.get(k,[]) == [y if i.lower()==x else i for i in v], f'unexpected checksum change {k}')
        if k == 'replaces' or k.startswith('replaces_'):
            require(not any(b.get(k,[])), 'custom package must not replace others: '+k)
    print('PASS: independent packages and unchanged upstream source verification')


def patch_cpu(text):
    # Only the non-native C target is modified. Rust remains generic x86-64.
    pattern = r'(?m)^([ \t]*KBUILD_CFLAGS[ \t]*\+=[ \t]*)-march=x86-64[ \t]+-mtune=generic[ \t]*$'
    text, n = re.subn(pattern, r'\g<1>-march=sandybridge -mtune=sandybridge', text)
    require(n == 1, 'x86 compiler-target line changed; cannot guarantee target CPU')
    return text


def validate(text):
    cfg = config_dict(text)
    exact = {'X86_NATIVE_CPU':'n','MAXSMP':'n','NR_CPUS':'8','NUMA_BALANCING':'n',
        'PREEMPT':'y','PREEMPT_DYNAMIC':'y','NO_HZ_IDLE':'y','NO_HZ_FULL':'n','HZ':'300',
        'TRANSPARENT_HUGEPAGE_MADVISE':'y','ZSWAP_COMPRESSOR_DEFAULT_LZ4':'y',
        'LOCALVERSION':'"-hasee"','X86_64':'y','SMP':'y','MODULES':'y',
        'CPU_MITIGATIONS':'y','X86_INTEL_PSTATE':'y','HIGH_RES_TIMERS':'y',
        'ZSWAP':'y','IOSCHED_BFQ':'y','IKCONFIG_PROC':'y','DEBUG_INFO_BTF':'y',
        'SUSPEND':'y','HIBERNATION':'y','USB_STORAGE_REALTEK':'m',
        'REALTEK_AUTOPM':'n','ACPI_FAN':'y','ACPI_EC':'y','ACPI_TABLE_UPGRADE':'y'}
    for k,v in exact.items():
        require(cfg.get(k,'n') == v, f'final config: {k}={cfg.get(k)} expected {v}')
    for k in ('BTRFS_FS','SATA_AHCI','BLK_DEV_SD','DRM_I915','DRM_NOUVEAU','ATH9K','ATL1C',
              'SND_HDA_INTEL','USB_STORAGE','USB_UAS','USB_XHCI_HCD','KVM_INTEL',
              'SENSORS_CORETEMP','INTEL_POWERCLAMP','USB_VIDEO_CLASS','ZRAM','ACPI_THERMAL'):
        require(cfg.get(k) in ('m','y'), f'missing hardware/thermal driver {k}')
    require(cfg.get('MODULE_SIG_FORCE','n') == 'n', 'unexpected forced module signature policy')
    if cfg.get('DEBUG_INFO_COMPRESSED_ZSTD') != 'y':
        print('WARNING: toolchain did not enable compressed DWARF; build may use more space')
    print('PASS: final config, security, BTF, storage, graphics, network and power drivers')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=['recipe','srcinfo','cpu','validate'])
    p.add_argument('path', type=Path)
    p.add_argument('--report', type=Path)
    a=p.parse_args()
    if a.action == 'recipe':
        recipe,config = a.path/'PKGBUILD',a.path/'config'
        old=config.read_bytes(); new=apply_config(old.decode()).encode()
        updated=recipe_text(recipe.read_text(),old,new)
        (a.path/'config.original').write_bytes(old)
        config.write_bytes(new); recipe.write_text(updated)
        if a.report:
            a.report.mkdir(parents=True,exist_ok=True)
            (a.report/'config-diff.txt').write_text(''.join(difflib.unified_diff(old.decode().splitlines(True),new.decode().splitlines(True),fromfile='manjaro',tofile='hasee')))
    elif a.action=='srcinfo': check_srcinfo(a.path)
    elif a.action=='cpu':
        f=a.path/'arch/x86/Makefile'; old=f.read_text(); new=patch_cpu(old); f.write_text(new)
        if a.report:
            (a.report/'cpu-target.patch').write_text(''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='a/arch/x86/Makefile',tofile='b/arch/x86/Makefile')))
    else: validate(a.path.read_text())

if __name__ == '__main__': main()

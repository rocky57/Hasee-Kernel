import hashlib
import importlib.util
from pathlib import Path
import unittest
import tempfile
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
def load(name,file):
    s=importlib.util.spec_from_file_location(name,ROOT/'scripts'/file)
    m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
p=load('hasee_profile','profile.py')
v=load('hasee_packages','validate-packages.py')

class ProfileTests(unittest.TestCase):
    def test_overlay(self):
        cfg=p.apply_config('CONFIG_MAXSMP=y\nCONFIG_NR_CPUS=8192\nCONFIG_CPU_MITIGATIONS=y\nCONFIG_DRM_I915=m\nCONFIG_X86_NATIVE_CPU=y\n')
        c=p.config_dict(cfg)
        self.assertEqual(c['NR_CPUS'],'8')
        self.assertEqual(c['MAXSMP'],'n')
        self.assertEqual(c['X86_NATIVE_CPU'],'n')
        self.assertEqual(c['CPU_MITIGATIONS'],'y')
        self.assertEqual(c['DRM_I915'],'m')
        self.assertEqual(c['PREEMPT'],'y')
    def test_recipe(self):
        old=b'CONFIG_NR_CPUS=8192\n'; new=p.apply_config(old.decode()).encode()
        original=('_kernelname=-MANJARO\npkgbase=linux${_basever}\nsource=(url config)\nsha256sums=("'+ 'a'*64+'" "'+hashlib.sha256(old).hexdigest()+'")\n'
          'echo "${_basekernel}-${CARCH}"\n  replaces=(\n virtualbox-guest-modules\n wireguard\n )\n')
        out=p.recipe_text(original,old,new)
        self.assertIn('pkgbase=linux618-hasee',out)
        self.assertIn('${_basekernel}-hasee-${CARCH}',out)
        self.assertIn('a'*64,out)
        self.assertIn(hashlib.sha256(new).hexdigest(),out)
        self.assertNotIn(hashlib.sha256(old).hexdigest(),out)
        self.assertIn('replaces=()',out)
        with self.assertRaises(ValueError): p.recipe_text(original,old+b'bad',new)
    def test_cpu_target(self):
        old='ifdef CONFIG_X86_NATIVE_CPU\nKBUILD_CFLAGS += -march=native\nelse\n        KBUILD_CFLAGS += -march=x86-64 -mtune=generic\nKBUILD_RUSTFLAGS += -Ctarget-cpu=x86-64 -Ztune-cpu=generic\nendif\n'
        new=p.patch_cpu(old)
        self.assertIn('-march=sandybridge -mtune=sandybridge',new)
        self.assertIn('-Ctarget-cpu=x86-64',new)
        with self.assertRaises(ValueError): p.patch_cpu(new)
    def test_srcinfo(self):
        with tempfile.TemporaryDirectory() as d:
            q=Path(d); a=b'a';b=b'b'
            (q/'config.original').write_bytes(a);(q/'config').write_bytes(b)
            base='pkgver = 6.18.66\npkgrel = 1\nsource = url\nsource = config\nsha256sums = '+'a'*64+'\nsha256sums = '
            (q/'.SRCINFO.original').write_text('pkgbase = linux618\n'+base+hashlib.sha256(a).hexdigest()+'\npkgname = linux618\n')
            good='pkgbase = linux618-hasee\n'+base+hashlib.sha256(b).hexdigest()+'\npkgname = linux618-hasee\npkgname = linux618-hasee-headers\n'
            (q/'.SRCINFO.hasee').write_text(good);p.check_srcinfo(q)
            (q/'.SRCINFO.hasee').write_text(good.replace('source = url','source = other'))
            with self.assertRaises(ValueError):p.check_srcinfo(q)

class PackageTests(unittest.TestCase):
    def test_separate_boot_namespace(self):
        with tempfile.TemporaryDirectory() as d:
            q=Path(d);k=q/'linux618-hasee-6.18.66-1-x86_64.pkg.tar.zst';h=q/'linux618-hasee-headers-6.18.66-1-x86_64.pkg.tar.zst';k.touch();h.touch()
            release='6.18.66-1-hasee';base='usr/lib/modules/'+release+'/'
            kp={x:x for x in (base+'pkgbase',base+'kernelbase',base+'vmlinuz','boot/linux618-hasee-x86_64.kver')}
            hp={base+'build/'+x:base+'build/'+x for x in ('Makefile','.config','Module.symvers','arch/x86/Makefile')}
            def read(f):
                return (kp if f==k else hp,{'pkgname':['linux618-hasee' if f==k else 'linux618-hasee-headers'],'arch':['x86_64'],'pkgver':['6.18.66-1']})
            def tar(*args):
                return {'pkgbase':'linux618-hasee','kernelbase':'6.18-hasee-x86_64','Makefile':'-march=sandybridge -mtune=sandybridge'}[args[-1].split('/')[-1]]
            with patch.object(v,'read_pkg',read),patch.object(v,'tar',tar):
                v.main(q)
                kp['boot/vmlinuz-6.18-x86_64']='boot/vmlinuz-6.18-x86_64'
                with self.assertRaises(SystemExit): v.main(q)

if __name__=='__main__':unittest.main()

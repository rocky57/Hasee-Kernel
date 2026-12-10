"""GPU policy tests, including no false NVIDIA success and no fixed DRM number."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]

def load(name,file):
    spec=importlib.util.spec_from_file_location(name,ROOT/'scripts'/file)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod

gpu=load('gpu','Hasee-GPU.py')
pkg=load('gpu_pkg','validate-gpu-package.py')

def fake():
    return {'intel':dict(pci='0000:00:02.0',driver='i915',cards=['/dev/dri/card7'],render=['/dev/dri/renderD130']),
            'nvidia':dict(pci='0000:01:00.0',driver='nouveau',cards=['/dev/dri/card3'],render=['/dev/dri/renderD131'])}

class GPU(unittest.TestCase):
    def test_renderer_actual(self):
        for name,expected in [('NVC3','nvidia'),('GeForce GT 555M/PCIe/SSE2','nvidia'),
                              ('Mesa Intel(R) HD Graphics 3000 (SNB GT2)','intel'),('llvmpipe (LLVM 21)','unverified'),
                              ('zink NVIDIA','unverified'),('','unverified'),('softpipe','unverified')]:
            with self.subTest(name=name):
                self.assertEqual(gpu.kind(gpu.renderer('OpenGL renderer string: '+name)),expected)
        self.assertIsNone(gpu.renderer('NVIDIA driver installed'))
    def test_exact_pci_prime(self):
        prefix,e,backend=gpu.route('nvidia',fake(),{'DISPLAY':':1','DRI_PRIME':'0','LIBGL_ALWAYS_SOFTWARE':'1'})
        self.assertEqual(prefix,[])
        self.assertEqual(backend,'nouveau-prime')
        self.assertEqual(e['DRI_PRIME'],'pci-0000_01_00_0')
        self.assertNotIn('LIBGL_ALWAYS_SOFTWARE',e)
    def test_intel_route(self):
        self.assertEqual(gpu.route('intel',fake(),{'DISPLAY':':1'})[1]['DRI_PRIME'],'pci-0000_00_02_0')
    def test_legacy_only_glx(self):
        g=fake();g['nvidia']['driver']=None;g['nvidia']['render']=[]
        self.assertIsNone(gpu.route('nvidia',g,{},which=lambda _:True))
        self.assertEqual(gpu.route('nvidia',g,{'DISPLAY':':1'},which=lambda _:True)[0],['optirun'])
        self.assertIsNone(gpu.desktop_order(g))
    def test_legacy_driver_no_whole_wayland(self):
        g=fake();g['nvidia']['driver']='nvidia'
        self.assertIsNone(gpu.desktop_order(g))
    def test_order_and_missing_nodes(self):
        g=fake();self.assertEqual(gpu.desktop_order(g),'/dev/dri/card3:/dev/dri/card7')
        g['intel']['render']=[];self.assertIsNone(gpu.desktop_order(g))
    def test_ambiguous_card_nodes_rejected(self):
        g=fake();g['nvidia']['cards'].append('/dev/dri/card6');self.assertIsNone(gpu.desktop_order(g))
    def test_auto_fallback_and_strict(self):
        def probe(target,_):
            return ({'ok':target=='intel'},([],{},'intel') if target=='intel' else None)
        ac={'ac':True,'cpu_max_c':60}
        self.assertIsNone(gpu.choose('performance',fake(),probe,ac)[0])
        self.assertIsNone(gpu.choose('hybrid',fake(),probe,ac)[0])
        self.assertEqual(gpu.choose('auto',fake(),probe,ac)[0][2],'intel')
        self.assertEqual(len(gpu.choose('auto',fake(),probe,ac)[1]),2)
    def test_auto_power_policy(self):
        for p in ({'ac':False,'cpu_max_c':30},{'ac':True,'cpu_max_c':85},{'ac':True,'cpu_max_c':None},{'ac':None,'cpu_max_c':30}):
            self.assertEqual(gpu.auto_candidates(p)[0],['intel'])
        self.assertEqual(gpu.auto_candidates({'ac':True,'cpu_max_c':60})[0],['nvidia','intel'])
    def test_explicit_not_temperature_blocked(self):
        r=gpu.choose('performance',fake(),lambda t,g:({'ok':True},([],{},t)),{'ac':False,'cpu_max_c':95})
        self.assertEqual(r[0][2],'nvidia')
    def test_probe_rejects_wrong_renderer(self):
        with patch.object(gpu.shutil,'which',return_value='/fake/glxinfo'),patch.object(gpu,'command',return_value=(0,'OpenGL renderer string: Mesa Intel(R) HD Graphics 3000')):
            self.assertFalse(gpu.probe('nvidia',fake(),{'DISPLAY':':1'})[0]['ok'])
    def test_probe_rejects_software_or_failed_command(self):
        for rc,out in [(0,'OpenGL renderer string: llvmpipe'),(1,'OpenGL renderer string: NVC3'),(0,'Accelerated: no\nOpenGL renderer string: NVC3'),(0,'direct rendering: No\nOpenGL renderer string: NVC3')]:
            with patch.object(gpu.shutil,'which',return_value='/fake/glxinfo'),patch.object(gpu,'command',return_value=(rc,out)):
                self.assertFalse(gpu.probe('nvidia',fake(),{'DISPLAY':':1'})[0]['ok'])
    def test_probe_accepts_hardware(self):
        with patch.object(gpu.shutil,'which',return_value='/fake/glxinfo'),patch.object(gpu,'command',return_value=(0,'direct rendering: Yes\nAccelerated: yes\nOpenGL renderer string: NVC3')):
            self.assertTrue(gpu.probe('nvidia',fake(),{'DISPLAY':':1'})[0]['ok'])
    def test_wayland_parser_does_not_accept_other_platform(self):
        data='GBM platform:\nOpenGL core profile renderer: NVC3\nWayland platform:\nOpenGL core profile renderer: Mesa Intel(R) HD Graphics 3000\nX11 platform:\nOpenGL core profile renderer: NVC3\n'
        self.assertEqual(gpu.kind(gpu.wayland_renderer(data)),'intel')
        self.assertIsNone(gpu.wayland_renderer('GBM platform:\nOpenGL core profile renderer: NVC3\n'))
    def test_locale_preserved_for_application(self):
        self.assertEqual(gpu.route('intel',fake(),{'LC_ALL':'pl_PL.UTF-8'})[1]['LC_ALL'],'pl_PL.UTF-8')
    def test_trial_flags(self):
        self.assertTrue(gpu.trial_allowed(gpu.TRIAL_ARGS))
        for bad in ['hasee.nouveau-trial',gpu.TRIAL_ARGS+' nomodeset',gpu.TRIAL_ARGS+' module_blacklist=nouveau',gpu.TRIAL_ARGS+' nouveau.modeset=0',gpu.TRIAL_ARGS.replace('systemd.mask=bumblebeed.service','')]:
            self.assertFalse(gpu.trial_allowed(bad))
    def test_fake_sysfs_no_card_number_assumption(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'pci';dev=Path(d)/'dri';root.mkdir();dev.mkdir()
            for pci,vendor,device,driver,card,render in [('0000:00:02.0','0x8086','0x0126','i915','card9','renderD131'),('0000:01:00.0','0x10de','0x0dce','nouveau','card5','renderD130')]:
                p=root/pci;p.mkdir()
                for k,v in [('vendor',vendor),('device',device),('class','0x030000')]:
                    (p/k).write_text(v)
                (p/'driver').symlink_to('/fake/'+driver)
                (p/'drm').mkdir()
                for n in (card,render):
                    (p/'drm'/n).mkdir();(dev/n).touch()
            found=gpu.devices(root,dev)
            self.assertEqual(found['nvidia']['driver'],'nouveau')
            self.assertEqual(gpu.desktop_order(found),str(dev/'card5')+':'+str(dev/'card9'))
    def test_unrelated_pci_not_selected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'0000:00:02.0';p.mkdir()
            for k,v in [('vendor','0x8086'),('device','0x9999'),('class','0x030000')]:
                (p/k).write_text(v)
            self.assertEqual(gpu.devices(root,root),{})
    def test_gpu_package_compressed(self):
        e=['usr/lib/modules/6.18-hasee/kernel/drivers/gpu/drm/i915/i915.ko.zst','./usr/lib/modules/6.18-hasee/kernel/drivers/gpu/drm/nouveau/nouveau.ko.xz']
        self.assertEqual(pkg.missing_drivers(e,[]),[])
        self.assertEqual(pkg.missing_drivers(e[:1],[]),['nouveau'])
    def test_gpu_package_builtin(self):
        self.assertEqual(pkg.missing_drivers([],['kernel/drivers/gpu/drm/i915/i915.ko','kernel/drivers/gpu/drm/nouveau/nouveau.ko']),[])
        self.assertEqual(pkg.missing_drivers(['random/nouveau.ko'],[]),['i915','nouveau'])
    def test_artifact_wiring(self):
        build=(ROOT/'scripts/build.sh').read_text(); workflow=(ROOT/'.github/workflows/build.yml').read_text()
        self.assertIn('validate-gpu-package.py',build)
        self.assertIn('./Hasee-GPU.py',build)
        self.assertIn('Hasee-GPU-Tools',workflow)
        self.assertLess(workflow.index('Hasee-GPU-Tools'),workflow.index('Build in Manjaro x86_64 container'))
        self.assertIn('python3 ./Hasee-GPU.py install',(ROOT/'scripts/Install-Hasee-Kernel.sh').read_text())

if __name__=='__main__': unittest.main()

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,ROOT/path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
rt=load('runtime','hardware/runtime.py');route=load('route18','scripts/ci-route.py');gpu=load('gpu18','scripts/Hasee-GPU.py')
class Hardware(unittest.TestCase):
    def test_softdep_preserves_other_options(self):
        s='blacklist nouveau\nsoftdep nvidia post: nvidia-uvm nvidia-drm\noptions nvidia foo=1\n'
        n=rt.remove_softdep(s);self.assertNotIn('softdep nvidia post:',n);self.assertIn('blacklist nouveau',n);self.assertIn('options nvidia foo=1',n)
    def test_unknown_softdep_fails(self):
        with self.assertRaises(RuntimeError):rt.remove_softdep('softdep nvidia post: other\n')
    def test_bbswitch_neutral_load(self):
        self.assertIn('load_state=-1 unload_state=1',rt.safe_bbswitch_options('options bbswitch load_state=0 unload_state=0\n'))
    def test_ini_sections(self):
        s='[bumblebeed]\nDriver=\nKeepUnusedXServer=true\n[driver-nvidia]\nPMMethod=auto\n[driver-nouveau]\nPMMethod=auto\n'
        s=rt.set_ini(s,'driver-nvidia','PMMethod','bbswitch');self.assertEqual(rt.get_ini(s,'driver-nvidia','PMMethod'),'bbswitch');self.assertEqual(rt.get_ini(s,'driver-nouveau','PMMethod'),'auto')
    def test_ini_missing_key(self):
        s=rt.set_ini('[bumblebeed]\nDriver=nvidia\n','bumblebeed','KeepUnusedXServer','false');self.assertEqual(rt.get_ini(s,'bumblebeed','KeepUnusedXServer'),'false')
    def test_ini_duplicate_fails(self):
        with self.assertRaises(RuntimeError):rt.set_ini('[bumblebeed]\nDriver=nvidia\nDriver=nouveau\n','bumblebeed','Driver','nvidia')
    def test_xorg_only_secondary(self):
        s='Section "Device"\n Driver "nvidia"\n Option "UseDisplayDevice" "DFP"\nEndSection\nSection "Device"\n Driver "intel"\nEndSection\n';n=rt.secondary_xorg(s);self.assertIn('Option "UseDisplayDevice" "none"',n);self.assertIn('Option "ProbeAllGpus" "false"',n);self.assertIn(' Driver "intel"\nEndSection',n)
    def test_xorg_unknown_fails(self):
        with self.assertRaises(RuntimeError):rt.secondary_xorg('Section "Device"\n Driver "intel"\nEndSection\n')
    def test_kernel_release_guard(self):
        self.assertTrue(rt.release_ok('6.18.67-1-hasee'));self.assertFalse(rt.release_ok('6.18.67-1-MANJARO'));self.assertFalse(rt.release_ok('../x-hasee'))
    def test_rules_target_only_exact_devices(self):
        self.assertIn('ST9500325AS',rt.RULES);self.assertIn('ATTR{queue/rotational}=="1"',rt.RULES);self.assertIn('ATTR{idVendor}=="0bda", ATTR{idProduct}=="0138"',rt.RULES)
    def test_fan_readonly(self):
        s=(ROOT/'hardware/fan/hasee_fan.c').read_text();self.assertIn('acpi_evaluate_integer(NULL, FRSP',s);self.assertIn('DMI_EXACT_MATCH(DMI_BIOS_VERSION, "SU272")',s);self.assertIn('DEVICE_ATTR_RO(fan1_input)',s);self.assertNotIn('acpi_execute_simple_method(',s);self.assertNotIn('ec_write(',s)
    def test_module_wiring(self):
        s=(ROOT/'hardware/build-modules.sh').read_text();self.assertIn('sha256sum -c SHA256SUMS',s);self.assertIn('makepkg --nobuild --nodeps',s);self.assertNotIn('--skipinteg',s);self.assertIn('modinfo -F vermagic',s);self.assertIn('48589295179',(ROOT/'.github/workflows/hardware.yml').read_text())
    def test_hardware_only_route(self):
        self.assertEqual(route.route(['hardware/fan/hasee_fan.c','hardware/runtime.py','.github/workflows/hardware.yml','scripts/ci-route.py','tests/test_hardware.py','scripts/Hasee-GPU.py','README.md']), 'tools')
        self.assertEqual(route.route(['hardware/fan/hasee_fan.c','scripts/build.sh']), 'kernel');self.assertEqual(route.route(['scripts/ci-route.py']), 'kernel');self.assertEqual(route.route(['hardware/unknown']), 'kernel')
    def test_wayland_probe_isolated(self):
        g={'intel':dict(pci='0000:00:02.0',driver='i915',render=['/dev/dri/renderD128'])}
        with patch.object(gpu.shutil,'which',return_value='/fake/eglinfo'),patch.object(gpu.Path,'is_file',return_value=True),patch.object(gpu,'command',return_value=(0,'Wayland platform:\nOpenGL core profile renderer: Mesa Intel(R) HD Graphics 3000\n')) as c:
            info=gpu.probe_wayland('intel',g,{'WAYLAND_DISPLAY':'wayland-0'});self.assertTrue(info['ok']);args,env=c.call_args.args[:2];self.assertEqual(args,['eglinfo','-B','-p','wayland']);self.assertIn('50_mesa.json',env['__EGL_VENDOR_LIBRARY_FILENAMES'])
    def test_write_and_rollback_state(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);f=root/'conf';f.write_text('old');state={'files':[]}
            with patch.object(rt,'store'):
                rt.write_change(state,f,b'new');self.assertEqual(f.read_bytes(),b'new');self.assertEqual(len(state['files']),1);self.assertEqual(rt.sha(f.read_bytes()),state['files'][0]['newsha'])
    def test_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'link';p.symlink_to('/etc/passwd')
            with self.assertRaises(RuntimeError):rt.root_path(p)
if __name__=='__main__':unittest.main()

"""Regression tests: CI decisions, real Git diffs, source cache, mocked ccache."""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT/'scripts'/f'{name}.py')
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


route = load('ci-route')
cache = load('source-cache')


class Routes(unittest.TestCase):
    def test_gpu_only(self):
        self.assertEqual(route.route(['scripts/Hasee-GPU.py','tests/test_gpu.py','README.md']), 'tools')
    def test_docs_only(self):
        self.assertEqual(route.route(['docs/GPU.md','docs/FAST-BUILD.md']), 'tools')
    def test_kernel_config(self):
        self.assertEqual(route.route(['config/performance.json']), 'kernel')
    def test_mixed(self):
        self.assertEqual(route.route(['scripts/Hasee-GPU.py','scripts/build.sh']), 'kernel')
    def test_unknown(self):
        self.assertEqual(route.route(['drivers/new.patch']), 'kernel')
    def test_empty(self):
        self.assertEqual(route.route([]), 'kernel')
    def test_workflow(self):
        self.assertEqual(route.route(['.github/workflows/build.yml']), 'kernel')
    def test_kernel_installer(self):
        self.assertEqual(route.route(['scripts/Install-Hasee-Kernel.sh']), 'kernel')
    def test_all_manual_modes(self):
        for mode in ('tools','kernel','full'):
            self.assertEqual(route.decide('workflow_dispatch',{'inputs':{'mode':mode}},None,ROOT)[0], mode)
    def test_manual_default(self):
        self.assertEqual(route.decide('workflow_dispatch',{},None,ROOT)[0], 'kernel')
    def test_invalid_manual(self):
        with self.assertRaises(ValueError):
            route.decide('workflow_dispatch',{'inputs':{'mode':'other'}},None,ROOT)
    def test_manual_tools_ref(self):
        with self.assertRaises(ValueError):
            route.decide('workflow_dispatch',{'inputs':{'mode':'tools','manjaro_ref':'a'*40}},None,ROOT)
    def test_missing_diff(self):
        self.assertEqual(route.decide('push',{'before':'0'*40},'a'*40,ROOT)[0], 'kernel')
    def test_unknown_commit(self):
        self.assertEqual(route.decide('push',{'before':'a'*40},'b'*40,ROOT)[0], 'kernel')
    def test_real_git_diff_and_rename(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            def git(*args):
                return subprocess.check_output(['git','-C',d,*args],text=True,stderr=subprocess.DEVNULL).strip()
            git('init','-q'); git('config','user.name','Test');git('config','user.email','test@example.test')
            (p/'scripts').mkdir(); (p/'docs').mkdir(); (p/'config').mkdir()
            (p/'scripts/Hasee-GPU.py').write_text('v1')
            (p/'config/performance.json').write_text('{}')
            git('add','.');git('commit','-qm','initial'); old=git('rev-parse','HEAD')
            (p/'scripts/Hasee-GPU.py').write_text('v2');git('commit','-qam','GPU')
            middle=git('rev-parse','HEAD')
            self.assertEqual(route.decide('push',{'before':old},middle,p)[0],'tools')
            git('mv','config/performance.json','docs/performance.json');git('commit','-qm','rename')
            head=git('rev-parse','HEAD')
            self.assertEqual(route.decide('push',{'before':middle},head,p)[0],'kernel')
            self.assertEqual(route.decide('push',{'before':old},head,p)[0],'kernel')


class SourceCache(unittest.TestCase):
    def test_regular_only_and_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); src=root/'src'; src.mkdir(); dst=root/'cache'; out=root/'work'
            (src/'linux.tar.xz').write_bytes(b'abc');(src/'linux.sig').write_bytes(b'sig')
            (src/'broken.part').write_bytes(b'partial');(src/'.secret').write_text('not a source')
            (src/'repo.git').mkdir();(src/'link').symlink_to(src/'linux.tar.xz');(src/'empty').touch()
            self.assertEqual(cache.snapshot(src,dst),(2,6))
            self.assertEqual(cache.copy_downloads(dst,out),(2,6))
            self.assertEqual((out/'linux.tar.xz').read_bytes(),b'abc')
            self.assertEqual({p.name for p in out.iterdir()},{'linux.tar.xz','linux.sig'})
    def test_limit(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);src=p/'src';src.mkdir()
            (src/'a').write_bytes(b'12345');(src/'b').write_bytes(b'12345')
            self.assertEqual(cache.copy_downloads(src,p/'dst',limit=6),(1,5))
    def test_does_not_replace_existing(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);src=p/'src';dst=p/'dst';src.mkdir();dst.mkdir()
            (src/'a').write_bytes(b'old');(dst/'a').write_bytes(b'new')
            self.assertEqual(cache.copy_downloads(src,dst),(0,0));self.assertEqual((dst/'a').read_bytes(),b'new')
    def test_snapshot_replaces_old_cache(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);src=p/'src';dst=p/'dst';src.mkdir();dst.mkdir()
            (src/'new.tar').write_bytes(b'new');(dst/'stale.tar').write_bytes(b'old')
            cache.snapshot(src,dst)
            self.assertEqual({f.name for f in dst.iterdir()},{'new.tar'})
    def test_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);src=p/'src';src.mkdir();dst=p/'dst';dst.symlink_to(src,target_is_directory=True)
            with self.assertRaises(ValueError): cache.snapshot(src,dst)
            with self.assertRaises(ValueError): cache.copy_downloads(src,dst)


class CompilerCache(unittest.TestCase):
    def run_mock(self, fail=False):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);bin=p/'bin';bin.mkdir();work=p/'work';work.mkdir();report=p/'report';report.mkdir()
            c=bin/'ccache';c.write_text('''#!/bin/bash
case "$1" in
--zero-stats) exit "${MOCK_FAIL:-0}";;
--show-stats) echo 'Cacheable calls: 10';;
--print-stats) printf 'direct_cache_hit 7\\npreprocessed_cache_hit 1\\ncache_miss 2\\n';;
*) exit 7;;
esac
''');c.chmod(0o755)
            # Termux is ARM and may not have /usr/bin/gcc. In this test, a mock
            # ccache executable stands in for the real one; the setup is
            # exercised on CI x86_64 where /usr/bin/gcc exists.
            if not Path('/usr/bin/gcc').exists(): self.skipTest('host gcc not present')
            env=dict(os.environ,PATH=str(bin)+':'+os.environ['PATH'],MOCK_FAIL='1' if fail else '0')
            cmd='''set -eu
source "$1"
if setup_ccache "$2" "$3"; then
  [[ $(command -v gcc) == "$2/ccache-wrappers/gcc" ]]
  [[ $CCACHE_COMPILERCHECK == content && $CCACHE_MAXSIZE == 4G ]]
else
  [[ ${HASEE_CCACHE_ACTIVE:-0} == 0 ]]
  [[ $(command -v gcc) != "$2/ccache-wrappers/gcc" ]]
fi
report_ccache "$4"
'''
            result=subprocess.run(['bash','-c',cmd,'bash',str(ROOT/'scripts/ci-cache.sh'),str(work),str(p/'cache'),str(report)],env=env,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr+result.stdout)
            return (report/'ccache-summary.txt').read_text()
    def test_wrappers_and_hit_report(self):
        self.assertIn('cacheable=10 hits=8 misses=2 hit_rate=80.0%',self.run_mock())
    def test_initialization_failure_falls_back(self):
        self.assertIn('not active',self.run_mock(fail=True))


if __name__ == '__main__': unittest.main()

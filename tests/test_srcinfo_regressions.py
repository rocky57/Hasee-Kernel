"""Regression tests for the makepkg 6.18.67-1 empty-field failure."""
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('srcinfo_profile',Path(__file__).resolve().parents[1]/'scripts/profile.py')
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)

class SrcinfoRegressionTests(unittest.TestCase):
    def test_exact_failure(self):
        self.assertEqual(p.srcinfo('\tpkgbase = linux618\n\treplaces = \n'),{'pkgbase':['linux618'],'replaces':['']})
    def test_spacing_crlf(self):
        self.assertEqual(p.srcinfo('\tdepends\t=\tfoo\r\n\tdepends = bar\r\n\tprovides =\r\n'),{'depends':['foo','bar'],'provides':['']})
    def test_values_contain_equals(self):
        self.assertEqual(p.srcinfo('source = https://host/file?x=a=b\nsource = alias::url\n')['source'],['https://host/file?x=a=b','alias::url'])
    def test_comments_and_empty(self):
        self.assertEqual(p.srcinfo(' # comment\n\n\t\n\tdepends = '),{'depends':['']})
    def test_malformed_not_silently_discarded(self):
        with self.assertRaisesRegex(ValueError,'line 2'):
            p.srcinfo('pkgbase = linux618\ninvalid metadata\n')
    def check(self,extra_old='',extra_new='',alter=None):
        with tempfile.TemporaryDirectory() as d:
            q=Path(d); a=b'old config'; b=b'new config'
            (q/'config.original').write_bytes(a);(q/'config').write_bytes(b)
            common='pkgver = 6.18.67\npkgrel = 1\nsource = url\nsource = config\nsha256sums = '+'a'*64+'\nsha256sums = '
            orig='pkgbase = linux618\n'+common+hashlib.sha256(a).hexdigest()+'\npkgname = linux618\n'+extra_old
            custom='pkgbase = linux618-hasee\n'+common+hashlib.sha256(b).hexdigest()+'\npkgname = linux618-hasee\npkgname = linux618-hasee-headers\n'+extra_new
            (q/'.SRCINFO.original').write_text(orig)
            (q/'.SRCINFO.hasee').write_text(alter(custom) if alter else custom)
            p.check_srcinfo(q)
    def test_empty_replaces_allowed(self): self.check('replaces = old-package\n','\treplaces = \n\tprovides =\n')
    def test_missing_replaces_allowed(self): self.check('replaces = old-package\n','')
    def test_nonempty_replaces_rejected(self):
        with self.assertRaisesRegex(ValueError,'must not replace'): self.check(extra_new='replaces = linux618\n')
    def test_arch_replaces_rejected(self):
        with self.assertRaisesRegex(ValueError,'must not replace'): self.check(extra_new='replaces_x86_64 = linux618\n')
    def test_new_source_rejected(self):
        with self.assertRaisesRegex(ValueError,'sources/keys changed'): self.check(extra_new='source_x86_64 = https://bad.test\n')
    def test_new_key_rejected(self):
        with self.assertRaisesRegex(ValueError,'sources/keys changed'): self.check(extra_new='validpgpkeys = ABC\n')
    def test_new_checksum_array_rejected(self):
        with self.assertRaisesRegex(ValueError,'checksum change'): self.check(extra_new='sha512sums_x86_64 = SKIP\n')
    def test_checksum_bypass_rejected(self):
        with self.assertRaisesRegex(ValueError,'checksum change'): self.check(alter=lambda s:s.replace('a'*64,'SKIP'))
    def test_empty_source_rejected(self):
        with self.assertRaisesRegex(ValueError,'empty source'): self.check('source = \n','source = \n')
    def test_missing_version_rejected(self):
        with self.assertRaisesRegex(ValueError,'pkgver'): self.check(alter=lambda s:s.replace('pkgver = 6.18.67\n',''))
    def test_duplicate_package_rejected(self):
        with self.assertRaisesRegex(ValueError,'duplicate package'): self.check(extra_new='pkgname = linux618-hasee\n')

if __name__=='__main__': unittest.main()

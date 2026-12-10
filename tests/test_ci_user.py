import pathlib, subprocess, tempfile, unittest, os

ROOT=pathlib.Path(__file__).resolve().parents[1]
class CIUserTests(unittest.TestCase):
    def run_case(self, mode):
        with tempfile.TemporaryDirectory() as d:
            env=dict(os.environ, CASE=mode, TEST_HOME=d)
            script=r"""
set -euo pipefail
exists=1; created=0
[[ $CASE != missing ]] || exists=0
getent() {
  case "$1:$2" in
    passwd:builder) ((exists)) || return 2; printf 'builder:x:%s:100:CI:%s:/bin/bash\n' "$([[ $CASE == root ]] && echo 0 || echo 1001)" "$TEST_HOME";;
    group:builder) return 2;;
    *) return 2;;
  esac
}
useradd() { (( ! exists )) || return 9; exists=1; created=1; }
id() { if [[ $1 == -gn ]]; then echo users; elif [[ $CASE == root ]]; then echo 0; else echo 1001; fi; }
runuser() { [[ $* == "-u builder -- test -w $TEST_HOME" ]]; }
source "$1"
ensure_builder_user
[[ $BUILDER_HOME == "$TEST_HOME" && $BUILDER_GROUP == users ]]
if [[ $CASE == missing ]]; then [[ $created == 1 ]]; else [[ $created == 0 ]]; fi
"""
            return subprocess.run(['bash','-c',script,'bash',str(ROOT/'scripts/ci-user.sh')],env=env,capture_output=True,text=True)
    def test_existing_user(self):
        r=self.run_case('existing'); self.assertEqual(r.returncode,0,r.stderr)
    def test_create_missing_user(self):
        r=self.run_case('missing'); self.assertEqual(r.returncode,0,r.stderr)
    def test_reject_root_uid(self):
        r=self.run_case('root'); self.assertNotEqual(r.returncode,0)

if __name__=='__main__': unittest.main()

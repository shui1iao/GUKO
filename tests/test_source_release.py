"""Exercise the real source packager in task-owned tiny Git repositories."""
import hashlib
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
ROOT=Path(__file__).resolve().parents[1]

@unittest.skipUnless(shutil.which('git'), 'Source packager runs separately in mandatory CI checkout step with Git; runtime image intentionally has no Git')
class ExactSourceTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        modules=(ROOT/'scripts/runtime_modules.txt').read_text().split()
        self.required={'version.txt','LICENSE','LICENSES/AGPL-3.0.txt','NOTICE-STREAM.md','telegram-bot/bot.py',
                       'telegram-bot/Dockerfile','scripts/build-source.py','scripts/runtime_modules.txt',*modules}
        for name in self.required:
            p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes((ROOT/name).read_bytes());p.chmod(0o644)
        (self.root/'guko.py').chmod(0o755)
        self.git('init','-q');self.git('add','.')
        self.version=(self.root/'version.txt').read_text().strip()
        # Not tracked: cannot accidentally leak into the source archive.
        (self.root/'local-source.tar.gz').write_bytes(b'private generated recursion sentinel')
        (self.root/'.env').write_text('PRIVATE_RUNTIME=must-not-appear\n')
    def git(self,*args):
        return subprocess.check_output(['git','-C',str(self.root),'-c','user.name=t','-c','user.email=t@example.invalid',
                                        '-c','commit.gpgsign=false',*args],text=True).strip()
    def commit(self):self.git('commit','-q','-m','fixture');return self.git('rev-parse','HEAD')
    def build(self,*args):
        return subprocess.run([sys.executable,str(self.root/'scripts/build-source.py'),*args],capture_output=True,text=True)
    def archive(self,label=''):return self.root/f'dist/guko-v{self.version}{label}-source.zip'

    def test_release_archive_is_deterministic_and_reads_only_the_commit(self):
        commit=self.commit();original=(self.root/'auth.py').read_bytes()
        a=self.build('--commit',commit);self.assertEqual(a.returncode,0,a.stderr);first=self.archive().read_bytes()
        # Working tree, index and mode changes after the commit are irrelevant.
        (self.root/'auth.py').write_text('modified = True\n');(self.root/'version.txt').write_text('9.9.9\n')
        (self.root/'extra.py').write_text('x = 1\n');self.git('add','extra.py');(self.root/'guko.py').chmod(0o644)
        b=self.build('--commit',commit);self.assertEqual(b.returncode,0,b.stderr)
        self.assertEqual(first,self.archive().read_bytes())
        with zipfile.ZipFile(self.archive()) as z:
            self.assertEqual({n.split('/',1)[1] for n in z.namelist()},self.required)
            self.assertEqual(z.read(f'guko-v{self.version}/auth.py'),original)
            self.assertEqual(z.getinfo(f'guko-v{self.version}/guko.py').external_attr>>16,0o100755)
            self.assertIn(commit,z.comment.decode())
        self.assertIn(hashlib.sha256(first).hexdigest(),(self.root/'dist/SHA256SUMS').read_text())
    def test_default_build_is_marked_as_development_snapshot(self):
        self.commit();(self.root/'auth.py').write_text('modified = True\n')
        result=self.build();self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse(self.archive().exists())
        with zipfile.ZipFile(self.archive('-dev')) as z:
            self.assertEqual({n.split('/',1)[1] for n in z.namelist()},self.required)
            self.assertEqual(z.read(f'guko-v{self.version}-dev/auth.py'),b'modified = True\n')
            self.assertIn('DEVELOPMENT',z.comment.decode())
    def test_private_files_are_refused_in_both_modes(self):
        self.git('add','--force','.env');commit=self.commit()
        for args in ((),('--commit',commit)):
            with self.subTest(args=args):
                result=self.build(*args);self.assertNotEqual(result.returncode,0);self.assertIn('private/generated',result.stderr)
        self.assertFalse((self.root/'dist').exists())
    def test_missing_runtime_module_and_links_are_refused(self):
        self.git('rm','-q','--cached','job_storage.py');commit=self.commit()
        result=self.build('--commit',commit);self.assertNotEqual(result.returncode,0);self.assertIn('job_storage.py',result.stderr)
        self.git('add','job_storage.py');(self.root/'link').symlink_to('/etc/hostname');self.git('add','link');commit=self.commit()
        result=self.build('--commit',commit);self.assertNotEqual(result.returncode,0);self.assertIn('link',result.stderr)
    def test_unknown_commit_is_refused(self):
        self.commit()
        for value in ('0'*40,'','--all'):
            with self.subTest(value=value):self.assertNotEqual(self.build('--commit='+value).returncode,0)

if __name__=='__main__':unittest.main()

"""Installer and Compose layouts. Temporary directories only; Docker is never run."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('bash'), 'bash required')
class InstallerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in ('install.sh', '.env.example'):
            shutil.copy2(ROOT / name, self.root / name)

    def run_install(self):
        return subprocess.run(['bash', str(self.root / 'install.sh')], capture_output=True, text=True, timeout=20)

    def names(self):
        return {str(p.relative_to(self.root)) for p in self.root.rglob('*')}

    def test_new_install_creates_data_layout_and_is_repeatable(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((self.root / 'data/servers.json').read_text()), {'servers': []})
        self.assertEqual(json.loads((self.root / 'data/history.json').read_text()), [])
        self.assertEqual((self.root / '.env').read_text(), (ROOT / '.env.example').read_text())
        for name in ('data/keys', 'data/media', 'data/results', 'data/tmp', 'fonts'):
            self.assertTrue((self.root / name).is_dir(), name)
        self.assertEqual((self.root / 'data/history.json').stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.root / 'servers.json').exists())
        self.assertIn('-f docker-compose.example.yml', result.stdout)
        for name in ('.env', 'data/servers.json', 'data/history.json'):
            (self.root / name).write_text('own ' + name)
        self.assertEqual(self.run_install().returncode, 0)
        for name in ('.env', 'data/servers.json', 'data/history.json'):
            self.assertEqual((self.root / name).read_text(), 'own ' + name)

    def test_release_download_uses_visible_env_template(self):
        (self.root / '.env.example').rename(self.root / 'default.env.example')
        self.assertEqual(self.run_install().returncode, 0)
        self.assertTrue((self.root / '.env').is_file())

    def test_existing_flat_layout_is_kept_without_migration(self):
        (self.root / 'servers.json').write_text('{"servers": [{"id": -1}]}')
        (self.root / 'history.json').write_text('[{"kind": "ipq"}]')
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'servers.json').read_text(), '{"servers": [{"id": -1}]}')
        self.assertEqual((self.root / 'history.json').read_text(), '[{"kind": "ipq"}]')
        self.assertFalse((self.root / 'data').exists())
        self.assertIn('docker-compose.legacy.example.yml', result.stdout)

    def test_flat_layout_gets_a_missing_history_file(self):
        (self.root / 'servers.json').write_text('{"servers": []}')
        self.assertEqual(self.run_install().returncode, 0)
        self.assertEqual((self.root / 'history.json').read_text(), '[]\n')

    def test_history_directory_stops_before_any_change(self):
        for layout in ('', 'data/'):
            with self.subTest(layout=layout):
                (self.root / (layout + 'history.json')).mkdir(parents=True)
                (self.root / (layout + 'servers.json')).write_text('{"servers": []}')
                before = self.names()
                result = self.run_install()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('is a directory', result.stderr)
                self.assertEqual(self.names(), before)


class LayoutFilesTest(unittest.TestCase):
    def test_new_and_legacy_compose_only_differ_in_mounts(self):
        new = (ROOT / 'docker-compose.example.yml').read_text()
        old = (ROOT / 'docker-compose.legacy.example.yml').read_text()
        self.assertEqual(new.split('    env_file: .env\n')[0], old.split('    env_file: .env\n')[0])
        self.assertIn('ghcr.io/shui1iao/guko:latest', new)
        self.assertIn('source: ./data\n        target: /data\n', new)
        for name in ('servers.json', 'history.json'):
            self.assertIn(f'source: ./{name}\n        target: /data/{name}\n'
                          '        bind:\n          create_host_path: false', old)
        for name in ('keys', 'media', 'results', 'tmp'):
            self.assertIn(f'- ./{name}:/data/{name}\n', old)

    @unittest.skipUnless(shutil.which('make'), 'make required')
    def test_make_follows_the_layout_on_disk(self):
        env = {k: v for k, v in os.environ.items() if k not in ('COMPOSE_YML', 'MAKEFLAGS')}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            shutil.copy2(ROOT / 'Makefile', root)

            def compose():
                out = subprocess.check_output(['make', '-n', 'up'], cwd=root, env=env, text=True)
                self.assertIn('docker build -f telegram-bot/Dockerfile', out)
                self.assertIn('--pull never', out)
                return re.search(r'compose -f (\S+)', out)[1]
            self.assertEqual(compose(), 'docker-compose.example.yml')
            (root / 'servers.json').write_text('{}')
            self.assertEqual(compose(), 'docker-compose.legacy.example.yml')
            (root / 'data').mkdir()
            (root / 'data/servers.json').write_text('{}')
            self.assertEqual(compose(), 'docker-compose.example.yml')

    def test_example_inventory_is_empty_and_env_lists_every_switch(self):
        self.assertEqual(json.loads((ROOT / 'servers.example.json').read_text()), {'servers': []})
        env = (ROOT / '.env.example').read_text()
        for name in ('BGP', 'IPPURE', 'IPQ', 'NQ', 'TCPQ', 'GB5', 'STREAM', 'NEXTTRACE', 'SS', 'ANYTLS', 'SNELL'):
            self.assertIn(f'ENABLE_{name}=true', env)


if __name__ == '__main__':
    unittest.main()

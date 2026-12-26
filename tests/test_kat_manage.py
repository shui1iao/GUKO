"""Built-in manage protocol; local mock executables only, never SSH/install Kat."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_kat_proxy import capabilities, new_source, reuse_source, k


class CapabilitiesTest(unittest.TestCase):
    def check(self, raw, port='', existing=False):
        return k.validate_capabilities(raw, 'ss', 'example.invalid', port, existing=existing)

    def test_actual_capability_not_version_allowlist_or_json_field_order(self):
        for version in ('0.8.4', '0.9.0', '99.12.34'):
            raw = capabilities(version=version)
            self.assertEqual(self.check(raw), hashlib.sha256(raw.encode()).hexdigest())
            data = json.loads(raw)
            raw = json.dumps(dict(reversed(list(data.items()))))
            self.assertEqual(len(self.check(raw, '443')), 64)

    def test_missing_manage_bad_json_duplicate_fields_nonfinite_and_multiline(self):
        for raw in ('', 'unknown command manage\n', '{}\n', '{bad JSON}\n', '[]\n',
                    '{"manage_api":1,"manage_api":1}\n', '{"manage_api":NaN}\n',
                    capabilities() + 'extra\n', capabilities().replace(',', ',\n', 1), '\x00secret'):
            with self.subTest(raw=raw), self.assertRaises(k.KatError) as caught:
                self.check(raw)
            self.assertEqual(str(caught.exception), k.CAPABILITY_INVALID)

    def test_wrong_api_layout_kind_action_and_flag_types_refuse(self):
        changes = [{'manage_api': v} for v in (0, 2, True, '1', None)]
        changes += [{'layout': 'legacy'}, {'kinds': ['anytls']}, {'kinds': 'ss'},
                    {'actions': []}, {'install_flags': '--host --sha256 --yes'},
                    {'install_flags': ['--host', '--sha256', '--yes', None]}]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(k.KatError):
                self.check(capabilities(**change))

    def test_every_used_flag_required_including_name_yes_and_port_only_when_used(self):
        flags = json.loads(capabilities())['install_flags']
        for missing in flags:
            raw = capabilities(install_flags=[f for f in flags if f != missing])
            with self.subTest(missing=missing), self.assertRaises(k.KatError):
                self.check(raw, '443')
        self.assertEqual(len(self.check(capabilities(install_flags=['--host', '--name', '--sha256', '--yes']))), 64)

    def test_missing_name_capability_refuses_even_with_other_install_flags(self):
        flags = json.loads(capabilities())['install_flags']
        with self.assertRaises(k.KatError):
            self.check(capabilities(install_flags=[flag for flag in flags if flag != '--name']))

    def test_oversized_output_refuses_before_json_parse_and_existing_hint_is_fixed(self):
        with patch.object(k, 'loads', side_effect=AssertionError('Never parse oversized output')):
            with self.assertRaises(k.KatError): self.check('x' * (k.MAX_CAPABILITIES + 1))
            with self.assertRaises(k.KatError): self.check('水' * k.MAX_CAPABILITIES)
        with self.assertRaises(k.KatError) as caught: self.check('private-password', existing=True)
        self.assertEqual(str(caught.exception), k.CAPABILITY_INVALID)
        self.assertNotIn('private-password', str(caught.exception))


class ManageShellTest(unittest.TestCase):
    """Execute generated guards/downloads with local sentinel-only Kat/curl mocks."""
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.env = dict(os.environ, PATH=str(self.root) + ':' + os.environ['PATH'],
                        MOCK_FILES=str(self.root), MOCK_MARKER=str(self.root / 'installed'),
                        MOCK_PROBE=str(self.root / 'probed'), MOCK_CURL=str(self.root / 'downloads'))
        curl = self.root / 'curl'
        curl.write_text('#!/bin/sh\nwhile [ "$#" -gt 0 ]; do case "$1" in https:*) url=$1;; -o) shift; dest=$1;; esac; shift; done\nprintf "%s\\n" "$url" >> "$MOCK_CURL"\ncp "$MOCK_FILES/${url##*/}" "$dest"\n')
        curl.chmod(0o700)
        self.raw = capabilities()
        self.binary = ('#!/bin/sh\ncase "$1:$2" in\nmanage:capabilities) '
                       'printf probe >> "$MOCK_PROBE"; printf %s ' + shlex.quote(self.raw) + '; exit 0;;\n'
                       'manage:install) printf "%s\\n" "$@" > "$MOCK_MARKER"; '
                       'printf "private-password\\n"; exit 0;;\n*) exit 1;; esac\n').encode()
        self.source = new_source(self.binary)
        core = self.source['server']
        asset = core['binary']['url'].rsplit('/', 1)[1]
        (self.root / asset).write_bytes(self.binary)
        (self.root / (asset + '.sha256')).write_text(core['sha256'] + '  ' + asset + '\n')
        self.plan = {'legacy': {kind:{'trace':False,'conflict':False} for kind in k.KINDS},
                     'layout': 'absent', 'paths': [], 'config_hashes': {}, 'core': None,
                     'digest': hashlib.sha256((k.HEAD + 'offline\n' + k.TAIL).encode()).hexdigest()}
        self.shell = 'bad(){ exit 23; }; secure(){ [ -f "$1" ] && [ ! -L "$1" ] || bad; }; discover(){ printf "offline\\n"; };'

    def tearDown(self):
        self.temp.cleanup()

    def command(self, install=False, plan=None, source=None, digest=None):
        with patch.object(k, 'SHELL', self.shell), patch.object(k, 'PREFLIGHT', ''):
            args = ('ss', 'example.invalid', '443', plan or self.plan, source or self.source)
            if install:
                command = k.install_command(*args, digest or hashlib.sha256(self.raw.encode()).hexdigest())
            else:
                command = k.capabilities_command(*args)
        # Never access a real installed binary, even on a developer's machine.
        return (command.replace('/usr/local/bin/kat', str(self.root / 'existing-kat'))
                .replace('/run/guko-kat-install.lock', str(self.root / 'install.lock')))

    def run_shell(self, command):
        return subprocess.run(['sh', '-c', command], capture_output=True, text=True, env=self.env, timeout=15)

    def test_missing_core_downloads_both_assets_checks_sha_then_probes_and_installs(self):
        command = self.command()
        self.assertLess(command.index('sha256sum -c -'), command.index('"$binary" manage capabilities'))
        result = self.run_shell(command)
        self.assertEqual(result.returncode, 0, result.stderr)
        digest = k.validate_capabilities(result.stdout, 'ss', 'example.invalid', '443')
        self.assertFalse((self.root / 'installed').exists())
        result = self.run_shell(self.command(install=True, digest=digest))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'GUKO_KAT_INSTALL_RC:0\n')
        self.assertNotIn('private-password', result.stdout + result.stderr)
        args = (self.root / 'installed').read_text().splitlines()
        self.assertEqual(args, ['manage', 'install', 'ss', '--host', 'example.invalid', '--name', 'ss', '--port', '443',
                                '--sha256', self.source['server']['sha256'], '--yes'])
        urls = (self.root / 'downloads').read_text().splitlines()
        self.assertEqual(len(urls), 4)
        self.assertEqual(urls[:2], urls[2:])  # one frozen release, not another latest lookup
        self.assertTrue(urls[0].endswith('.sha256'))

    def test_each_remote_asset_hash_rejected_before_running_binary(self):
        for field in ('binary', 'checksum'):
            path = self.root / self.source['server'][field]['url'].rsplit('/', 1)[1]
            original = path.read_bytes()
            path.write_bytes(original + b'tampered')
            with self.subTest(field=field):
                result = self.run_shell(self.command(install=True))
                self.assertEqual(result.returncode, 65, result.stderr)
                self.assertFalse((self.root / 'probed').exists())
                self.assertFalse((self.root / 'installed').exists())
            path.write_bytes(original)

    def test_capabilities_changed_since_approval_never_installs(self):
        result = self.run_shell(self.command(install=True, digest='f'*64))
        self.assertEqual(result.returncode, 68, result.stderr)
        self.assertTrue((self.root / 'probed').exists())
        self.assertFalse((self.root / 'installed').exists())

    def test_existing_core_never_downloads_and_old_core_fails_safely(self):
        existing = self.root / 'existing-kat'
        for body, expected in ((self.binary, 0), (b'#!/bin/sh\necho unknown-manage-secret >&2\nexit 1\n', 66)):
            existing.write_bytes(body); existing.chmod(0o700)
            digest = hashlib.sha256(body).hexdigest()
            source = reuse_source(version='0.8.4', sha256=digest)
            plan = dict(self.plan, core={'version': '0.8.4', 'sha256': digest})
            command = self.command(plan=plan, source=source)
            self.assertNotIn('curl -', command)
            result = self.run_shell(command)
            self.assertEqual(result.returncode, expected, result.stderr)
            self.assertNotIn('unknown-manage-secret', result.stdout + result.stderr)
            self.assertFalse((self.root / 'downloads').exists())
            self.assertFalse((self.root / 'installed').exists())
        self.assertEqual(existing.read_bytes(), body)

    def test_existing_core_identity_mismatch_never_runs_or_downloads(self):
        existing = self.root / 'existing-kat'
        existing.write_bytes(self.binary); existing.chmod(0o700)
        source = reuse_source(version='0.9.0')
        plan = dict(self.plan, core={'version': '0.9.0', 'sha256': 'a'*64})
        result = self.run_shell(self.command(plan=plan, source=source))
        self.assertEqual(result.returncode, 23)
        self.assertFalse((self.root / 'probed').exists())
        self.assertFalse((self.root / 'downloads').exists())

    def test_core_appearing_before_download_never_gets_replaced(self):
        existing = self.root / 'existing-kat'; existing.write_bytes(b'preserved')
        result = self.run_shell(self.command(install=True))
        self.assertEqual(result.returncode, 23)
        self.assertEqual(existing.read_bytes(), b'preserved')
        self.assertFalse((self.root / 'downloads').exists())

    def test_remote_capability_disk_and_output_bounds(self):
        # Frozen mock core floods capabilities; the script must not fill disk or install.
        body = b'#!/bin/sh\nwhile :; do printf "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\\n"; done\n'
        source = new_source(body)
        asset = source['server']['binary']['url'].rsplit('/', 1)[1]
        (self.root / asset).write_bytes(body)
        (self.root / (asset + '.sha256')).write_text(source['server']['sha256'] + '  ' + asset + '\n')
        result = self.run_shell(self.command(source=source))
        self.assertIn(result.returncode, (66,69))
        self.assertEqual(result.stdout, '')
        self.assertFalse((self.root / 'installed').exists())

    def test_another_writer_blocks_actual_install_even_across_ssh_aliases(self):
        import fcntl
        with (self.root / 'install.lock').open('a') as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            command = self.command(install=True)
            self.assertLess(command.index('flock -n 9'), command.rindex('first=$(discover)'))
            result = self.run_shell(command)
        self.assertEqual(result.returncode, 75, result.stderr)
        self.assertFalse((self.root / 'installed').exists())

    def test_generated_remote_shell_has_no_python_or_manager_download_or_help_probe(self):
        for command in (self.command(), self.command(install=True), k.preflight_command()):
            for forbidden in ('python3', 'Kat-Manager', 'kat_manager.py', 'kat_config.py', 'kat.sh', '--help', 'apt-get'):
                self.assertNotIn(forbidden, command)


if __name__ == '__main__':
    unittest.main()

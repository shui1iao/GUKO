"""Offline inventory regressions. No real inventory, geolocation, Nezha or SSH."""
import asyncio
import base64
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_full_features import bot
import auth
import guko
import guko_inventory as store
from optional import update_from_nezha as nezha


class PrivateInventory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'servers.json'
        for p in (
            patch.object(bot, 'DATA_DIR', self.root), patch.object(bot, 'SERVERS_JSON', self.path),
            patch.object(guko, 'INV', self.path), patch.object(nezha, 'OUT', self.path),
            patch.object(nezha, 'PANEL', 'panel.example'), patch.object(nezha, 'ALIASES', {}),
            patch.dict(os.environ, {'TMP_DIR': str(self.root / 'tmp')}),
        ):
            p.start()
            self.addCleanup(p.stop)
        geo = patch.object(bot, 'geolocate_host', return_value='jp')
        self.geo = geo.start()
        self.addCleanup(geo.stop)
        self.seed([])

    def seed(self, rows):
        inv = {'defaults': {'ssh': {'port': 2222, 'user': 'operator', 'key': '/fixture/key'}},
               'servers': rows, 'preserve': {'local': 1}}
        self.path.write_text(json.dumps(inv))

    def add(self, name='one', host='192.0.2.1'):
        return bot.upsert_server(bot.build_server_item(name, host, None, None))[0]


class IdentityTest(PrivateInventory):
    def test_only_unique_exact_ids_can_read_delete_edit_or_move(self):
        rows = [{'legacy_id': -1, 'name': 'Legacy', 'aliases': ['old'], 'host': '192.0.2.10'},
                {'nezha_id': 7, 'name': 'Legacy', 'host': '192.0.2.12', 'ssh': {'host': 'relay.example'}}]
        self.seed(rows)
        for sid in ('Legacy', 'old', '192.0.2.10', 'egacy', ' -1', '', None):
            self.assertIsNone(bot.find_server_by_id(sid))
        self.assertEqual(bot.find_server_by_id('-1'), rows[0])
        self.assertEqual(bot.find_server_by_id('7'), rows[1])
        self.assertIsNone(bot.find_server('Legacy', rows))
        self.assertIsNone(bot.find_server('192.0.2.12', rows))
        self.assertEqual(bot.find_server('relay.example', rows), rows[1])
        self.assertEqual(bot.find_server('OLD', iter(rows)), rows[0])
        # Typed commands keep partial names, but only when one server matches.
        named = [{'id': 'a', 'name': 'AlphaNode', 'host': '192.0.2.20'},
                 {'id': 'b', 'name': 'BetaWave HK', 'host': '192.0.2.21'},
                 {'id': 'c', 'name': 'BetaWave SG', 'host': '192.0.2.22'},
                 {'id': 'd', 'name': 'BetaWave', 'host': '192.0.2.23'}]
        self.assertEqual(bot.find_server('alpha', named), named[0])
        self.assertEqual(bot.find_server('betawave', named), named[3])
        self.assertIsNone(bot.find_server('wave', named))
        self.seed([*rows, {'id': '-1', 'name': 'other'}])
        original = self.path.read_bytes()
        self.assertIsNone(bot.find_server_by_id('-1'))
        self.assertIsNone(bot.update_server_by_id('-1', {'name': 'bad'}))
        self.assertIsNone(bot.delete_server_by_id('-1'))
        self.assertFalse(bot.move_server_by_id('-1', 'down'))
        self.assertEqual(self.path.read_bytes(), original)

    def test_readd_after_delete_never_reuses_legacy_or_new_id(self):
        self.seed([{'id': -1, 'name': 'one', 'host': '192.0.2.1'}])
        bot.delete_server_by_id('-1')
        a = self.add()
        bot.delete_server_by_id(a['id'])
        b = self.add()
        self.assertEqual(len({bot.server_id(a), bot.server_id(b), '-1'}), 3)
        self.assertIsNone(bot.delete_server_by_id(a['id']))
        self.assertEqual(bot.find_server_by_id(b['id']), b)
        self.assertLessEqual(len(b['id'].encode()), 36)
        with self.assertRaises(ValueError):
            bot.upsert_server(a)

    def test_batch_preflight_and_one_write_without_geo_under_inventory_lock(self):
        items, errors = bot.parse_bulk_lines('A 192.0.2.1\nB node.example:2223 admin')
        self.assertFalse(errors)
        self.geo.assert_not_called()
        def outside_inventory_lock(host):
            self.assertFalse(bot._INVENTORY_LOCK._is_owned())
            return 'jp'
        self.geo.side_effect = outside_inventory_lock
        with patch.object(bot, '_atomic_write_json', wraps=bot._atomic_write_json) as writer:
            saved = bot.upsert_servers(items)
            writer.assert_called_once()
            self.assertEqual(bot.load_inventory()['servers'], saved)
            self.assertNotIn('id', items[0])
            self.assertEqual(saved[0]['country'], 'jp')
            self.assertEqual(self.geo.call_count, 2)
        before = self.path.read_bytes()
        for conflict in ({'name': 'a', 'host': '192.0.2.20'},
                         {'name': 'new', 'aliases': ['b'], 'host': '192.0.2.20'},
                         {'name': 'new', 'host': 'unused.example', 'ssh': {'host': '192.0.2.1', 'port': 2222}},
                         {'name': 'new', 'host': 'NODE.EXAMPLE.', 'ssh': {'port': 2223}},
                         {'name': 'c', 'host': 'node3.example'}):
            with self.subTest(conflict=conflict), self.assertRaises(ValueError):
                bot.upsert_servers([{'name': 'C', 'host': '192.0.2.3'}, conflict])
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(self.geo.call_count, 2)

    def test_recheck_after_geo_and_stale_save_preserve_newer_writer(self):
        old = bot.load_inventory()
        def concurrent_write(host):
            latest = store.read_inventory(self.path)
            latest['servers'].append({'id': 'external', 'name': 'one', 'host': '192.0.2.10'})
            store.save_snapshot(self.path, latest, nezha._replace_json)
            return 'us'
        self.geo.side_effect = concurrent_write
        with self.assertRaises(ValueError):
            self.add()
        with self.assertRaises(ValueError):
            bot.save_inventory(old)
        self.assertEqual(bot.load_inventory()['servers'][0]['id'], 'external')
        self.assertEqual(len(list(self.root.glob('servers.json.bak-*'))), 1)

    def test_corrupt_read_is_not_an_empty_snapshot(self):
        for bad in ('', '{', '{}', '{"servers":null}', '{"servers":[null]}'):
            self.path.write_text(bad)
            with self.assertRaises(ValueError):
                self.add()
            self.assertEqual(self.path.read_text(), bad)


class SshTest(PrivateInventory):
    def test_inheritance_and_auth_switch_clear_flat_and_nested_credentials(self):
        new = bot.build_server_item('one', '192.0.2.1', None, None, 'default')
        self.assertEqual(new['ssh'], {})
        cfg = bot.ssh_config(new)
        self.assertEqual((cfg['user'], cfg['port']), ('operator', 2222))
        self.seed([dict(new, id='node', key='/old', user='old-user', port=2022,
                        ssh={'key': '/nested', 'custom': 1})])
        changed = bot.update_server_by_id('node', {'ssh': {'auth': 'password', 'password': 'fake',
                                                           'user': None, 'port': None}})
        inv = bot.load_inventory()
        self.assertNotIn('key', changed)
        self.assertNotIn('key', changed['ssh'])
        self.assertIsNone(auth.resolve_ssh(changed, inv)['key'])
        for args in (auth.ssh_args(changed, 'true', inv=inv),
                     auth.scp_from_args(changed, '/tmp/from', 'to', inv=inv)):
            self.assertEqual(args[:2], ['sshpass', '-e'])
            self.assertIn('PubkeyAuthentication=no', args)
            self.assertIn('2222', args)
            self.assertNotIn('-i', args)
            self.assertNotIn('fake', ' '.join(args))
            self.assertIn('StrictHostKeyChecking=accept-new', args)
            self.assertTrue(any(v.startswith(f'UserKnownHostsFile={auth.known_hosts_path()}') for v in args))
        changed = bot.update_server_by_id('node', {'ssh': {'auth': 'key', 'key': None}})
        self.assertEqual(changed['ssh'], {'auth': 'key', 'custom': 1})
        self.assertIsNone(bot.ssh_env_for(changed))
        self.assertIn('/fixture/key', bot.ssh_args(changed, 'true'))
        self.assertEqual(auth.known_hosts_path().stat().st_mode & 0o777, 0o600)

    def test_retarget_preserves_identity_and_manual_fields_rejects_late_results(self):
        old = {'host': '192.0.2.1', 'ssh': {'host': 'relay.example', 'port': 2022}, 'country': 'uk',
               'ipv6_status': {'available': True}, 'ipv6': '2606:4700::1',
               'specs': {'cached_at': 'then', 'cpu_cores': '4'}}
        self.seed([old])
        sid = bot.server_id(old)
        updated = bot.update_server_by_id(sid, {'host': '192.0.2.9'})
        self.assertEqual(bot.server_id(updated), sid)
        self.assertEqual(bot.ssh_config(updated)['host'], updated['host'])
        self.assertEqual(updated['country'], 'uk')
        for field in ('specs', 'ipv6_status', 'ipv6'):
            self.assertNotIn(field, updated)
        self.assertIsNone(bot.update_ipv6_from_output(old, 'GUKO_IPV6=disabled'))
        self.assertIsNone(bot.cache_server_specs(old, {'cpu_cores': '2'}))
        self.assertEqual(bot.find_server_by_id(sid), updated)
        bot.update_server_by_id(sid, {'host': 'relay.example'})
        self.assertIsNone(bot.cache_server_specs(old, {'cpu_cores': '2'}))
        self.assertIsNone(bot.update_ipv6_from_output(old, 'GUKO_IPV6=disabled'))

    def test_inherited_default_change_rejects_late_specs_and_auto_caches(self):
        s = self.add()
        bot.update_ipv6_from_output(s, 'GUKO_IPV6=disabled')
        async def change_defaults(*args, **kwargs):
            inv = bot.load_inventory()
            inv['defaults']['ssh']['port'] = 5555
            bot.save_inventory(inv)
            return 0, 'CPU=8'
        with patch.object(bot, 'run_cmd', side_effect=change_defaults):
            self.assertIsNone(asyncio.run(bot.read_server_specs(s)))
        current = bot.find_server_by_id(s['id'])
        for field in ('specs', 'country', 'ipv6_status'):
            self.assertNotIn(field, current)

    def test_bulk_input_rejects_malformed_fields_without_echoing_credentials(self):
        bad = ['A example.org 0', 'B example.org:65536', 'C example.org 22 operator extra',
               'D example.org "unterminated', 'E 999.1.1.1', 'F bad..example',
               'G example.org 22 2222', 'H example.org password:fake', 'I example.org:bad']
        items, errors = bot.parse_bulk_lines('\n'.join(bad))
        self.assertEqual(items, [])
        self.assertEqual(len(errors), len(bad))
        self.assertNotIn('fake', '\n'.join(errors))
        items, errors = bot.parse_bulk_lines('A example.org 22 operator\nB node.example:22\nC example.org operator', same_port=2222)
        self.assertEqual(len(errors), 2)
        self.assertEqual(items[0]['ssh'], {'port': 2222, 'user': 'operator'})
        items, errors = bot.parse_bulk_lines('A [2001:db8::1]:2200 "password:two words"\nB node.example key:', auth_mode='per')
        self.assertEqual(len(errors), 1)
        self.assertEqual(items[0]['ssh']['password'], 'two words')
        self.assertEqual(items[0]['ssh']['port'], 2200)
        self.geo.assert_not_called()


class CommandAndSyncTest(PrivateInventory):
    def test_path_and_cli_run_refuse_ambiguous_forward_exit(self):
        with patch.dict(os.environ, {'DATA_DIR': str(self.root)}, clear=True):
            self.assertEqual(store.inventory_path(), self.path)
        self.seed([{'id': '1', 'name': 'same', 'aliases': ['first'], 'host': '192.0.2.30'},
                   {'id': '2', 'name': 'same', 'host': '192.0.2.31'}])
        with patch.object(guko.subprocess, 'run', return_value=SimpleNamespace(returncode=17)) as run, redirect_stderr(io.StringIO()) as err:
            self.assertNotEqual(guko.main(['run', 'same', 'true']), 0)
            run.assert_not_called()
            self.assertEqual(guko.main(['run', 'first', 'true']), 17)
            self.assertIn('operator@192.0.2.30', run.call_args.args[0])
            self.assertIn(str(self.path), err.getvalue())

    def test_health_timeout_and_nonzero_do_not_skip_following_nodes(self):
        self.seed([{'id': i, 'host': f'192.0.2.{i}'} for i in (1, 2, 3)])
        responses = [subprocess.TimeoutExpired('ssh', 30), SimpleNamespace(returncode=3, stdout=''),
                     SimpleNamespace(returncode=0, stdout='OK')]
        with patch.object(guko.subprocess, 'run', side_effect=responses) as run, redirect_stdout(io.StringIO()) as out:
            self.assertNotEqual(guko.main(['health']), 0)
            self.assertEqual(run.call_count, 3)
            self.assertIn('ok=1 failed=2', out.getvalue())

    def test_nezha_source_merge_preserves_local_unseen_and_other_panel_fields(self):
        rows = [{'id': 'manual', 'source': 'local-manual', 'name': 'local', 'nezha_id': 5},
                {'id': 'unseen', 'source': 'nezha:panel.example', 'name': 'keep', 'nezha_id': 8},
                {'id': 'other', 'source': 'nezha:elsewhere', 'nezha_id': 5},
                {'source': 'nezha:panel.example', 'nezha_id': 5, 'ssh': {'host': 'relay.example'},
                 'name': 'my-name', 'aliases': ['local-alias'], 'state': {'local': 1}}]
        self.seed(rows)
        snapshot = [{'id': 5, 'name': 'remote', 'state': {'cpu': 30}},
                    {'id': 9, 'name': 'new', 'geoip': {'ip': {'ipv4_addr': '192.0.2.9'}}}]
        with patch.multiple(nezha, NEZHA_USER='', NEZHA_PASSWORD=''), patch.object(nezha, 'ws_read_one', return_value={'servers': snapshot}), patch.object(nezha, 'fetch_service_stats', return_value={}):
            nezha.main()
            nezha.main()
        inv = bot.load_inventory()
        self.assertEqual(inv['preserve'], {'local': 1})
        self.assertEqual(inv['defaults']['ssh']['port'], 2222)
        self.assertEqual(len(inv['servers']), 5)
        self.assertEqual(inv['servers'][:3], rows[:3])
        self.assertEqual(inv['servers'][3], dict(rows[3], state={'local': 1, 'cpu': 30}))
        self.assertNotEqual(bot.server_id(inv['servers'][4]), '9')

    def test_nezha_empty_invalid_or_admin_failure_never_overwrite(self):
        original = self.path.read_bytes()
        with patch.multiple(nezha, NEZHA_USER='fixture', NEZHA_PASSWORD='fixture'), patch.object(nezha, 'ws_read_one') as ws, patch.object(nezha, 'fetch_service_stats') as stats:
            for rows in ([], None, {}, [{'id': 7}], [{'id': 2, 'name': 'x'}] * 2):
                with patch.object(nezha, 'fetch_admin_servers', return_value=rows), self.assertRaises(ValueError):
                    nezha.main()
            with patch.object(nezha, 'fetch_admin_servers', side_effect=RuntimeError), self.assertRaises(RuntimeError):
                nezha.main()
            ws.assert_not_called()
            stats.assert_not_called()
            self.assertEqual(self.path.read_bytes(), original)

    def test_ws_eof_at_each_stage_and_size_cap(self):
        key = base64.b64encode(b'x' * 16)
        accept = base64.b64encode(hashlib.sha1(key + b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest())
        header = b'HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: ' + accept + b'\r\n\r\n'
        large = b'\x81\x7f' + (nezha.MAX_MESSAGE + 1).to_bytes(8, 'big')
        for wire, exc in [(b'', EOFError), (header + b'\x81', EOFError),
                          (header + b'\x81\x7e\0', EOFError), (header + b'\x81\x02{', EOFError),
                          (header + large, ValueError)]:
            sock = Mock()
            sock.recv.side_effect = [wire, b'']
            with patch.object(nezha.os, 'urandom', return_value=b'x' * 16), patch.object(nezha.socket, 'create_connection'), patch.object(nezha.ssl, 'create_default_context') as tls:
                tls.return_value.wrap_socket.return_value = sock
                with self.assertRaises(exc):
                    nezha.ws_read_one(host='panel.example')
                sock.close.assert_called_once()

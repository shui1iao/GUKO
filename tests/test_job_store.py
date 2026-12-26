"""Offline bot lifecycle tests; private temporary inventory/history, no SSH or Telegram."""
import asyncio
from contextlib import ExitStack
import errno
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location('guko_job_store_test', ROOT / 'telegram-bot/bot.py')
bot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bot)
NODE = {'id': '-1', 'name': 'test', 'host': '192.0.2.2'}


class JobStorage(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, {'GUKO_HISTORY_STATE_DIR': ''}))
        stack.enter_context(patch.multiple(
            bot, DATA_DIR=self.root, HISTORY_JSON=self.root/'history.json', SERVERS_JSON=self.root/'servers.json',
            RESULTS_DIR=self.root/'results', MEDIA_DIR=self.root/'media', TMP_DIR=self.root/'tmp', KEYS_DIR=self.root/'keys',
            JOBS={}, RUNNING=set(), _BACKGROUND_JOBS={}, _READY_HISTORY=None, _LAST_STORAGE_CHECK=None,
            _STORAGE_MESSAGE='', MAX_RUNNING_JOBS=4, RETENTION_DAYS={'result': 0, 'backup': 0},
            ALLOW_INSECURE_STARTUP=True, BOT_TOKEN='offline', ALLOWED_USERS={'1'},
        ))
        bot.SERVERS_JSON.write_text(json.dumps({'servers': [NODE]}))
        bot.RESULTS_DIR.mkdir()
        self.api = SimpleNamespace(send_message=AsyncMock(), send_photo=AsyncMock(), send_document=AsyncMock())

    def test_startup_init_and_fail_closed(self):
        bot.startup_check()
        self.assertEqual(json.loads(bot.HISTORY_JSON.read_text()), [])
        self.assertEqual(bot.load_active_jobs(), [])
        self.assertTrue(bot._active_path().is_relative_to(bot.RESULTS_DIR))
        bot.HISTORY_JSON.unlink()
        with self.assertRaises(FileNotFoundError):
            bot.save_history([])
        bot.HISTORY_JSON.mkdir()
        with self.assertRaises(SystemExit):
            bot.startup_check()
        self.assertTrue(bot.HISTORY_JSON.is_dir())
        bot.HISTORY_JSON.rmdir()
        bot.HISTORY_JSON.write_text('[]')
        bot.HISTORY_JSON.chmod(0o400)
        with self.assertRaises(SystemExit):
            bot.startup_check()

    def test_malformed_history_never_becomes_an_empty_store(self):
        for data in ('', '{', '{}', '[null]', '[{}]', '[{"kind":"ipq","media_paths":{}}]',
                     '[{"kind":"nq","kind":"ipq"}]', '[{"kind":"nq","value":1e999}]'):
            with self.subTest(data=data):
                bot.HISTORY_JSON.write_text(data)
                with self.assertRaises(ValueError):
                    bot.history_append('new', {'kind':'ipq', 'status':'done'})
                with self.assertRaises(ValueError):
                    bot.save_history([])
                self.assertEqual(bot.HISTORY_JSON.read_text(), data)
        bot.HISTORY_JSON.write_text('[]')
        with patch.object(Path, 'read_text', side_effect=PermissionError('offline')):
            with self.assertRaises(PermissionError):
                bot.save_history([{'job_id':'new'}])
        self.assertEqual(bot.HISTORY_JSON.read_text(), '[]')

    def test_bind_write_rolls_back_or_blocks_only_a_torn_file(self):
        store = bot.job_storage
        bot.save_history([{'job_id': 'old'}])
        bot.initialize_history()
        before = bot.HISTORY_JSON.read_bytes()
        journal = bot._history_journal()
        rewrite = store._rewrite
        busy = patch.object(os, 'replace', side_effect=OSError(errno.EBUSY, 'bind'))
        calls = []

        def torn(path, body, mode):
            calls.append(body)
            path.write_bytes(b'[{"jo')
            raise OSError(errno.ENOSPC, 'full')

        def torn_once(path, body, mode):
            return rewrite(path, body, mode) if calls else torn(path, body, mode)

        # Disk filled during the write, but the old bytes could be put back.
        with busy, patch.object(store, '_rewrite', torn_once), self.assertRaises(OSError):
            bot.save_history([{'job_id': 'new'}])
        self.assertEqual(bot.HISTORY_JSON.read_bytes(), before)
        self.assertFalse(journal.exists())

        # Killed after a complete write: provable from the digest, so continue.
        with busy, patch.object(store, '_drop_journal', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            bot.save_history([{'job_id': 'complete'}])
        self.assertTrue(journal.exists())
        self.assertEqual(bot.load_history(), [{'job_id': 'complete'}])
        self.assertFalse(journal.exists() or store._digest_file(journal).exists())

        # Torn and not restorable: keep the exact preimage and refuse to go on.
        before = bot.HISTORY_JSON.read_bytes()
        with busy, patch.object(store, '_rewrite', torn), self.assertRaises(OSError):
            bot.save_history([{'job_id': 'new'}])
        self.assertEqual(journal.read_bytes(), before)
        with self.assertRaises(OSError):
            bot.save_history([])
        with self.assertRaises(SystemExit):
            bot.startup_check()
        self.assertEqual(journal.read_bytes(), before)

    def test_archive_failure_returns_none_and_keeps_execution_status(self):
        source = self.root/'report.png'
        source.write_bytes(b'png')
        jid, key = bot.start_job(NODE, 'ipq')
        with patch.object(bot.job_storage, 'save_media', side_effect=OSError('full')):
            self.assertIsNone(bot.persist_result_file(NODE, 'ipq', source, '.png', jid=jid))
        self.assertIsNone(bot.persist_result_file(NODE, 'ipq', self.root/'absent.png', jid=jid))
        bot.JOBS[jid]['status'] = 'done'
        bot.finish_job(jid, key)
        row = bot.load_history()[-1]
        self.assertEqual(row['status'], 'done')
        self.assertTrue(row['artifact_error'])

    def test_history_keeps_every_runner_diagnostic(self):
        fields = {k: k + ' detail' for k in (
            'cleanup_error', 'render_error', 'artifact_error', 'extraction_error', 'delivery_error')}
        for kind in ('ipq', 'nq', 'tcpq', 'gb5', 'stream', 'nexttrace', 'bgp', 'ippure', 'ss', 'anytls', 'snell'):
            with self.subTest(kind=kind):
                jid, key = bot.start_job(NODE, kind)
                bot.JOBS[jid].update(fields, status='done', exit_code=7, raw_path=self.root/'raw.txt',
                                     media_paths=[self.root/'a.png', 'b.png'], log='bad \udcff byte')
                bot.finish_job(jid, key)
                row = bot.load_history()[-1]
                self.assertEqual(row['job_id'], jid)
                self.assertEqual({k: row[k] for k in fields}, fields)
                self.assertEqual((row['exit_code'], row['raw_path']), (7, str(self.root/'raw.txt')))
                self.assertEqual(row['media_paths'], [str(self.root/'a.png'), 'b.png'])
        self.assertEqual(bot.load_active_jobs(), [])

    def test_limit_drops_streams_not_the_latest_result_of_a_server(self):
        def row(i, kind, **extra):
            return dict(job_id=f'g2-{i:032x}', job_store_v2=True, server_id='-1', kind=kind, status='done', **extra)
        rows = [{'job_id': 'legacy', 'kind': 'stream', 'server_id': '-1'}, row(1, 'ipq')]
        rows += [row(i, 'stream') for i in range(2, 8)]
        with patch.object(bot, 'HISTORY_LIMIT', 3):
            kept = [r['job_id'][-2:] for r in bot._retained_rows(rows)]
        self.assertEqual(kept, ['cy', '01', '05', '06', '07'])

    def test_restart_preserves_success_repairs_none_and_does_not_replay(self):
        old = dict(job_id='done', server_id='-1', kind='ipq', status='done', media_paths=['archive.png'])
        bad = dict(job_id='running', status='running', started_at=bot.iso_now(), completed_at=None, delivery_error=None)
        bot.save_history([old, bad])
        jid, _ = bot.start_job(NODE, 'ipq', arbitrary_secret='do-not-persist')
        self.assertEqual(bot.load_history(), [old, bad])
        self.assertNotIn('do-not-persist', bot._active_path().read_text())
        bot.JOBS.clear(); bot.RUNNING.clear()
        self.assertEqual(bot.reconcile_interrupted_history(), 2)
        records = bot.load_history()
        self.assertEqual(records[0], old)
        self.assertTrue(records[1]['completed_at'])
        self.assertEqual(records[1]['delivery_error'], bot.INTERRUPTED_MESSAGE)
        self.assertEqual(records[-1]['job_id'], jid)
        self.assertEqual(records[-1]['status'], 'failed')
        self.assertIn('远端状态待核', records[-1]['log_tail'])
        self.assertEqual(bot.load_active_jobs(), [])
        self.assertEqual(bot.reconcile_interrupted_history(), 0)

    def test_committed_terminal_wins_over_stale_active(self):
        jid, key = bot.start_job(NODE, 'ipq')
        bot.JOBS[jid].update(status='done')
        with patch.object(bot, '_save_active', side_effect=OSError('disk full')):
            bot.finish_job(jid, key)
        self.assertNotIn(key, bot.RUNNING)
        self.assertEqual(bot.reconcile_interrupted_history(), 0)
        self.assertEqual([x['status'] for x in bot.load_history()], ['done'])
        self.assertFalse(bot.load_active_jobs())

    def test_unique_assignment_legacy_ambiguity_and_unknown_picture(self):
        sibling = dict(NODE, id='-11', host='192.0.2.4')
        bot.SERVERS_JSON.write_text(json.dumps({'servers':[NODE, sibling]}))
        bot.save_history([
            dict(job_id='wrong', server_id='-11', server='test', kind='ipq'),
            dict(job_id='legacy', server='test', kind='ipq'),
            dict(job_id='right', server_id=-1, server='renamed', kind='ipq'),
            dict(job_id='old-host', server=NODE['host'], kind='tcpq'),
        ])
        bot.JOBS['ipq--1-fake'] = dict(server_id='-11', server='test', status='running')
        self.assertEqual(bot.server_jobs(NODE), [])
        self.assertEqual([r['job_id'] for r in bot.server_history(NODE)], ['right', 'old-host'])
        folder = bot.kind_result_dir(NODE, 'bgp')
        folder.mkdir(parents=True)
        (folder / 'latest.png').write_bytes(b'old')
        self.assertEqual(bot.history_item_for(NODE, 'bgp')['status'], 'unknown')

    def test_failed_commit_never_replaces_last_image_or_holds_slot(self):
        old = bot.kind_result_dir(NODE, 'ipq') / 'latest.png'
        old.parent.mkdir(parents=True)
        old.write_bytes(b'original')
        row = dict(job_id='old', server_id='-1', kind='ipq', status='done', media_paths=[str(old)])
        bot.save_history([row])
        jid, key = bot.start_job(NODE, 'ipq')
        fresh = self.root / 'test.png'
        fresh.write_bytes(b'fresh')
        bot.clear_result_files(NODE, 'ipq')
        a = bot.persist_result_file(NODE, 'ipq', fresh, '.png', True, jid=jid)
        b = bot.persist_result_file(NODE, 'ipq', fresh, '.png', True, jid=jid)
        self.assertNotEqual(a, b)
        self.assertEqual(Path(a).read_bytes(), b'fresh')
        bot.JOBS[jid].update(status='done', media_paths=[a, b], log='large'*100000)
        with patch.object(bot, 'save_history', side_effect=OSError('full')):
            bot.finish_job(jid, key)
        self.assertEqual(bot.JOBS[jid]['status'], 'done')
        self.assertIn('history_error', bot.JOBS[jid])
        self.assertNotIn('log', bot.JOBS[jid])
        self.assertEqual(bot.load_history(), [row])
        self.assertEqual(bot.load_active_jobs()[0]['job_id'], jid)
        self.assertEqual(old.read_bytes(), b'original')
        self.assertNotIn(key, bot.RUNNING)
        new, _ = bot.start_job(NODE, 'ipq')
        bot.finish_job(jid, key)  # A late done callback may not free the retry.
        self.assertIn(key, bot.RUNNING)
        bot.finish_job(new)
        self.assertNotIn(key, bot.RUNNING)

    async def test_start_failure_cancellation_and_budget(self):
        waiter = asyncio.Event()
        async def runner(*args):
            await waiter.wait()
        def launch():
            return bot.launch_job(NODE, 'ipq', runner, self.api, 1, NODE)
        with patch.object(bot, '_save_active', side_effect=OSError('full')):
            self.assertIsNone(launch())
        self.assertFalse(bot.RUNNING or bot.JOBS)
        with patch.object(asyncio, 'create_task', side_effect=RuntimeError('no loop')):
            self.assertIsNone(launch())
        self.assertFalse(bot.RUNNING or bot.load_active_jobs())
        jid = launch()
        with patch.object(bot, 'MAX_RUNNING_JOBS', 1):
            self.assertIsNone(bot.launch_job(NODE, 'nq', runner, self.api, 1, NODE))
        task = bot._BACKGROUND_JOBS[jid]
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0)
        self.assertFalse(bot.RUNNING or bot.load_active_jobs() or bot._BACKGROUND_JOBS)
        self.assertEqual(bot.load_history()[-1]['status'], 'cancelled')

    async def test_ip_launch_precedes_failed_notice_and_context_is_scoped(self):
        for kind, action in [('bgp', 'bgpip'), ('ippure', 'ippureip')]:
            with self.subTest(kind=kind):
                async def runner(api, chat_id, node, jid, *args):
                    image = self.root/'out.png'
                    image.write_bytes(b'result')
                    saved = bot.persist_result_file(node, kind, image, '.png', False)
                    self.assertEqual(Path(saved).parent.name, bot.job_storage.job_token(jid))
                    bot.JOBS[jid].update(status='done', media_path=saved)
                    bot.finish_job(jid)
                query = SimpleNamespace(data=f'{action}:192.0.2.9', message=SimpleNamespace(chat_id=1), answer=AsyncMock())
                async def fail_notice(*args, **kwargs):
                    self.assertTrue(bot._BACKGROUND_JOBS)
                    await asyncio.sleep(0)
                    raise RuntimeError('Telegram offline')
                with patch.object(bot, 'guard', AsyncMock(return_value=True)), patch.object(bot, f'run_{kind}_task', runner), \
                        patch.object(bot, 'send_running_notice', fail_notice):
                    await bot.on_button(SimpleNamespace(callback_query=query), SimpleNamespace(bot=self.api))
                await asyncio.sleep(0)
                self.assertFalse(bot.RUNNING or bot._BACKGROUND_JOBS)
                self.assertIsNone(bot._TASK_JID.get())
                self.assertEqual(bot.load_history()[-1]['status'], 'done')
                self.assertTrue(bot.load_history()[-1]['notice_error'])

    async def test_bound_old_job_resend_and_limits(self):
        node = dict(NODE, id='x'*36, name='😃<&>'*5000)
        archive = bot.kind_result_dir(node, 'stream-unified') / 'report.txt'
        archive.parent.mkdir(parents=True)
        archive.write_text('first'*5000)
        old = dict(job_id='old', kind='stream', status='done', server_id=node['id'], raw_path=str(archive),
                   urls=['https://example.invalid/'+'<'*5000], selected='&'*3500)
        rows = [old] + [dict(old, job_id=f'new-{i}', raw_path=None) for i in range(60)]
        bot.save_history(rows)
        self.assertEqual(bot.history_item_for(node, 'stream', 'old'), old)
        text, markup = bot._history_page(node, 'stream', 7)
        self.assertLessEqual(len(text.encode('utf-16-le')), 8192)
        self.assertLessEqual(len(bot.history_detail_text(node, 'stream', 'old').encode('utf-16-le')), 8192)
        for row in markup.inline_keyboard:
            for button in row:
                self.assertLessEqual(len(button.callback_data.encode()), 64)
        token = bot._history_token(old)
        bot.save_history(rows + [dict(old, job_id='even-newer')])
        q = SimpleNamespace(message=SimpleNamespace(chat_id=1), edit_message_text=AsyncMock())
        with patch.object(bot, 'find_server_by_id', return_value=node):
            await bot._on_history_button(q, self.api, f'histr:{node["id"]}:{token}')
        self.assertEqual(self.api.send_document.await_args.kwargs['document'], archive.read_bytes())
        self.assertIsNone(bot._history_by_token(NODE, token))
        self.assertIsNone(bot.history_item_for(node, 'stream', 'gone'))

    def test_only_explicit_new_unreferenced_files_are_eligible(self):
        old = bot.kind_result_dir(NODE, 'ipq')/'latest.png'
        old.parent.mkdir(parents=True)
        old.write_bytes(b'legacy')
        backup = self.root/'servers.json.bak-legacy'
        backup.write_bytes(b'legacy')
        bot.initialize_history()
        bot.register_inventory_backup(backup)  # Off. Enabling later must not enroll existing files.
        self.assertFalse((bot._job_state_dir()/'retention').exists())
        bot.RETENTION_DAYS.update(result=1, backup=1)
        generated = []
        for i in range(3):
            jid, key = bot.start_job(NODE, 'ipq')
            path = bot.persist_result_file(NODE, 'ipq', old, jid=jid)
            bot.JOBS[jid].update(status='done', media_paths=[path])
            generated.append(Path(path))
            bot.finish_job(jid, key)
        generated[1].write_bytes(b'changed after enrollment')
        new_backups = [self.root / ('servers.json.bak-new-' + str(i)) for i in range(2)]
        for path in new_backups:
            path.write_bytes(b'new')
            bot.register_inventory_backup(path)
            time.sleep(0.005)
        self.assertEqual(bot.load_history()[-1]['media_paths'], [str(generated[-1])])
        def cleanup(age):
            return bot.job_storage.cleanup(bot._job_state_dir(), bot.RESULTS_DIR, bot.SERVERS_JSON,
                                           bot.load_history(), bot.RETENTION_DAYS, now=time.time()+age)
        self.assertEqual(cleanup(3600), 0)
        self.assertEqual(bot.job_storage.cleanup(bot._job_state_dir(), bot.RESULTS_DIR, bot.SERVERS_JSON, [],
                                                 {'result': 1, 'backup': 0}, now=time.time()+2*86400), 0)
        self.assertEqual(cleanup(2*86400), 2)
        self.assertFalse(generated[0].exists() or new_backups[0].exists())
        self.assertTrue(all(p.exists() for p in [backup, old, *generated[1:], new_backups[1]]))

    def test_memory_bound_storage_warning_and_latest_complete_protection(self):
        source = self.root/'report.png'
        source.write_bytes(b'png')
        with patch.object(bot, 'JOB_SUMMARY_LIMIT', 2):
            for i in range(4):
                jid, key = bot.start_job(NODE, 'bgp')
                if not i:
                    image = bot.persist_result_file(NODE, 'bgp', source, jid=jid)
                    bot.JOBS[jid].update(status='done', media_paths=[image])
                else:
                    bot.JOBS[jid].update(status='failed', stderr='x'*10000)
                bot.finish_job(jid, key)
        self.assertEqual(len(bot.JOBS), 2)
        self.assertFalse(any('stderr' in job for job in bot.JOBS.values()))
        self.assertEqual([r['status'] for r in bot.load_history()], ['done', 'failed'])
        with patch.object(bot, 'STORAGE_WARN_MIB', 1), patch.object(bot.job_storage, 'storage_usage', return_value=(2**21, 3, 1, 2**31)):
            bot.check_storage()
        self.assertIn('容量预警', bot._STORAGE_MESSAGE)


if __name__ == '__main__':
    unittest.main()

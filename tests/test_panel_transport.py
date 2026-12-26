"""Local PTB serialization, action binding and transport failure paths."""
import asyncio
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from telegram import Bot
from telegram.error import BadRequest
from test_full_features import bot
from panel_callbacks import ButtonStore, PanelBot, endpoint_map
from guko_transport import collect


class PanelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s = {'id': 'stable', 'host': 'example.invalid', 'ssh': {'port': 1234}}
        self.inv = {'servers': [self.s]}
        self.store = ButtonStore(lambda: endpoint_map(self.inv, bot.server_id))

    async def test_real_ptb_transport_uses_short_chat_bound_buttons(self):
        client = PanelBot('12345:offline', self.store)
        with patch.object(Bot, '_do_post', new=AsyncMock(return_value=True)) as send:
            await client.edit_message_text('x', chat_id=222, message_id=2, reply_markup=bot.server_markup(self.s))
            data = send.await_args.kwargs.get('data') or send.await_args.args[1]
            keys = [b.callback_data for row in data['reply_markup'].inline_keyboard for b in row if b.callback_data]
            self.assertTrue(keys and all(k.startswith('g:') and len(k.encode()) <= 64 for k in keys))
            self.assertEqual(self.store.resolve(222, keys[0]), 'ipq:stable')
            self.assertIsNone(self.store.resolve(333, keys[0]))
            self.s['ssh']['port'] += 1
            self.assertIsNone(self.store.resolve(222, keys[0]))
            self.assertIsNone(self.store.resolve(222, 'delconfirm:stable'))

    async def test_duplicate_edit_only(self):
        client = PanelBot('12345:offline', self.store)
        with patch.object(Bot, '_do_post', side_effect=BadRequest('Message is not modified: same')):
            self.assertTrue(await client.edit_message_text('x', chat_id=1, message_id=2))
        with patch.object(Bot, '_do_post', side_effect=BadRequest('bad markup')):
            with self.assertRaises(BadRequest):
                await client.edit_message_text('x', chat_id=1, message_id=2)

    async def test_old_action_and_disabled_entry_do_not_launch(self):
        q = SimpleNamespace(id='42', data='ipq:stable', answer=AsyncMock(), message=SimpleNamespace(chat_id=1))
        update = SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=1))
        with patch.object(bot,'ALLOWED_USERS', {'1'}), patch.object(bot,'BUTTONS',self.store), \
                patch.object(bot,'launch_job') as start, patch.object(bot,'find_server_by_id') as find:
            await bot.dispatch_button(update, None)
            self.assertIn('失效', q.answer.await_args.args[0])
            with patch.dict(os.environ, ENABLE_IPQ='false'):
                await bot.on_button(update, None, decoded='ipqrun:stable:4')
                self.assertIn('未启用', q.answer.await_args.args[0])
            start.assert_not_called()
            find.assert_not_called()

    async def test_pagination_and_large_output(self):
        inv = {'servers': [{'id': str(i),'name':str(i)} for i in range(110)]}
        with patch.object(bot,'load_inventory',return_value=inv):
            for markup in (bot.main_menu_markup(1), bot.server_sort_markup(inv['servers'],1)):
                self.assertLess(sum(len(row) for row in markup.inline_keyboard),100)
        client = SimpleNamespace(send_document=AsyncMock(),send_message=AsyncMock())
        self.assertTrue(await bot.send_original_output(client, 1, 'x'*50000))
        client.send_document.assert_awaited_once()
        client.send_message.assert_not_awaited()


class CollectorTests(unittest.IsolatedAsyncioTestCase):
    async def test_url_split_and_real_nonzero(self):
        script = "import time;print('https://Report.Check.Place/ip/',end='',flush=True);time.sleep(.05);print('test.svg');raise SystemExit(3)"
        code, out, url = await bot.run_until_report([sys.executable,'-c',script],timeout=3)
        self.assertEqual((3, 'https://Report.Check.Place/ip/test.svg'), (code,url))
        self.assertIn('test.svg',out)

    async def test_output_bounded(self):
        code, out = await collect([sys.executable,'-c','print("z"*150000)'],timeout=3,limit=4096)
        self.assertEqual(code,125)
        self.assertLessEqual(len(out.encode()),4096)
        self.assertIn('截断',out)

    async def test_cancel_group_and_keep_timeout_output(self):
        with tempfile.TemporaryDirectory() as root:
            pidfile = Path(root)/'pid'
            child = f'import os,time;open({str(pidfile)!r},"w").write(str(os.getpid()));time.sleep(30)'
            script = f'import subprocess,sys,time;subprocess.Popen([sys.executable,"-c",{child!r}]);print("early",flush=True);time.sleep(30)'
            task = asyncio.create_task(collect([sys.executable,'-c',script], timeout=15))
            async with asyncio.timeout(5):
                while not pidfile.exists() or not pidfile.read_text():
                    await asyncio.sleep(.01)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError): await task
            stat = Path('/proc')/pidfile.read_text()/'stat'
            async with asyncio.timeout(3):
                while stat.exists():
                    try:
                        if stat.read_text().split()[2] == 'Z': break
                    except FileNotFoundError:
                        break
                    await asyncio.sleep(.02)
            code, text = await collect([sys.executable,'-c','import time;print("early",flush=True);time.sleep(30)'],timeout=.4)
            self.assertEqual(code,124)
            self.assertIn('early',text)

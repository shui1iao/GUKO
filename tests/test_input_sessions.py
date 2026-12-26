"""Conversation boundaries below the PTB transport; no Telegram, SSH or live inventory."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, patch

from test_full_features import bot, callbacks


class InputSessions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s = {'id': 'old', 'name': 'A', 'host': '192.0.2.1',
                  'ssh': {'host': '192.0.2.2'}, 'specs': {'cpu': 'known'}}
        self.defaults = {'user': 'admin', 'port': 2222, 'key': '/default'}
        inv = {'servers': [self.s], 'defaults': {'ssh': self.defaults}}
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for name, value in {
            'ALLOWED_USERS': {'1', '2', '3'}, 'ADMIN_USERS': {'1', '2'}, 'ADD_SESSIONS': {},
            'KEYS_DIR': Path(temp.name), 'load_inventory': lambda: inv,
            'find_server_by_id': lambda sid: self.s if sid == 'old' else None,
            'main_menu_markup': lambda: None, 'tool_enabled': lambda name: True,
            'bot_task_started_notice': AsyncMock(), 'geolocate_host': lambda host: None,
        }.items():
            p = patch.object(bot, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.tasks = []
        self.context = Obj(bot=Obj(), application=Obj(create_task=lambda coro, update=None: self.tasks.append(coro)))

    async def asyncTearDown(self):
        for coro in self.tasks:
            coro.close()
        for key, sess in list(bot.ADD_SESSIONS.items()):
            bot._expire_session(key, sess['token'])

    def update(self, user=1, chat=-10, text='', data=None):
        message = Obj(text=text, chat_id=chat, reply_text=AsyncMock(return_value=None))
        q = Obj(data=data, message=message, answer=AsyncMock(), edit_message_text=AsyncMock(return_value=None))
        return Obj(effective_user=Obj(id=user), effective_chat=Obj(id=chat), message=message,
                   effective_message=message, callback_query=q if data is not None else None)

    async def click(self, action, **kwargs):
        u = self.update(data=action, **kwargs)
        await bot.on_button(u, self.context)
        return u.callback_query.edit_message_text

    async def send(self, text, **kwargs):
        u = self.update(text=text, **kwargs)
        await bot.fallback_panel(u, self.context)
        return u.message.reply_text

    def button(self, sender, action):
        markup = sender.await_args.kwargs['reply_markup']
        return next(data for data in callbacks(markup) if data.startswith(action + ':'))

    async def single(self, **kwargs):
        menu = await self.click('add:start', **kwargs)
        await self.click(self.button(menu, 'add:one'), **kwargs)
        return await self.send('B 192.0.2.5', **kwargs)

    async def test_group_users_chat_and_step_isolation(self):
        first = await self.single()
        self.assertIn('admin@192.0.2.5:2222', first.await_args.args[0])
        other = await self.single(user=2)
        old = self.button(first, 'addauth:skip')
        for kwargs in ({'user': 2}, {'user': 3}, {'chat': 11}):
            await self.click(old, **kwargs)
        await self.click(self.button(other, 'addauth:password'), user=2)
        await self.send('ignored', user=3)
        await self.click(self.button(other, 'addauth:skip'), user=2)
        self.assertEqual(bot.ADD_SESSIONS[-10, 2]['step'], 'single_password')
        await self.click(self.button(first, 'add:cancel'))
        await self.single()
        await self.click(old)  # Same chat, actor and step, but a different operation.
        await self.click('addauth:skip')  # Unknown pre-restart keyboard.
        await self.click(self.button(first, 'add:cancel'))
        self.assertEqual(bot.ADD_SESSIONS[-10, 1]['step'], 'single_auth')
        bot.ADMIN_USERS.remove('2')
        await self.send('ignored', user=2)
        self.assertNotIn((-10, 2), bot.ADD_SESSIONS)
        self.assertEqual(self.tasks, [])

    async def test_private_expiry_restart_and_changed_defaults(self):
        first = await self.single(chat=1)
        bot.ADD_SESSIONS[1, 1]['expires'] = 0
        await self.click(self.button(first, 'addauth:default'), chat=1)
        self.assertFalse(bot.ADD_SESSIONS)
        await self.click(self.button(first, 'addauth:skip'), chat=1)
        second = await self.single(chat=1)
        self.defaults['port'] += 1
        await self.click(self.button(second, 'addauth:default'), chat=1)
        self.assertFalse(bot.ADD_SESSIONS)
        self.assertFalse(self.tasks)

    async def test_single_invalid_fields_and_reply_to_old_prompt(self):
        menu = await self.click('add:start')
        await self.click(self.button(menu, 'add:one'))
        for text in ('"bad 192.0.2.8', 'B 192.0.2.8 65536', 'B 192.0.2.8 22 user extra'):
            await self.send(text)
            self.assertEqual(bot.ADD_SESSIONS[-10, 1]['step'], 'single_basic')
        auth = await self.send('B 192.0.2.8 53580 other')
        self.assertIn('other@192.0.2.8:53580', auth.await_args.args[0])
        await self.click(self.button(auth, 'addauth:password'))
        bot.ADD_SESSIONS[-10, 1]['prompt_id'] = 100
        u = self.update(text='wrong reply')
        u.message.message_id = 101
        u.message.reply_to_message = Obj(message_id=90)
        await bot.fallback_panel(u, self.context)
        self.assertFalse(self.tasks)
        self.assertEqual(bot.ADD_SESSIONS[-10, 1]['step'], 'single_password')

    async def test_download_cannot_commit_after_cancel_and_restart(self):
        first = await self.single()
        upload = await self.click(self.button(first, 'addauth:key'))

        async def download():
            await self.click(self.button(upload, 'add:cancel'))
            await self.single()
            return b'not-a-key'

        u = self.update()
        u.message.chat = Obj(send_action=AsyncMock())
        u.message.document = Obj(file_name='key', file_size=10, get_file=AsyncMock(
            return_value=Obj(download_as_bytearray=download)))
        with patch.object(bot, 'save_private_key') as save:
            await bot.document_handler(u, self.context)
            save.assert_not_called()
        self.assertEqual(bot.ADD_SESSIONS[-10, 1]['step'], 'single_auth')

    async def test_upload_unique_and_cancel_removes_only_pending_key(self):
        begin = '-----BEGIN ' + 'OPENSSH PRIVATE KEY-----'
        end = '-----END ' + 'OPENSSH PRIVATE KEY-----'
        key = f'{begin}\nfixture\n{end}'
        old = Path(bot.save_private_key(-10, key, 'telegram-key'))
        port = await self.click('add:bulk')
        auth = await self.click(self.button(port, 'bulkport:per'))
        await self.click(self.button(auth, 'bulkauth:key'))
        lines = await self.send(key)
        pending = Path(bot.ADD_SESSIONS[-10, 1]['pending_key'])
        self.assertNotEqual(old, pending)
        self.assertEqual(pending.stat().st_mode & 0o777, 0o600)
        await self.click(self.button(lines, 'add:cancel'))
        self.assertFalse(pending.exists())
        self.assertTrue(old.exists())

    async def test_bulk_atomic_validation_uniform_port_and_background_conflict(self):
        start = await self.click('add:bulk')
        await self.click(self.button(start, 'bulkport:same'))
        for bad in ('0', '-1', '65536', 'abc'):
            await self.send(bad)
            self.assertEqual(bot.ADD_SESSIONS[-10, 1]['step'], 'bulk_port')
        auth = await self.send('53580')
        prompt = await self.click(self.button(auth, 'bulkauth:skip'))
        self.assertIn('名称 IP [用户]', prompt.await_args.args[0])
        self.assertNotIn('[端口]', prompt.await_args.args[0])
        self.assertIn('SSH 探测 IPv6', prompt.await_args.args[0])
        for invalid in ('"bad 192.0.2.5', 'bad 192.0.2.5 22 user'):
            await self.send('ok 192.0.2.4 user\n' + invalid)
            self.assertFalse(self.tasks)
        reply = await self.send('ok 192.0.2.4 user\nother 192.0.2.5')
        self.assertEqual(len(self.tasks), 1)
        self.assertFalse(bot.ADD_SESSIONS)
        await self.click('add:start')
        with (patch.object(bot, 'upsert_servers', side_effect=ValueError('名称冲突')) as batch,
              patch.object(bot, 'detect_server_ipv6', AsyncMock()) as detect):
            await self.tasks.pop()
            batch.assert_called_once()
            items = batch.call_args.args[0]
            self.assertEqual(len(items), 2)
            self.assertEqual(items[0]['ssh']['user'], 'user')
            self.assertEqual(items[1]['ssh']['port'], 53580)
            self.assertIn('名称冲突', reply.await_args.args[0])
            detect.assert_not_awaited()
        self.assertEqual(bot.ADD_SESSIONS[-10, 1]['step'], 'add_start')

    async def test_edit_rechecks_endpoint_and_confirmation(self):
        with patch.object(bot, 'update_server_by_id', return_value=self.s) as write:
            panel = await self.click('edit:old')
            await self.click(self.button(panel, 'editfield:old:password'))
            self.s['ssh']['host'] = '192.0.2.99'
            await self.send('private')
            write.assert_not_called()
            panel = await self.click('edit:old')
            await self.click(self.button(panel, 'editfield:old:host'))
            prompt = await self.send('192.0.2.3:6000')
            self.assertIn('admin@192.0.2.99:2222', prompt.await_args.args[0])
            self.assertIn('admin@192.0.2.3:6000', prompt.await_args.args[0])
            write.assert_not_called()
            self.defaults['user'] = 'other'
            await self.click(self.button(prompt, 'add:confirm'))
            write.assert_not_called()
            panel = await self.click('edit:old')
            await self.click(self.button(panel, 'editfield:old:host'))
            prompt = await self.send('192.0.2.3:6000')
            await self.click(self.button(prompt, 'add:confirm'))
            write.assert_called_once_with('old', {'host': '192.0.2.3', 'ssh': {'host': '192.0.2.3', 'port': 6000}})
            await self.click(self.button(prompt, 'add:confirm'))
            write.assert_called_once()

    async def test_edit_auth_explicitly_resets_incompatible_settings(self):
        with patch.object(bot, 'update_server_by_id', return_value=self.s) as write:
            panel = await self.click('edit:old')
            await self.click(self.button(panel, 'editdefault:old'))
            write.assert_called_once_with('old', {'ssh': {'auth': 'key', 'key': None, 'password': None}})
            panel = await self.click('edit:old')
            await self.click(self.button(panel, 'editfield:old:password'))
            await self.send('  exact password  ')
            write.assert_called_with('old', {'ssh': {'auth': 'password', 'key': None, 'password': '  exact password  '}})

    async def test_nexttrace_back_cancel_other_flow_disabled_and_delayed_input(self):
        with patch.object(bot, 'launch_job', return_value='job') as launch:
            for action in ('add:back', 'add:cancel'):
                prompt = await self.click('ntask:old', user=3)
                with patch.object(bot, 'server_detail_text_with_specs', AsyncMock(return_value='panel')):
                    await self.click(self.button(prompt, action), user=3)
                await self.send('192.0.2.8', user=3)
            await self.click('ntask:old')
            await self.click('add:bulk')
            await self.send('192.0.2.8')
            await self.click('ntask:old')
            self.defaults['port'] += 1
            await self.send('192.0.2.8')
            await self.click('ntask:old')
            with patch.object(bot, 'tool_enabled', return_value=False):
                await self.send('192.0.2.8')
                await self.click('ntask:old')
            await self.click('ntrun:old:192.0.2.8')
            await self.send('192.0.2.8')
            await self.click('ntask:old', user=3)
            await self.send('192.0.2.8', user=2)
            launch.assert_not_called()
            await self.send('192.0.2.8', user=3)
            await self.send('192.0.2.9', user=3)
            launch.assert_called_once()
            self.assertEqual(launch.call_args.kwargs['target'], '192.0.2.8')

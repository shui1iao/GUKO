"""Real PTB application, handlers and HTTP serialization against a local fake
Bot API. No Telegram, SSH or live inventory."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs

from telegram import Update
from telegram.ext import Application
from test_full_features import bot


class FakeTelegram(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        self.calls, self.lock = [], threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
                name = self.path.rsplit('/', 1)[1]
                data = {k: v[0] for k, v in parse_qs(body.decode(errors='replace')).items()}
                with outer.lock:
                    outer.calls.append((name, data))
                result = True
                if name == 'getMe':
                    result = {'id': 1, 'is_bot': True, 'first_name': 'x', 'username': 'x_bot'}
                elif name.startswith(('send', 'edit')):
                    result = {'message_id': 50, 'date': 1, 'chat': {'id': 1, 'type': 'private'}, 'text': 'x'}
                payload = json.dumps({'ok': True, 'result': result}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        super().__init__(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()


class EndToEnd(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.api = FakeTelegram()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.path = root / 'servers.json'
        self.path.write_text(json.dumps({'servers': [
            {'name': 'Alpha', 'host': '192.0.2.1', 'ssh': {'port': 2222}, 'specs': {'cpu_cores': '2'}},
            {'name': 'Beta', 'host': '192.0.2.2', 'ssh': {'port': 22}, 'specs': {'cpu_cores': '2'}}]}))
        for name, value in {'SERVERS_JSON': self.path, 'HISTORY_JSON': root / 'history.json', 'RESULTS_DIR': root / 'results',
                            'DATA_DIR': root, 'ALLOWED_USERS': {'1', '2'}, 'ADMIN_USERS': {'1'}, 'ADD_SESSIONS': {},
                            'JOBS': {}, 'RUNNING': set()}.items():
            p = patch.object(bot, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.app = bot.build_application(base_url=f'http://127.0.0.1:{self.api.server_port}/bot')
        await self.app.initialize()
        self.serial = 0

    async def asyncTearDown(self):
        await self.app.shutdown()
        self.api.shutdown()
        self.api.server_close()

    async def feed(self, *, text=None, data=None, user=1):
        self.serial += 1
        person = {'id': user, 'is_bot': False, 'first_name': 'u'}
        message = {'message_id': self.serial, 'date': 1, 'chat': {'id': user, 'type': 'private'}, 'from': person, 'text': text or 'menu'}
        if text and text.startswith('/'):
            message['entities'] = [{'type': 'bot_command', 'offset': 0, 'length': len(text.split()[0])}]
        raw = {'update_id': self.serial}
        if data is None:
            raw['message'] = message
        else:
            raw['callback_query'] = {'id': str(self.serial), 'from': person, 'chat_instance': 'c', 'message': message, 'data': data}
        start = len(self.api.calls)
        await self.app.process_update(Update.de_json(raw, self.app.bot))
        for _ in range(200):
            await asyncio.sleep(.01)
            if len(self.api.calls) > start:
                break
        await asyncio.sleep(.05)
        return self.api.calls[start:]

    @staticmethod
    def buttons(calls):
        found = {}
        for _, data in calls:
            for row in json.loads(data.get('reply_markup', '{}')).get('inline_keyboard', []):
                found.update({b['text']: b['callback_data'] for b in row if 'callback_data' in b})
        return found

    async def test_menu_to_launch_and_stale_buttons(self):
        menu = self.buttons(await self.feed(text='/list'))
        alpha = next(v for k, v in menu.items() if 'Alpha' in k)
        self.assertTrue(all(v.startswith('g:') for v in menu.values()))
        panel_calls = await self.feed(data=alpha)
        self.assertEqual([n for n, _ in panel_calls if n == 'answerCallbackQuery'], ['answerCallbackQuery'])
        panel = self.buttons(panel_calls)
        with patch.object(bot, 'run_bgp_task', AsyncMock()) as run:
            await self.feed(data=next(v for k, v in panel.items() if 'BGP' in k))
            run.assert_awaited_once()
            self.assertEqual(run.await_args.args[2]['host'], '192.0.2.1')
        self.assertEqual(bot.RUNNING, set())
        # A raw pre-upgrade action, another user's token and a retargeted server all fail closed.
        with patch.object(bot, 'launch_job') as launch:
            for data, user in (('bgp:192.0.2.1-2222', 1), (alpha, 2)):
                calls = await self.feed(data=data, user=user)
                self.assertEqual([n for n, _ in calls], ['answerCallbackQuery'])
                self.assertIn('失效', calls[0][1]['text'])
            inv = json.loads(self.path.read_text())
            inv['servers'][0]['ssh']['port'] = 3333
            inv['servers'][0]['id'] = '192.0.2.1-2222'
            self.path.write_text(json.dumps(inv))
            calls = await self.feed(data=next(v for k, v in panel.items() if 'IP质量' in k))
            self.assertIn('失效', calls[0][1]['text'])
            launch.assert_not_called()

    async def test_command_cancels_pending_input_and_errors_are_reported(self):
        menu = self.buttons(await self.feed(text='/list'))
        await self.feed(data=menu['➕ 添加服务器'])
        self.assertTrue(bot.ADD_SESSIONS)
        await self.feed(text='/version')
        self.assertFalse(bot.ADD_SESSIONS)
        with patch.object(bot, 'menu_text', side_effect=RuntimeError('secret detail')):
            calls = await self.feed(text='/list')
        self.assertIn('发生错误', calls[0][1]['text'])
        self.assertNotIn('secret', str(calls))

    async def test_many_concurrent_reports_share_a_large_pool(self):
        default = Application.builder().token('1:a').build().bot
        self.assertEqual(self.app.bot._request[1]._client_kwargs['limits'], default._request[1]._client_kwargs['limits'])
        await asyncio.gather(*(self.app.bot.send_message(1, str(i)) for i in range(40)))

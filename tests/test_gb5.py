from __future__ import annotations

import asyncio
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("ALLOWED_USERS", "1")

spec = importlib.util.spec_from_file_location(
    "guko_bot_gb5_under_test", ROOT / "telegram-bot" / "bot.py"
)
assert spec and spec.loader
bot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bot)
from frozen_sources import install as inject_frozen_sources
inject_frozen_sources(bot)


class Geekbench5CommandTest(unittest.TestCase):
    def test_low_available_memory_gets_temporary_swap(self):
        command = bot.gb5_remote_command()

        self.assertIn("MemAvailable:", command)
        self.assertIn("SwapFree:", command)
        self.assertIn("memory_headroom_kb", command)
        self.assertIn("-lt 1500000", command)
        self.assertIn("fallocate -l 2G", command)
        self.assertNotIn("MemTotal:", command)
        self.assertNotIn("-lt 900000", command)

    def test_command_tracks_oom_kills_and_is_valid_posix_shell(self):
        command = bot.gb5_remote_command()

        self.assertIn("/proc/vmstat", command)
        self.assertIn(bot.GB5_OOM_MARKER, command)
        checked = subprocess.run(
            ["/bin/sh", "-n"],
            input=command,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_claim_url_is_canonicalized_and_secret_is_removed(self):
        raw = (
            "https://browser.geekbench.com/v5/cpu/24480000\n"
            "https://browser.geekbench.com/v5/cpu/24480000/claim?key=private-value"
        )

        cleaned = bot.sanitize_geekbench5_output(raw)

        self.assertNotIn("claim?key=", cleaned)
        self.assertNotIn("private-value", cleaned)
        self.assertEqual(
            bot.canonical_geekbench5_url(raw),
            "https://browser.geekbench.com/v5/cpu/24480000",
        )
        self.assertEqual(
            bot.parse_geekbench5_scores(raw)["url"],
            "https://browser.geekbench.com/v5/cpu/24480000",
        )

    def test_swap_cleanup_checks_only_the_owned_file_and_retains_it_on_uncertainty(self):
        # Isolated cleanup function only. No swapon/swapoff, /proc mutations or SSH.
        for state in ('failed', 'still-active', 'inactive', 'released', 'unreadable', 'unowned'):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                bundle = root / 'private'
                bundle.mkdir()
                swap = bundle / 'geekbench5.swap'
                swap.touch()
                table = root / 'swaps'
                header = 'Filename Type Size Used Priority\n/OTHER file 1 0 0\n'
                if state != 'unreadable':
                    table.write_text(header + ('' if state == 'inactive' else f'{swap} file 1 0 0\n'))
                command = bot._GB5_SWAP_STATE.replace('/proc/swaps', 'swaps') + bot._GB5_CLEANUP + r'''
                    timeout() {
                        printf '%s' "$*" > attempt
                        [ "$state_fixture" != failed ] || return 5
                        if [ "$state_fixture" = released ]; then printf '%s' "$header" > swaps; fi
                        return 0
                    }
                    bundle="$PWD/private"; swapfile="$bundle/geekbench5.swap"
                    swap_owned=1; if [ "$state_fixture" = unowned ]; then swap_owned=0; fi
                    trap cleanup EXIT; exit 137
                '''
                result = subprocess.run(['/bin/sh', '-c', command], cwd=root, capture_output=True,
                                        env=dict(os.environ, state_fixture=state, header=header), text=True, timeout=5)
                self.assertEqual(result.returncode, 137, result.stderr)
                expected = state in ('inactive', 'released')
                self.assertEqual(swap.exists(), not expected)
                self.assertIn(bot.GB5_CLEANUP_OK if expected else bot.GB5_CLEANUP_FAILED, result.stdout)
                if state in ('failed', 'still-active', 'released'):
                    self.assertEqual((root / 'attempt').read_text(), f'-k 5 45 swapoff {swap}')
                else:
                    self.assertFalse((root / 'attempt').exists())
                if not expected:
                    self.assertIn(str(swap), result.stdout)

    def test_csv_endpoint_supplies_scores_and_metadata(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = (
            b'ID,24480000\nModel,"QEMU Standard PC"\nProcessor,AMD EPYC\n'
            b'Platform,Linux x86 (64-bit)\nSingle-Core,926\nMulti-Core,1669\n'
        )

        with patch.object(bot.urllib.request, "urlopen", return_value=response) as urlopen:
            scores = bot.fetch_geekbench5_csv_scores(
                "https://browser.geekbench.com/v5/cpu/24480000/claim?key=private-value"
            )

        self.assertEqual(scores["single"], "926")
        self.assertEqual(scores["multi"], "1669")
        self.assertEqual(scores["processor"], "AMD EPYC")
        self.assertEqual(scores["url"], "https://browser.geekbench.com/v5/cpu/24480000")
        self.assertEqual(urlopen.call_args.args[0].full_url, "https://browser.geekbench.com/v5/cpu/24480000.csv")

    def test_result_image_contains_score_card_and_separate_progress_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "gb5.png"
            bot.gb5_result_image(
                {"name": "Hidden server metadata"},
                {
                    "single": "926",
                    "multi": "1669",
                    "url": "https://browser.geekbench.com/v5/cpu/24480000",
                },
                output,
            )
            with bot.Image.open(output) as image:
                self.assertEqual(image.size, (940, 520))
                rgb = image.convert("RGB")
                self.assertEqual(rgb.getpixel((0, 0)), (245, 247, 250))
                self.assertEqual(rgb.getpixel((30, 30)), (255, 255, 255))
                self.assertEqual(rgb.getpixel((30, 310)), (255, 255, 255))
                self.assertEqual(rgb.getpixel((260, 399)), (47, 111, 191))
                self.assertEqual(rgb.getpixel((700, 399)), (219, 234, 254))
                self.assertEqual(rgb.getpixel((750, 464)), (22, 163, 74))


class GeekbenchTaskTest(unittest.IsolatedAsyncioTestCase):
    public = 'https://browser.geekbench.com/v5/cpu/24480000'
    output = ('Single-Core Score 926\nMulti-Core Score 1669\n' + public +
              '/ClAiM?source=test&Key=private-value\n' + public + '?claim=private-value\n' +
              public + '/cla\x1b[32mim?key=private-value\x1b[0m\n')
    server = {'id': 'mock', 'host': 'test.invalid', 'name': 'GB5'}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.job = {'status': 'running', 'server_id': 'mock', 'kind': 'gb5'}
        self.api = SimpleNamespace(send_message=AsyncMock(), send_photo=AsyncMock())
        self.runner = AsyncMock()
        for mock in (patch.dict(bot.JOBS, {'j': self.job}, clear=True),
                     patch.object(bot, 'RESULTS_DIR', self.root), patch.object(bot, 'finish_job'),
                     patch.object(bot, 'ssh_args', side_effect=lambda s,c,**kw: ['stub',c]),
                     patch.object(bot, 'ssh_env_for', return_value=None),
                     patch.object(bot, 'run_subprocess', self.runner),
                     patch.object(bot, 'fetch_geekbench5_csv_scores', side_effect=AssertionError('offline'))):
            mock.start()
            self.addCleanup(mock.stop)

    async def test_no_claim_in_any_file_history_or_failed_delivery_and_no_stale_picture(self):
        self.runner.return_value = (0, self.output + '\n' + bot.GB5_CLEANUP_OK + '\n')
        self.api.send_photo.side_effect = RuntimeError('offline')
        self.api.send_message.side_effect = RuntimeError('offline')
        saved = self.root / 'history.json'
        with patch.object(bot, 'HISTORY_JSON', saved), patch.object(bot, 'gb5_result_image', wraps=bot.gb5_result_image) as render:
            await bot.run_gb5_task(self.api, 1, self.server, 'j')
            bot.history_append('j', self.job)
        self.assertEqual(self.job['status'], 'done')
        self.assertEqual(self.job['exit_code'], 0)
        self.assertEqual(self.job['report_url'], self.public)
        self.assertNotIn('render_error', self.job)
        self.assertIn('delivery_error', self.job)
        self.assertTrue(Path(self.job['media_path']).is_file())
        self.assertFalse(Path(render.call_args.args[-1]).exists())
        self.assertIn(self.public, Path(self.job['raw_path']).read_text())
        for path in self.root.rglob('*'):
            if path.is_file():
                self.assertNotIn(b'private-value', path.read_bytes())
        self.assertNotIn('private-value', repr(self.job) + repr(self.api.send_message.await_args_list))
        self.runner.assert_awaited_once()

    async def test_failed_swap_cleanup_and_score_archive_do_not_erase_result(self):
        self.runner.return_value = (0, self.output + bot.GB5_CLEANUP_FAILED)
        with patch.object(bot, 'persist_result_file', side_effect=OSError('full')):
            await bot.run_gb5_task(self.api, 1, self.server, 'j')
        self.assertEqual(self.job['status'], 'done')
        self.assertIn('artifact_error', self.job)
        self.assertNotIn('render_error', self.job)
        self.assertIn('geekbench5.swap', self.job['cleanup_error'])
        self.assertIn('geekbench5.swap', self.api.send_message.await_args.args[1])
        self.api.send_photo.assert_awaited_once()

    async def test_oom_is_an_observation_not_a_kill_attribution(self):
        self.runner.return_value = (137, self.output + bot.GB5_OOM_MARKER + '\n' + bot.GB5_CLEANUP_OK + '\n')
        await bot.run_gb5_task(self.api, 1, self.server, 'j')
        self.assertEqual((self.job['status'], self.job['exit_code']), ('failed', 137))
        message = self.api.send_message.await_args.args[1]
        self.assertIn('137', message)
        self.assertIn('无法据此确认', message)
        self.assertNotIn('private-value', message)
        self.assertNotIn('private-value', Path(self.job['raw_path']).read_text())

    async def test_cancel_runs_one_scoped_read_only_check_on_same_connection_target(self):
        self.runner.side_effect = [asyncio.CancelledError(), asyncio.TimeoutError()]
        with self.assertRaises(asyncio.CancelledError):
            await bot.run_gb5_task(self.api, 1, self.server, 'j')
        self.assertEqual(self.job['status'], 'cancelled')
        self.assertIn('geekbench5.swap', self.job['cleanup_error'])
        execution, check = self.runner.await_args_list
        self.assertEqual(execution.args[0][:-1], check.args[0][:-1])
        self.assertEqual(check.kwargs['timeout'], 20)
        for command in (execution, check):
            self.assertIn(self.job['cleanup_error'].split('：')[-1].rsplit('/',1)[0], command.args[0][-1])
        for forbidden in ('rm ', 'swapon', 'swapoff', '--upload'):
            self.assertNotIn(forbidden, check.args[0][-1])


if __name__ == "__main__":
    unittest.main()

"""Offline tests for chart targets and the BGP/IPPure/NextTrace task runners."""
import asyncio
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("ALLOWED_USERS", "1")
spec = importlib.util.spec_from_file_location("chart_bot_under_test", ROOT / "telegram-bot/bot.py")
assert spec and spec.loader
bot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bot)
import guko_chart_target as targets

IP = "203.0.113.7"
SERVER = {"id": "9", "name": "Test", "host": IP}


def client(**overrides):
    methods = {name: AsyncMock() for name in ("send_message", "send_photo", "send_document")}
    return SimpleNamespace(**{**methods, **overrides})


def messages(chat):
    return "\n".join(str(call.args[1]) for call in chat.send_message.await_args_list)


class TargetTest(unittest.TestCase):
    def test_complete_addresses_and_domains(self):
        for value, expected in (
            (IP, IP), (f" {IP} ", IP), (f"https://{IP}:8443/path", IP),
            ("Example.COM.", "example.com"), ("https://example.com/a?q=1.1.1.1", "example.com"),
            ("example.com:443", "example.com"), ("1.1.1.1.example.com", "1.1.1.1.example.com"),
        ):
            with self.subTest(value=value):
                self.assertEqual(targets.parse_chart_target(value), expected)

    def test_partial_or_ambiguous_targets_are_rejected(self):
        for value in (
            "", None, "host 1.1.1.1", "1.1.1.1 2.2.2.2", "x1.1.1.1", "1.1.1.1.1", "999.1.1.1", "01.1.1.1",
            "1.1.1.0/24", "2001:db8::1", "[2001:db8::1]", "user@example.com", "localhost", "-a.example.com",
            "a..example.com", "example.com:0", "example.com:99999", "ftp://example.com", "a.com;id", "$(id).com",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                targets.parse_chart_target(value)

    def test_domain_is_resolved_once_and_literal_never(self):
        with patch.object(targets.socket, "getaddrinfo", return_value=[(0, 0, 0, "", (IP, 0))]) as lookup:
            self.assertEqual(asyncio.run(bot.resolve_target_to_ipv4("https://example.com/1.1.1.1")), (IP, "example.com"))
            lookup.assert_called_once()
            self.assertEqual(asyncio.run(bot.resolve_target_to_ipv4(IP)), (IP, None))
            lookup.assert_called_once()


class ToolSelectionTest(unittest.TestCase):
    def test_bundled_tool_beats_old_data_copy_but_not_an_explicit_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            stale = data / "tools" / "bgp_fetch.py"
            stale.parent.mkdir()
            stale.write_text("stale")
            custom = data / "custom.py"
            custom.write_text("custom")
            with patch.object(bot, "DATA_DIR", data):
                self.assertEqual(bot.chart_tool_path("bgp_fetch.py", stale), ROOT / "telegram-bot/tools/bgp_fetch.py")
                self.assertEqual(bot.chart_tool_path("bgp_fetch.py", custom), custom)
                with self.assertRaises(RuntimeError):
                    bot.chart_tool_path("absent.py", data / "tools" / "absent.py")

    def test_missing_browser_never_installs_anything(self):
        run = AsyncMock(return_value=(2, ""))
        with patch.object(bot.shutil, "which", return_value="/usr/bin/node"), patch.object(bot, "run_subprocess", run):
            with self.assertRaisesRegex(RuntimeError, "Dockerfile"):
                asyncio.run(bot.ensure_ippure_tool())
        run.assert_awaited_once()
        self.assertEqual(run.await_args.args[0][:2], ["node", "-e"])


class IPPureTest(unittest.TestCase):
    def generate(self, tmp, *, marker=IP, corrupt=False):
        async def run(args, timeout, **_kwargs):
            png = Path(args[args.index("--outdir") + 1]) / "ippure.png"
            bot.Image.effect_noise((200, 200), 50).save(png)
            if corrupt:
                png.write_bytes(png.read_bytes()[:-2000])
            return 0, (f"IPPURE_VERIFIED={marker}\n" if marker else "") + f"{png}\n"

        with patch.object(bot, "IPPURE_TMP_ROOT", Path(tmp)), patch.object(
            bot, "ensure_ippure_tool", AsyncMock(return_value=Path("tool.js"))
        ), patch.object(bot, "run_subprocess", side_effect=run):
            return asyncio.run(bot.generate_ippure_png(IP))

    def test_only_a_confirmed_decodable_image_is_returned(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(self.generate(tmp).is_file())
        for case in ({"marker": None}, {"marker": "203.0.113.70"}, {"corrupt": True}):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(RuntimeError):
                    self.generate(tmp, **case)
                self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_image_outside_the_task_directory_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "other.png"
            bot.Image.new("RGB", (10, 10)).save(outside)
            own = Path(tmp) / "own"
            own.mkdir()
            with self.assertRaises(RuntimeError):
                bot.verified_ippure_png(f"IPPURE_VERIFIED={IP}\n{outside}", IP, own)


class ChartRunnerTest(unittest.TestCase):
    def run_chart(self, kind, chat, *, generate=None, saved="/archive/x.png", server=SERVER):
        """Return (job, temporary directory still present)."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "job"
            work.mkdir()
            png = work / "chart.png"
            bot.Image.new("RGB", (20, 20)).save(png)
            persist = Mock(side_effect=saved) if isinstance(saved, Exception) else Mock(return_value=saved)
            finish = Mock()
            with patch.dict(bot.JOBS, {"j": {"status": "running"}}, clear=True), patch.object(
                bot, f"generate_{kind}_png", generate or AsyncMock(return_value=png)
            ), patch.object(bot, "persist_result_file", persist), patch.object(bot, "finish_job", finish):
                asyncio.run(getattr(bot, f"run_{kind}_task")(chat, 1, server, "j"))
                finish.assert_called_once()
                if persist.called:
                    self.assertEqual(persist.call_args.kwargs["jid"], "j")
                return dict(bot.JOBS["j"]), work.exists()

    def test_delivery_failure_keeps_done_and_archive(self):
        for kind in ("bgp", "ippure"):
            with self.subTest(kind=kind):
                chat = client(send_photo=AsyncMock(side_effect=OSError("down")))
                job, left = self.run_chart(kind, chat)
                self.assertEqual((job["status"], job["media_path"]), ("done", "/archive/x.png"))
                self.assertIn("delivery_error", job)
                self.assertIn("历史", messages(chat))
                self.assertFalse(left)

    def test_archive_failure_keeps_done_and_still_delivers(self):
        for saved in (None, OSError("disk full")):
            with self.subTest(saved=saved):
                chat = client()
                job, _ = self.run_chart("bgp", chat, saved=saved)
                self.assertEqual(job["status"], "done")
                self.assertIn("artifact_error", job)
                self.assertNotIn("media_path", job)
                chat.send_photo.assert_awaited_once()

    def test_unconfirmed_ippure_image_is_never_sent(self):
        chat = client()
        job, _ = self.run_chart("ippure", chat, generate=AsyncMock(side_effect=RuntimeError("未确认")))
        self.assertEqual(job["status"], "failed")
        chat.send_photo.assert_not_awaited()
        chat.send_document.assert_not_awaited()

    def test_failure_notice_error_does_not_escape(self):
        chat = client(send_message=AsyncMock(side_effect=OSError("down")))
        job, _ = self.run_chart("bgp", chat, generate=AsyncMock(side_effect=RuntimeError("x")))
        self.assertEqual(job["status"], "failed")
        self.assertIn("delivery_error", job)

    def test_domain_uses_and_shows_the_resolved_address(self):
        chat = client()
        with patch.object(targets.socket, "getaddrinfo", return_value=[(0, 0, 0, "", (IP, 0))]) as lookup:
            job, _ = self.run_chart("bgp", chat, server={**SERVER, "host": "example.com"})
        lookup.assert_called_once()
        self.assertEqual(job["target"], f"example.com → {IP}")
        self.assertIn(IP, messages(chat))


class NextTraceImageTest(unittest.TestCase):
    def test_wrapping_keeps_every_character_color_and_width(self):
        line = "\x1b[31m" + "a" * 149 + "中文" + "\x1b[0m" + "b" * 200
        spans = bot.ansi_to_spans(line)
        rows = bot.wrap_terminal_spans(spans, 150)
        self.assertEqual("".join(t for row in rows for t, _, _ in row), bot.strip_ansi(line))
        self.assertTrue(all(sum(bot.terminal_text_width(t) for t, _, _ in row) <= 150 for row in rows))
        self.assertEqual({c for row in rows for t, c, _ in row if "中" in t or "a" in t}, {spans[0][1]})

    def test_long_output_is_paged_within_photo_limits_and_capped(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages = bot.render_nexttrace_images("\n".join(["x" * 150] * 101), 0, tmp)
            self.assertEqual(len(pages), 2)
            for page in pages:
                with bot.Image.open(page) as im:
                    self.assertLessEqual(sum(im.size), bot.TELEGRAM_PHOTO_MAX_DIM_SUM)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                bot.render_nexttrace_images("row\n" * 501, 0, tmp)
            self.assertEqual(list(Path(tmp).iterdir()), [])


class NextTraceRunnerTest(unittest.TestCase):
    def run_trace(self, chat, result, *, target="1.1.1.1", arch=(0, "x86_64\n"), render=None, saved="/archive/n.jpg", preserve=None):
        run = AsyncMock(side_effect=[arch, result])
        source = AsyncMock(return_value={"binary": {}})
        with patch.dict(bot.JOBS, {"j": {"status": "running"}}, clear=True), patch.object(
            bot, "run_subprocess", run
        ), patch.object(bot, "resolve_tool", source), patch.object(
            bot.tool_sources, "shell_download", return_value=":; "
        ), patch.object(bot, "ssh_args", side_effect=lambda _s, remote, tty=False: ["ssh", remote]), patch.object(
            bot, "ssh_env_for", return_value=None
        ), patch.object(bot, "preserve_tool_output", preserve or Mock()), patch.object(
            bot, "persist_result_file", return_value=saved
        ) as persist, patch.object(bot, "finish_job") as finish, patch.object(
            bot, "render_nexttrace_images", render or bot.render_nexttrace_images
        ):
            asyncio.run(bot.run_nexttrace_task(chat, 1, SERVER, "j", target))
            finish.assert_called_once()
            return dict(bot.JOBS["j"]), run, source, persist

    def test_architecture_uses_stdout_only(self):
        _, run, source, _ = self.run_trace(client(), (0, "1  1.1.1.1  1ms"), arch=(0, "banner\naarch64\n"))
        self.assertEqual(run.await_args_list[0].kwargs["stdout_only_codes"], (0,))
        self.assertEqual(source.await_args.args[-1], "aarch64")

    def test_drawing_leaves_the_event_loop_and_cleans_its_directory(self):
        seen = {}

        def render(_out, _code, out_dir):
            seen.update(thread=threading.current_thread(), dir=Path(out_dir))
            path = Path(out_dir) / "p.jpg"
            bot.Image.new("RGB", (20, 20)).save(path)
            return [path]

        chat = client()
        job, _, _, persist = self.run_trace(chat, (0, "hop"), render=render)
        self.assertIsNot(seen["thread"], threading.main_thread())
        self.assertFalse(seen["dir"].exists())
        self.assertEqual((job["status"], job["media_paths"]), ("done", ["/archive/n.jpg"]))
        self.assertEqual(persist.call_args.kwargs["jid"], "j")
        chat.send_photo.assert_awaited_once()

    def test_render_archive_and_delivery_failures_keep_execution_status(self):
        chat = client(send_photo=AsyncMock(side_effect=OSError("down")))
        job, *_ = self.run_trace(chat, (0, "1  1.1.1.1  1ms"), saved=None, preserve=Mock(side_effect=ValueError("big")))
        self.assertEqual(job["status"], "done")
        self.assertIn("artifact_error", job)
        self.assertIn("delivery_error", job)
        self.assertIn("1ms", messages(chat))

    def test_oversized_output_falls_back_to_text_and_full_document(self):
        chat = client()
        out = "\n".join(f"row {i}" for i in range(600))
        job, *_ = self.run_trace(chat, (0, out))
        self.assertEqual(job["status"], "done")
        self.assertIn("render_error", job)
        chat.send_photo.assert_not_awaited()
        self.assertEqual(chat.send_document.await_args.kwargs["document"].decode(), out)

    def test_partial_and_empty_results_are_not_done(self):
        for result in ((124, "1  1.1.1.1  1ms"), (0, "\x1b[0m\n")):
            with self.subTest(result=result):
                job, *_ = self.run_trace(client(), result)
                self.assertEqual((job["status"], job["exit_code"]), ("failed", result[0]))

    def test_invalid_target_never_reaches_ssh(self):
        job, run, _, _ = self.run_trace(client(), (0, "x"), target="1.1.1.1;id")
        self.assertEqual(job["status"], "failed")
        run.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import asyncio
import contextlib
import gzip
import http.client
import importlib.util
import io
import ipaddress
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("BOT_TOKEN", "123456:test-token")
os.environ.setdefault("ALLOWED_USERS", "1")

fetch_spec = importlib.util.spec_from_file_location(
    "guko_bgp_fetch_under_test", ROOT / "telegram-bot" / "tools" / "bgp_fetch.py"
)
assert fetch_spec and fetch_spec.loader
bgp = importlib.util.module_from_spec(fetch_spec)
fetch_spec.loader.exec_module(bgp)

bot_spec = importlib.util.spec_from_file_location(
    "guko_bot_bgp_under_test", ROOT / "telegram-bot" / "bot.py"
)
assert bot_spec and bot_spec.loader
bot = importlib.util.module_from_spec(bot_spec)
bot_spec.loader.exec_module(bot)


VALID_SVG = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
    b'<rect width="10" height="10"/></svg>'
)


class BGPFetchTest(unittest.TestCase):
    def render_with(self, direct_effect, tmp: str):
        ip = ipaddress.IPv4Address("198.51.100.238")
        prefix = ipaddress.IPv4Network("198.51.100.0/24")
        relay_config = Path(tmp) / "relay.json"
        relay_config.write_text("{}")

        def convert(svg_path: Path, png_path: Path):
            self.assertEqual(svg_path.read_bytes(), VALID_SVG)
            png_path.write_bytes(b"\x89PNG\r\n\x1a\nregression")

        with patch.object(bgp, "prefixes", return_value=[prefix]), patch.object(
            bgp, "fetch", side_effect=direct_effect
        ), patch.object(
            bgp, "fetch_via_managed_server", return_value=(VALID_SVG, "image/svg+xml")
        ) as relayed, patch.object(
            bgp, "svg_to_png", side_effect=convert
        ):
            rc = bgp.fetch_bgp(ip, outdir=Path(tmp), relay_config=relay_config)
            latest = Path(tmp) / "latest-198.51.100.238.png"
            self.assertEqual(rc, 0)
            relayed.assert_called_once()
            self.assertTrue(latest.exists())

    def test_login_html_is_retried_through_the_selected_managed_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.render_with(
                lambda _url, **_kwargs: (b"<html><h1>Login to bgp.tools</h1></html>", "text/html"),
                tmp,
            )

    def test_http_403_is_retried_through_the_selected_managed_target(self):
        error = urllib.error.HTTPError(
            "https://bgp.tools/pathimg/rt-198.51.100.0_24",
            403,
            "Forbidden",
            Message(),
            None,
        )
        with tempfile.TemporaryDirectory() as tmp:
            self.render_with(lambda _url, **_kwargs: (_ for _ in ()).throw(error), tmp)

    def test_body_read_timeout_is_retried_through_managed_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.render_with(
                lambda _url, **_kwargs: (_ for _ in ()).throw(TimeoutError("body read timed out")),
                tmp,
            )

    def test_direct_standard_svg_bypasses_relay_and_404_does_not_relay(self):
        ip = ipaddress.IPv4Address("198.51.100.238")
        prefix = ipaddress.IPv4Network("198.51.100.0/24")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def convert(_svg_path: Path, png_path: Path):
                png_path.write_bytes(b"\x89PNG\r\n\x1a\nvalid")

            with patch.object(bgp, "prefixes", return_value=[prefix]), patch.object(
                bgp, "fetch", return_value=(VALID_SVG, "image/svg+xml")
            ), patch.object(bgp, "fetch_via_managed_server") as relayed, patch.object(
                bgp, "svg_to_png", side_effect=convert
            ):
                self.assertEqual(bgp.fetch_bgp(ip, outdir=root, relay_config=root / "relay.json"), 0)
                relayed.assert_not_called()

            not_found = urllib.error.HTTPError("https://bgp.tools/pathimg/missing", 404, "Not Found", Message(), None)
            with patch.object(bgp, "prefixes", return_value=[prefix]), patch.object(
                bgp, "fetch", side_effect=not_found
            ), patch.object(bgp, "fetch_via_managed_server") as relayed:
                self.assertNotEqual(bgp.fetch_bgp(ip, outdir=root, relay_config=root / "relay.json"), 0)
                relayed.assert_not_called()

    def test_direct_request_uses_current_ip_bot_path_without_legacy_query(self):
        ip = ipaddress.IPv4Address("198.51.100.238")
        prefix = ipaddress.IPv4Network("198.51.100.0/24")
        seen = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def fetch_direct(url, timeout):
                self.assertLessEqual(timeout, 20)
                seen.append(url)
                return VALID_SVG, "image/svg+xml"

            def convert(_svg_path: Path, png_path: Path):
                png_path.write_bytes(b"\\x89PNG\\r\\n\\x1a\\nvalid")

            with patch.object(bgp, "prefixes", return_value=[prefix]), patch.object(
                bgp, "fetch", side_effect=fetch_direct
            ), patch.object(bgp, "svg_to_png", side_effect=convert):
                self.assertEqual(bgp.fetch_bgp(ip, outdir=root), 0)

        self.assertEqual(seen, ["https://bgp.tools/pathimg/rt-198.51.100.0_24"])

    def test_compressed_response_is_decompressed_with_a_hard_output_bound(self):
        compressed = gzip.compress(b"x" * (bgp.MAX_SVG_BYTES + 1), compresslevel=9)

        class Response:
            def __init__(self):
                self.headers = Message()
                self.headers["Content-Encoding"] = "gzip"

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, limit):
                self.limit = limit
                return compressed

        response = Response()
        with patch.object(bgp, "urlopen", return_value=response), patch.object(
            bgp.gzip, "decompress", side_effect=AssertionError("unbounded decompressor used")
        ):
            with self.assertRaises(urllib.error.URLError):
                bgp.fetch("https://bgp.tools/pathimg/test")
        self.assertEqual(response.limit, bgp.MAX_SVG_BYTES + 1)

    def test_only_standard_svg_qnames_are_accepted(self):
        self.assertTrue(bgp.is_svg_document(VALID_SVG))
        self.assertTrue(bgp.is_svg_document(b"<svg/>"))
        self.assertFalse(bgp.is_svg_document(b'<svg xmlns="urn:not-svg"/>'))
        self.assertFalse(bgp.is_svg_document(b"<html/>"))

    def test_relay_uses_accept_new_known_hosts_and_rejects_oversize_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key = root / "key"
            known_hosts = root / "known_hosts"
            key.write_text("test-key")
            known_hosts.write_text("")
            config = root / "relay.json"
            config.write_text(json.dumps({
                "host": "relay.example",
                "user": "root",
                "port": 53580,
                "key": str(key),
                "known_hosts": str(known_hosts),
            }))
            def bounded_run(_args, **kwargs):
                self.assertNotIn("capture_output", kwargs)
                self.assertIs(kwargs["stderr"], subprocess.DEVNULL)
                kwargs["stdout"].write(VALID_SVG)
                return SimpleNamespace(returncode=0)

            with patch.object(subprocess, "run", side_effect=bounded_run) as run:
                result = bgp.fetch_via_managed_server("https://bgp.tools/pathimg/test?a&b", config)
            self.assertEqual(result, (VALID_SVG, "image/svg+xml"))
            args = run.call_args.args[0]
            self.assertIn("StrictHostKeyChecking=accept-new", args)
            self.assertIn(f"UserKnownHostsFile={known_hosts}", args)
            self.assertNotIn("StrictHostKeyChecking=no", args)
            remote = args[-1]
            self.assertIn("--max-filesize", remote)
            self.assertIn("'https://bgp.tools/pathimg/test?a&b'", remote)

            def oversized_run(_args, **kwargs):
                kwargs["stdout"].write(b"x" * (bgp.MAX_SVG_BYTES + 1))
                return SimpleNamespace(returncode=0)

            with patch.object(subprocess, "run", side_effect=oversized_run):
                self.assertIsNone(
                    bgp.fetch_via_managed_server("https://bgp.tools/pathimg/test", config)
                )

    def test_bot_resolves_exact_managed_server_with_inventory_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key = root / "default_key"
            key.write_text("test-key")
            selected = {
                "name": "TEST-NODE",
                "host": "198.51.100.238",
                "ssh": {"host": "relay.example"},
            }
            inventory = {
                "defaults": {
                    "ssh": {
                        "user": "admin",
                        "port": 53580,
                        "key": str(key),
                    }
                },
                "servers": [selected],
            }
            with patch.object(bot, "load_inventory", return_value=inventory), patch.object(
                bot, "TMP_DIR", root
            ):
                config = bot.build_bgp_relay_config(dict(selected))
            self.assertEqual(config["host"], "relay.example")
            self.assertEqual(config["user"], "admin")
            self.assertEqual(config["port"], 53580)
            self.assertEqual(config["key"], str(key))
            self.assertEqual(Path(config["known_hosts"]).stat().st_mode & 0o777, 0o600)

            stale = dict(selected, host="198.51.100.239")
            with patch.object(bot, "load_inventory", return_value=inventory), patch.object(
                bot, "TMP_DIR", root
            ):
                self.assertIsNone(bot.build_bgp_relay_config(stale))

    def test_concurrent_generation_uses_unique_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            async def run_tool(*args, **_kwargs):
                argv = list(args[0])
                outdir = Path(argv[argv.index("--outdir") + 1])
                await asyncio.sleep(0.01)
                png = outdir / "latest-198.51.100.238.png"
                png.write_bytes(b"\x89PNG\r\n\x1a\nconcurrent")
                return 0, f"PNG={png}\n"

            async def generate_pair():
                return await asyncio.gather(
                    bot.generate_bgp_png("198.51.100.238"),
                    bot.generate_bgp_png("198.51.100.238"),
                )

            with patch.object(bot, "BGP_OUT_ROOT", root), patch.object(
                bot, "ensure_bgp_tool", new=AsyncMock()
            ), patch.object(bot, "run_subprocess", side_effect=run_tool):
                first, second = asyncio.run(generate_pair())
            self.assertNotEqual(first.parent, second.parent)

    def test_generation_cancellation_cleans_temporary_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(bot, "BGP_OUT_ROOT", root), patch.object(
                bot, "ensure_bgp_tool", new=AsyncMock()
            ), patch.object(
                bot, "run_subprocess", new=AsyncMock(side_effect=asyncio.CancelledError())
            ):
                with self.assertRaises(asyncio.CancelledError):
                    asyncio.run(bot.generate_bgp_png("198.51.100.238"))
            self.assertEqual(list(root.iterdir()), [])

    def test_persistence_failure_cleans_relay_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outdir = root / "job"
            outdir.mkdir()
            png = outdir / "latest.png"
            png.write_bytes(b"\x89PNG\r\n\x1a\n")
            client = SimpleNamespace(send_message=AsyncMock(), send_photo=AsyncMock())
            with patch.object(
                bot, "generate_bgp_png", new=AsyncMock(return_value=png)
            ), patch.object(
                bot, "persist_result_file", side_effect=OSError("disk full")
            ), patch.object(bot, "JOBS", {"cleanup-test": {}}), patch.object(bot, "finish_job"):
                asyncio.run(
                    bot.run_bgp_task(
                        client,
                        1,
                        {"name": "TEST-NODE", "host": "198.51.100.238"},
                        "cleanup-test",
                    )
                )
            self.assertFalse(outdir.exists())

    def test_generic_ip_task_explicitly_disables_managed_relay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outdir = root / "job"
            outdir.mkdir()
            png = outdir / "latest.png"
            png.write_bytes(b"\x89PNG\r\n\x1a\n")
            saved = root / "saved.png"
            saved.write_bytes(png.read_bytes())
            client = SimpleNamespace(send_message=AsyncMock(), send_photo=AsyncMock())
            generated = AsyncMock(return_value=png)
            with patch.object(bot, "generate_bgp_png", new=generated), patch.object(
                bot, "persist_result_file", return_value=saved
            ), patch.object(bot, "JOBS", {"generic-test": {}}), patch.object(bot, "finish_job"):
                asyncio.run(
                    bot.run_bgp_task(
                        client,
                        1,
                        {"name": "1.1.1.1", "host": "1.1.1.1", "id": "1.1.1.1"},
                        "generic-test",
                        False,
                    )
                )
            self.assertIsNotNone(generated.await_args)
            self.assertIsNone(generated.await_args.args[1])

    def fetch_result(self, tmp, **patches):
        """Run fetch_bgp offline and return (exit code, printed text)."""
        out = io.StringIO()
        with patch.multiple(bgp, **patches), contextlib.redirect_stdout(out):
            code = bgp.fetch_bgp(ipaddress.IPv4Address("198.51.100.238"), outdir=Path(tmp))
        return code, out.getvalue()

    def test_no_route_does_not_query_prefixes_again(self):
        not_found = urllib.error.HTTPError("https://bgp.tools/x", 404, "Not Found", Message(), None)
        prefixes = Mock(return_value=[ipaddress.IPv4Network("198.51.100.0/24")])
        with tempfile.TemporaryDirectory() as tmp:
            code, text = self.fetch_result(tmp, prefixes=prefixes, fetch=Mock(side_effect=not_found))
        self.assertEqual(code, 3)
        self.assertTrue(text.startswith("NONE\n"))
        prefixes.assert_called_once()

    def test_timeout_and_outage_are_not_reported_as_no_route(self):
        nets = [ipaddress.IPv4Network("198.51.100.0/24")]
        for error, code, state in (
            (TimeoutError("read"), 4, "TIMEOUT"),
            (urllib.error.URLError(TimeoutError("connect")), 4, "TIMEOUT"),
            (urllib.error.URLError("refused"), 5, "UNAVAILABLE"),
        ):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as tmp:
                got, text = self.fetch_result(
                    tmp, prefixes=Mock(return_value=nets), fetch=Mock(side_effect=error)
                )
                self.assertEqual((got, text.split("\n")[0]), (code, state))

    def test_search_outage_tries_fallbacks_but_never_claims_no_route(self):
        def fetch(url, timeout):
            if "/search?" in url:
                raise urllib.error.URLError("refused")
            raise urllib.error.HTTPError(url, 404, "Not Found", Message(), None)

        with tempfile.TemporaryDirectory() as tmp:
            mocked = Mock(side_effect=fetch)
            code, text = self.fetch_result(tmp, fetch=mocked)
        self.assertEqual((code, text.split("\n")[0]), (5, "UNAVAILABLE"))
        self.assertEqual(mocked.call_count, 3)  # one search, then /24 and /23

    def test_candidates_share_one_deadline(self):
        clock = [1000.0]
        timeouts = []

        def slow(_url, timeout):
            timeouts.append(timeout)
            clock[0] += timeout
            raise TimeoutError("slow")

        nets = [ipaddress.IPv4Network("198.51.100.0/24")] * 10
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            bgp.time, "monotonic", side_effect=lambda: clock[0]
        ):
            code, _ = self.fetch_result(tmp, prefixes=Mock(return_value=nets), fetch=slow)
        self.assertEqual(code, 4)
        self.assertLessEqual(sum(timeouts), bgp.TOOL_BUDGET - bgp.RENDER_RESERVE + 0.01)
        self.assertEqual(len(timeouts), 10)

    def test_truncated_body_is_an_outage_not_a_crash(self):
        response = MagicMock()
        response.__enter__.return_value.read.side_effect = http.client.IncompleteRead(b"x")
        response.__exit__.return_value = False
        with patch.object(bgp, "urlopen", return_value=response):
            with self.assertRaises(urllib.error.URLError):
                bgp.fetch("https://bgp.tools/pathimg/test")

    def test_tool_starts_from_source_and_image_layouts(self):
        source = ROOT / "telegram-bot" / "tools" / "bgp_fetch.py"
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "app"
            (image / "tools").mkdir(parents=True)
            shutil.copy2(source, image / "tools")
            shutil.copy2(ROOT / "guko_chart_target.py", image)
            for script in (source, image / "tools" / "bgp_fetch.py"):
                with self.subTest(script=script):
                    # An invalid target stops before any DNS or HTTP request.
                    done = subprocess.run(
                        [sys.executable, str(script), "198.51.100.0/24"],
                        cwd=tmp, env=env, capture_output=True, text=True, timeout=30,
                    )
                    self.assertEqual(done.returncode, 1, done.stderr)
                    self.assertIn("ERROR:", done.stderr)
                    self.assertNotIn("Traceback", done.stderr)

    def test_bot_classifies_only_the_tool_status_line(self):
        self.assertIn("超时", bot.bgp_failure_message(124, ""))
        self.assertIn("超时", bot.bgp_failure_message(4, "TIMEOUT\nREASON=x"))
        self.assertIn("不可用", bot.bgp_failure_message(5, "UNAVAILABLE\nREASON=x"))
        self.assertIn("没有这个地址", bot.bgp_failure_message(3, "NONE\nTARGET=x"))
        self.assertEqual(bot.bgp_failure_message(2, "PLACEHOLDER\nIP=x"), bot.bgp_retry_message())
        self.assertEqual(bot.bgp_failure_message(1, "converter returned NONE"), "converter returned NONE")

    def test_tall_svg_reduces_target_width_below_telegram_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / "tall.svg"
            svg.write_bytes(
                b'<svg xmlns="http://www.w3.org/2000/svg" width="256pt" height="824pt" viewBox="0 0 256 824"/>'
            )
            width = bgp.svg_target_width(svg)
            self.assertLess(width, 2400)
            self.assertLessEqual(width + width * (824 / 256), bgp.TELEGRAM_SAFE_DIM_SUM + 2)

    def test_clamp_png_dimensions_resizes_oversized_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "oversized.png"
            bot.Image.new("RGB", (2400, 7725), (255, 255, 255)).save(png, format="PNG")
            bgp.clamp_png_dimensions(png)
            with bot.Image.open(png) as im:
                self.assertLessEqual(im.size[0] + im.size[1], bgp.TELEGRAM_SAFE_DIM_SUM)

    def test_send_telegram_photo_resizes_oversized_and_falls_back_to_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            oversized = Path(tmp) / "big.png"
            bot.Image.new("RGB", (2400, 7725), (255, 255, 255)).save(oversized, format="PNG")
            sent_dims = []

            async def fake_send_photo(_chat_id, photo=None, **_kwargs):
                with bot.Image.open(photo) as im:
                    sent_dims.append(im.size)

            client = SimpleNamespace(send_photo=AsyncMock(side_effect=fake_send_photo), send_document=AsyncMock())
            asyncio.run(bot.send_telegram_photo(client, 1, oversized))
            self.assertEqual(len(sent_dims), 1)
            self.assertLessEqual(sent_dims[0][0] + sent_dims[0][1], bot.TELEGRAM_PHOTO_SAFE_DIM_SUM)
            client.send_document.assert_not_called()

            extreme = Path(tmp) / "extreme.png"
            bot.Image.new("RGB", (100, 2500), (255, 255, 255)).save(extreme, format="PNG")
            client2 = SimpleNamespace(send_photo=AsyncMock(), send_document=AsyncMock())
            asyncio.run(bot.send_telegram_photo(client2, 1, extreme))
            client2.send_photo.assert_not_called()
            client2.send_document.assert_awaited_once()

            normal = Path(tmp) / "normal.png"
            bot.Image.new("RGB", (800, 600), (255, 255, 255)).save(normal, format="PNG")
            client3 = SimpleNamespace(
                send_photo=AsyncMock(side_effect=RuntimeError("Photo_invalid_dimensions")),
                send_document=AsyncMock(),
            )
            asyncio.run(bot.send_telegram_photo(client3, 1, normal))
            client3.send_document.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()

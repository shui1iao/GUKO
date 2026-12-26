from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.versioning import normalize_version

ROOT = Path(__file__).resolve().parents[1]


def must_match(pattern: str, text: str, flags: int = 0) -> str:
    match = re.search(pattern, text, flags)
    assert match is not None
    return match.group(1)


class VersionCarryTest(unittest.TestCase):
    def test_patch_ten_carries_into_minor(self):
        self.assertEqual(normalize_version("0.1.10"), "0.2.0")

    def test_minor_ten_carries_into_major(self):
        self.assertEqual(normalize_version("0.10.0"), "1.0.0")

    def test_legacy_patch_above_ten_carries_once_and_resets(self):
        self.assertEqual(normalize_version("0.1.24"), "0.2.0")

    def test_already_normal_version_is_unchanged(self):
        self.assertEqual(normalize_version("0.2.5"), "0.2.5")

    def test_invalid_version_is_rejected(self):
        for value in ("", "1.2", "v1.2.3", "1.-1.0", "1.2.x"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_version(value)

    def test_project_version_files_are_consistent_and_already_carried(self):
        version = (ROOT / "version.txt").read_text().strip()
        docker_text = (ROOT / "telegram-bot" / "Dockerfile").read_text()
        self.assertEqual(must_match(r"^ARG GUKO_VERSION=(\S+)$", docker_text, re.MULTILINE), version)
        self.assertEqual(normalize_version(version), version)
        # A pinned value would outlive upgrades in every copied .env.
        self.assertNotRegex((ROOT / ".env.example").read_text(), r"(?m)^GUKO_VERSION=")

    def test_cli_prints_the_carried_version(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "versioning.py"), "0.2.10"],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.stdout.strip(), "0.3.0")


class BuildIdentityTest(unittest.TestCase):
    """Run the bot's own resolver without importing Telegram dependencies."""

    @classmethod
    def setUpClass(cls):
        tree = ast.parse((ROOT / "telegram-bot" / "bot.py").read_text())
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_build_identity")
        scope = {"json": json}
        exec(compile(ast.Module([function], []), "bot.py", "exec"), scope)
        cls.resolve = staticmethod(scope["_build_identity"])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = Path(temp.name) / "app"
        self.app.mkdir()

    def test_image_metadata_wins_over_a_stale_env_file(self):
        (self.app / "guko-build.json").write_text('{"version": "1.2.3", "source_url": "https://example.invalid/s.zip"}')
        (self.app / "version.txt").write_text("1.2.2\n")
        self.assertEqual(self.resolve(self.app, {"GUKO_VERSION": "0.7.9"}), ("1.2.3", "https://example.invalid/s.zip"))

    def test_missing_or_damaged_metadata_falls_back_without_error(self):
        env = {"GUKO_VERSION": "0.7.9"}
        self.assertEqual(self.resolve(self.app, {}), ("unknown", ""))
        self.assertEqual(self.resolve(self.app, env), ("0.7.9", ""))
        (self.app / "version.txt").write_text("1.2.2\n")
        for damaged in (None, "", "{", "[]", '{"version": 5}', '{"version": " "}'):
            with self.subTest(damaged=damaged):
                if damaged is not None:
                    (self.app / "guko-build.json").write_text(damaged)
                self.assertEqual(self.resolve(self.app, env), ("1.2.2", ""))

    def test_source_checkout_uses_repository_version(self):
        folder = self.app / "telegram-bot"
        folder.mkdir()
        (self.app / "version.txt").write_text("1.2.2\n")
        self.assertEqual(self.resolve(folder, {})[0], "1.2.2")

    def test_operator_source_url_overrides_the_image(self):
        (self.app / "guko-build.json").write_text('{"version": "1.2.3", "source_url": "https://example.invalid/a"}')
        self.assertEqual(self.resolve(self.app, {"GUKO_SOURCE_URL": "https://example.invalid/b"})[1], "https://example.invalid/b")


if __name__ == "__main__":
    unittest.main()

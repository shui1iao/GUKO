from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def workflow_jobs(name):
    """Split a workflow into its jobs without needing a YAML package."""
    body = (WORKFLOWS / name).read_text().split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([a-z]+):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


class DockerPublishWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.text = (WORKFLOWS / "docker-publish.yml").read_text()

    def test_image_build_never_publishes_version_or_latest_tags(self):
        self.assertNotIn(":latest", self.text)
        self.assertNotIn("imagetools create", self.text)
        self.assertEqual(re.findall(r'^\s*tag="(.+)"$', self.text, re.M),
                         ["$IMAGE:$commit-release", "$IMAGE:$commit"])
        trigger = self.text.split("\npermissions:", 1)[0]
        self.assertIn("branches: [main]", trigger)
        self.assertNotIn("tags:", trigger)

    def test_release_build_checks_version_and_commit_before_pushing(self):
        for check in ('test "$RELEASE_TAG" = "v$version"', 'test "$RELEASE_COMMIT" = "$commit"'):
            self.assertLess(self.text.index(check), self.text.index("docker/build-push-action"))

    def test_multiarch_image_has_identity_and_attestations(self):
        for required in ("platforms: linux/amd64,linux/arm64", "provenance: mode=max", "sbom: true",
                         "GUKO_VERSION=${{ steps.identity.outputs.version }}",
                         "GUKO_REVISION=${{ steps.identity.outputs.commit }}",
                         "GUKO_SOURCE_URL=${{ steps.identity.outputs.source }}"):
            self.assertIn(required, self.text)


class ReleaseWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.text = (WORKFLOWS / "release.yml").read_text()
        self.jobs = workflow_jobs("release.yml")

    def test_job_order_puts_latest_after_a_complete_release(self):
        self.assertEqual(list(self.jobs), ["prepare", "image", "publish", "promote"])
        self.assertIn("needs: prepare\n", self.jobs["image"])
        self.assertIn("needs: [prepare, image]\n", self.jobs["publish"])
        self.assertIn("needs: [prepare, image, publish]\n", self.jobs["promote"])
        self.assertEqual([name for name, job in self.jobs.items() if '"$IMAGE:latest"' in job], ["promote"])
        self.assertNotIn("if: always()", self.text)

    def test_exact_main_ci_version_and_existing_release_are_checked_first(self):
        job = self.jobs["prepare"]
        for required in ('test "$tag" = "v$version"', "refs/tags/$tag^{commit}", "git/ref/heads/main",
                         "head_sha=$SHA&branch=main&event=push",
                         '.status == "completed" and .conclusion == "success"',
                         "Release already exists; refusing"):
            self.assertIn(required, job)
            self.assertLess(job.index(required), job.index("Build exact assets"))
        self.assertNotIn("--clobber", self.text)

    def test_all_jobs_use_the_same_verified_identity(self):
        self.assertIn('build-source.py --commit "$RELEASE_COMMIT"', self.jobs["prepare"])
        self.assertIn("uses: ./.github/workflows/docker-publish.yml", self.jobs["image"])
        for name in ("image", "publish"):
            self.assertIn("${{ needs.prepare.outputs.commit }}", self.jobs[name])
        for name in ("publish", "promote"):
            self.assertIn("DIGEST: ${{ needs.image.outputs.digest }}", self.jobs[name])
            self.assertIn("sha256sum --check --strict SHA256SUMS", self.jobs[name])

    def test_version_image_is_checked_before_tag_and_release(self):
        job = self.jobs["publish"]
        order = [job.index(x) for x in ("org.opencontainers.image.version", "existing.json",
                                        "imagetools create", "gh release create")]
        self.assertEqual(order, sorted(order))
        for required in ("--verify-tag", "--latest"):
            self.assertIn(required, job)

    def test_every_checksummed_asset_is_published(self):
        names = re.search(r"sha256sum (default\.env\.example .+?) > SHA256SUMS", self.jobs["prepare"])[1]
        create = re.search(r"gh release create .+", self.jobs["publish"])[0]
        expected = {name.strip('"') for name in names.split()} | {"SHA256SUMS"}
        self.assertEqual(set(re.findall(r'dist/([^\s"]+)', create)) - {"release-notes.md"}, expected)


class RuntimeModuleListTest(unittest.TestCase):
    """Docker, CI and the source ZIP share scripts/runtime_modules.txt."""

    def setUp(self):
        self.modules = (ROOT / "scripts/runtime_modules.txt").read_text().split()
        self.docker = (ROOT / "telegram-bot/Dockerfile").read_text()

    def test_list_matches_the_root_modules(self):
        self.assertEqual(self.modules, sorted(p.name for p in ROOT.glob("*.py")))

    def test_docker_copies_exactly_the_list_and_checks_it(self):
        copied = re.search(r"^COPY (auth\.py .+) /app/$", self.docker, re.M)[1].split()
        self.assertEqual(copied, self.modules)
        self.assertIn("RUN xargs -n1 test -f < /app/runtime_modules.txt", self.docker)

    def test_ci_and_make_compile_the_list(self):
        self.assertIn("py_compile $(cat scripts/runtime_modules.txt)", (WORKFLOWS / "ci.yml").read_text())
        self.assertIn("py_compile $$(cat scripts/runtime_modules.txt)", (ROOT / "Makefile").read_text())

    def test_ci_checks_each_shell_script_separately(self):
        text = (WORKFLOWS / "ci.yml").read_text()
        self.assertIn("for script in *.sh scripts/*.sh; do", text)
        self.assertIn('bash -n "$script"', text)

    def test_public_image_is_independent(self):
        self.assertNotIn("FROM guko-local:", self.docker)
        self.assertNotIn("COPY local-source.tar.gz", self.docker)
        self.assertNotIn("COPY stream-unified", self.docker)
        self.assertIn("stream-unified/", (ROOT / ".dockerignore").read_text())


class ReleaseScriptTest(unittest.TestCase):
    """Run the real release updater with git/gh sentinels; never push or tag a repo."""

    def run_release(self, *, prepared=True, ci='success', main_moved=False):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = root / 'work'; work.mkdir()
            mocks = root / 'bin'; mocks.mkdir()
            (work / 'scripts').mkdir()
            (work / 'scripts/versioning.py').write_text((ROOT / 'scripts/versioning.py').read_text())
            (work / 'version.txt').write_text('0.7.9\n' if prepared else '0.7.8\n')
            (work / 'CHANGELOG.md').write_text('# Changelog\n\n## [0.7.9] - 2026-12-10\n\n- Prepared notes.\n')
            baseline = root / 'version-before'; baseline.write_bytes((work / 'version.txt').read_bytes())
            head = root / 'head'; head.write_text('a' * 40 + '\n')
            calls = root / 'calls'
            (mocks / 'git').write_text('''#!/bin/sh
printf 'git %s\\n' "$*" >> "$MOCK_CALLS"
case "$*" in
  'branch --show-current') echo main;;
  'fetch origin main --tags'|'status --porcelain'|'add -A'|'push origin HEAD:main') :;;
  'rev-parse HEAD'|'rev-parse origin/main') cat "$MOCK_HEAD";;
  'rev-parse v0.7.9') exit 1;;
  'diff --cached --quiet') cmp -s "$MOCK_VERSION" version.txt;;
  'commit -m Release v0.7.9')
    if cmp -s "$MOCK_VERSION" version.txt; then exit 1; fi
    printf '%s\\n' bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb > "$MOCK_HEAD";;
  'tag -a v0.7.9 -m v0.7.9'|'push origin v0.7.9') :;;
  *) echo "Unexpected git arguments: $*" >&2; exit 99;;
esac
''')
            (mocks / 'gh').write_text('''#!/bin/sh
printf 'gh %s\\n' "$*" >> "$MOCK_CALLS"
case "$1:$2" in
  repo:view) echo fixture/GUKO;;
  api:repos/fixture/GUKO/actions/workflows/ci.yml/runs*) echo "$MOCK_CI";;
  api:repos/fixture/GUKO/git/ref/heads/main)
    if [ "$MOCK_MOVED" = 1 ]; then echo cccccccccccccccccccccccccccccccccccccccc; else cat "$MOCK_HEAD"; fi;;
  *) echo "Unexpected gh arguments: $*" >&2; exit 99;;
esac
''')
            for tool in mocks.iterdir(): tool.chmod(0o700)
            before = {str(p.relative_to(work)): p.read_bytes() for p in work.rglob('*') if p.is_file()}
            env = dict(os.environ, PATH=str(mocks) + ':' + os.environ['PATH'],
                       MOCK_CALLS=str(calls), MOCK_HEAD=str(head), MOCK_VERSION=str(baseline),
                       MOCK_CI=ci, MOCK_MOVED='1' if main_moved else '0')
            result = subprocess.run(['bash', str(ROOT / 'release.sh'), '0.7.9', 'Prepared notes.'],
                                    cwd=work, env=env, capture_output=True, text=True, timeout=30)
            if prepared:
                after = {str(p.relative_to(work)): p.read_bytes() for p in work.rglob('*') if p.is_file()}
                self.assertEqual(before, after, 'Prepared version update must produce no changes')
            else:
                self.assertEqual((work / 'version.txt').read_text(), '0.7.9\n')
            return result, calls.read_text()

    def test_prepared_version_skips_commit_and_tags_exact_current_head(self):
        result, calls = self.run_release()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('git diff --cached --quiet\n', calls)
        self.assertNotIn('git commit ', calls)
        self.assertIn('head_sha=' + 'a'*40 + '&branch=main&event=push', calls)
        self.assertIn('git push origin HEAD:main\n', calls)
        self.assertIn('git push origin v0.7.9\n', calls)
        self.assertLess(calls.index('actions/workflows/ci.yml/runs'), calls.index('git/ref/heads/main'))
        self.assertLess(calls.index('git/ref/heads/main'), calls.index('git tag -a v0.7.9'))

    def test_changed_version_still_commits_before_exact_head_ci_and_tag(self):
        result, calls = self.run_release(prepared=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('git commit -m Release v0.7.9\n', calls)
        self.assertIn('head_sha=' + 'b'*40 + '&branch=main&event=push', calls)
        self.assertLess(calls.index('git commit '), calls.index('git push origin HEAD:main'))
        self.assertLess(calls.index('git/ref/heads/main'), calls.index('git tag -a v0.7.9'))

    def test_version_update_moves_unreleased_notes_and_docker_default(self):
        script = (ROOT / 'release.sh').read_text()
        updater = script.split("<<'PYHELP'\n", 1)[1].split('\nPYHELP\n', 1)[0]
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / 'telegram-bot').mkdir()
            (work / 'version.txt').write_text('0.7.9\n')
            (work / 'telegram-bot/Dockerfile').write_text('ARG GUKO_VERSION=0.7.9\nENV A=1\n')
            log = work / 'CHANGELOG.md'
            log.write_text('# Changelog\n\n## [Unreleased]\n\n- Pending.\n\n## [0.7.9] - 2026-12-11\n\n- Old.\n')
            for _ in range(2):  # Repeating the same version must not add anything.
                subprocess.run([sys.executable, '-c', updater, '0.8.0', 'Summary.'], cwd=work, check=True)
                text = log.read_text()
                self.assertRegex(text, r'\A# Changelog\n\n## \[0\.8\.0\] - [0-9-]{10}\n\n- Summary\.\n\n'
                                       r'- Pending\.\n\n## \[0\.7\.9\] - 2026-12-11\n\n- Old\.\n\Z')
            self.assertEqual((work / 'version.txt').read_text(), '0.8.0\n')
            self.assertEqual((work / 'telegram-bot/Dockerfile').read_text(), 'ARG GUKO_VERSION=0.8.0\nENV A=1\n')

    def test_prepared_version_still_refuses_failed_main_ci(self):
        result, calls = self.run_release(ci='failure')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Main CI stopped: failure', result.stderr)
        self.assertNotIn('git commit ', calls)
        self.assertNotIn('git tag ', calls)
        self.assertNotIn('git push origin v0.7.9', calls)

    def test_prepared_version_still_refuses_moved_main_before_tag(self):
        result, calls = self.run_release(main_moved=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('git/ref/heads/main', calls)
        self.assertNotIn('git commit ', calls)
        self.assertNotIn('git tag ', calls)
        self.assertNotIn('git push origin v0.7.9', calls)


class ReleaseNotesTest(unittest.TestCase):
    def notes(self, version):
        program = """index($0, "## [" version "]") == 1 { capture=1; next }
        capture && index($0, "## [") == 1 { exit }
        capture { print }"""
        return subprocess.check_output(["awk", "-v", "version=" + version, program, str(ROOT / "CHANGELOG.md")], text=True)

    def test_current_version_has_its_own_notes(self):
        notes = self.notes((ROOT / "version.txt").read_text().strip())
        self.assertTrue(notes.strip())
        self.assertNotIn("## [", notes)

    def test_published_0_7_9_notes_stay_intact(self):
        notes = self.notes("0.7.9")
        for required in ("kat manage", "kat.service", "kat manage migrate", "SHA256"):
            self.assertIn(required, notes)
        self.assertNotIn("--family 4", notes)
        self.assertNotIn("Photo_invalid_dimensions", notes)


if __name__ == "__main__":
    unittest.main()

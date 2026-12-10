from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "docker-publish.yml"


class DockerPublishWorkflowTest(unittest.TestCase):
    def test_only_release_tags_publish_latest(self):
        text = WORKFLOW.read_text()
        tag_if_pattern = (
            r'\s*if \[ "\$\{\{ github\.ref_type \}\}" = "tag" \]; then\n'
            r'.*?\n\s*fi'
        )
        tag_blocks = re.findall(tag_if_pattern, text, re.DOTALL)
        self.assertEqual(len(tag_blocks), 1)
        self.assertTrue(all("$IMAGE:latest" in block for block in tag_blocks))
        outside_tag_blocks = re.sub(tag_if_pattern, "", text, flags=re.DOTALL)
        self.assertNotIn("$IMAGE:latest", outside_tag_blocks)

    def test_release_publication_requires_successful_exact_main_ci(self):
        text = WORKFLOW.read_text()
        self.assertIn("if: github.ref_type == 'tag'", text)
        self.assertIn('test "$SHA" = "$MAIN"', text)
        self.assertIn('head_sha=$SHA&branch=main&event=push', text)
        self.assertIn('.status == "completed" and .conclusion == "success"', text)
        self.assertLess(text.index('Verify exact main CI'), text.index('Build and push image'))

    def test_multiarch_image_has_revision_and_attestations(self):
        text = WORKFLOW.read_text()
        for required in ('platforms: linux/amd64,linux/arm64', 'provenance: mode=max',
                         'sbom: true', 'build-args: GUKO_REVISION=${{ github.sha }}'):
            self.assertIn(required, text)


if __name__ == "__main__":
    unittest.main()

class ExactReleaseAssetsTest(unittest.TestCase):
    def test_dynamic_assets_exact_main_ci_and_no_old_release_overwrite(self):
        text=(ROOT/'.github/workflows/release.yml').read_text()
        for required in ('test "$tag" = "v$(cat version.txt)"','head_sha=$SHA&branch=main&event=push',
                         'dist/default.env.example','dist/docker-compose.example.yml',
                         'dist/guko-${RELEASE_TAG}-source.zip','dist/SHA256SUMS',
                         '--verify-tag','--latest','Release already exists; refusing'):
            self.assertIn(required,text)
        self.assertNotIn('--clobber',text)
        self.assertNotIn('guko-v0.6.9-source.zip',text)
        self.assertLess(text.index('same') if 'same' in text else text.index('main CI'),text.index('Publish complete'))
    def test_public_docker_is_independent_and_offers_matching_source(self):
        text=(ROOT/'telegram-bot/Dockerfile').read_text()
        self.assertNotIn('FROM guko-local:',text)
        self.assertNotIn('COPY local-source.tar.gz',text)
        self.assertIn('guko-v${GUKO_VERSION}-source.zip',text)
        self.assertNotIn('COPY stream-unified',text)
        self.assertIn('stream-unified/',(ROOT/'.dockerignore').read_text())
        for module in ('kat_proxy.py','tool_sources.py','stream_unified.py'):
            self.assertIn(module,text)
        compile_step=(ROOT/'.github/workflows/ci.yml').read_text()
        for module in ('kat_proxy.py','tool_sources.py','stream_unified.py','proxy_nodes.py'):self.assertIn(module,compile_step)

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


class ActualCurrentReleaseNotesTest(unittest.TestCase):
    def test_existing_workflow_awk_extracts_this_exact_version_only(self):
        version=(ROOT/'version.txt').read_text().strip()
        program='''index($0, "## [" version "]") == 1 { capture=1; next }
        capture && index($0, "## [") == 1 { exit }
        capture { print }'''
        notes=subprocess.check_output(['awk','-v','version='+version,program,str(ROOT/'CHANGELOG.md')],text=True)
        self.assertIn('kat manage',notes)
        self.assertIn('kat.service',notes)
        self.assertIn('kat manage migrate',notes)
        self.assertIn('SHA256',notes)
        self.assertNotIn('--family 4',notes)
        self.assertNotIn('## [',notes)
        self.assertNotIn('Photo_invalid_dimensions',notes)

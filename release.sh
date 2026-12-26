#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'HELP'
Usage: ./release.sh <version> "release notes"

Example:
  ./release.sh 0.1.2 "修复脚本更新检测并补充部署文档。"

The script will:
  1. check that the git working tree is clean;
  2. update version.txt and the Dockerfile default;
  3. add the CHANGELOG.md entry, moving any "Unreleased" notes into it;
  4. commit/push main, wait for exact main CI, then tag/push.
The tag starts release.yml, which builds the image and assets, publishes the
GitHub Release, and moves the "latest" image tag only after both succeeded.
Requires gh authentication; never force-push or rewrite an existing release.
HELP
}

version="${1:-}"
notes="${2:-}"
if [[ -z "$version" || -z "$notes" || "$version" == "-h" || "$version" == "--help" ]]; then
  usage
  exit 1
fi
normalized_version="$(python3 scripts/versioning.py "$version")" || exit 1
if [[ "$normalized_version" != "$version" ]]; then
  echo "version carried: $version -> $normalized_version"
fi
version="$normalized_version"
command -v gh >/dev/null || { echo 'gh with repository access required' >&2; exit 1; }
test "$(git branch --show-current)" = main
git fetch origin main --tags
test "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)"
if git rev-parse "v$version" >/dev/null 2>&1; then
  echo 'Tag already exists; refusing to overwrite' >&2; exit 1
fi
if [[ -n "$(git status --porcelain)" ]]; then
  echo "working tree is not clean" >&2
  git status --short
  exit 1
fi

python3 - "$version" "$notes" <<'PYHELP'
import datetime, json, re, sys
from pathlib import Path

version, notes = sys.argv[1], sys.argv[2]
root = Path('.')

if (root / 'version.txt').exists():
    (root / 'version.txt').write_text(version + '\n')

for name in ['package.json', 'package-lock.json']:
    p = root / name
    if p.exists():
        data = json.loads(p.read_text())
        data['version'] = version
        if name == 'package-lock.json' and 'packages' in data and '' in data['packages']:
            data['packages']['']['version'] = version
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')

dockerfile = root / 'telegram-bot' / 'Dockerfile'
if dockerfile.exists():
    text = dockerfile.read_text()
    text = re.sub(r'^ARG GUKO_VERSION=.*$', f'ARG GUKO_VERSION={version}', text, flags=re.M)
    dockerfile.write_text(text)

changelog = root / 'CHANGELOG.md'
header = '# Changelog\n\n'
text = changelog.read_text() if changelog.exists() else header
if f'## [{version}]' not in text:
    body = text[len(header):] if text.startswith(header) else text
    # Unreleased notes describe this version now; keep them in its entry.
    pending = re.match(r'## \[Unreleased\][^\n]*\n(.*?)(?=^## \[|\Z)', body, flags=re.M | re.S)
    unreleased = ''
    if pending:
        body = body[pending.end():]
        unreleased = pending.group(1).strip()
    entry = f'## [{version}] - {datetime.date.today().isoformat()}\n\n- {notes}\n'
    if unreleased:
        entry += '\n' + unreleased + '\n'
    changelog.write_text(header + entry + '\n' + body)
PYHELP

git add -A
if git diff --cached --quiet; then
  echo 'Version files already prepared; using current HEAD'
else
  git commit -m "Release v$version"
fi
git push origin HEAD:main
sha=$(git rev-parse HEAD)
repo=$(gh repo view --json nameWithOwner --jq .nameWithOwner)
# No tag publication until the same main commit has a successful CI run.
for attempt in $(seq 1 120); do
  result=$(gh api "repos/$repo/actions/workflows/ci.yml/runs?head_sha=$sha&branch=main&event=push" --jq '.workflow_runs | map(select(.status == "completed")) | first | .conclusion // "waiting"')
  if [ "$result" = success ]; then break; fi
  if [ "$result" != waiting ]; then echo "Main CI stopped: $result" >&2; exit 1; fi
  sleep 15
done
test "$result" = success
test "$(gh api "repos/$repo/git/ref/heads/main" --jq .object.sha)" = "$sha"
git tag -a "v$version" -m "v$version"
git push origin "v$version"

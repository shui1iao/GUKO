#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'HELP'
Usage: ./release.sh <version> "release notes"

Example:
  ./release.sh 0.1.2 "修复脚本更新检测并补充部署文档。"

The script will:
  1. check that the git working tree is clean;
  2. update version files when they exist;
  3. prepend CHANGELOG.md;
  4. commit/push main, wait for exact main CI, then tag/push.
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

for path in root.glob('*.sh'):
    text = path.read_text()
    text = re.sub(r'^(VERSION=")[0-9]+\.[0-9]+\.[0-9]+(".*)$', rf'\g<1>{version}\g<2>', text, flags=re.M)
    text = re.sub(r'^(SCRIPT_VERSION=")[0-9]+\.[0-9]+\.[0-9]+(".*)$', rf'\g<1>{version}\g<2>', text, flags=re.M)
    path.write_text(text)

for name in ['package.json', 'package-lock.json']:
    p = root / name
    if p.exists():
        data = json.loads(p.read_text())
        data['version'] = version
        if name == 'package-lock.json' and 'packages' in data and '' in data['packages']:
            data['packages']['']['version'] = version
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')

bot = root / 'telegram-bot' / 'bot.py'
if bot.exists():
    text = bot.read_text()
    text = re.sub(r"GUKO_VERSION = os\.environ\.get\('GUKO_VERSION', '[^']+'\)\.strip\(\) or '[^']+'", f"GUKO_VERSION = os.environ.get('GUKO_VERSION', '{version}').strip() or '{version}'", text)
    bot.write_text(text)

dockerfile = root / 'telegram-bot' / 'Dockerfile'
if dockerfile.exists():
    text = dockerfile.read_text()
    text = re.sub(r'^ARG GUKO_VERSION=.*$', f'ARG GUKO_VERSION={version}', text, flags=re.M)
    dockerfile.write_text(text)

env = root / '.env.example'
if env.exists():
    text = env.read_text()
    text = re.sub(r'^GUKO_VERSION=.*$', f'GUKO_VERSION={version}', text, flags=re.M)
    env.write_text(text)

changelog = root / 'CHANGELOG.md'
entry = f"## [{version}] - {datetime.date.today().isoformat()}\n\n- {notes}\n\n"
if changelog.exists():
    text = changelog.read_text()
    if f'## [{version}]' not in text:
        if text.startswith('# Changelog\n\n'):
            text = '# Changelog\n\n' + entry + text[len('# Changelog\n\n'):]
        else:
            text = '# Changelog\n\n' + entry + text
    changelog.write_text(text)
else:
    changelog.write_text('# Changelog\n\n' + entry)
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

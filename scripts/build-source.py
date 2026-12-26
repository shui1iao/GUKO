#!/usr/bin/env python3
"""Deterministic Corresponding Source ZIP; never runtime or untracked data.

--commit REV  Release archive. Names, modes and contents all come from the Git
              objects of that commit; the working tree is not read.
(no option)   Development snapshot of the tracked working-tree files. It is
              named "-dev-source.zip" and is not a release source offer.

Legacy embedded CLI bundles are excluded; each stream task records the matching
CLI source of its own official release.
"""
import argparse
import hashlib
from pathlib import Path, PurePosixPath
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MODULE_LIST = 'scripts/runtime_modules.txt'
REQUIRED = {'version.txt', 'LICENSE', 'LICENSES/AGPL-3.0.txt', 'NOTICE-STREAM.md', MODULE_LIST,
            'telegram-bot/bot.py', 'telegram-bot/Dockerfile', 'scripts/build-source.py'}
PRIVATE_NAMES = {'.env', 'servers.json', 'servers.yml', 'history.json', 'docker-compose.yml', 'local-source.tar.gz'}
PRIVATE_DIRS = {'.git', 'keys', 'results', 'media', 'tmp', 'node_modules', '__pycache__', 'dist'}
PRIVATE_ROOTS = {'data', 'fonts', 'backups'}
PRIVATE_SUFFIXES = {'.pyc', '.bak', '.pem', '.key', '.ttf', '.woff', '.woff2'}


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def check_path(name):
    p = PurePosixPath(name)
    if (p.is_absolute() or '..' in p.parts or name in PRIVATE_NAMES or p.parts[0] in PRIVATE_ROOTS
            or set(p.parts) & PRIVATE_DIRS or p.suffix in PRIVATE_SUFFIXES):
        raise ValueError('Unexpected private/generated source inventory path: ' + name)


def included(name):
    return bool(name) and not name.startswith('stream-unified/')


def commit_files(commit):
    """{name: (executable, contents)} from Git objects only."""
    files = {}
    for entry in filter(None, git('ls-tree', '-r', '-z', '--full-tree', commit).decode().split('\0')):
        meta, name = entry.split('\t', 1)
        if not included(name):
            continue
        check_path(name)
        mode, kind, oid = meta.split()
        if kind != 'blob' or mode not in ('100644', '100755'):
            raise ValueError('Unsupported source entry (link or submodule): ' + name)
        files[name] = (mode == '100755', git('cat-file', 'blob', oid))
    return files


def worktree_files():
    files = {}
    for name in filter(included, git('ls-files', '-z').decode().split('\0')):
        check_path(name)
        path = ROOT / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('Missing or unsupported tracked source file: ' + name)
        files[name] = (bool(path.stat().st_mode & 0o111), path.read_bytes())
    return files


def check_complete(files):
    missing = REQUIRED - set(files)
    if MODULE_LIST in files:
        missing |= set(files[MODULE_LIST][1].decode().split()) - set(files)
    if missing:
        raise ValueError('Incomplete Corresponding Source, missing: ' + ', '.join(sorted(missing)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', default=str(ROOT / 'dist'))
    parser.add_argument('--commit', help='build the release archive from this Git revision')
    args = parser.parse_args()
    if args.commit is not None:
        if not args.commit or args.commit.startswith('-'):
            raise SystemExit('Invalid commit')
        commit = git('rev-parse', '--verify', args.commit + '^{commit}').decode().strip()
        files, label = commit_files(commit), ''
        comment = 'GUKO release source, commit ' + commit
    else:
        files, label = worktree_files(), '-dev'
        comment = 'GUKO DEVELOPMENT SNAPSHOT of a working tree, not a release source'
    check_complete(files)
    version = files['version.txt'][1].decode().strip()
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        raise SystemExit('Invalid release version')
    prefix = 'guko-v' + version + label
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    target = output / (prefix + '-source.zip')
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.comment = comment.encode()
        for name, (executable, body) in sorted(files.items()):
            info = zipfile.ZipInfo(prefix + '/' + name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if executable else 0o100644) << 16
            z.writestr(info, body)
    with zipfile.ZipFile(target) as z:
        if z.testzip() is not None:
            raise SystemExit('Source archive corruption')
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (output / 'SHA256SUMS').write_text(digest + '  ' + target.name + '\n')
    print(digest + '  ' + str(target))


if __name__ == '__main__':
    main()

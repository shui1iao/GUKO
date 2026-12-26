"""Local job store primitives. Callers serialize history mutations.

Only files enrolled at creation time while retention is enabled may be cleaned.
Inventory IDs, existing history and legacy result directories are never migrated.
"""
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time
import uuid


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _new_file(path, body, mode=0o600):
    """Publish complete bytes exclusively, including on first initialization."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            os.fchmod(fd, mode)
            f.write(body)
            f.flush()
            os.fsync(fd)
        os.link(name, path)
        sync_dir(path.parent)
    finally:
        os.unlink(name)


def _check_regular(path, writable=False):
    mode = path.lstat().st_mode
    if not stat.S_ISREG(mode):
        raise ValueError(f'{path}: 必须为普通文件，拒绝目录或符号链接')
    if not mode & 0o444:
        raise PermissionError(f'{path}: 不可读')
    if writable:
        if not mode & 0o222:
            raise PermissionError(f'{path}: 不可写')
        os.close(os.open(path, os.O_RDWR | os.O_NOFOLLOW))


def _digest_file(journal):
    return journal.with_name(journal.name + '.sha256')


def _drop_journal(journal):
    # The digest is meaningless without its journal, so remove the journal first.
    journal.unlink()
    _digest_file(journal).unlink(missing_ok=True)
    sync_dir(journal.parent)


def settle_journal(path, journal):
    """Clear a provably complete or never-started write; refuse a torn one."""
    try:
        _check_regular(journal)
    except FileNotFoundError:
        return
    with os.fdopen(os.open(path, os.O_RDWR | os.O_NOFOLLOW), 'r+b') as f:
        os.fsync(f.fileno())
        current = f.read()
    digest = _digest_file(journal)
    if current == journal.read_bytes() or (
            digest.is_file() and digest.read_text() == hashlib.sha256(current).hexdigest()):
        _drop_journal(journal)
        return
    raise OSError(f'单文件挂载写入中断，请人工核对原件和写前副本 {journal}')


def _rewrite(path, body, mode):
    """Same-inode replacement for a file that is itself a mount point."""
    with os.fdopen(os.open(path, os.O_RDWR | os.O_NOFOLLOW), 'r+b') as f:
        os.fchmod(f.fileno(), mode)
        f.write(body)
        f.truncate()
        f.flush()
        os.fsync(f.fileno())
        f.seek(0)
        if f.read() != body:
            raise OSError('写回校验失败')


def atomic_json(path, payload, mode, *, journal=None):
    body = (json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    if journal is not None:
        settle_journal(path, journal)
    fd, temp = tempfile.mkstemp(prefix=f'.{path.name}.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            os.fchmod(fd, mode)
            f.write(body)
            f.flush()
            os.fsync(fd)
        try:
            os.replace(temp, path)
        except OSError as exc:
            if exc.errno not in (errno.EBUSY, errno.EXDEV):
                raise
        else:
            sync_dir(path.parent)
            return
        # A legacy single-file bind cannot change inode. Never truncate history
        # until its exact preimage is durable on a persistent mount.
        _check_regular(path, writable=True)
        if journal is None:
            _rewrite(path, body, mode)
            return
        before = path.read_bytes()
        _digest_file(journal).unlink(missing_ok=True)
        _new_file(_digest_file(journal), hashlib.sha256(body).hexdigest().encode())
        _new_file(journal, before)
        try:
            _rewrite(path, body, mode)
        except OSError:
            _rewrite(path, before, mode)  # If this fails too, the journal stays.
            _drop_journal(journal)
            raise
        _drop_journal(journal)
    finally:
        Path(temp).unlink(missing_ok=True)


def _unique_pairs(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('JSON 对象有重复键')
    return obj


def validate_records(rows, *, active=False):
    if not isinstance(rows, list):
        raise ValueError('历史必须是 JSON 数组')
    ids = set()
    for row in rows:
        if not isinstance(row, dict) or not (row.get('job_id') or row.get('kind')):
            raise ValueError('历史记录缺少任务标识')
        for k in ('job_id', 'kind', 'status', 'log_tail', 'raw_path', 'json_path', 'proxy_report_path'):
            if row.get(k) is not None and not isinstance(row[k], str):
                raise ValueError(f'历史 {k} 类型错误')
        if row.get('server_id') is not None and type(row['server_id']) not in (str, int):
            raise ValueError('历史服务器标识类型错误')
        if row.get('tool_source') is not None and not isinstance(row['tool_source'], dict):
            raise ValueError('历史来源类型错误')
        for key in ('media_paths', 'urls'):
            values = row.get(key)
            if values is not None and (not isinstance(values, list) or not all(isinstance(x, str) for x in values)):
                raise ValueError(f'历史 {key} 必须为字符串数组')
        if active:
            if not row.get('job_id') or not row.get('kind') or row.get('server_id') in ('', None) or row.get('status') != 'running' or row['job_id'] in ids:
                raise ValueError('活动任务记录异常')
            ids.add(row['job_id'])
    return rows


def read_records(path, *, active=False, initialize=False, required=False):
    try:
        _check_regular(path, writable=initialize)
    except FileNotFoundError:
        if not initialize:
            if required:
                raise
            return []
        _new_file(path, b'[]\n')
        _check_regular(path, writable=True)
    rows = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_unique_pairs)
    # Reject NaN, infinities (including exponent overflow) and lone surrogates
    # here rather than after a runner has already performed work.
    json.dumps(rows, allow_nan=False, ensure_ascii=False).encode()
    return validate_records(rows, active=active)


def job_token(jid):
    return hashlib.sha256(str(jid).encode()).hexdigest()[:24]


def save_media(root, src, suffix, jid):
    if not suffix or '/' in suffix or '\\' in suffix or '\x00' in suffix:
        raise ValueError('无效结果文件后缀')
    folder = root / job_token(jid or uuid.uuid4().hex)
    if folder.is_symlink():
        raise ValueError('拒绝归档到链接目录')
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    dest = folder / ('media-' + uuid.uuid4().hex + suffix)
    fd, tmp = tempfile.mkstemp(dir=folder)
    try:
        with os.fdopen(fd, 'wb') as output, src.open('rb') as source:
            shutil.copyfileobj(source, output, length=128 * 1024)
            if not output.tell() or output.tell() != os.fstat(source.fileno()).st_size:
                raise OSError('结果文件未完整写入')
            output.flush()
            os.fsync(fd)
        os.rename(tmp, dest)
        sync_dir(folder)
        sync_dir(root)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return str(dest)


def _files(root):
    if root.is_symlink():
        return
    for folder, _, files in os.walk(root, followlinks=False):
        for name in files:
            path = Path(folder) / name
            if not path.is_symlink() and path.is_file():
                yield path


def _backups(inventory):
    if inventory.parent.exists():
        for path in inventory.parent.iterdir():
            if path.name.startswith(inventory.name + '.bak-') and not path.is_symlink() and path.is_file():
                yield path


def storage_usage(results, inventory, history):
    files = count = 0
    for path in _files(results):
        files += path.stat().st_size
        count += 1
    backups = list(_backups(inventory))
    size = files + sum(p.stat().st_size for p in backups) + history.stat().st_size
    return size, count, len(backups), shutil.disk_usage(results).free


def _identity(path):
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or path.absolute() != path.resolve():
        return None
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def enroll(state, category, paths, *, jid=None):
    """Never infer eligibility from a directory scan, name, age or mtime."""
    entries = []
    for path in paths:
        identity = _identity(path)
        if identity:
            entries.append([str(path.absolute()), identity])
    if entries:
        ticket = {'type': category, 'created': time.time(), 'entries': entries, 'job_id': jid}
        _new_file(state / 'retention' / (uuid.uuid4().hex + '.json'), json.dumps(ticket).encode())


def job_files(root, jid):
    if not re.fullmatch(r'g2-[a-f0-9]{32}', jid):
        return
    direct = root / (jid + '.txt')
    if direct.is_file():
        yield direct
    folder = root / job_token(jid)
    if folder.is_dir() and not folder.is_symlink():
        for path in folder.iterdir():
            if path.name.startswith('media-') or path.name in {
                'original-output.txt', 'report.txt', 'report.json', 'report.png',
                'transport-output.txt', 'stderr.txt',
            }:
                yield path


def _references(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key.endswith('_path') and isinstance(value, str):
                yield Path(value).resolve()
            elif key.endswith('_paths') and isinstance(value, list):
                for item in value:
                    if isinstance(item, str):
                        yield Path(item).resolve()
            elif isinstance(value, (dict, list)):
                yield from _references(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from _references(item)


def cleanup(state, results, inventory, history, days, *, now=None):
    """Only called under both store locks after validating both indexes, at idle."""
    queue = state / 'retention'
    if queue.is_symlink() or not queue.is_dir() or not any(d > 0 for d in days.values()):
        return 0
    now = time.time() if now is None else now
    pinned = set(_references(history))
    recorded = {row.get('job_id') for row in history}
    have_commit = any(row.get('job_store_v2') and row.get('status') != 'running' for row in history)
    backups = list(_backups(inventory))
    if backups:
        pinned.add(max(backups, key=lambda p: p.stat().st_ctime_ns).resolve())
    removed = 0
    for ticket in queue.iterdir():
        if ticket.is_symlink() or not re.fullmatch(r'[a-f0-9]{32}\.json', ticket.name):
            continue
        data = json.loads(ticket.read_text(encoding='utf-8'))
        group = data['type']
        age = days[group]
        if group == 'result' and (not have_commit or not data.get('job_id') or data['job_id'] in recorded):
            continue  # A fresh/empty index is not evidence that an archive was superseded.
        if age <= 0 or not (0 < data['created'] <= now - age * 86400):
            continue
        pending = False
        for name, identity in data['entries']:
            file = Path(name)
            if file in pinned:
                pending = True
                continue
            if group == 'backup':
                if file.parent != inventory.parent.resolve() or not file.name.startswith(inventory.name + '.bak-'):
                    continue
            elif group == 'result':
                if not file.is_relative_to(results.resolve()) or file.is_relative_to(state.resolve()):
                    continue
            else:
                continue
            if file.is_file() and identity and _identity(file) == identity:
                file.unlink()
                removed += 1
        if not pending:
            ticket.unlink()
    return removed

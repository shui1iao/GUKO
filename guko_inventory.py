"""Inventory file, stable identity and lookup shared by the Bot, CLI and Nezha."""
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import secrets
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from auth import resolve_ssh


def inventory_path():
    data = Path(os.environ.get('DATA_DIR', '/data'))
    return Path(os.environ.get('GUKO_INV') or os.environ.get('VPSPILOT_INV') or data / 'servers.json').expanduser()


class Inventory(dict):
    # Not serialized/exported. Reject stale read-modify-write snapshots, even
    # across processes or when the old and new timestamps are the same second.
    revision = None


def _validate(inv):
    if not isinstance(inv, dict) or not isinstance(inv.get('servers'), list):
        raise ValueError('清单缺少有效的 servers 列表')
    for record in [inv.get('defaults', {}), *inv['servers']]:
        if not isinstance(record, dict) or (record.get('ssh') is not None and not isinstance(record['ssh'], dict)):
            raise ValueError('清单记录或 SSH 配置无效')
        if record.get('aliases') is not None and not isinstance(record['aliases'], (str, list)):
            raise ValueError('清单别名格式无效')


@contextmanager
def _locked_bytes(path, *, write=False):
    # Re-check the inode after flock: a waiter can have the old inode open
    # across os.replace. Lock the file itself also for single-file mounts.
    while True:
        try:
            f = path.open('rb')
        except FileNotFoundError:
            if path.is_symlink():
                raise
            if not write:
                yield None
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                if path.exists():
                    continue
                yield None
                return
            finally:
                os.close(fd)
        with f:
            fcntl.flock(f, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
            if not os.path.samestat(os.fstat(f.fileno()), path.stat()):
                continue
            yield f.read()
            return


def read_inventory(path, *, missing=None):
    with _locked_bytes(path) as raw:
        if raw is None:
            if missing is None:
                raise FileNotFoundError(path)
            return Inventory(missing)
        data = json.loads(raw)
        _validate(data)
        inv = Inventory(data)
        inv.revision = hashlib.sha256(raw).digest()
    for server in inv['servers']:
        invalidate_caches(server, inv)
    return inv


def save_snapshot(path, inv, write_json):
    _validate(inv)
    if path.is_symlink():
        raise ValueError('拒绝替换清单符号链接，请指定实际文件')
    with _locked_bytes(path, write=True) as raw:
        version = hashlib.sha256(raw).digest() if raw is not None else None
        if version != getattr(inv, 'revision', None):
            raise ValueError('清单已变更，请重新读取后再试')
        saved_backup = None
        if raw is not None:
            prefix = f'{path.name}.bak-{datetime.now():%Y%m%d-%H%M%S}-'
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=prefix, delete=False) as backup:
                backup.write(raw)
                backup.flush()
                os.fsync(backup.fileno())
            saved_backup = Path(backup.name)
        write_json(path, inv, 0o600)
        # After replace, another writer can already be locking the new inode.
        # Never adopt its bytes as the revision of this older in-memory dict.
        if isinstance(inv, Inventory):
            written = (json.dumps(inv, ensure_ascii=False, indent=2) + '\n').encode()
            inv.revision = hashlib.sha256(written).digest()
    return saved_backup


def compact_server_identifier(value, max_bytes=36):
    text = str(value if value is not None else '').strip()
    if len(text.encode()) <= max_bytes:
        return text
    safe_prefix = re.sub(r'[^A-Za-z0-9_.-]+', '_', text).strip('_.-')[:20] or 'server'
    digest = hashlib.sha256(text.encode()).hexdigest()[:12]
    return f'{safe_prefix}-{digest}'


def server_id(s):
    # Do not change the legacy host/port derivation to the effective endpoint:
    # existing callbacks and history use this exact identifier.
    for key in ('id', 'legacy_id', 'nezha_id'):
        if s.get(key) is not None:
            return compact_server_identifier(s.get(key))
    host = str(s.get('host') or '').strip()
    if host:
        port = (s.get('ssh') or {}).get('port') or s.get('port')
        safe_host = re.sub(r'[^A-Za-z0-9_.-]+', '_', host).strip('_')
        return compact_server_identifier(f'{safe_host}-{port}' if port else safe_host)
    return compact_server_identifier(s.get('name'))


def allocate_id(inv):
    # New IDs never share the old numeric namespace. Reserve a whole prefix
    # not used by any existing ID; advance the counter in the same commit.
    if 'guko_id_sequence' not in inv:
        prefix = 'g' + secrets.token_hex(8) + '-'
        if any(server_id(s).startswith(prefix) for s in inv['servers']):
            raise ValueError('服务器 ID 前缀冲突，请重试')
        inv['guko_id_sequence'] = {'prefix': prefix, 'next': 1}
    seq = inv['guko_id_sequence']
    if (not isinstance(seq, dict) or not re.fullmatch(r'g[0-9a-f]{16}-', str(seq.get('prefix')))
            or type(seq.get('next')) is not int or not 1 <= seq['next'] < 10**18):
        raise ValueError('服务器 ID 序列无效')
    sid = seq['prefix'] + str(seq['next'])
    seq['next'] += 1
    return sid


def unique_server(sid, servers):
    if sid is None or not str(sid).strip():
        return None
    matches = [s for s in servers if server_id(s) == str(sid)]
    return matches[0] if len(matches) == 1 else None


def _normalized(host):
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return str(host or '').casefold().removesuffix('.')


def endpoint(server, inv):
    cfg = resolve_ssh(server, inv)
    return _normalized(cfg['host']), cfg['port'], cfg['user']


def invalidate_caches(server, inv, *, changed=False):
    # Untagged legacy caches are still usable until an explicit retarget.
    # Preserve manual country, specs and addresses (no probe metadata).
    def stale(tag):
        return changed or (tag is not None and tag != list(endpoint(server, inv)))
    status = server.get('ipv6_status')
    if isinstance(status, dict) and stale(status.get('endpoint')):
        server.pop('ipv6_status', None)
        server.pop('ipv6', None)
    specs = server.get('specs')
    if isinstance(specs, dict) and ('cached_at' in specs or 'endpoint' in specs) and stale(specs.get('endpoint')):
        server.pop('specs', None)
    if 'country_endpoint' in server and stale(server['country_endpoint']):
        server.pop('country_endpoint', None)
        server.pop('country', None)


def _labels(s):
    aliases = s.get('aliases') or []
    if isinstance(aliases, str):
        aliases = [aliases]
    return {str(v).strip().casefold() for v in (server_id(s), s.get('name'), *aliases) if v}


def find_server(name, servers):
    q = str(name or '').strip().casefold()
    if not q:
        return None
    # Never select the first partial match. Nor accept an unambiguous name
    # whose ID would be ambiguous in a subsequent callback.
    records = list(servers)
    matches = []
    for s in records:
        host = resolve_ssh(s)['host']
        if q in _labels(s) or (host and _normalized(q) == _normalized(host)):
            matches.append(s)
    if len(matches) == 1:
        return unique_server(server_id(matches[0]), records)
    return None


def check_conflicts(item, inv, *, replacing=None):
    """Reject new collisions without blocking unrelated edits to legacy rows."""
    labels = _labels(item)
    dest = endpoint(item, inv)[:2]
    old_labels = _labels(replacing) if replacing is not None else set()
    old_dest = endpoint(replacing, inv)[:2] if replacing is not None else None
    for other in inv['servers']:
        if other is replacing:
            continue
        other_labels = _labels(other)
        other_dest = endpoint(other, inv)[:2]
        if ((labels - old_labels) & other_labels or
                (other_dest[0] and other_dest[0] in labels - old_labels) or
                (dest != old_dest and dest[0] and dest[0] in other_labels)):
            raise ValueError('服务器名称、别名或 ID 冲突')
        if dest != old_dest and dest[0] and dest == other_dest:
            raise ValueError('SSH 主机及端口冲突')

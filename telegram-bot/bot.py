#!/usr/bin/env python3
import asyncio
import io
import panel_callbacks
from contextvars import ContextVar
import uuid
import job_storage
import stream_unified
import tool_sources
import csv
import copy
import guko_inventory
import hashlib
import html
import ipaddress
import json
import os
import select
import secrets
import signal
import re
import subprocess
import tempfile
import threading
import time
from datetime import datetime
import urllib.request
import shutil
import shlex
import guko_chart_target
import kat_proxy
from weakref import WeakValueDictionary
from proxy_nodes import (
    remote_command, SNAPSHOT_EXIT, SNAPSHOT_HEADER, READ_ERROR, ProxyReadError,
    parse_snapshot, render_snapshot, snell_version_command, snapshot_command,
)
import socket
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse
import urllib.error
from PIL import Image, ImageDraw, ImageFont

from auth import (
    inventory_defaults, prepare_known_hosts, resolve_ssh, scp_from_args,
    ssh_args as build_ssh_args, ssh_host, ssh_port, ssh_user,
)

from telegram import BotCommand, CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

def _build_identity(folder, environ):
    """Version and exact source URL. Metadata is optional and never blocks startup.

    Baked image metadata wins over the environment: existing .env files may
    still pin the GUKO_VERSION of an older release.
    """
    build = {}
    try:
        loaded = json.loads((folder / 'guko-build.json').read_text(encoding='utf-8'))
        if isinstance(loaded, dict):
            build = {k: v.strip() for k, v in loaded.items() if isinstance(v, str)}
    except (OSError, ValueError):
        pass
    version = build.get('version', '')
    # Image: /app/version.txt. Source checkout: the parent of telegram-bot/.
    candidates = [folder / 'version.txt']
    if folder.name == 'telegram-bot':
        candidates.append(folder.parent / 'version.txt')
    for path in candidates:
        if version:
            break
        try:
            version = path.read_text(encoding='utf-8').strip()
        except (OSError, ValueError):
            pass
    version = version or environ.get('GUKO_VERSION', '').strip() or 'unknown'
    return version, environ.get('GUKO_SOURCE_URL', '').strip() or build.get('source_url', '')


GUKO_VERSION, GUKO_SOURCE_URL = _build_identity(Path(__file__).resolve().parent, os.environ)
DATA_DIR = Path(os.environ.get('DATA_DIR', '/data'))
SERVERS_JSON = guko_inventory.inventory_path()
KULIN_BASE_URL = os.environ.get('KULIN_BASE_URL') or os.environ.get('KOMARI_BASE_URL') or ''
KULIN_USERNAME = os.environ.get('KULIN_USERNAME') or os.environ.get('KOMARI_USERNAME') or ''
KULIN_PASSWORD = os.environ.get('KULIN_PASSWORD') or os.environ.get('KOMARI_PASSWORD') or ''
KULIN_API_CACHE_TTL = int(os.environ.get('KULIN_API_CACHE_TTL', '300'))
KULIN_GEO_CACHE = {'ts': 0.0, 'by_ip': {}}
MEDIA_DIR = Path(os.environ.get('MEDIA_DIR', DATA_DIR / 'media'))
TMP_DIR = Path(os.environ.get('TMP_DIR', DATA_DIR / 'tmp'))
KEYS_DIR = Path(os.environ.get('KEYS_DIR', DATA_DIR / 'keys'))
RENDER_CHECKPLACE = Path(os.environ.get('RENDER_CHECKPLACE', '/app/render_checkplace.py'))
BGP_FETCH = Path(os.environ.get('BGP_FETCH', DATA_DIR / 'tools/bgp_fetch.py'))
IPPURE_DOWNLOAD = Path(os.environ.get('IPPURE_DOWNLOAD', DATA_DIR / 'tools/download_ippure.js'))
BGP_OUT_ROOT = Path(os.environ.get('BGP_OUT_ROOT', MEDIA_DIR / 'guko-bgp'))
IPPURE_TMP_ROOT = Path(os.environ.get('IPPURE_TMP_ROOT', TMP_DIR / 'guko-ippure'))
BOT_TOKEN = os.environ.get('BOT_TOKEN', '').strip()
ALLOWED_USERS = {x.strip() for x in os.environ.get('ALLOWED_USERS', '').split(',') if x.strip()}
ADMIN_USERS = {x.strip() for x in os.environ.get('ADMIN_USERS', '').split(',') if x.strip()} or set(ALLOWED_USERS)
ALLOW_INSECURE_STARTUP = os.environ.get('ALLOW_INSECURE_STARTUP', 'false').strip().lower() in ('1', 'true', 'yes', 'on')
SCRIPT_SOURCES = {
    'nexttrace': ('NextTrace', 'https://github.com/nxtrace/NTrace-core'),
    'stream': ('Service Unlock (official latest)', 'https://github.com/shui1iao/service-unlock'),
    'ipq': ('IPQuality / Check.Place', 'https://github.com/xykt/IPQuality'),
    'nq': ('NodeQuality / Check.Place', 'https://github.com/LloydAsp/NodeQuality'),
    'tcpq': ('TcpQuality', 'https://github.com/ibsgss/TcpQuality'),
    'ss': ('Kat-Server', 'https://github.com/shui1iao/Kat-Server'),
    'anytls': ('Kat-Server', 'https://github.com/shui1iao/Kat-Server'),
    'snell': ('Snell-Manager', 'https://github.com/shui1iao/Snell-Manager'),
}
PROXY_TOOLS = {
    'ss': {
        'name': 'Kat SS',
        'service': 'kat',
        'install_arg': 'install',
        'button': '🔐 SS',
    },
    'anytls': {
        'name': 'Kat AnyTLS',
        'service': 'kat',
        'install_arg': 'install',
        'button': '🛡 AnyTLS',
    },
    'snell': {
        'name': 'Snell',
        'service': 'snell',
        'script_url': 'https://snell.siaoz.si',
        'install_arg': 'install',
        'button': '🌀 Snell',
    },
}

GB5_OOM_MARKER = '__GUKO_GB5_OOM__'
JOBS = {}
# Short-lived, single-use, user/chat/server/protocol-bound install decisions.
KAT_INSTALL_CONFIRMATIONS = {}
KAT_WRITE_LOCKS = WeakValueDictionary()
RUNNING = set()
ADD_SESSIONS = {}  # (chat, user) -> one pending add, edit or NextTrace step
SESSION_TTL = 600
HISTORY_JSON = Path(os.environ.get('HISTORY_JSON', DATA_DIR / 'history.json'))
RESULTS_DIR = Path(os.environ.get('RESULTS_DIR', DATA_DIR / 'results'))
# Legacy rows stay in place. Limit only new records; protect latest complete reports.
HISTORY_LIMIT = max(1, int(os.environ.get('HISTORY_LIMIT', '500')))
MAX_RUNNING_JOBS = max(1, int(os.environ.get('GUKO_MAX_RUNNING_JOBS', '16')))
JOB_SUMMARY_LIMIT = 20
STORAGE_WARN_MIB = int(os.environ.get('GUKO_STORAGE_WARN_MIB', '0'))
RETENTION_DAYS = {
    'result': int(os.environ.get('GUKO_RESULT_RETENTION_DAYS', '0')),
    'backup': int(os.environ.get('GUKO_BACKUP_RETENTION_DAYS', '0')),
}
_BACKGROUND_JOBS = {}
_TASK_JID = ContextVar('job_id', default=None)
_START_NOTICE = ContextVar('start_notice', default=(None, None))
_READY_HISTORY = None
_STORAGE_MESSAGE = ''
_LAST_STORAGE_CHECK = None


def startup_check():
    problems = []
    if not BOT_TOKEN or BOT_TOKEN in {'123456:replace-me', '123:abc', 'CHANGE_ME'}:
        problems.append('BOT_TOKEN is empty or still an example value')
    if not ALLOWED_USERS:
        problems.append('ALLOWED_USERS is empty; GUKO requires whitelist mode')
    if '*' in ALLOWED_USERS or '0' in ALLOWED_USERS:
        problems.append('ALLOWED_USERS contains unsafe wildcard-like value')
    for d in (DATA_DIR, MEDIA_DIR, TMP_DIR, RESULTS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    KEYS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(KEYS_DIR, 0o700)
        for key_file in KEYS_DIR.iterdir():
            if key_file.is_file():
                os.chmod(key_file, 0o600)
    except Exception as e:
        problems.append(f'failed to tighten key permissions: {e}')
    HISTORY_JSON.parent.mkdir(parents=True, exist_ok=True)
    if SERVERS_JSON.exists():
        try:
            inv = json.loads(SERVERS_JSON.read_text() or '{}')
            leaked = []
            blob = json.dumps(inv, ensure_ascii=False)
            for marker in ('BOT_TOKEN', 'CHANGE_ME', 'PRIVATE KEY'):
                if marker in blob:
                    leaked.append(marker)
            if leaked:
                problems.append('servers.json appears to contain private/example markers: ' + ', '.join(leaked))
        except Exception as e:
            problems.append(f'cannot parse servers inventory: {e}')
    if problems and not ALLOW_INSECURE_STARTUP:
        raise SystemExit('安全启动检查失败：\n- ' + '\n- '.join(problems) + '\n\n请配置 .env；如确实要临时跳过，设置 ALLOW_INSECURE_STARTUP=true')
    if problems:
        print('WARNING: insecure startup allowed:\n- ' + '\n- '.join(problems), flush=True)
    try:
        initialize_history()
        interrupted = reconcile_interrupted_history()
    except (ValueError, OSError, RecursionError) as exc:
        raise SystemExit(f'历史存储检查失败：{exc}。请核对挂载、权限和备份，未自动重置历史。') from exc
    check_storage()
    if interrupted:
        print(f'reconciled {interrupted} interrupted task record(s)', flush=True)


def allowed(update: Update) -> bool:
    user = update.effective_user
    return bool(user and str(user.id) in ALLOWED_USERS)


def is_admin(update: Update) -> bool:
    user = update.effective_user
    return bool(user and str(user.id) in ADMIN_USERS)


async def guard(update: Update) -> bool:
    if allowed(update):
        return True
    user = update.effective_user
    uid = user.id if user else 'unknown'
    if update.callback_query:
        await update.callback_query.answer('无权限', show_alert=True)
    elif update.effective_message:
        await update.effective_message.reply_text(f'无权限使用这个GUKO bot。你的 ID：{uid}')
    return False


async def admin_guard(update: Update) -> bool:
    if not await guard(update):
        return False
    if is_admin(update):
        return True
    if update.callback_query:
        await update.callback_query.answer('需要管理员权限', show_alert=True)
    elif update.effective_message:
        await update.effective_message.reply_text('需要管理员权限。')
    return False


_INVENTORY_LOCK = threading.RLock()
_HISTORY_LOCK = threading.RLock()
COMPACT_PHOTO_ONLY = os.environ.get('GUKO_COMPACT_PHOTO_ONLY', '').strip().lower() in ('1', 'true', 'yes', 'on')


def _job_state_dir():
    # In the original Compose layout /data/history.json is a single-file bind;
    # its siblings do NOT survive recreation, whereas results/ is persistent.
    base = RESULTS_DIR if HISTORY_JSON.parent == DATA_DIR and RESULTS_DIR.parent == DATA_DIR else HISTORY_JSON.parent
    return Path(os.environ.get('GUKO_HISTORY_STATE_DIR') or base / '.guko-jobs')


def _history_journal():
    return _job_state_dir() / (HISTORY_JSON.name + '.before-write')


def _atomic_write_json(path: Path, payload, mode: int = 0o600):
    job_storage.atomic_json(path, payload, mode, journal=_history_journal() if path == HISTORY_JSON else None)


def load_inventory() -> dict:
    with _INVENTORY_LOCK:
        defaults = inventory_defaults()
        return guko_inventory.read_inventory(SERVERS_JSON, missing={
            'source': 'local',
            'defaults': {'ssh': {k: defaults[k] for k in ('user', 'port', 'key')}},
            'servers': [],
        })


def save_inventory(inv: dict):
    with _INVENTORY_LOCK:
        backup = guko_inventory.save_snapshot(SERVERS_JSON, inv, _atomic_write_json)
    if backup:
        register_inventory_backup(backup)


def redact_inventory(inv: dict):
    def clean_server(s):
        out = json.loads(json.dumps(s, ensure_ascii=False))
        ssh = out.get('ssh') or {}
        if 'password' in ssh:
            ssh['password'] = '***'
        if out.get('password'):
            out['password'] = '***'
        if 'key' in ssh and ssh.get('key'):
            ssh['key'] = str(ssh['key']).replace(str(DATA_DIR), '/data')
        if out.get('key'):
            out['key'] = str(out['key']).replace(str(DATA_DIR), '/data')
        out['ssh'] = ssh
        return out
    data = {k: v for k, v in inv.items() if k != 'servers'}
    defaults = json.loads(json.dumps(data.get('defaults') or {}, ensure_ascii=False))
    if 'password' in defaults:
        defaults['password'] = '***'
    if defaults.get('key'):
        defaults['key'] = str(defaults['key']).replace(str(DATA_DIR), '/data')
    dssh = defaults.get('ssh') or {}
    if 'password' in dssh:
        dssh['password'] = '***'
    if dssh.get('key'):
        dssh['key'] = str(dssh['key']).replace(str(DATA_DIR), '/data')
    defaults['ssh'] = dssh
    data['defaults'] = defaults
    data['servers'] = [clean_server(s) for s in inv.get('servers', [])]
    return data


def compact_server_identifier(value, max_bytes=36):
    return guko_inventory.compact_server_identifier(value, max_bytes)


def server_id(s):
    return guko_inventory.server_id(s)


def reorder_servers(servers, sid: str, direction: str):
    offset = {'up': -1, 'down': 1}.get(direction)
    if offset is None:
        return None
    reordered = list(servers)
    selected = guko_inventory.unique_server(sid, reordered)
    if selected is None:
        return None
    index = reordered.index(selected)
    target = index + offset
    if target < 0 or target >= len(reordered):
        return None
    reordered[index], reordered[target] = reordered[target], reordered[index]
    return reordered


def move_server_by_id(sid: str, direction: str):
    with _INVENTORY_LOCK:
        inv = load_inventory()
        reordered = reorder_servers(inv.get('servers') or [], sid, direction)
        if reordered is None:
            return False
        inv['servers'] = reordered
        inv['updated_at'] = datetime.now().astimezone().isoformat(timespec='seconds')
        save_inventory(inv)
        return True


def _validated_name(name):
    if not isinstance(name, str) or not name.strip() or any(ord(c) < 32 for c in name):
        raise ValueError('服务器名称无效')
    return name.strip()


def _apply_ssh_patch(server, patch):
    ssh = dict(server.get('ssh') or {})
    changes = dict(patch.get('ssh') or {})
    if 'host' in patch:
        if 'host' in changes and changes['host'] != patch['host']:
            raise ValueError('SSH 地址不一致')
        server['host'] = ssh_host(patch['host'], allow_short=True)
        if 'host' in ssh:
            changes['host'] = server['host']
    elif changes.get('host') is not None:
        server['host'] = changes['host'] = ssh_host(changes['host'], allow_short=True)
    if changes.get('port') is not None:
        changes['port'] = ssh_port(changes['port'])
    if changes.get('user') is not None:
        changes['user'] = ssh_user(changes['user'])
    if 'auth' in changes:
        mode = changes['auth']
        if mode not in ('key', 'password', None):
            raise ValueError('SSH 认证方式无效')
        for field in ('key', 'password'):
            if field != mode:
                server.pop(field, None)
                ssh.pop(field, None)
                changes.pop(field, None)
    for k, v in changes.items():
        if k in ('key', 'password') and v is not None:
            _validate_credential(v)
        if k in ('auth', 'key', 'password', 'port', 'user'):
            server.pop(k, None)
        if v is None:
            ssh.pop(k, None)
        else:
            ssh[k] = v
    if changes or 'ssh' in server:
        server['ssh'] = ssh


def update_server_by_id(sid: str, patch: dict, *, expected_endpoint=None, expected_generation=None):
    with _INVENTORY_LOCK:
        inv = load_inventory()
        servers = inv['servers']
        original = guko_inventory.unique_server(sid, servers)
        if original is None:
            return None
        before = guko_inventory.endpoint(original, inv)
        if expected_endpoint is not None and tuple(expected_endpoint) != before:
            return None
        if expected_generation is not None and original.get('endpoint_generation', 0) != expected_generation:
            return None
        merged = dict(original)
        for k in ('name', 'aliases', 'role', 'specs', 'ipv6', 'ipv6_status'):
            if k in patch:
                merged[k] = patch[k]
        if 'name' in patch:
            merged['name'] = _validated_name(merged['name'])
        if 'host' in patch or 'ssh' in patch:
            _apply_ssh_patch(merged, patch)
        if server_id(merged) != str(sid):
            # A legacy entry may only have a host-derived ID. Freeze the old
            # ID on a retarget; never rekey history or rewrite other entries.
            merged['id'] = str(sid)
        changed = guko_inventory.endpoint(merged, inv) != before
        if changed:
            # Even a change A -> B -> A invalidates a probe begun at the first A.
            merged['endpoint_generation'] = original.get('endpoint_generation', 0) + 1
            guko_inventory.invalidate_caches(merged, inv, changed=True)
        if changed or 'name' in patch or 'aliases' in patch:
            guko_inventory.check_conflicts(merged, inv, replacing=original)
        servers[servers.index(original)] = merged
        inv['updated_at'] = iso_now()
        save_inventory(inv)
        return merged


def delete_server_by_id(sid: str):
    with _INVENTORY_LOCK:
        inv = load_inventory()
        removed = guko_inventory.unique_server(sid, inv['servers'])
        if removed is None:
            return None
        inv['servers'].remove(removed)
        inv['updated_at'] = iso_now()
        save_inventory(inv)
        return removed


def _stage_new_servers(items, inv):
    staged = []
    conflicts = []
    for number, original in enumerate(items, 1):
        item = copy.deepcopy(original)
        try:
            if any(k in item for k in ('id', 'legacy_id', 'nezha_id')):
                raise ValueError('新增服务器不能指定旧 ID')
            item['name'] = _validated_name(item.get('name'))
            cfg = resolve_ssh(item, inv)
            ssh_host(cfg['host'], allow_short=True)
            ssh_user(cfg['user'])
            if cfg['auth'] == 'password' and not cfg['password']:
                raise ValueError('缺少 SSH 密码')
            item['id'] = guko_inventory.allocate_id(inv)
            item.setdefault('role', 'manual')
            item.setdefault('source', 'local-manual')
            item.setdefault('state', {})
            guko_inventory.check_conflicts(item, inv)
            inv['servers'].append(item)
            staged.append(item)
        except ValueError as exc:
            conflicts.append(f'第 {number} 项：{exc}')
    if conflicts:
        raise ValueError('；'.join(conflicts))
    return staged


def upsert_servers(items):
    # Preflight the entire batch without writing. No network call in a lock;
    # repeat the collision check against the latest inventory at commit time.
    items = copy.deepcopy(list(items))
    if not items:
        return []
    snapshot = load_inventory()
    _stage_new_servers(items, copy.deepcopy(snapshot))
    for item in items:
        enrich_server_geo(item, snapshot)
    with _INVENTORY_LOCK:
        inv = load_inventory()
        if inventory_defaults(inv) != inventory_defaults(snapshot):
            raise ValueError('默认 SSH 配置已变更，请重新确认')
        staged = _stage_new_servers(items, inv)
        inv['updated_at'] = iso_now()
        save_inventory(inv)
        return staged


def upsert_server(item: dict):
    return upsert_servers([item])[0], 'added'


def ssh_config(s):
    return resolve_ssh(s, load_inventory())


def fmt_bytes(n):
    if n is None:
        return '-'
    n = float(n)
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if abs(n) < 1024:
            return f'{n:.1f}{unit}'
        n /= 1024
    return f'{n:.1f}PB'


def pct_num(used, total):
    if used is None or total in (None, 0):
        return None
    return float(used) / float(total) * 100


def pct(used, total):
    p = pct_num(used, total)
    return '-' if p is None else f'{p:.1f}%'


def meter(value, total=100, width=22):
    p = pct_num(value, total)
    if p is None:
        return '▕' + '▱' * width + '▏', '-'
    p = max(0, min(100, p))
    filled = max(0, min(width, round(p / 100 * width)))
    if p >= 85:
        icon = '🔴'
    elif p >= 65:
        icon = '🟠'
    else:
        icon = '🟢'
    # Braille/box chars render cleaner in Telegram than block+shade when wrapped in <code>.
    bar_text = '▕' + '▰' * filled + '▱' * (width - filled) + '▏'
    return bar_text, f'{icon} {p:.1f}%'


def usage_block(label, emoji, used, total):
    b, p = meter(used, total)
    return f'{emoji} <b>{label}</b>  {p}\n<code>{b}</code>\n{fmt_bytes(used)} / {fmt_bytes(total)}'


def cpu_block(cpu, width=22):
    b, p = meter(float(cpu or 0), 100, width)
    return f'🧠 <b>CPU</b>  {p}\n<code>{b}</code>'


def fmt_duration(seconds):
    if seconds is None:
        return '-'
    seconds = int(seconds)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    if days:
        return f'{days}天 {hours}小时'
    if hours:
        return f'{hours}小时 {minutes}分'
    return f'{minutes}分'


def short_cpu_name(name):
    if not name:
        return '-'
    text = str(name).replace('(R)', '').replace('(TM)', '')
    text = ' '.join(text.split())
    return text[:58] + ('…' if len(text) > 58 else '')


IPV4_RE = re.compile(r'(?:^|\D)((?:\d{1,3}\.){3}\d{1,3})(?:\D|$)')
DOMAIN_RE = re.compile(r'^(?:https?://)?(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?::\d+)?(?:[/?#].*)?$')


def is_ipv4(value):
    m = IPV4_RE.search(str(value or ''))
    if not m:
        return False
    try:
        parts = [int(x) for x in m.group(1).split('.')]
        return len(parts) == 4 and all(0 <= x <= 255 for x in parts)
    except Exception:
        return False


def extract_ipv4(value):
    m = IPV4_RE.search(str(value or ''))
    return m.group(1) if m and is_ipv4(m.group(1)) else ''


def normalize_domain(value):
    text = str(value or '').strip()
    if not text or text.startswith('/'):
        return ''
    first = text.split()[0].strip()
    if extract_ipv4(first):
        return ''
    if not DOMAIN_RE.match(first):
        return ''
    parsed = urlparse(first if '://' in first else '//' + first)
    host = (parsed.hostname or '').strip().rstrip('.')
    return host if re.match(r'^[A-Za-z0-9.-]+$', host) else ''


def safe_target(value):
    text = str(value or '').strip()
    text = re.sub(r'^[a-zA-Z][a-zA-Z0-9+.-]*://', '', text).split('/')[0].split('?')[0].replace(':', '_')
    text = re.sub(r'[^A-Za-z0-9_.-]+', '_', text).strip('_')
    return text or 'target'


def country_flag(code):
    code = (code or '').strip().upper()
    if code == 'TW':
        code = 'CN'
    if len(code) != 2 or not code.isalpha():
        return '🌐'
    return chr(0x1F1E6 + ord(code[0]) - ord('A')) + chr(0x1F1E6 + ord(code[1]) - ord('A'))


def kulin_api_request(path, *, timeout=4):
    if not (KULIN_USERNAME and KULIN_PASSWORD):
        return None
    if not KULIN_BASE_URL:
        return None
    base = KULIN_BASE_URL.rstrip('/')
    cookie = urllib.request.HTTPCookieProcessor()
    opener = urllib.request.build_opener(cookie)
    try:
        login_body = json.dumps({'username': KULIN_USERNAME, 'password': KULIN_PASSWORD}).encode()
        login_req = urllib.request.Request(
            base + '/api/v1/login',
            data=login_body,
            headers={'Content-Type': 'application/json', 'User-Agent': 'GUKO/1.0'},
        )
        with opener.open(login_req, timeout=timeout) as resp:
            json.loads(resp.read().decode(errors='replace') or '{}')
        req = urllib.request.Request(base + path, headers={'User-Agent': 'GUKO/1.0'})
        with opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode(errors='replace') or '{}')
    except Exception:
        return None


def flatten_kulin_servers(payload):
    data = (payload or {}).get('data')
    if isinstance(data, dict):
        for key in ('servers', 'list', 'items', 'records'):
            if isinstance(data.get(key), list):
                return data.get(key)
    if isinstance(data, list):
        return data
    return []


def ip_from_kulin_host(item):
    if not isinstance(item, dict):
        return ''
    geoip = item.get('geoip')
    if isinstance(geoip, dict):
        geo_ip = geoip.get('ip')
        if isinstance(geo_ip, dict):
            found = extract_ipv4(geo_ip.get('ipv4_addr') or geo_ip.get('IP') or geo_ip.get('ip') or '')
            if found:
                return found
        found = extract_ipv4(geoip.get('ip') or geoip.get('ipv4') or '')
        if found:
            return found
    host = item.get('host')
    if isinstance(host, dict):
        return extract_ipv4(host.get('IP') or host.get('ip') or host.get('ipv4') or '')
    return extract_ipv4(item.get('ip') or item.get('ipv4') or item.get('host') or '')


def country_from_kulin_item(item):
    if not isinstance(item, dict):
        return ''
    geoip = item.get('geoip')
    candidates = []
    if isinstance(geoip, dict):
        candidates.extend([geoip.get('country_code'), geoip.get('country'), geoip.get('region')])
    candidates.extend([item.get('region'), item.get('country'), item.get('country_code')])
    host = item.get('host')
    if isinstance(host, dict):
        candidates.extend([host.get('CountryCode'), host.get('country_code'), host.get('country')])
    for val in candidates:
        text = str(val or '').strip().lower()
        if len(text) == 2 and text.isalpha():
            return text
    return ''


def kulin_geo_map():
    now = time.time()
    if now - float(KULIN_GEO_CACHE.get('ts') or 0) < KULIN_API_CACHE_TTL:
        return KULIN_GEO_CACHE.get('by_ip') or {}
    by_ip = {}
    payload = kulin_api_request('/api/v1/server')
    for item in flatten_kulin_servers(payload):
        ip = ip_from_kulin_host(item)
        code = country_from_kulin_item(item)
        if ip and code:
            by_ip[ip] = code
    KULIN_GEO_CACHE['ts'] = now
    KULIN_GEO_CACHE['by_ip'] = by_ip
    return by_ip


def geolocate_host(host, timeout=4):
    try:
        ip = str(ipaddress.IPv4Address(host))
    except ValueError:
        return None
    # Keep GUKO's country flags aligned with Kulin/Komari. Its panel writes
    # server.region from the currently configured GeoIP provider, so prefer
    # that over ad-hoc public web APIs.
    code = kulin_geo_map().get(ip)
    if code:
        return code
    providers = [
        (f'http://ip-api.com/json/{ip}?fields=status,countryCode,query,message', lambda d: d.get('countryCode') if d.get('status') == 'success' else None),
        (f'https://ipinfo.io/{ip}/json', lambda d: d.get('country')),
        (f'https://get.geojs.io/v1/ip/country/{ip}.json', lambda d: d.get('country')),
    ]
    for url, pick in providers:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'GUKO/1.0'})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode(errors='replace'))
            code = pick(data)
            if code:
                return str(code).lower()
        except Exception:
            continue
    return None


_GEO_LOCK = threading.Lock()


def enrich_server_geo(item, inv=None):
    if item.get('country'):
        item['country'] = str(item['country']).lower()
        return item
    endpoint = guko_inventory.endpoint(item, inv)
    with _GEO_LOCK:
        code = geolocate_host(endpoint[0])
    if code:
        item['country'] = code
        item['country_endpoint'] = list(endpoint)
    return item


ANSI_RE = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')
C0_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def strip_ansi(text):
    return ANSI_RE.sub('', text or '')


def strip_osc(text):
    text = text or ''
    parts = []
    start = 0
    i = 0
    while i < len(text):
        if text[i] != '\x1b' or i + 1 >= len(text) or text[i + 1] != ']':
            i += 1
            continue
        parts.append(text[start:i])
        i += 2
        while i < len(text):
            if text[i] == '\x07':
                i += 1
                break
            if text[i] == '\x1b' and i + 1 < len(text) and text[i + 1] == '\\':
                i += 2
                break
            i += 1
        start = i
    parts.append(text[start:])
    return ''.join(parts)


def tcpquality_text_output(text):
    clean = strip_osc(strip_ansi(text)).replace('\r', '\n')
    lines = []
    previous_blank = False
    for raw_line in clean.splitlines():
        line = C0_RE.sub('', raw_line).rstrip()
        if '探测进度' in line:
            continue
        is_blank = not line.strip()
        if is_blank and previous_blank:
            continue
        lines.append(line)
        previous_blank = is_blank
    return '\n'.join(lines).strip()


def safe(s):
    return html.escape(str(s)) if s is not None else '-'


def running_text(s, task):
    return f'正在运行中：{safe(s.get("name"))} {task}'


async def send_running_notice(bot, chat_id, s, task):
    await bot.send_message(chat_id, running_text(s, task), parse_mode=ParseMode.HTML)


async def bot_task_started_notice(bot, chat_id, s, task, started=True):
    jid, reason = _START_NOTICE.get()
    _START_NOTICE.set((None, None))
    try:
        if started:
            await send_running_notice(bot, chat_id, s, task)
        else:
            await bot.send_message(chat_id, (reason or '这个任务已经在运行中') + f'：{safe(s.get("name"))} {task}', parse_mode=ParseMode.HTML)
    except Exception:
        if started and jid:
            _record_notice_error(jid)
        else:
            print('任务启动提示发送失败', flush=True)


def is_valid_hostname(value):
    try:
        ssh_host(value)
    except ValueError:
        return False
    return True


def parse_host_port(text):
    raw = str(text or '').strip()
    if raw.startswith('['):
        match = re.fullmatch(r'\[([^]]+)\](?::([^:]+))?', raw)
        if not match:
            raise ValueError('SSH 地址格式不正确')
        try:
            host = str(ipaddress.IPv6Address(match[1]))
        except ValueError:
            raise ValueError('IPv6 地址无效') from None
        return ssh_host(host), ssh_port(match[2]) if match[2] else None
    if raw.count(':') == 1:
        host, port = raw.split(':')
        return ssh_host(host), ssh_port(port)
    return ssh_host(raw), None


async def resolve_tool(jid, resolver, *args):
    source = await asyncio.to_thread(resolver, *args)
    JOBS[jid]['tool_source'] = source
    return source


def tool_source_html(item):
    source = item.get('tool_source') or {}
    if not source:
        return ''  # Old history has no proof: never label it with today's latest.
    version = source.get('version') or 'branch content (no release version)'
    commit = source.get('commit')
    label = version + (' · ' + commit if commit else '')
    offer = source.get('source_offer')
    return ('来源：' + safe(label) + (' · <a href="' + safe(offer) + '">对应源码/官方来源</a>' if offer else ''))


def stream_source_offer(job):
    # Never advertise an unrelated public tag for a local/modified build.
    offer = safe(GUKO_SOURCE_URL) if GUKO_SOURCE_URL else '本地构建，请向部署者获取此版本完整源码'
    return tool_source_html(job) + f'\nGUKO对应源：{offer}'


def source_repo(kind):
    return SCRIPT_SOURCES.get(kind, ('', ''))[1]


def _script_command_text(kind, **kwargs):
    if kind == 'nexttrace':
        target = kwargs.get('target') or '<目标IP或域名>'
        return (
            '脚本命令：\n'
            '任务临时目录程序（实际版本见本任务来源，不改全局安装）\n'
            f'nexttrace {target}'
        )
    if kind == 'stream':
        mode = str(kwargs.get('ip_mode') or '4')
        if mode not in {'auto', '4', '6'}:
            raise ValueError('unsupported report address family')
        return ('脚本命令（Service Unlock，每任务官方latest，经SSH校验上传）：\n'
                f'service-unlock --machine --family {mode} --timeout 6 --workers 4')
    if kind == 'ipq':
        suffix = ' -4' if kwargs.get('ip_mode', '4') == '4' else ''
        return '脚本命令：\nbash <(curl -Ls https://IP.Check.Place) -y' + suffix
    if kind in PROXY_TOOLS:
        tool = PROXY_TOOLS[kind]
        action = kwargs.get('action') or 'ensure'
        if action == 'view':
            return 'GUKO 只读配置：直接解析目标服务器现有文件，不调用管理脚本、不写配置。'
        arg = tool['install_arg']
        if kind in kat_proxy.KINDS:
            return 'Kat只读发现全部实例；仅另行明确确认新安装时调用 Kat-Server 内置 kat manage install ' + kind
        return f"原管理脚本（仅未安装时调用；已有节点只读）：\nbash <(curl -Ls {tool['script_url']}) {arg}"
    if kind == 'nq':
        selected = kwargs.get('selected')
        ip_mode = kwargs.get('ip_mode')
        extra = ''
        if selected or ip_mode:
            extra = f'\n选择：{selected or "-"}；{ip_mode or "-"}'
        return '脚本命令：\nbash <(curl -sL https://run.NodeQuality.com)' + extra
    if kind == 'tcpq':
        mode = tcpquality_mode(kwargs.get('mode') or 'v4')
        args = ' '.join(mode['args'])
        return (
            '脚本命令：\n'
            '任务冻结的同commit wrapper/core（历史版本以原来源记录为准）\n'
            f'bash runTcpQuality.sh --no-rootfs {args}'
        )
    return ''


def script_command_text(kind, **kwargs):
    text = _script_command_text(kind, **kwargs)
    source = kwargs.get('source') or {}
    if source:
        version = source.get('version') or 'branch content (no release version)'
        if source.get('commit'):
            version += ' · ' + source['commit']
        text += '\n本次来源：' + version + '\n' + (source.get('source_offer') or '')
    return text


def script_command_html(kind, **kwargs):
    return safe(script_command_text(kind, **kwargs))


def find_server(name: str, servers: Iterable[dict]):
    """Typed commands only; buttons use find_server_by_id. Exact labels win and
    a partial label must identify exactly one server, never the first of several."""
    records = list(servers)
    exact = guko_inventory.find_server(name, records)
    q = str(name or '').strip().casefold()
    if exact or not q:
        return exact
    matches = [s for s in records if any(q in label for label in guko_inventory._labels(s))]
    # Several exact owners also match here, so ambiguity still returns nothing.
    return guko_inventory.unique_server(server_id(matches[0]), records) if len(matches) == 1 else None


def find_server_by_id(sid: str):
    return guko_inventory.unique_server(sid, load_inventory()['servers'])


def server_button_label(s):
    return f"{country_flag(s.get('country'))} {s.get('name')}"


def _page(servers, page, size, action):
    pages = max(1, (len(servers) + size - 1) // size)
    page = max(0, min(page, pages - 1))
    nav = []
    if page:
        nav.append(InlineKeyboardButton('上一页', callback_data=f'{action}:{page-1}'))
    if pages > 1:
        nav.append(InlineKeyboardButton(f'{page+1}/{pages}', callback_data='sort:stay'))
    if page+1 < pages:
        nav.append(InlineKeyboardButton('下一页', callback_data=f'{action}:{page+1}'))
    return page * size, nav


def main_menu_markup(page=0):
    servers = load_inventory().get('servers', [])
    start, nav = _page(servers, page, 40, 'listpage')
    servers = servers[start:start+40]
    rows = []
    for i in range(0, len(servers), 2):
        rows.append([
            InlineKeyboardButton(server_button_label(s), callback_data=f"srv:{server_id(s)}")
            for s in servers[i:i+2]
        ])
    if nav:
        rows.append(nav)
    rows.append([
        InlineKeyboardButton('➕ 添加服务器', callback_data='add:start'),
        InlineKeyboardButton('📥 批量导入', callback_data='add:bulk'),
    ])
    rows.append([InlineKeyboardButton('↕️ 调整顺序', callback_data='sort:list')])
    return InlineKeyboardMarkup(rows)


def server_sort_markup(servers, page=0):
    rows = []
    last = len(servers) - 1
    start, nav = _page(servers, page, 24, 'sortpage')
    for index, server in enumerate(servers[start:start+24], start):
        sid = server_id(server)
        rows.append([
            InlineKeyboardButton(f'{index + 1}. {server.get("name") or sid}', callback_data='sort:stay'),
            InlineKeyboardButton('⬆️', callback_data=f'sort:up:{sid}' if index > 0 else 'sort:stay'),
            InlineKeyboardButton('⬇️', callback_data=f'sort:down:{sid}' if index < last else 'sort:stay'),
        ])
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton('↩️ 返回服务器列表', callback_data='act:list')])
    return InlineKeyboardMarkup(rows)


def server_has_ipv6(s):
    return bool(s.get('ipv6') and str(s.get('ipv6')).strip() not in ('-', 'None'))


def _step_markup(sess, rows):
    # These nonces scope the displayed actions to THIS input step, independently
    # of transport-level callback expiry. Only the current prompt can advance it.
    if sess is not None:
        sess['actions'] = {action for row in rows for _, action in row}
    token = sess['token'] if sess is not None else 'inactive'
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(label, callback_data=f'{action}:{token}') for label, action in row]
        for row in rows
    ])


_CANCEL = [('❌ 取消', 'add:cancel')]
_BACK = [('↩️ 返回操作面板', 'add:back')]


def add_start_markup(sess):
    return _step_markup(sess, [
        [('➕ 添加单台', 'add:one')],
        [('📥 批量导入', 'add:bulk')],
        [('↩️ 返回列表', 'add:back')],
    ])


def add_auth_markup(sess):
    return _step_markup(sess, [
        [('♻️ 使用默认密钥', 'addauth:default')],
        [('📁 使用已有密钥路径', 'addauth:keypath')],
        [('🔑 上传/粘贴新私钥', 'addauth:key')],
        [('🔐 使用密码', 'addauth:password')],
        [('📦 不测试登录（仍经 SSH 探测 IPv6）', 'addauth:skip')],
        _CANCEL,
    ])


def bulk_mode_markup(sess):
    return _step_markup(sess, [
        [('✅ 全部同一个端口', 'bulkport:same')],
        [('🧩 每台自己写端口', 'bulkport:per')],
        _CANCEL,
    ])


def bulk_auth_markup(sess):
    return _step_markup(sess, [
        [('🔑 全部同一把密钥', 'bulkauth:key')],
        [('🔐 全部同一个密码', 'bulkauth:password')],
        [('🧩 每台自己写认证', 'bulkauth:per')],
        [('📦 不测试登录（仍经 SSH 探测 IPv6）', 'bulkauth:skip')],
        _CANCEL,
    ])


def add_help_text():
    return (
        '➕ <b>添加服务器</b>\n\n'
        '仅新增，不覆盖已有服务器。修改已有配置请从服务器面板选择“编辑”。\n'
        '未填写的用户和端口继承默认设置。保存后会通过 SSH 探测 IPv6。\n'
        '操作限时 10 分钟。请勿在群聊中发送密码或私钥。'
    )


def bulk_help_text():
    return (
        '📥 <b>批量导入服务器</b>\n\n'
        '仅新增；有格式错误或名称、别名、端点等冲突时整批不导入。\n'
        '省略用户或端口则继承默认设置。导入后通过 SSH 探测 IPv6。\n'
        '操作限时 10 分钟。请勿在群聊中发送密码或私钥。\n\n'
        '先选择端口策略，再选择认证方式。'
    )


def bulk_lines_text(sess):
    port = sess.get('same_port')
    if port is not None:
        note = f'统一端口 {port}，不要在地址或单独一列再写端口。'
        fmt, example = '名称 IP [用户]', 'hk-01 192.0.2.1 admin'
    else:
        note = '端口可单列或写成 IP:端口，勿重复。'
        fmt, example = '名称 IP [端口] [用户]', 'hk-01 192.0.2.1 2222 admin'
    if sess['auth_mode'] == 'per':
        fmt += ' key:路径或password:密码'
        example += ' key:/data/keys/hk-01'
        note += '每行末尾必须指定一种认证，例如 <code>password:你的密码</code>。'
    return (
        '请发送服务器列表，每行一台，地址也可用域名。\n'
        f'{note}\n格式：<code>{fmt}</code>\n例：<code>{example}</code>\n'
        '含空格的字段请用引号括起。整批新增，不另做登录测试，仍通过 SSH 探测 IPv6。'
    )


def tool_enabled(name):
    val = os.environ.get(f'ENABLE_{name.upper()}', 'true').strip().lower()
    return val in ('1', 'true', 'yes', 'on')



def button_rows(buttons, per_row=2):
    return [buttons[i:i+per_row] for i in range(0, len(buttons), per_row)]


def server_markup(s):
    sid = server_id(s)
    host = s.get('host') or ''
    rows = []
    if host:
        rows.append([InlineKeyboardButton('📋 复制 IPv4', copy_text=CopyTextButton(host))])
    if s.get('ipv6'):
        rows.append([InlineKeyboardButton('📋 复制 IPv6', copy_text=CopyTextButton(s.get('ipv6')))])

    test_buttons = []
    if tool_enabled('ipq'):
        test_buttons.append(InlineKeyboardButton('🧪 IP质量', callback_data=f'ipq:{sid}'))
    if tool_enabled('nq'):
        test_buttons.append(InlineKeyboardButton('📊 NodeQuality', callback_data=f'nqask:{sid}'))
    if tool_enabled('tcpq'):
        test_buttons.append(InlineKeyboardButton('📡 TCPQuality', callback_data=f'tqask:{sid}'))
    if tool_enabled('gb5'):
        test_buttons.append(InlineKeyboardButton('🏁 GB5', callback_data=f'gb5:{sid}'))
    if tool_enabled('stream'):
        test_buttons.append(InlineKeyboardButton('🎬 流媒体', callback_data=f'stream:{sid}'))
    if tool_enabled('bgp'):
        test_buttons.append(InlineKeyboardButton('🧭 BGP图', callback_data=f'bgp:{sid}'))
    if tool_enabled('ippure'):
        test_buttons.append(InlineKeyboardButton('🧼 IPPure', callback_data=f'ippure:{sid}'))
    if tool_enabled('ss'):
        test_buttons.append(InlineKeyboardButton(PROXY_TOOLS['ss']['button'], callback_data=f'proxy:ss:{sid}'))
    if tool_enabled('anytls'):
        test_buttons.append(InlineKeyboardButton(PROXY_TOOLS['anytls']['button'], callback_data=f'proxy:anytls:{sid}'))
    if tool_enabled('snell'):
        test_buttons.append(InlineKeyboardButton(PROXY_TOOLS['snell']['button'], callback_data=f'proxy:snell:{sid}'))
    rows.extend(button_rows(test_buttons, 2))

    ops_buttons = [
        InlineKeyboardButton('📋 当前任务', callback_data=f'jobsrv:{sid}'),
        InlineKeyboardButton('📜 历史记录', callback_data=f'hist:{sid}'),
        InlineKeyboardButton('🧪 测试SSH', callback_data=f'testssh:{sid}'),
    ]
    if tool_enabled('nexttrace'):
        ops_buttons.append(InlineKeyboardButton('🛣 NextTrace', callback_data=f'ntask:{sid}'))
    rows.extend(button_rows(ops_buttons, 2))
    rows.extend([
        [InlineKeyboardButton('✏️ 编辑', callback_data=f'edit:{sid}'), InlineKeyboardButton('🗑 删除', callback_data=f'delask:{sid}')],
        [InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')],
    ])
    return InlineKeyboardMarkup(rows)


NQ_ITEMS = [
    ('hardware', '硬件', 'HardwareQuality', 1),
    ('ip', 'IP质量', 'IPQuality', 2),
    ('net', '网络', 'NetQuality', 4),
    ('backroute', '回程', 'Backroute Trace', 8),
]
NQ_ALL_MASK = sum(x[3] for x in NQ_ITEMS)
NQ_DEFAULT_MASK = 0
NQ_IP_MODES = {'4': '仅 IPv4', '46': 'IPv4 + IPv6'}

TCPQUALITY_MODES = {
    'v4': {
        'label': '三网质量 · IPv4',
        'args': ('-v4',),
        'sections': ('ipv4',),
        'family': 'v4',
        'report_required': True,
    },
    'v6': {
        'label': '三网质量 · IPv6',
        'args': ('-v6',),
        'sections': ('ipv6',),
        'family': 'v6',
        'report_required': True,
    },
    'intl-v4': {
        'label': '国际互联',
        'args': ('--intl',),
        'sections': ('intl',),
        'family': 'v4',
        'report_required': True,
    },
    'route-v4': {
        'label': '回程线路 · IPv4',
        'args': ('--route', '-v4'),
        'sections': (),
        'family': 'v4',
        'report_required': False,
    },
    'route-v6': {
        'label': '回程线路 · IPv6',
        'args': ('--route', '-v6'),
        'sections': (),
        'family': 'v6',
        'report_required': False,
    },
    'speedtest': {
        'label': '三网测速',
        'args': ('--only-speedtest',),
        'sections': ('speedtest',),
        'family': 'v4',
        'report_required': True,
    },
    'all': {
        'label': '完整检测',
        'args': ('-v4', '-v6', '--intl', '--speedtest'),
        'sections': ('ipv4', 'ipv6', 'intl', 'speedtest'),
        'family': 'both',
        'report_required': True,
    },
}

TCPQUALITY_CATEGORIES = {
    'full': {
        'label': '三网质量',
        'description': '检测全国三网节点的 TCP 延迟、重传和回程线路。',
        'modes': ('v4', 'v6'),
    },
    # Keep the old callback valid for TCPQuality menus already sent to Telegram.
    'intl': {
        'label': '国际互联',
        'description': '检测常用网站和 CDN 的国际互联；上游当前使用 IPv4。',
        'modes': ('intl-v4',),
    },
    'route': {
        'label': '回程线路',
        'description': '只识别三网回程，不做 nping 丢包探测，也不会生成公开报告链接。',
        'modes': ('route-v4', 'route-v6'),
    },
    'speedtest': {
        'label': '三网测速',
        'description': '运行国内三网单线程测速，会消耗较多流量。',
        'modes': ('speedtest',),
        'start_label': '🚀 开始三网测速',
    },
    'complete': {
        'label': '完整检测',
        'description': '运行三网 IPv4 / IPv6、国际互联和三网测速，耗时较长并会消耗较多流量。',
        'modes': ('all',),
        'start_label': '🧪 开始完整检测',
    },
}


def tcpquality_mode(mode):
    key = str(mode or '').strip().lower()
    if key not in TCPQUALITY_MODES:
        raise ValueError(f'未知 TCPQuality 模式：{mode}')
    return TCPQUALITY_MODES[key]


def tcpquality_category(category):
    key = str(category or '').strip().lower()
    if key not in TCPQUALITY_CATEGORIES:
        raise ValueError(f'未知 TCPQuality 检测项目：{category}')
    return TCPQUALITY_CATEGORIES[key]


def tcpquality_available_modes(s, category):
    config = tcpquality_category(category)
    return [
        mode for mode in config['modes']
        if not (tcpquality_mode(mode)['family'] == 'v6' and not server_has_ipv6(s))
    ]


def tcpquality_markup(s):
    sid = server_id(s)

    def cat_callback(category):
        modes = tcpquality_available_modes(s, category)
        if len(modes) == 1:
            return f'tqrun:{sid}:{modes[0]}'
        return f'tqmode:{sid}:{category}'

    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton('📡 三网质量', callback_data=cat_callback('full')),
            InlineKeyboardButton('🧭 回程线路', callback_data=cat_callback('route')),
        ],
        [
            InlineKeyboardButton('🌍 国际互联', callback_data=cat_callback('intl')),
            InlineKeyboardButton('🚀 三网测速', callback_data=cat_callback('speedtest')),
        ],
        [InlineKeyboardButton('🧪 完整检测', callback_data=cat_callback('complete'))],
        [InlineKeyboardButton('↩️ 返回操作面板', callback_data=f'srv:{sid}')],
    ])


def tcpquality_family_markup(s, category):
    sid = server_id(s)
    config = tcpquality_category(category)
    rows = []
    for mode in config['modes']:
        mode_config = tcpquality_mode(mode)
        if mode_config['family'] == 'v6' and not server_has_ipv6(s):
            continue
        button_label = config.get('start_label')
        if not button_label:
            button_label = 'IPv6' if mode_config['family'] == 'v6' else 'IPv4'
        rows.append([InlineKeyboardButton(button_label, callback_data=f'tqrun:{sid}:{mode}')])
    rows.append([InlineKeyboardButton('↩️ 返回 TCPQuality', callback_data=f'tqask:{sid}')])
    return InlineKeyboardMarkup(rows)


def tcpquality_menu_text(s):
    ipv6_note = '三网质量和回程线路可选 IPv4 / IPv6。' if server_has_ipv6(s) else '当前未配置 IPv6，点击项目将直接按 IPv4 运行。'
    return (
        f'📡 <b>{safe(s.get("name"))} · TCPQuality</b>\n\n'
        '选择检测项目。完整检测包含三网 IPv4 / IPv6、国际互联和三网测速。\n\n'
        f'{safe(ipv6_note)}\n'
        '除回程线路外，结果会生成 tcpquality.ibsgss.uk 公开报告。'
    )


def tcpquality_family_menu_text(s, category):
    config = tcpquality_category(category)
    family_note = '请选择 IPv4 或 IPv6。'
    if category == 'intl':
        family_note = '国际互联按上游能力使用 IPv4。'
    elif config.get('start_label'):
        family_note = '确认后开始执行。'
    elif not server_has_ipv6(s):
        family_note = '这台服务器未配置 IPv6，只能选择 IPv4。'
    return (
        f'📡 <b>{safe(s.get("name"))} · {safe(config["label"])}</b>\n\n'
        f'{safe(config["description"])}\n{safe(family_note)}'
    )


def tcpquality_remote_command(mode, source):
    config = tcpquality_mode(mode)
    args = ' '.join(shlex.quote(arg) for arg in config['args'])
    downloads = ''.join(tool_sources.shell_download(source['files'][name], '"$bundle/' + name + '"')
                        for name in ('runTcpQuality.sh', 'runTcpQuality-core.sh'))
    return (
        "set -eu; export TERM=xterm-256color; cd /tmp; "
        "bundle=$(mktemp -d /tmp/tcpquality.XXXXXX); "
        'cleanup() { rm -rf "$bundle"; }; '
        "trap cleanup EXIT; trap 'exit 130' HUP INT TERM; "
        + downloads + 'chmod 700 "$bundle/runTcpQuality.sh" "$bundle/runTcpQuality-core.sh"; '
        + 'timeout 20 bash "$bundle/runTcpQuality.sh" --rootfs-help >"$bundle/help" 2>&1 || exit 65; '
        + 'grep -Fq -- --no-rootfs "$bundle/help" || { echo "GUKO: TCP no-rootfs interface unavailable"; exit 65; }; '
        + 'timeout 20 bash "$bundle/runTcpQuality-core.sh" '+args+' --help >"$bundle/help" 2>&1 || { echo "GUKO: TCP arguments unsupported"; exit 65; }; '
        + 'TCPQUALITY_RAW_BASE=' + shlex.quote(source['raw_base']) + ' '
        + 'bash "$bundle/runTcpQuality.sh" --no-rootfs ' + args
    )


IPV6_UNCHECKED = (False, '尚未确认 IPv6 可用，仅可测试 IPv4。')
IPV6_PROBE_COMMAND = r'''if [ "$(cat /proc/sys/net/ipv6/conf/all/disable_ipv6 2>/dev/null)" = 1 ]; then
printf 'GUKO_IPV6=disabled\n'; exit 0; fi
if command -v ip >/dev/null 2>&1; then
if ! addresses=$(ip -6 -o addr show scope global 2>/dev/null); then
printf 'GUKO_IPV6=unknown\n'; exit 0; fi
if [ -z "$addresses" ]; then printf 'GUKO_IPV6=no-address\n'; exit 0; fi
fi
if ! command -v curl >/dev/null 2>&1; then printf 'GUKO_IPV6=no-curl\n'; exit 0; fi
for u in https://api64.ipify.org https://ipv6.icanhazip.com; do
v=$(curl --noproxy '*' -6 -fsS --connect-timeout 2 --max-time 4 "$u" 2>/dev/null) || continue
case "$v" in *[!0-9a-fA-F:]*|'') continue;; *:*) printf 'GUKO_IPV6=%s\n' "$v"; exit 0;; esac
done
printf 'GUKO_IPV6=unknown\n'
'''


def stored_ipv6_status(s):
    record = s.get('ipv6_status') or {}
    if record.get('available') in (True, False):
        return bool(record['available']), record.get('reason') or '已记录 IPv6 状态。'
    # Preserve legacy discovered addresses until the next real test refreshes them.
    if server_has_ipv6(s):
        return True, '已记录 IPv6，实际测试时更新状态。'
    return IPV6_UNCHECKED


def ssh_endpoint(s):
    return guko_inventory.endpoint(s, load_inventory())


def update_ipv6_from_output(s, output, *, expected_endpoint=None):
    values = re.findall(r'^GUKO_IPV6=([^\r\n]+)', output, re.M)
    if not values:
        return None  # SSH/timeout without evidence must not erase known addresses.
    value = values[-1].strip()
    reasons = {
        'disabled': '系统已禁用 IPv6，仅可测试 IPv4。',
        'no-address': '未检测到全局 IPv6 地址，仅可测试 IPv4。',
    }
    if value in reasons:
        available, address, reason = False, '', reasons[value]
    else:
        try:
            ip = ipaddress.IPv6Address(value)
        except ValueError:
            return None
        if not ip.is_global:
            return None
        available, address, reason = True, str(ip), '已记录 IPv6 可用，实际测试时更新状态。'
    endpoint = expected_endpoint or ssh_endpoint(s)
    patch = {'ipv6': address, 'ipv6_status': {
        'available': available, 'reason': reason, 'checked_at': iso_now(),
        'endpoint': list(endpoint),
    }}
    updated = update_server_by_id(server_id(s), patch, expected_endpoint=endpoint,
                                  expected_generation=s.get('endpoint_generation', 0))
    if updated is None:
        return None
    s.update(patch)
    return available, reason


async def detect_server_ipv6(s):
    """One initial detection when adding/importing, never from menu callbacks."""
    try:
        endpoint = ssh_endpoint(s)
        code, out = await run_subprocess(ssh_args(s, IPV6_PROBE_COMMAND, tty=False),
                                         timeout=20, env=ssh_env_for(s))
        if code == 0:
            status = update_ipv6_from_output(s, out, expected_endpoint=endpoint)
            if status is not None:
                return status
    except Exception:
        pass
    return False, 'IPv6 状态未确认；实际测试时更新，不影响已保存的服务器。'


def ipquality_markup(s, ip_mode='4', ipv6_status=IPV6_UNCHECKED):
    if not ipv6_status[0]:
        ip_mode = '4'
    sid = server_id(s)
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(('✅ ' if mode == ip_mode else '☐ ') + label,
                              callback_data=f'ipqproto:{sid}:{mode}')
         for mode, label in NQ_IP_MODES.items() if mode == '4' or ipv6_status[0]],
        [InlineKeyboardButton('✅ 开始测试', callback_data=f'ipqrun:{sid}:{ip_mode}')],
        [InlineKeyboardButton('↩️ 返回操作面板', callback_data=f'srv:{sid}')],
    ])


def ipquality_menu_text(s, ip_mode='4', ipv6_status=IPV6_UNCHECKED):
    if not ipv6_status[0]:
        ip_mode = '4'
    return (
        f'🧪 <b>{safe(s.get("name"))} · IP质量</b>\n\n'
        f'IP 协议：<b>{safe(nq_ip_mode_text(ip_mode))}</b>\n\n'
        '选择 IPv4 + IPv6 时，会等待两种协议检测结束并分别返回报告。\n'
        f'{safe(ipv6_status[1])}'
    )


def ipquality_remote_command(ip_mode='4', *, source):
    if ip_mode not in NQ_IP_MODES:
        raise ValueError('未知 IP质量协议选项')
    suffix = ' -4' if ip_mode == '4' else ''
    return (
        'export TERM=xterm-256color; cd /tmp || exit; '
        'script=$(mktemp /tmp/guko-ipquality.XXXXXX.sh) || exit; '
        'trap \'rm -f -- "$script"\' EXIT; '
        + tool_sources.shell_download(source, '"$script"')
        + 'bash "$script" -y' + suffix
    )


def confirm_nq_markup(s, mask=NQ_DEFAULT_MASK, ip_mode='4', ipv6_status=IPV6_UNCHECKED):
    if not ipv6_status[0]:
        ip_mode = '4'
    sid = server_id(s)
    rows = []
    for _key, label, _full, bit in NQ_ITEMS:
        mark = '✅' if mask & bit else '☐'
        new_mask = mask & ~bit if mask & bit else mask | bit
        rows.append([InlineKeyboardButton(f'{mark} {label}', callback_data=f'nqtoggle:{sid}:{new_mask}:{ip_mode}')])
    rows.append([
        InlineKeyboardButton('全选', callback_data=f'nqsel:{sid}:{NQ_ALL_MASK}:{ip_mode}'),
        InlineKeyboardButton('清空', callback_data=f'nqsel:{sid}:0:{ip_mode}'),
    ])
    rows.append([InlineKeyboardButton(('✅ ' if ip_mode == mode else '☐ ') + label,
                                      callback_data=f'nqproto:{sid}:{mask}:{mode}')
                 for mode, label in NQ_IP_MODES.items() if mode == '4' or ipv6_status[0]])
    run_text = '✅ 开始测试' if mask != NQ_ALL_MASK else '✅ 开始全测'
    rows.append([InlineKeyboardButton(run_text, callback_data=f'nqrun:{sid}:{mask}:{ip_mode}')])
    rows.append([InlineKeyboardButton('↩️ 返回操作面板', callback_data=f'srv:{sid}')])
    return InlineKeyboardMarkup(rows)


def nq_selected(mask):
    return [item for item in NQ_ITEMS if mask & item[3]]


def nq_selected_text(mask):
    items = nq_selected(mask)
    if not items:
        return '未选择'
    return ' / '.join(item[2] for item in items)


def nq_ip_mode_text(ip_mode):
    return NQ_IP_MODES.get(str(ip_mode), NQ_IP_MODES['4'])


def nq_answer_script(mask):
    return ''.join(('y\n' if mask & bit else 'n\n') for _key, _label, _full, bit in NQ_ITEMS)


def nq_remote_ipv_arg(s, ip_mode):
    # Let upstream detect live IPv6; inventory metadata may be absent or stale.
    return '' if ip_mode == '46' else '-4'


def validate_nodequality_work_dir(work_dir):
    if not isinstance(work_dir, str) or not re.fullmatch(r'/root/guko-nodequality-[0-9a-f]{32}', work_dir):
        raise ValueError('不合法的本次 NodeQuality 日志目录')
    return work_dir


# Only the verified NodeQuality Bash process reads this file. Do not patch the
# upstream script or put a curl executable on the system or BenchOs PATH.
_NQ_GUARD = r'''
_guko_dir=${BASH_ENV%/*}
unset BASH_ENV
_guko_get() {
    local name=$1 url=$2 dest="$_guko_dir/$1"
    command curl -q -fsSL --proto '=https' --proto-redir '=https' --connect-timeout 15 \
        --max-time 60 --max-filesize 4194304 --retry 5 --retry-connrefused --retry-max-time 120 \
        -o "$dest" "$url" </dev/null || { echo "GUKO_NQ_DOWNLOAD=$name" >&2; exit 65; }
    # swap.sh is sourced and starts with a comment, not an interpreter line.
    if [[ -s $dest && $(wc -c < "$dest") -le 4194304 ]] &&
       { head -n 1 "$dest" | grep -Eq '^#!.*(bash|/sh)([[:space:]]|$)' ||
         { [[ $name == swap ]] && grep -Eq '^[[:space:]]*(function[[:space:]]+)?[a-zA-Z_][a-zA-Z_0-9]*[[:space:]]*\(\)' "$dest"; }; } &&
       grep -Eq '^[[:space:]]*[^#[:space:]]' "$dest" &&
       ! head -c 1024 "$dest" | grep -Eiq '^[[:space:]]*<(\?xml|!doctype|html|head|body|error)' &&
       bash -n "$dest" </dev/null 2>/dev/null; then return 0; fi
    echo "GUKO_NQ_INVALID=$name" >&2; exit 65
}
_guko_prefix=https://raw.githubusercontent.com/LloydAsp/NodeQuality/refs/heads/main/part
_guko_get swap "$_guko_prefix/swap.sh"
_guko_get header "$_guko_prefix/header.sh"
if (( GUKO_NQ_MASK & 1 )); then _guko_get hardware https://Hardware.Check.Place; fi
if (( GUKO_NQ_MASK & 2 )); then _guko_get ip https://IP.Check.Place; fi
if (( GUKO_NQ_MASK & 12 )); then _guko_get net https://Net.Check.Place; fi

# At the official upload boundary the per-task files still exist. Check the
# selected pairs before upstream deletes BenchOs, never use another task's logs.
_guko_results() {
    local name base bit=1 valid=0
    for name in hardware_quality ip_quality net_quality backroute_trace; do
        if (( GUKO_NQ_MASK & bit )); then
            base="${result_directory:?}/$name"
            if [[ -f $base.log && ! -L $base.log && -s $base.log && -f $base.json && ! -L $base.json && -s $base.json ]] &&
               LC_ALL=C grep -q '[^[:space:]]' "$base.log" &&
               LC_ALL=C grep -Eq '^[[:space:]]*(\{|\[)' "$base.json" &&
               LC_ALL=C grep -q '[[:alnum:]]' "$base.json"; then
                valid=$((valid | bit))
                if [[ -n ${GUKO_NQ_COPY:-} && $GUKO_NQ_MASK != 15 ]]; then
                    head -c 2097153 -- "$base.log" > "$GUKO_NQ_COPY/$name.log" || :
                fi
            fi
        fi
        bit=$((bit * 2))
    done
    printf '\nGUKO_NQ_RESULTS=%d\n' "$valid" >&2
    (( valid != 0 ))
}
curl() {
    local name
    if [[ $# == 2 && ( $1 == -sL || $1 == -Ls ) ]]; then
        case "$2" in
            "$_guko_prefix/swap.sh") name=swap ;;
            "$_guko_prefix/header.sh") name=header ;;
            https://Hardware.Check.Place) name=hardware ;;
            https://IP.Check.Place) name=ip ;;
            https://Net.Check.Place) name=net ;;
            *) echo 'GUKO_NQ_INVALID=unknown' >&2; return 65 ;;
        esac
        [[ -s $_guko_dir/$name ]] || { echo "GUKO_NQ_INVALID=$name" >&2; return 65; }
        # A reader that exits early only breaks the pipe; the script was valid.
        cat -- "$_guko_dir/$name" 2>/dev/null
    elif [[ $1 == '-L#o' && $2 == BenchOs.tar.gz ]]; then
        command curl -q -f --retry 3 --retry-connrefused --connect-timeout 15 --max-time 300 \
            --retry-max-time 300 --proto '=https' --proto-redir '=https' "$@" ||
            { echo 'GUKO_NQ_DOWNLOAD=BenchOs' >&2; exit 65; }
    else
        if [[ $1 == -X && $2 == POST && ${!#} == https://api.nodequality.com/api/v1/record ]]; then
            _guko_results || return 65
        fi
        command curl "$@"
    fi
}
'''


def nodequality_remote_command(s, mask=NQ_ALL_MASK, ip_mode='4', *, work_dir=None, source):
    if type(mask) is not int or not 1 <= mask <= NQ_ALL_MASK:
        raise ValueError('请选择有效的 NodeQuality 检测项')
    log_setup = dir_arg = ''
    if work_dir is not None:
        validate_nodequality_work_dir(work_dir)
        quoted = shlex.quote(work_dir)
        log_setup = f'umask 077; mkdir -m 700 -- {quoted}; '
        dir_arg = ' -d ' + quoted
    answers = nq_answer_script(mask)
    ipv_arg = nq_remote_ipv_arg(s, ip_mode)
    ensure_curl = (
        "if ! command -v curl >/dev/null 2>&1; then "
        "if command -v apt-get >/dev/null 2>&1; then "
        "export DEBIAN_FRONTEND=noninteractive; apt-get update -qq; apt-get install -y -qq curl ca-certificates; "
        "elif command -v apk >/dev/null 2>&1; then apk add --no-cache curl ca-certificates; "
        "elif command -v dnf >/dev/null 2>&1; then dnf install -y curl ca-certificates; "
        "elif command -v yum >/dev/null 2>&1; then yum install -y curl ca-certificates; "
        "else echo 'GUKO: NodeQuality requires curl and no supported package manager was found' >&2; exit 127; fi; "
        "fi; "
    )
    return (
        "set -e; export TERM=xterm-256color; cd /root; "
        + ensure_curl
        + log_setup
        + 'private=$(mktemp -d /root/guko-nq.XXXXXXXX); script="$private/main.sh"; '
        + 'trap \'rm -f -- "$script" "$private/guard" "$private/swap" "$private/header" '
          '"$private/hardware" "$private/ip" "$private/net"; rmdir -- "$private"\' EXIT; '
        + tool_sources.shell_download(source, '"$script"')
        + 'bash -n "$script" >/dev/null 2>&1 || { echo GUKO_NQ_INVALID=main; exit 65; }; '
        + "printf '%s' " + shlex.quote(_NQ_GUARD) + ' > "$private/guard"; '
        + 'printf %b ' + shlex.quote(answers) + f' | GUKO_NQ_COPY={work_dir or ""} GUKO_NQ_MASK={mask} BASH_ENV="$private/guard" bash "$script" ' + ipv_arg + dir_arg
    )






def stream_menu_text(s):
    return (
        f'🎬 准备在 <b>{safe(s.get("name"))}</b> 跑流媒体检测：\n\n'
        '按实际出口自动识别地区，检测全球＋对应当地服务；识别失败仅检测全球。\n'
        '一份单框分区报告、一张图；整份报告固定使用 IPv4（--family 4）。\n'
        'Unknown表示证据不足或安全限制；可达不等于播放、登录或实际注册成功。'
    )


def stream_markup(s):
    sid = server_id(s)
    return InlineKeyboardMarkup([
        [InlineKeyboardButton('✅ 开始流媒体检测', callback_data=f'streamrun:{sid}')],
        [InlineKeyboardButton('↩️ 返回操作面板', callback_data=f'srv:{sid}')],
    ])


def nq_menu_text(s, mask, ip_mode, ipv6_status=IPV6_UNCHECKED):
    if not ipv6_status[0]:
        ip_mode = '4'
    return (
        f'📊 选择要在 <b>{safe(s.get("name"))}</b> 跑的 NodeQuality 项目：\n\n'
        f'当前项目：<b>{safe(nq_selected_text(mask))}</b>\n'
        f'IP 协议：<b>{safe(nq_ip_mode_text(ip_mode))}</b>\n\n'
        '点击项目进行选择/取消；全选就是完整 NodeQuality。\n'
        f'{safe(ipv6_status[1])}'
    )

def menu_text():
    d = load_inventory()
    servers = d.get('servers', [])
    return (
        f'<b>GUKO</b> <code>v{safe(GUKO_VERSION)}</code>\n'
        f'服务器 <b>{len(servers)}</b> 台\n\n'
        '👇 点服务器打开操作面板。'
    )


def server_detail_text(s):
    name = safe(s.get('name'))
    title = f"{country_flag(s.get('country'))} <b>{name}</b>"
    cfg = ssh_config(s)
    lines = [
        title,
        f"<code>{safe(cfg.get('host'))}</code> · SSH <code>{safe(cfg.get('port'))}</code> · <code>{safe(cfg.get('user'))}</code>",
    ]
    ipv6 = s.get('ipv6')
    if ipv6 and str(ipv6).strip() not in ('-', 'None'):
        lines.append(f"IPv6 <code>{safe(ipv6)}</code>")
    return '\n'.join(lines)


def ssh_env_for(s):
    cfg = ssh_config(s)
    if cfg.get('auth') == 'password' and cfg.get('password'):
        env = os.environ.copy()
        env['SSHPASS'] = str(cfg['password'])
        return env
    return None


async def run_cmd(args, timeout=60, env=None):
    return await run_subprocess(args, timeout=timeout, env=env)


def ssh_args(s, remote, *, tty=False):
    prepare_known_hosts()
    return build_ssh_args(s, remote, tty=tty, inv=load_inventory())


async def test_server_login(s, timeout=15):
    try:
        code, out = await run_cmd(ssh_args(s, 'printf "ok:"; hostname', tty=False), timeout=timeout, env=ssh_env_for(s))
        return code == 0, strip_ansi(out).strip()
    except FileNotFoundError as e:
        return False, f'缺少依赖：{e}'
    except Exception as e:
        return False, str(e)


def server_specs_remote_script():
    return r'''
set -eu
cores=$(nproc 2>/dev/null || true)
mem_bytes=$(awk '/MemTotal:/ {print $2 * 1024; exit}' /proc/meminfo 2>/dev/null || true)
disk_bytes=''
if command -v lsblk >/dev/null 2>&1; then
  disk_bytes=$(lsblk -bdn -o SIZE,TYPE 2>/dev/null | awk '$2 == "disk" {sum += $1} END {if (sum > 0) printf "%.0f", sum}')
fi
[ -n "$disk_bytes" ] || disk_bytes=$(df -B1 / 2>/dev/null | awk 'NR==2 {printf "%.0f", $2}')
printf 'CPU=%s\nMEM_BYTES=%s\nDISK_BYTES=%s\n' "$cores" "$mem_bytes" "$disk_bytes"
'''


def fmt_capacity_2(value):
    try:
        n = float(value)
    except Exception:
        return ''
    if n <= 0:
        return ''
    gb = n / 1000 / 1000 / 1000
    if gb < 1:
        return f'{n / 1000 / 1000:.2f}MB'
    return f'{gb:.2f}GB'


def format_server_specs(specs):
    if not isinstance(specs, dict):
        return ''
    parts = []
    cores = specs.get('cpu_cores')
    if cores not in (None, ''):
        try:
            cores_text = str(int(float(cores)))
        except Exception:
            cores_text = str(cores)
        parts.append(f'🧠 {safe(cores_text)} Cores')
    mem = fmt_capacity_2(specs.get('mem_bytes'))
    if mem:
        parts.append(f'💾 {safe(mem)} 内存')
    disk = fmt_capacity_2(specs.get('disk_bytes'))
    if disk:
        parts.append(f'🗄️ {safe(disk)} 硬盘')
    return ' · '.join(parts)


def cache_server_specs(s, specs, *, expected_endpoint=None):
    if not isinstance(specs, dict) or not specs:
        return None
    payload = dict(specs)
    payload['cached_at'] = iso_now()
    endpoint = expected_endpoint or ssh_endpoint(s)
    payload['endpoint'] = list(endpoint)
    return update_server_by_id(server_id(s), {'specs': payload}, expected_endpoint=endpoint,
                               expected_generation=s.get('endpoint_generation', 0))


async def read_server_specs(s, timeout=8):
    try:
        endpoint = ssh_endpoint(s)
        code, out = await run_cmd(ssh_args(s, server_specs_remote_script(), tty=False), timeout=timeout, env=ssh_env_for(s))
        if code != 0:
            return None
        vals = {}
        for raw in strip_ansi(out).splitlines():
            if '=' in raw:
                k, v = raw.split('=', 1)
                vals[k.strip()] = v.strip()
        specs = {
            'cpu_cores': vals.get('CPU') or '',
            'mem_bytes': vals.get('MEM_BYTES') or '',
            'disk_bytes': vals.get('DISK_BYTES') or '',
        }
        if not any(specs.values()):
            return None
        if cache_server_specs(s, specs, expected_endpoint=endpoint) is None:
            return None
        return specs
    except Exception:
        return None


async def server_detail_text_with_specs(s):
    text = server_detail_text(s)
    specs_text = format_server_specs(s.get('specs'))
    if not specs_text:
        specs = await read_server_specs(s)
        specs_text = format_server_specs(specs)
    if specs_text:
        text += '\n' + specs_text
    return text


def _validate_credential(value):
    if not isinstance(value, str) or not value.strip() or any(c in value for c in '\0\r\n'):
        raise ValueError('SSH 认证字段为空或格式不正确')


def build_server_item(name, host, user, port, auth_kind=None, password=None, key=None):
    ssh = {}
    if user is not None:
        ssh['user'] = ssh_user(user)
    if port is not None:
        ssh['port'] = ssh_port(port)
    if auth_kind in ('password', 'key'):
        value = password if auth_kind == 'password' else key
        _validate_credential(value)
        ssh.update({'auth': auth_kind, auth_kind: value})
    elif auth_kind not in (None, 'default', 'skip'):
        raise ValueError('SSH 认证方式无效')
    return {
        'name': _validated_name(name), 'host': ssh_host(host),
        'role': 'manual', 'source': 'local-manual', 'ssh': ssh,
    }


def parse_bulk_lines(text, *, same_port=None, auth_mode='skip', shared_auth=None):
    items, errors = [], []
    for lineno, raw in enumerate((text or '').splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        try:
            parts = shlex.split(line)
            if len(parts) < 2:
                raise ValueError('字段太少')
            name, address, *fields = parts
            host, port = parse_host_port(address)
            if same_port is not None:
                if port is not None:
                    raise ValueError('统一端口时请勿另填端口')
                port = ssh_port(same_port)
            if fields and fields[0].isdigit():
                if port is not None:
                    raise ValueError('端口重复，统一端口时请勿另填端口')
                port = ssh_port(fields.pop(0))
            user = None
            if fields and not fields[0].startswith(('key:', 'password:')):
                user = ssh_user(fields.pop(0))
            kind, credential = auth_mode, shared_auth
            if auth_mode == 'per':
                if len(fields) != 1 or not fields[0].startswith(('key:', 'password:')):
                    raise ValueError('请提供唯一的 key: 或 password: 字段')
                kind, credential = fields.pop().split(':', 1)
            if fields:
                raise ValueError('存在多余字段')
            item = build_server_item(name, host, user, port, kind,
                                     password=credential if kind == 'password' else None,
                                     key=credential if kind == 'key' else None)
            items.append(item)
        except ValueError as exc:
            errors.append(f'第 {lineno} 行：{exc}')
    return items, errors


def save_private_key(chat_id, content, filename='id_key'):
    text = content.decode() if isinstance(content, bytes) else str(content or '')
    text = text.strip()
    if len(text) > 128 * 1024 or not re.fullmatch(
        r'-----BEGIN ((?:[A-Z0-9]+ )*PRIVATE KEY)-----\r?\n.+?\r?\n-----END \1-----', text, re.S
    ):
        raise ValueError('私钥需要完整且匹配的 BEGIN/END 标记。')
    KEYS_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    safe_name = safe_target(filename).replace('.', '_')[:40] or 'id_key'
    # Exclusive creation at 0600: two uploads in the same second must never
    # overwrite a key that a different server or conversation already uses.
    fd, path = tempfile.mkstemp(prefix=f'{chat_id}-{safe_name}-', suffix='.pem', dir=KEYS_DIR)
    try:
        with os.fdopen(fd, 'w') as f:
            f.write(text + '\n')
    except Exception:
        Path(path).unlink(missing_ok=True)
        raise
    return path


def edit_markup(s, sess=None):
    sid = server_id(s)
    return _step_markup(sess, [
        [('改名称', f'editfield:{sid}:name'), ('改主机/IP', f'editfield:{sid}:host')],
        [('改端口', f'editfield:{sid}:port'), ('改用户', f'editfield:{sid}:user')],
        [('改密钥路径', f'editfield:{sid}:key'), ('改密码', f'editfield:{sid}:password')],
        [('改为默认密钥', f'editdefault:{sid}')],
        _BACK,
    ])


def _session_key(update):
    chat = getattr(update, 'effective_chat', None)
    user = getattr(update, 'effective_user', None)
    return (chat.id, user.id) if chat and user else None


def _discard_upload(sess):
    # Only files exclusively created for this uncommitted session are eligible.
    path = sess.pop('pending_key', None)
    if path:
        Path(path).unlink(missing_ok=True)


def _expire_session(key, token):
    sess = ADD_SESSIONS.get(key)
    if sess and sess['token'] == token:
        ADD_SESSIONS.pop(key)
        sess['timer'].cancel()
        _discard_upload(sess)


def clear_add_session(update):
    key = _session_key(update)
    sess = ADD_SESSIONS.get(key)
    if sess:
        _expire_session(key, sess['token'])


def _active_session(update):
    key = _session_key(update)
    sess = ADD_SESSIONS.get(key)
    if not sess:
        return None
    if (time.monotonic() >= sess['expires'] or not allowed(update)
            or (sess['step'] != 'nexttrace' and not is_admin(update))):
        clear_add_session(update)
        return None
    return sess


def add_session(update, step, previous=None, **data):
    key = _session_key(update)
    if not key or not allowed(update) or (step != 'nexttrace' and not is_admin(update)):
        raise ValueError('无权开始操作。')
    if previous is None:
        clear_add_session(update)
        sess = {'expires': time.monotonic() + SESSION_TTL}
    else:
        if _active_session(update) is not previous:
            raise ValueError('操作已失效。')
        previous['timer'].cancel()
        sess = dict(previous)
    # A new object and nonce on every transition also invalidate in-flight
    # downloads and prompts from earlier steps in the very same workflow.
    token = secrets.token_urlsafe(6)
    timer = asyncio.get_running_loop().call_later(sess['expires'] - time.monotonic(), _expire_session, key, token)
    sess.update(data, step=step, token=token, timer=timer, actions=set(), prompt_id=None)
    ADD_SESSIONS[key] = sess
    return sess


async def _prompt(update, sess, text, markup=None):
    if markup is None:
        markup = _step_markup(sess, [_CANCEL])
    q = update.callback_query
    send = q.edit_message_text if q else update.effective_message.reply_text
    try:
        message = await send(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    except Exception:
        _expire_session(_session_key(update), sess['token'])
        raise
    sess['prompt_id'] = getattr(message, 'message_id', None)


def _input_session(update):
    sess = _active_session(update)
    if not sess:
        return None
    prompt_id = sess.get('prompt_id')
    if isinstance(prompt_id, int):
        reply = getattr(update.message, 'reply_to_message', None)
        if ((reply and reply.message_id != prompt_id)
                or getattr(update.message, 'message_id', prompt_id + 1) <= prompt_id):
            return None
    return sess


async def session_button(update, data, chat_id):
    # Main menu entries start a new flow. In-flow selectors, including cancel
    # and back, require the exact action and nonce issued for the active step.
    if data in ('add:start', 'add:bulk') or not data.startswith((
        'add:', 'addauth:', 'bulkport:', 'bulkauth:', 'editfield:', 'editdefault:', 'ntrun:'
    )):
        clear_add_session(update)
        return data, None
    sess = _active_session(update)
    action, _, token = data.rpartition(':')
    if (not sess or _session_key(update)[0] != chat_id or token != sess['token']
            or action not in sess['actions']):
        # Don't edit away a newer prompt, or one belonging to another admin.
        await update.effective_message.reply_text('按钮已失效或不属于你的当前操作，请重新打开面板。')
        return None, None
    if action == 'add:back':
        if sess.get('sid') and not _same_target(sess):
            await _changed(update)
            return None, None
        clear_add_session(update)
        return ('srv:' + sess['sid'] if sess.get('sid') else 'act:list'), None
    return action, sess


def _defaults_snapshot(inv=None):
    defaults = inventory_defaults(inv if inv is not None else load_inventory())
    return hashlib.sha256(json.dumps(defaults, sort_keys=True).encode()).digest()


def _endpoint(s, inv=None):
    cfg = resolve_ssh(s, inv if inv is not None else load_inventory())
    # Include inherited parameters and the effective authentication choice,
    # without retaining a second copy of any password in the session.
    auth = [cfg.get(k) for k in ('auth', 'key', 'password')]
    return (s.get('host'), cfg['host'], cfg['port'], cfg['user'],
            hashlib.sha256(json.dumps(auth).encode()).digest())


def _endpoint_text(endpoint):
    _, host, port, user, _ = endpoint
    return f'{user}@{host}:{port}'


def _same_target(sess):
    try:
        s = find_server_by_id(sess['sid'])
        if s and _endpoint(s) == sess['endpoint']:
            return s
    except (TypeError, ValueError):
        pass  # A now-invalid inventory/endpoint cannot authorize delayed input.
    return None


async def _changed(update):
    clear_add_session(update)
    await update.effective_message.reply_text('服务器或 SSH 配置已变化，当前操作已取消，请重新选择。')


def _probe_target(saved, endpoint):
    return _same_target({'sid': server_id(saved), 'endpoint': endpoint})


async def _commit_add(update, sess, items, endpoints, *, bulk):
    reply = update.effective_message.reply_text
    if not allowed(update) or not is_admin(update) or time.monotonic() >= sess['expires']:
        _discard_upload(sess)
        await reply('操作已过期或无权限，未提交。')
        return
    if sess['defaults'] != _defaults_snapshot():
        _discard_upload(sess)
        await reply('默认 SSH 配置已变化，请重新添加。')
        return
    try:
        if bulk:
            saved = await asyncio.to_thread(upsert_servers, items)
        else:
            server, _action = await asyncio.to_thread(upsert_server, items[0])
            saved = [server]
    except ValueError as exc:
        _discard_upload(sess)
        await reply('未新增任何服务器。请解决冲突或从服务器面板编辑已有记录。\n' + str(exc)[:1200],
                    reply_markup=main_menu_markup())
        return
    except OSError:
        # An I/O failure may have happened after the write. Never unlink a key
        # that might already be referenced or invite an unconditional retry.
        await reply('无法确认写入结果，请检查清单后再继续。')
        return

    sem = asyncio.Semaphore(3)

    async def initialize(server, endpoint):
        async with sem:
            note = ''
            if not bulk and sess['auth_kind'] in ('key', 'password', 'default'):
                if not _probe_target(server, endpoint):
                    return '目标已变化，未连接。'
                ok, output = await test_server_login(server)
                note = ('✅ 登录成功：' if ok else '⚠️ 登录测试失败：') + output[-500:] + '\n'
            if not _probe_target(server, endpoint):
                return note + '目标已变化，未探测 IPv6。'
            _, reason = await detect_server_ipv6(server)
            return note + reason

    results = await asyncio.gather(*(initialize(s, ep) for s, ep in zip(saved, endpoints)))
    lines = [f'✅ 已导入 {len(saved)} 台服务器。' if bulk else '✅ 服务器已添加。']
    if bulk or sess['auth_kind'] is None:
        lines.append('未单独测试登录；IPv6 探测使用 SSH。')
    for server, endpoint, result in zip(saved[:8], endpoints, results):
        lines.append(f'- {server.get("name")}  {_endpoint_text(endpoint)}\n  {result}')
    await reply('\n'.join(lines)[:3600], reply_markup=main_menu_markup())


async def _submit_add(update, context, sess, items, *, bulk):
    if _active_session(update) is not sess or not is_admin(update):
        return
    inv = load_inventory()
    endpoints = [_endpoint(item, inv) for item in items]
    if (sess['defaults'] != _defaults_snapshot(inv)
            or any(not item.get('name') or not ep[1] or not ep[3] or not 1 <= ep[2] <= 65535
                   for item, ep in zip(items, endpoints))):
        await _changed(update)
        return
    # Consume the prompt before handing the submitted write to PTB. Completion
    # must never clear a newer add/edit/trace started during enrichment or SSH.
    ADD_SESSIONS.pop(_session_key(update))
    sess['timer'].cancel()
    context.application.create_task(_commit_add(update, sess, items, endpoints, bulk=bulk))
    send = update.callback_query.edit_message_text if update.callback_query else update.effective_message.reply_text
    await send('已提交新增请求，后台校验并保存后将通过 SSH 探测 IPv6。可以继续其他操作。')


async def finish_single_add(update: Update, context: ContextTypes.DEFAULT_TYPE, sess: dict):
    if not sess or _active_session(update) is not sess or not is_admin(update):
        return
    kinds = {'single_auth': (None, 'default'), 'single_password': ('password',),
             'single_key_text': ('key',), 'single_key_path': ('key',)}
    kind = sess.get('auth_kind')
    if (kind not in kinds.get(sess['step'], ()) or 'auth_kind' not in sess or 'defaults' not in sess
            or not sess.get('name') or not sess.get('host')
            or (kind == 'key' and not sess.get('key')) or (kind == 'password' and not sess.get('password'))):
        await _changed(update)
        return
    item = await asyncio.to_thread(build_server_item, sess['name'], sess['host'], sess.get('user'),
                                   sess.get('port'), kind, sess.get('password'), sess.get('key'))
    await _submit_add(update, context, sess, [item], bulk=False)


async def finish_bulk_add(update: Update, context: ContextTypes.DEFAULT_TYPE, sess: dict, text: str):
    if not sess or _active_session(update) is not sess or sess['step'] != 'bulk_lines':
        return
    if ('defaults' not in sess or 'same_port' not in sess or sess.get('auth_mode') not in ('skip', 'key', 'password', 'per')
            or (sess['auth_mode'] in ('key', 'password') and not sess.get('shared_auth'))):
        await _changed(update)
        return
    items, errors = await asyncio.to_thread(
        parse_bulk_lines, text, same_port=sess['same_port'], auth_mode=sess['auth_mode'],
        shared_auth=sess.get('shared_auth'),
    )
    if _active_session(update) is not sess:
        return
    if errors or not items:
        await update.effective_message.reply_text(
            '整批未导入，请修正后重新发送完整列表。\n' + ('\n'.join(errors[:8])[:1500] or '没有可导入的服务器。')
        )
        return
    await _submit_add(update, context, sess, items, bulk=True)


def job_id(kind, s):
    return 'g2-' + uuid.uuid4().hex

KIND_NAME = {
    'ipq': 'IP质量', 'nq': 'NodeQuality', 'tcpq': 'TCPQuality', 'gb5': 'GB5', 'stream': '流媒体检测',
    'nexttrace': 'NextTrace', 'bgp': 'BGP图', 'ippure': 'IPPure图',
    'ss': 'SS', 'anytls': 'AnyTLS', 'snell': 'Snell',
    'vless': 'VLESS（历史）',  # Passive archive label only, NEVER a runnable tool.
}
STATUS_ICON = {'running': '🟢', 'done': '✅', 'failed': '🔴', 'inconclusive': '🟡', 'cancelled': '⏹', 'unknown': '❔'}
INTERRUPTED_MESSAGE = '任务因 GUKO 重启或进程中断，未完成'


def iso_now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def kind_result_dir(s, kind):
    sid, kind = str(server_id(s)), str(kind)
    if any(x in ('', '.', '..') or '/' in x or '\\' in x or '\x00' in x for x in (sid, kind)):
        raise ValueError('结果目录标识无效')
    root = RESULTS_DIR / sid / kind
    if root.parent.is_symlink() or root.is_symlink():
        raise ValueError('拒绝使用符号链接结果目录')
    return root


def _usable_image(p):
    try:
        return (p.suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp'} and not p.is_symlink()
                and p.is_file() and p.stat().st_size > 0)
    except (OSError, ValueError):
        return False


def latest_result_files(s, kind):
    # Only old top-level images. New job subdirectories aren't a commit record.
    root = kind_result_dir(s, kind)
    if not root.is_dir():
        return []
    return sorted((p for p in root.iterdir() if _usable_image(p)), key=lambda p: p.stat().st_mtime, reverse=True)


def legacy_media_files(s, kind):
    host = str(s.get('host') or '').strip()
    files = []
    if kind == 'bgp' and host and _legacy_owner(s, host):
        for base in ('guko-bgp', 'vpspilot-bgp'):
            files.extend(p for p in (MEDIA_DIR / base).glob('*/latest-*.png')
                         if p.name == f'latest-{host}.png' and _usable_image(p))
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def all_result_files(s, kind):
    return latest_result_files(s, kind) or legacy_media_files(s, kind)


def clear_result_files(s, kind):
    # Compatibility entry point. Deletion before history commit is never safe.
    return None


def persist_result_file(s, kind, src, suffix=None, clear=True, *, jid=None):
    """Archive under this job; None means nothing was archived. Never deletes."""
    if not src:
        return None
    src = Path(src)
    jid = jid or _TASK_JID.get()
    try:
        if not src.is_file() or src.stat().st_size <= 0:
            return None
        return job_storage.save_media(kind_result_dir(s, kind), src, suffix or src.suffix or '.bin', jid)
    except (OSError, ValueError) as exc:
        print('结果文件归档失败', type(exc).__name__, flush=True)
        if jid in JOBS:
            JOBS[jid]['artifact_error'] = JOBS[jid].get('artifact_error') or '结果文件归档失败'
        return None


def latest_media_path(item):
    return next((Path(x) for x in item.get('media_paths') or [] if _usable_image(Path(x))), None)


def _active_path():
    return _job_state_dir() / 'active.json'


def initialize_history():
    global _READY_HISTORY
    with _HISTORY_LOCK:
        state = _job_state_dir()
        if state.is_symlink() or _active_path().absolute() == HISTORY_JSON.absolute():
            raise ValueError('请使用独立的普通任务状态目录')
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
        job_storage.settle_journal(HISTORY_JSON, _history_journal())
        for parent in (HISTORY_JSON.parent, state):
            if not parent.stat().st_mode & 0o222:
                raise PermissionError(f'{parent}: 不可写')
            with tempfile.TemporaryFile(dir=parent):
                pass
        job_storage.read_records(HISTORY_JSON, initialize=True)
        job_storage.read_records(_active_path(), active=True, initialize=True)
        _READY_HISTORY = HISTORY_JSON


def load_history():
    with _HISTORY_LOCK:
        job_storage.settle_journal(HISTORY_JSON, _history_journal())
        return job_storage.read_records(HISTORY_JSON, required=_READY_HISTORY == HISTORY_JSON)


def save_history(items):
    with _HISTORY_LOCK:
        load_history()  # Never repair a damaged or vanished live file by replacing it.
        job_storage.validate_records(items)
        _atomic_write_json(HISTORY_JSON, items, 0o600)
        if load_history() != json.loads(json.dumps(items, allow_nan=False)):
            raise OSError('历史写入校验失败')


def load_active_jobs():
    with _HISTORY_LOCK:
        return job_storage.read_records(_active_path(), active=True, required=_READY_HISTORY == HISTORY_JSON)


def _save_active(rows):
    job_storage.validate_records(rows, active=True)
    _atomic_write_json(_active_path(), rows)


def _duration(job):
    if job.get('duration_sec') is not None:
        return
    try:
        st = datetime.fromisoformat(str(job.get('started_at') or job.get('created_at')))
        en = datetime.fromisoformat(str(job['completed_at']))
        job['duration_sec'] = max(0, int((en - st).total_seconds()))
    except (ValueError, TypeError):
        pass


def reconcile_interrupted_history():
    """Terminal history wins if the process died before active-index removal."""
    with _HISTORY_LOCK:
        items = load_history()
        active = load_active_jobs()
        recorded = {item.get('job_id') for item in items}
        items.extend(dict(item, log_tail=INTERRUPTED_MESSAGE + '；远端状态待核，未自动重试。')
                     for item in active if item['job_id'] not in recorded)
        changed = 0
        now = iso_now()
        for item in items:
            if item.get('status') != 'running':
                continue
            item['status'] = 'failed'
            item['completed_at'] = item.get('completed_at') or now
            item['delivery_error'] = item.get('delivery_error') or INTERRUPTED_MESSAGE
            if not (item.get('log_tail') or '').strip():
                item['log_tail'] = INTERRUPTED_MESSAGE
            _duration(item)
            changed += 1
        if changed:
            save_history(items)
        if active:
            _save_active([])
        return changed


def register_inventory_backup(path):
    """Called by the inventory writer only for a newly created exclusive backup."""
    if RETENTION_DAYS['backup'] > 0:
        try:
            job_storage.enroll(_job_state_dir(), 'backup', [Path(path)])
        except (OSError, ValueError):
            print('新备份未登记保留策略，默认保留', flush=True)


def check_storage():
    global _LAST_STORAGE_CHECK, _STORAGE_MESSAGE
    _LAST_STORAGE_CHECK = time.monotonic()
    try:
        size, count, backups, free = job_storage.storage_usage(RESULTS_DIR, SERVERS_JSON, HISTORY_JSON)
        warn = STORAGE_WARN_MIB > 0 and (size >= STORAGE_WARN_MIB * 2**20 or free < 100 * 2**20)
        _STORAGE_MESSAGE = ('⚠️ 容量预警 ' if warn else '') + (
            f'历史、结果区（{count} 文件）及 {backups} 份备份共 {size/2**20:.1f} MiB；结果卷可用 {free/2**20:.1f} MiB')
        print(_STORAGE_MESSAGE, flush=True)
        if any(value > 0 for value in RETENTION_DAYS.values()):
            with _INVENTORY_LOCK, _HISTORY_LOCK:
                if not RUNNING and not load_active_jobs() and _READY_HISTORY == HISTORY_JSON:
                    job_storage.cleanup(_job_state_dir(), RESULTS_DIR, SERVERS_JSON, load_history(), RETENTION_DAYS)
    except Exception as exc:
        _STORAGE_MESSAGE = '⚠️ 容量统计或清理中止，请检查存储。'
        print(_STORAGE_MESSAGE, type(exc).__name__, flush=True)


def _retained_rows(rows):
    # Never prune pre-upgrade records. For non-stream keep the latest attempt
    # plus the last good result/image if the new attempt has no replacement.
    active = {x['job_id'] for x in load_active_jobs()}
    kept, latest, good, images = [], set(), set(), set()
    count = 0
    for row in reversed(rows):
        jid = row.get('job_id')
        if not row.get('job_store_v2') or not re.fullmatch(r'g2-[a-f0-9]{32}', jid or ''):
            kept.append(row)
            continue
        key = (str(row.get('server_id')), row.get('kind'))
        complete = row.get('status') in ('done', 'inconclusive') and not row.get('artifact_error')
        image = (complete and row.get('media_paths') and not row.get('render_error') and not row.get('extraction_error')
                 and all(_usable_image(Path(p)) for p in row['media_paths']))
        fallback = key in latest and ((complete and key not in good) or (image and key not in images))
        newest = key not in latest and (count < HISTORY_LIMIT or not key[0].startswith('ip-query:'))
        if jid in active or fallback or newest or (key[1] == 'stream' and count < HISTORY_LIMIT):
            kept.append(row)
            latest.add(key)
            count += 1
            if complete:
                good.add(key)
            if image:
                images.add(key)
    return kept[::-1]


def history_append(jid, job):
    urls = history_urls(job.get('log') or '')
    if job.get('kind') == 'tcpq':
        report = validated_tcpquality_url(job.get('report_url'))
        urls = [report] if report else []
    item = {
        'job_id': jid,
        'server': job.get('server'),
        'server_id': job.get('server_id'),
        'kind': job.get('kind'),
        'status': job.get('status'),
        'target': job.get('target'),
        'selected': job.get('selected'),
        'ip_mode': job.get('ip_mode'),
        'region': job.get('region'),
        'report_url': job.get('report_url'),
        'delivery_error': job.get('delivery_error'),
        'tool_source': job.get('tool_source'),
        'started_at': job.get('started_at'),
        'completed_at': job.get('completed_at'),
        'duration_sec': job.get('duration_sec'),
        'urls': urls,
        'media_paths': [str(p) for p in (job.get('media_paths') or [job.get('media_path')]) if p],
        'log_tail': trim_log(strip_ansi(job.get('log') or job.get('log_tail') or ''), 3500),
    }
    for field in ('raw_path', 'artifact_error', 'render_error', 'extraction_error', 'exit_code', 'cleanup_error', 'execution_status',
                  'verification_status', 'archive_status', 'delivery_status', 'notice_error', 'job_store_v2'):
        if field in job:
            item[field] = job[field]
    if job.get('kind') == 'stream':
        item.update({key: job.get(key) for key in
                     ('exit_code', 'proto', 'render_error', 'artifact_error', 'raw_path', 'json_path', 'report_format', 'unknown_count', 'extra_family', 'selection', 'cleanup_error')})
        if isinstance(job.get('supplement'), dict):
            item['supplement'] = dict(job['supplement'])
            item['rrc_status'] = job.get('rrc_status', job.get('status'))
    if job.get('kind') in kat_proxy.KINDS:
        item['proxy_report_path'] = job.get('proxy_report_path')
        item['proxy_snapshot'] = job.get('proxy_snapshot')
    # One odd diagnostic value must not cost the whole terminal record.
    for field, value in item.items():
        if value is not None and field.endswith(('_error', '_path')):
            item[field] = str(value)
        if isinstance(item[field], str):
            item[field] = item[field].encode('utf-8', 'replace').decode()
    with _HISTORY_LOCK:
        hist = load_history()
        if any(x.get('job_id') == jid for x in hist):
            raise ValueError('任务 ID 已归档，拒绝覆盖')
        save_history(_retained_rows(hist + [item]))


def create_job(s, kind, status='running', **extra):
    jid = job_id(kind, s)
    if jid in JOBS:
        raise ValueError('重复任务 ID')
    now = iso_now()
    JOBS[jid] = {
        **extra, 'status': status, 'server': s.get('name'), 'server_id': str(server_id(s)),
        'kind': kind, 'created_at': now, 'job_store_v2': True,
    }
    if status == 'running':
        JOBS[jid]['started_at'] = now
    return jid


def start_job(s, kind, **extra):
    key = (server_id(s), kind)
    with _HISTORY_LOCK:
        if key in RUNNING:
            _START_NOTICE.set((None, '这个任务已经在运行中'))
            return None, key
        if len(RUNNING) >= MAX_RUNNING_JOBS:
            _START_NOTICE.set((None, '后台任务已满，请稍后再试'))
            return None, key
        jid = None
        RUNNING.add(key)
        try:
            if _READY_HISTORY != HISTORY_JSON:
                initialize_history()
            history = load_history()
            active = load_active_jobs()
            jid = create_job(s, kind, status='running', **extra)
            if any(x.get('job_id') == jid for x in history):
                raise ValueError('任务 ID 已存在')
            job = JOBS[jid]
            job['_key'] = key
            if RETENTION_DAYS['result'] > 0:
                root = kind_result_dir(s, 'stream-unified' if kind == 'stream' else kind)
                private = root / job_storage.job_token(jid)
                direct = root / (jid + '.txt')
                # An existing namespace is never eligible, even on an ID collision.
                for path in (private, direct):
                    try:
                        path.lstat()
                    except FileNotFoundError:
                        continue
                    raise ValueError('任务存档目录已存在')
            # Runner arguments can include credentials and confirmation tickets.
            # Persist only the minimal recovery record, never the invocation.
            active.append({'job_id': jid, **{k: job[k] for k in (
                'server_id', 'server', 'kind', 'status', 'started_at', 'created_at', 'job_store_v2')}})
            _save_active(active)
        except BaseException:
            RUNNING.discard(key)
            if jid:
                JOBS.pop(jid, None)
            raise
        return jid, key


def _summarize_job(jid, job):
    # Completed jobs must not keep raw runner payloads, snapshots or the task
    # object graph alive. Direct runner callers also get a bounded tail.
    summary = {k: job[k] for k in (
        'server', 'server_id', 'kind', 'status', 'created_at', 'started_at', 'completed_at',
        'duration_sec', 'exit_code', 'media_paths', 'media_path', 'raw_path', 'json_path',
        'report_url', 'artifact_error', 'delivery_error', 'render_error', 'notice_error',
        'proxy_report_path', 'extraction_error', 'cleanup_error', 'history_error',
        'selected', 'target', 'ip_mode', 'region',
    ) if k in job}
    if not job.get('_key'):
        if 'tool_source' in job:
            summary['tool_source'] = job['tool_source']
        if isinstance(job.get('log'), str):
            summary['log'] = job['log'][-16384:]
        if isinstance(job.get('selection'), dict) and len(str(job['selection'])) <= 8192:
            summary['selection'] = job['selection']
    for key, value in summary.items():
        if isinstance(value, str) and key != 'log':
            summary[key] = value[:1024]
    if 'media_paths' in summary:
        summary['media_paths'] = (summary['media_paths'] or [])[:16]
    JOBS[jid] = dict(summary, _finished=True)
    completed = [i for i, j in JOBS.items() if j.get('_finished')]
    for old in completed[:-JOB_SUMMARY_LIMIT]:
        JOBS.pop(old, None)


def finish_job(jid, key=None):
    with _HISTORY_LOCK:
        job = JOBS.get(jid)
        if job is None or job.get('_finished'):
            return
        key = job.get('_key') or key
        try:
            if job.get('status') in (None, '', 'running'):
                try:
                    task = asyncio.current_task()
                except RuntimeError:
                    task = None
                cancelled = task and getattr(task, 'cancelling', lambda: False)()
                job['status'] = 'cancelled' if cancelled else 'failed'
                job['delivery_error'] = job.get('delivery_error') or INTERRUPTED_MESSAGE
                if not (job.get('log') or '').strip():
                    job['log'] = INTERRUPTED_MESSAGE
            job['completed_at'] = iso_now()
            _duration(job)
            history_append(jid, job)
            if job.get('_key'):
                records = load_active_jobs()
                _save_active([x for x in records if x['job_id'] != jid])
        except Exception as exc:
            # Preserve the execution status and the durable recovery evidence.
            job['history_error'] = '历史未确认写入或活动登记未清除，请检查存储'
            job['artifact_error'] = job.get('artifact_error') or job['history_error']
            print(job['history_error'], type(exc).__name__, flush=True)
        else:
            if RETENTION_DAYS['result'] > 0 and job.get('_key'):
                try:
                    kind = 'stream-unified' if job['kind'] == 'stream' else job['kind']
                    root = kind_result_dir({'id': job['server_id']}, kind)
                    job_storage.enroll(_job_state_dir(), 'result', job_storage.job_files(root, jid), jid=jid)
                except (OSError, ValueError):
                    print('新结果未登记保留策略，默认保留', flush=True)
        finally:
            if key is not None:
                RUNNING.discard(key)
            _summarize_job(jid, job)


def _record_notice_error(jid):
    message = '任务开始提示发送失败'
    print(message, flush=True)
    with _HISTORY_LOCK:
        job = JOBS.get(jid)
        if job is not None:
            job['notice_error'] = message
            job['delivery_error'] = job.get('delivery_error') or message
            if not job.get('_finished'):
                return
        # A fast runner may already have committed while the notice awaited I/O.
        try:
            items = load_history()
            for item in items:
                if item.get('job_id') == jid:
                    item['notice_error'] = message
                    item['delivery_error'] = item.get('delivery_error') or message
                    save_history(items)
                    break
        except Exception as exc:
            print('未能记录提示交付状态', type(exc).__name__, flush=True)


def _job_completed(jid, key, task):
    _BACKGROUND_JOBS.pop(jid, None)
    cancelled = task.cancelled()
    if not cancelled:
        exc = task.exception()
        if exc:
            print('后台任务异常退出', type(exc).__name__, flush=True)
    job = JOBS.get(jid)
    if job is not None and not job.get('_finished'):
        # Also handles cancellation before the coroutine's first instruction.
        if cancelled and job.get('status') == 'running':
            job['status'] = 'cancelled'
        finish_job(jid, key)
    if not RUNNING and _LAST_STORAGE_CHECK is not None and time.monotonic() - _LAST_STORAGE_CHECK >= 3600:
        asyncio.get_running_loop().run_in_executor(None, check_storage)


def launch_job(s, kind, runner, bot, chat_id, server, *runner_tail, **extra):
    try:
        jid, key = start_job(s, kind, **extra)
    except Exception as exc:
        print('任务登记失败，未启动', type(exc).__name__, flush=True)
        _START_NOTICE.set((None, '任务登记失败，请检查历史存储；未启动'))
        return None
    if not jid:
        return None
    token = _TASK_JID.set(jid)
    coro = None
    try:
        coro = runner(bot, chat_id, server, jid, *runner_tail)
        task = asyncio.create_task(coro)
        _BACKGROUND_JOBS[jid] = task
        task.add_done_callback(lambda done: _job_completed(jid, key, done))
    except BaseException as exc:
        if asyncio.iscoroutine(coro):
            coro.close()
        JOBS[jid].update(status='failed', log='后台调度失败，任务未启动')
        finish_job(jid, key)
        if not isinstance(exc, Exception):
            raise
        _START_NOTICE.set((None, '任务调度失败，未启动'))
        return None
    finally:
        _TASK_JID.reset(token)
    _START_NOTICE.set((jid, None))
    return jid


def _legacy_owner(s, value):
    """No alias, substring or JID matching. Missing identity is not a wildcard."""
    if not value or value not in (s.get('name'), s.get('host')) or not SERVERS_JSON.is_file():
        return False
    matches = [row for row in load_inventory().get('servers', [])
               if value in (row.get('name'), row.get('host'), str(server_id(row)))]
    return len(matches) == 1 and str(server_id(matches[0])) == str(server_id(s))


def server_history(s, limit=20):
    sid = str(server_id(s))
    if not sid:
        return []
    rows = load_history()
    owners = {}
    out = []
    for item in rows:
        owner = item.get('server_id')
        if owner not in (None, ''):
            if str(owner) != sid:
                continue
        else:
            name = item.get('server')
            if not isinstance(name, str) or not name:
                continue
            if name not in owners:
                # Refuse ambiguous legacy rows even if a namesake was deleted.
                owners[name] = _legacy_owner(s, name) and not any(
                    x.get('server') == name and x.get('server_id') not in (None, '') and str(x['server_id']) != sid
                    for x in rows)
            if not owners[name]:
                continue
        out.append(item)
    seen = {x.get('kind') for x in out}
    root = kind_result_dir(s, 'bgp').parent
    scan = {'bgp'}
    if root.is_dir():
        scan.update(p.name for p in root.iterdir() if p.name in KIND_NAME and p.is_dir() and not p.is_symlink())
    for kind in sorted(scan - seen):
        files = all_result_files(s, kind)
        if files:
            out.append({
                'job_id': f'file-{sid}-{kind}', 'server': s.get('name'), 'server_id': sid,
                'kind': kind, 'status': 'unknown',
                'completed_at': datetime.fromtimestamp(files[0].stat().st_mtime).astimezone().isoformat(timespec='seconds'),
                'media_paths': [str(p) for p in files], 'log_tail': '仅发现旧图片，状态未知，无任务完成凭据。',
            })
    return out[-limit:] if limit else out


def history_item_for(s, kind, jid=None):
    items = [x for x in reversed(server_history(s, None)) if x.get('kind') == kind]
    if jid is None:
        return items[0] if items else None
    matches = [x for x in items if x.get('job_id') == jid]
    return matches[0] if len(matches) == 1 else None


def _history_token(item):
    # A page offset is not an identity. A compact, server-scoped digest fits
    # Telegram's 64-byte callback limit even for long pre-upgrade job IDs.
    identity = [item.get('server_id'), item.get('kind'), item.get('job_id') or item]
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:20]


def _history_by_token(s, token):
    matches = [item for item in server_history(s, None) if _history_token(item) == token]
    return matches[0] if len(matches) == 1 else None


def _short(value, length=80):
    value = str(value if value is not None else '-')
    return value if len(value) <= length else value[:length - 1] + '…'


def _html_lines(lines):
    # Truncate only at complete HTML boundaries. Budget UTF-16 conservatively,
    # counting markup/entities too; never split an escape or closing tag.
    output, left, skipped = [], 3900, False
    for line in lines:
        size = len(line.encode('utf-16-le')) // 2 + 1
        if size > left:
            skipped = True
            continue
        output.append(line)
        left -= size
    if skipped:
        output.append('… 摘要已省略部分内容。')
    return '\n'.join(output)


def _latest_by_kind(items):
    latest = {}
    for item in reversed(items):
        kind = item.get('kind')
        if kind and re.fullmatch(r'[a-zA-Z0-9_-]{1,12}', kind):
            latest.setdefault(kind, item)
    return latest


def history_markup(s, items=None):
    sid = server_id(s)
    latest = _latest_by_kind(server_history(s, None) if items is None else items)
    buttons = []
    for kind, item in latest.items():
        icon = STATUS_ICON.get(item.get('status'), '•')
        buttons.append(InlineKeyboardButton(f'{icon} {KIND_NAME.get(kind, kind)}', callback_data=f'histp:{sid}:{kind}:0'))
    rows = button_rows(buttons, 2)
    rows.append([InlineKeyboardButton('🔄 刷新历史', callback_data=f'hist:{sid}')])
    rows.append([InlineKeyboardButton('↩️ 返回操作面板', callback_data=f'srv:{sid}')])
    return InlineKeyboardMarkup(rows)


def _history_page(s, kind, page):
    sid = server_id(s)
    entries = [x for x in reversed(server_history(s, None)) if x.get('kind') == kind]
    pages = max(1, (len(entries) + 7) // 8)
    page = min(max(0, page), pages - 1)
    lines = [f'📜 {safe(_short(s.get("name")))} · {safe(KIND_NAME.get(kind, kind))} · {page+1}/{pages}',
             '选择任务查看详情并重发已归档的报告，不会重新执行。']
    rows = []
    for i, item in enumerate(entries[page*8:page*8+8], start=page*8+1):
        icon = STATUS_ICON.get(item.get('status'), '•')
        when = _short(item.get('completed_at') or item.get('started_at'), 25)
        job = _short(item.get('job_id') or '旧记录', 72)
        lines.append(f'{i}. {icon} {safe(when)} · {safe(_short(item.get("status"), 24))}\n<code>{safe(job)}</code>')
        rows.append([InlineKeyboardButton(f'{i}. {icon} {when} · {job[-8:]}', callback_data=f'histj:{sid}:{_history_token(item)}')])
    navigation = [InlineKeyboardButton(label, callback_data=f'histp:{sid}:{kind}:{n}')
                  for label, n in [('上一页', page-1), ('下一页', page+1)] if 0 <= n < pages]
    if navigation:
        rows.append(navigation)
    rows.append([InlineKeyboardButton('↩️ 返回历史记录', callback_data=f'hist:{sid}')])
    return _html_lines(lines), InlineKeyboardMarkup(rows)


def history_detail_text(s, kind, jid=None, *, item=None):
    if item is None:
        item = history_item_for(s, kind, jid)
    name = safe(_short(s.get('name')))
    title = safe(_short(KIND_NAME.get(kind, kind)))
    if not item:
        return f'📜 <b>{name}</b> 暂无 {title} 历史。'
    icon = STATUS_ICON.get(item.get('status'), '•')
    lines = [f'{icon} <b>{name} · {title}</b>', f'状态：<b>{safe(_short(item.get("status")))}</b>']
    for label, key in [('任务', 'job_id'), ('时间', 'completed_at'), ('耗时（秒）', 'duration_sec'),
                       ('目标', 'target'), ('选择', 'selected'), ('IP模式', 'ip_mode'), ('地区', 'region')]:
        if item.get(key) is not None:
            lines.append(f'{label}：<code>{safe(_short(item[key], 110))}</code>')
    for label, key in [('归档异常', 'artifact_error'), ('渲染异常', 'render_error'), ('交付异常', 'delivery_error'),
                       ('清理异常', 'cleanup_error')]:
        if item.get(key):
            lines.append(label + '：' + safe(_short(item[key], 120)))
    proof = tool_source_html(item)
    if proof:
        lines.append(proof)
    if kind != 'tcpq':
        lines.extend(safe(url) for url in (item.get('urls') or [])[:8])
    if kind == 'nq' and item.get('status') == 'done':
        lines.append(script_command_html('nq', selected=item.get('selected'), ip_mode=item.get('ip_mode'), source=item.get('tool_source')))
    if latest_media_path(item):
        lines.append('图片：已有存档。' if item.get('status') != 'unknown' else '仅发现旧图片，状态未知，无任务完成凭据。')
    elif item.get('log_tail') and kind != 'tcpq':
        lines.append('<pre>' + safe(_short(item['log_tail'], 600)) + '</pre>')
    if kind == 'stream' and isinstance(item.get('supplement'), dict):
        sub = item['supplement']
        lines.append('补充检测：<b>' + safe(_short(sub.get('status'))) + '</b>')
        if sub.get('unknown_count'):
            lines.append('未知项目：' + safe(sub['unknown_count']))
        if sub.get('error'):
            lines.append('补充错误：' + safe(_short(sub['error'], 300)))
        if sub.get('raw_path') or sub.get('json_path'):
            lines.append('补充原始报告/JSON已独立归档。')
    text = _html_lines(lines)
    return sanitize_geekbench5_output(text) if kind == 'gb5' else text


def history_text(s, items=None):
    latest = _latest_by_kind(server_history(s, None) if items is None else items)
    name = safe(_short(s.get('name')))
    if not latest:
        return f'📜 <b>{name}</b> 暂无测试历史。'
    lines = [f'📜 <b>{name}</b> 各类最新记录', '点击分类查看具体任务。']
    for kind, item in latest.items():
        icon = STATUS_ICON.get(item.get('status'), '•')
        when = item.get('completed_at') or item.get('started_at') or '-'
        lines.append(f'{icon} {safe(KIND_NAME.get(kind, kind))} · {safe(_short(item.get("status"), 24))} · {safe(_short(when, 32))}')
    return _html_lines(lines)


def server_jobs(s):
    sid = str(server_id(s))
    return [(jid, j) for jid, j in JOBS.items() if sid and j.get('server_id') not in (None, '')
            and str(j['server_id']) == sid and not j.get('_finished') and (j.get('_key') or j.get('status') == 'running')]


def compact_job_line(s, jid, j):
    status = j.get('status') or '-'
    icon = STATUS_ICON.get(status, '•')
    kind = KIND_NAME.get(j.get('kind'), j.get('kind') or '-')
    label = '·'.join(str(x) for x in (kind, j.get('selected') or j.get('target') or j.get('region'), j.get('ip_mode')) if x)
    return f'{icon} {safe(_short(label, 100))} - {safe(_short(status, 24))}'


def job_status_text(s):
    jobs = server_jobs(s)
    name = safe(_short(s.get('name')))
    if not jobs:
        return f'📋 <b>{name}</b> 当前没有任务。'
    lines = [f'📋 <b>{name}</b> 当前任务（{len(jobs)}）']
    lines.extend(compact_job_line(s, jid, j) for jid, j in jobs[-10:])
    return _html_lines(lines)


def extract_urls(text):
    text = strip_ansi(text or '')
    urls = re.findall(r'https?://[^\s<>"\'\x00-\x1f\x7f]+', text)
    return [u.rstrip('.,;，。)】]') for u in urls]


def history_urls(text, limit=24):
    urls = []
    seen = set()
    tq = tcpquality_url(text)
    if tq:
        urls.append(tq)
        seen.add(tq)
    nq = nodequality_url(text)
    if nq:
        urls.append(nq)
        seen.add(nq)
    for u in extract_urls(text):
        clean = strip_ansi(u).rstrip('.,;，。)】]')
        m = re.search(r'(https?://nodequality\.com/r/[A-Za-z0-9]{32})', clean)
        if m:
            clean = m.group(1)
        if clean not in seen and (
            'Report.Check.Place/' in clean
            or 'browser.geekbench.com/' in clean
            or 'nodequality.com/r/' in clean
        ):
            urls.append(clean)
            seen.add(clean)
    for u in extract_urls(text):
        clean = strip_ansi(u).rstrip('.,;，。)】]')
        if clean not in seen:
            urls.append(clean)
            seen.add(clean)
        if len(urls) >= limit:
            break
    return urls[:limit]


def first_report_url(text, category=None):
    urls = extract_urls(text)
    reports = [u for u in urls if 'Report.Check.Place' in u]
    if category:
        needle = f'/Report.Check.Place/{category}/'
        needle2 = f'Report.Check.Place/{category}/'
        for u in reports:
            clean = strip_ansi(u).strip()
            if needle in clean or needle2 in clean:
                return clean
        return None
    return strip_ansi(reports[0]).strip() if reports else None



def geekbench_urls(text):
    urls = []
    seen = set()
    for u in extract_urls(text):
        clean = strip_ansi(u).rstrip('.,;，。)】]')
        if re.search(r'browser\.geekbench\.com/v\d+/cpu/\d+', clean) and clean not in seen:
            urls.append(clean)
            seen.add(clean)
    return urls

def validated_tcpquality_url(value):
    clean = strip_ansi(str(value or '')).strip()
    match = re.fullmatch(r'https://tcpquality\.ibsgss\.uk/r/([A-Za-z0-9_-]{10})', clean, re.I)
    if not match:
        return None
    return f'https://tcpquality.ibsgss.uk/r/{match.group(1)}'


def tcpquality_url(text):
    # SGR reset may separate the real token from curl progress digits.
    for candidate in extract_urls(ANSI_RE.sub(' ', text or '')):
        report = validated_tcpquality_url(re.sub('^http:', 'https:', candidate))
        if report:
            return report
    return None


def nodequality_url(text):
    clean = strip_ansi(text or '')
    # NodeQuality output can be immediately followed by curl progress digits
    # (for example the trailing "00" from "100"), so capture only the token.
    m = re.search(r'https?://nodequality\.com/r/([A-Za-z0-9]{32})', clean)
    if m:
        return f'https://nodequality.com/r/{m.group(1)}'
    for u in extract_urls(clean):
        u = strip_ansi(u).rstrip('.,;，。')
        m = re.search(r'(https?://nodequality\.com/r/[A-Za-z0-9]{32})', u)
        if m:
            return m.group(1)
    return None


def all_report_urls(text, category):
    urls = []
    seen = set()
    needle = f'Report.Check.Place/{category}/'
    for u in extract_urls(text):
        clean = strip_ansi(u).strip()
        if needle in clean and clean not in seen:
            urls.append(clean)
            seen.add(clean)
    return urls


def trim_log(text, limit=3200):
    text = (text or '').strip()
    return text[-limit:] if len(text) > limit else text



def run_pty_command_sync(args, timeout=900, send_enter_after=2):
    master, slave = os.openpty()
    try:
        try:
            os.set_blocking(master, False)
        except Exception:
            pass
        proc = subprocess.Popen(args, stdin=slave, stdout=slave, stderr=slave, close_fds=True)
        os.close(slave)
        slave = None
        out = bytearray()
        start = time.monotonic()
        sent_enter = False
        while True:
            now = time.monotonic()
            if not sent_enter and now - start >= send_enter_after:
                try:
                    os.write(master, b'\r')
                except OSError:
                    pass
                sent_enter = True
            if now - start > timeout:
                try:
                    proc.terminate()
                    time.sleep(1)
                    if proc.poll() is None:
                        proc.kill()
                except Exception:
                    pass
                return 124, out.decode(errors='replace') + '\n命令超时'
            r, _, _ = select.select([master], [], [], 0.2)
            if r:
                try:
                    chunk = os.read(master, 8192)
                    if chunk:
                        out.extend(chunk)
                except OSError:
                    pass
            if proc.poll() is not None:
                # drain remaining output
                for _ in range(10):
                    r, _, _ = select.select([master], [], [], 0.05)
                    if not r:
                        break
                    try:
                        chunk = os.read(master, 8192)
                        if chunk:
                            out.extend(chunk)
                    except OSError:
                        break
                return proc.returncode, out.decode(errors='replace')
    finally:
        if slave is not None:
            try:
                os.close(slave)
            except OSError:
                pass
        try:
            os.close(master)
        except OSError:
            pass


async def run_pty_command(args, timeout=900, send_enter_after=2):
    return await asyncio.to_thread(run_pty_command_sync, args, timeout, send_enter_after)


async def send_long_text(bot, chat_id, text, *, parse_mode=None):
    # Do not split markup, and never discard the end of a report.
    if len(text.encode('utf-16-le')) <= 7800:
        await bot.send_message(chat_id, text or '无输出', parse_mode=parse_mode)
        return
    if parse_mode == ParseMode.HTML:
        text = html.unescape(re.sub(r'</?(?:pre|b|i|code|u|s)>', '', text))
    await bot.send_document(chat_id, document=io.BytesIO(text.encode()), filename='GUKO-report.txt')


async def run_until_report(args, timeout=900, env=None, *, wait_for_exit=False):
    # Both families now await real EOF. A read boundary is not a URL boundary.
    code, text = await run_subprocess(args, timeout=timeout, env=env)
    urls = re.findall(r'https://Report\.Check\.Place/ip/[A-Za-z0-9_-]+\.svg(?=$|[\s\x1b])', strip_ansi(text))
    return code, text, urls[0] if urls else None


async def run_subprocess(args, timeout, *, send_enter_after=None, env=None, stdout_only_codes=()):
    from guko_transport import collect
    return await collect(args, timeout=timeout, env=env, send_enter_after=send_enter_after,
                         stdout_only_codes=stdout_only_codes)


async def resolve_target_to_ipv4(target):
    """Return (ipv4, domain or None). Resolve a domain once; never pick out substrings."""
    ip, host = await asyncio.to_thread(guko_chart_target.resolve_chart_target, target)
    return str(ip), host


def parse_bgp_png(stdout, target, outdir):
    m = re.search(r'^LATEST=(.+)$', stdout or '', re.M)
    if m:
        return Path(m.group(1).strip())
    return Path(outdir) / f'latest-{safe_target(target)}.png'


def bgp_retry_message():
    return 'BGP 图暂时没取到，应该是 bgp.tools 偶发抽风，请再试一次。'


def bgp_failure_message(code, output):
    """Classify by the tool's own status line, not by words inside error text."""
    found = re.search(r'^(PLACEHOLDER|NONE|TIMEOUT|UNAVAILABLE)\s*$', output or '', re.M)
    state = 'TIMEOUT' if code == 124 else (found.group(1) if found else '')
    return {
        'PLACEHOLDER': bgp_retry_message(),
        'NONE': 'bgp.tools 没有这个地址的可用路由路径图。',
        'TIMEOUT': 'BGP 图获取超时，bgp.tools 没有在限定时间内完成响应，请稍后再试。',
        'UNAVAILABLE': 'bgp.tools 暂时不可用或返回了无效内容，请稍后再试。',
    }.get(state) or trim_log(output, 1000) or f'BGP 生成失败：{code}'


def chart_tool_path(name, configured):
    """Prefer the bundled tool. DATA_DIR/tools only ever held copies made by old
    versions, which would silently miss fixes; any other path is a real override."""
    if configured != DATA_DIR / 'tools' / name and configured.is_file():
        return configured
    bundled = Path(__file__).resolve().parent / 'tools' / name
    if bundled.is_file():
        return bundled
    raise RuntimeError(f'内置工具 {name} 不存在，请使用项目 Dockerfile 构建镜像。')


async def ensure_bgp_tool():
    return chart_tool_path('bgp_fetch.py', BGP_FETCH)


async def ensure_ippure_tool():
    """Check dependencies only. Installing packages at runtime is never attempted."""
    if not shutil.which('node'):
        raise RuntimeError('容器里没有 node，无法运行 IPPure。请使用项目 Dockerfile 构建镜像。')
    tool = chart_tool_path('download_ippure.js', IPPURE_DOWNLOAD)
    code, _ = await run_subprocess([
        'node', '-e',
        'const fs=require("fs"); const {chromium}=require("playwright"); '
        'const paths=[process.env.CHROMIUM_PATH,"/usr/bin/chromium","/usr/bin/chromium-browser","/usr/bin/google-chrome","/usr/bin/google-chrome-stable",chromium.executablePath()]; '
        'process.exit(paths.some(p=>p&&fs.existsSync(p))?0:2)'
    ], timeout=20)
    if code != 0:
        raise RuntimeError('Playwright 或 Chromium 不可用，无法运行 IPPure。请使用项目 Dockerfile 重新构建镜像；不会在运行时自动安装。')
    return tool


def build_bgp_relay_config(server):
    inv = load_inventory()
    sid = str(server_id(server))
    matches = [item for item in (inv.get('servers') or []) if str(server_id(item)) == sid]
    if len(matches) != 1 or str(matches[0].get('host') or '') != str(server.get('host') or ''):
        return None
    cfg = resolve_ssh(matches[0], inv)
    if cfg.get('auth') != 'key' or not cfg.get('key'):
        return None
    known_hosts = TMP_DIR / 'ssh_known_hosts'
    known_hosts.parent.mkdir(parents=True, exist_ok=True)
    known_hosts.touch(mode=0o600, exist_ok=True)
    os.chmod(known_hosts, 0o600)
    return {
        'host': cfg.get('host'),
        'user': cfg.get('user'),
        'port': cfg.get('port'),
        'key': cfg.get('key'),
        'known_hosts': str(known_hosts),
    }


async def generate_bgp_png(ip, relay_server=None):
    tool = await ensure_bgp_tool()
    BGP_OUT_ROOT.mkdir(parents=True, exist_ok=True)
    outdir = Path(tempfile.mkdtemp(prefix='bgp-', dir=str(BGP_OUT_ROOT)))
    complete = False
    try:
        args = ['python3', str(tool), '--outdir', str(outdir)]
        if relay_server:
            relay = build_bgp_relay_config(relay_server)
            if relay:
                relay_path = outdir / 'relay.json'
                fd = os.open(relay_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                    json.dump(relay, handle)
                args.extend(['--relay-config', str(relay_path)])
        args.append(ip)
        # An overridden tool outside the project still needs the shared target module.
        env = {**os.environ, 'PYTHONPATH': str(Path(guko_chart_target.__file__).resolve().parent)}
        # The tool stops itself at 100s, so its own classification arrives first.
        code, out = await run_subprocess(args, timeout=120, env=env, stdout_only_codes=(0,))
        if code != 0:
            raise RuntimeError(bgp_failure_message(code, out))
        png = parse_bgp_png(out, ip, outdir)
        if not png.exists() or png.stat().st_size <= 0:
            raise RuntimeError('BGP 图片生成后未找到文件')
        complete = True
        return png
    finally:
        if not complete:
            shutil.rmtree(outdir, True)


IPPURE_MAX_PIXELS = 40_000_000


def verified_ippure_png(output, ip, outdir):
    """Accept only this run's confirmed-hidden export, and only if it fully decodes."""
    lines = [line.strip() for line in (output or '').splitlines()]
    if f'IPPURE_VERIFIED={ip}' not in lines:
        raise RuntimeError('IPPure 未确认目标和 IP 隐藏状态，图片未发送')
    png = next((Path(line) for line in reversed(lines) if line.endswith('.png')), None)
    if not png or png.is_symlink() or not png.is_file() or png.resolve().parent != Path(outdir).resolve():
        raise RuntimeError('IPPure 图片生成后未找到文件')
    try:
        with Image.open(png) as im:
            if im.format != 'PNG' or im.width * im.height > IPPURE_MAX_PIXELS:
                raise ValueError('unexpected image')
            im.load()
    except Exception as exc:
        raise RuntimeError('IPPure 图片损坏或尺寸异常，未发送') from exc
    return png


async def generate_ippure_png(ip):
    tool = await ensure_ippure_tool()
    IPPURE_TMP_ROOT.mkdir(parents=True, exist_ok=True)
    outdir = Path(tempfile.mkdtemp(prefix='ippure-', dir=str(IPPURE_TMP_ROOT)))
    complete = False
    try:
        code, out = await run_subprocess(
            ['node', str(tool), '--ip', ip, '--outdir', str(outdir)], timeout=120, stdout_only_codes=(0,))
        if code == 124:
            raise RuntimeError('IPPure 页面加载或导出超时，请稍后再试')
        if code != 0:
            raise RuntimeError(trim_log(out, 1000) or f'IPPure 生成失败：{code}')
        png = await asyncio.to_thread(verified_ippure_png, out, ip, outdir)
        complete = True
        return png
    finally:
        if not complete:
            shutil.rmtree(outdir, True)


TELEGRAM_PHOTO_MAX_DIM_SUM = 10000
TELEGRAM_PHOTO_SAFE_DIM_SUM = 9600
TELEGRAM_PHOTO_MAX_RATIO = 20.0
TELEGRAM_PHOTO_MAX_BYTES = 10 * 1024 * 1024


def _prepare_telegram_photo_sync(path: Path):
    """Return (send_path, temp_path, use_document) satisfying Telegram sendPhoto limits."""
    size = path.stat().st_size
    try:
        with Image.open(path) as im:
            w, h = im.size
            if w <= 0 or h <= 0:
                return path, None, False
            ratio = max(w, h) / max(1, min(w, h))
            if ratio > TELEGRAM_PHOTO_MAX_RATIO:
                return path, None, True
            if (w + h) <= TELEGRAM_PHOTO_MAX_DIM_SUM and size <= TELEGRAM_PHOTO_MAX_BYTES:
                return path, None, False
            scale = min(1.0, TELEGRAM_PHOTO_SAFE_DIM_SUM / float(w + h))
            work = im
            if scale < 1.0:
                new_w = max(1, int(w * scale))
                new_h = max(1, int(h * scale))
                resample = getattr(Image, 'Resampling', Image).LANCZOS
                work = im.resize((new_w, new_h), resample)
            fd, tmp_name = tempfile.mkstemp(prefix='guko-tg-photo-', suffix='.png')
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                work.save(tmp_path, format='PNG', optimize=True)
                if tmp_path.stat().st_size <= TELEGRAM_PHOTO_MAX_BYTES:
                    return tmp_path, tmp_path, False
                jpg_path = tmp_path.with_suffix('.jpg')
                try:
                    work.convert('RGB').save(jpg_path, format='JPEG', quality=92, optimize=True)
                    tmp_path.unlink(missing_ok=True)
                    if jpg_path.stat().st_size <= TELEGRAM_PHOTO_MAX_BYTES:
                        return jpg_path, jpg_path, False
                    jpg_path.unlink(missing_ok=True)
                    return path, None, True
                except Exception:
                    jpg_path.unlink(missing_ok=True)
                    raise
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
    except Exception:
        return path, None, False


async def send_telegram_photo(bot, chat_id, path, **kwargs):
    src = Path(path)
    send_path, temp_path, use_document = await asyncio.to_thread(_prepare_telegram_photo_sync, src)
    try:
        if use_document and hasattr(bot, 'send_document'):
            with src.open('rb') as doc:
                return await bot.send_document(chat_id, document=doc, filename=src.name, **kwargs)
        try:
            with send_path.open('rb') as f:
                return await bot.send_photo(chat_id, photo=f, **kwargs)
        except Exception as exc:
            err = str(exc).lower()
            if hasattr(bot, 'send_document') and ('photo_invalid_dimensions' in err or 'image_process_failed' in err):
                with src.open('rb') as doc:
                    return await bot.send_document(chat_id, document=doc, filename=src.name, **kwargs)
            raise
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


async def send_png_and_cleanup(bot, chat_id, png, cleanup_dir=None):
    try:
        await send_telegram_photo(bot, chat_id, png)
    finally:
        if cleanup_dir:
            await asyncio.to_thread(shutil.rmtree, str(cleanup_dir), True)

async def notify_chart(bot, chat_id, jid, text, **kwargs):
    """A failed notice is a delivery problem; it never changes the task result."""
    try:
        await bot.send_message(chat_id, text, **kwargs)
        return True
    except Exception as exc:
        JOBS[jid].setdefault('delivery_error', f'消息发送失败：{type(exc).__name__}')
        return False


def archive_chart(s, kind, jid, src, suffix, clear=True):
    """Return the archived path, or None after recording why there is no archive."""
    try:
        saved = persist_result_file(s, kind, src, suffix, clear, jid=jid)
    except Exception:
        saved = None
    if not saved:
        JOBS[jid]['artifact_error'] = '结果图归档失败；检测执行状态未被替换'
    return saved


async def run_chart_task(bot, chat_id, s, jid, kind, label, generate):
    """Generate, archive and deliver one chart; only generation decides the status."""
    key = (server_id(s), kind)
    name = safe(s.get('name'))
    cleanup_dir = None
    try:
        try:
            ip, host = await resolve_target_to_ipv4(s.get('host'))
            JOBS[jid]['target'] = f'{host} → {ip}' if host else ip
            png = await generate(ip)
        except Exception as e:
            JOBS[jid].update({'status': 'failed', 'log': repr(e)})
            await notify_chart(bot, chat_id, jid, f"❌ {name} {label}失败：<code>{safe(e)}</code>", parse_mode=ParseMode.HTML)
            return
        cleanup_dir = Path(png).parent
        JOBS[jid].update({'status': 'done', 'log': f'{label}已生成'})
        saved = archive_chart(s, kind, jid, png, '.png')
        if saved:
            JOBS[jid]['media_path'] = saved
        try:
            await send_png_and_cleanup(bot, chat_id, png, cleanup_dir)
        except Exception as exc:
            JOBS[jid]['delivery_error'] = f'图片发送失败：{type(exc).__name__}'
            hint = '结果图已归档，可在历史中重新发送。' if saved else '结果图也未能归档，需要重新生成。'
            await notify_chart(bot, chat_id, jid, f'⚠️ {name} {label}已生成，但图片发送失败。{hint}', parse_mode=ParseMode.HTML)
            return
        if host:
            # Separate from the picture: an IPPure image with a hidden IP stays shareable.
            await notify_chart(bot, chat_id, jid, f'{label}本次使用的地址：{safe(host)} → <code>{safe(ip)}</code>', parse_mode=ParseMode.HTML)
    finally:
        if cleanup_dir:
            shutil.rmtree(cleanup_dir, True)
        finish_job(jid, key)


async def run_bgp_task(bot, chat_id, s, jid, allow_relay=True):
    await run_chart_task(bot, chat_id, s, jid, 'bgp', 'BGP 图',
                         lambda ip: generate_bgp_png(ip, s if allow_relay else None))


async def run_ippure_task(bot, chat_id, s, jid):
    await run_chart_task(bot, chat_id, s, jid, 'ippure', 'IPPure 图', generate_ippure_png)


def ip_tools_markup(ip):
    row = []
    if tool_enabled('ippure'):
        row.append(InlineKeyboardButton('🧼 IPPure 图', callback_data=f'ippureip:{ip}'))
    if tool_enabled('bgp'):
        row.append(InlineKeyboardButton('🧭 BGP 图', callback_data=f'bgpip:{ip}'))
    if not row:
        row.append(InlineKeyboardButton('未启用 IP 图像工具', callback_data='noop'))
    return InlineKeyboardMarkup([row])


ANSI_MAX_BYTES = 2 * 1024 * 1024
ANSI_RENDER_SEMAPHORE = asyncio.Semaphore(1)
NQ_ANSI_REPORTS = (
    ('硬件', 'hardware', 1, 'hardware_quality.log'),
    ('IP质量', 'ip', 2, 'ip_quality.log'),
    ('网络', 'net', 4, 'net_quality.log'),
    ('回程', 'backroute', 8, 'backroute_trace.log'),
)


def ipquality_ansi_reports(output):
    """Collect full terminal reports, including upstream Lite without a URL."""
    lines = output.split('\n')
    starts = [i for i, line in enumerate(lines)
              if re.search(r'IP质量体检报告|IP QUALITY CHECK REPORT', strip_ansi(line))]
    reports = []
    seen = set()
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(lines)
        body = strip_ansi('\n'.join(lines[start:end]))
        candidates = [u for u in extract_urls(body) if 'report.check.place/ip/' in u.lower()]
        url = candidates[0] if candidates else None
        if url and not re.fullmatch(r'https://Report\.Check\.Place/ip/[A-Za-z0-9_-]+\.svg', url):
            continue  # A truncated upload link is not evidence for Lite either.
        section = '\n'.join(lines[max(0, start - 1):end])
        try:
            raw = extract_ip_ansi_report(section, url)
        except ValueError:
            continue
        # Header + URL/footer alone is not a result. Look only for a nonempty
        # intervening row, not for any particular vendor, score or layout.
        has_content = False
        for row in body.split('\n')[1:]:
            if (url and url in row) or re.search(r'感谢使用xy系列脚本|Thanks for running xy scripts!', row):
                break
            if re.search(r'[^\W_]', row):
                has_content = True
                break
        identity = url or strip_ansi(raw).strip()
        if not has_content or identity in seen:
            continue
        seen.add(identity)
        reports.append((url, raw))
        if len(reports) == 2:  # at most one image per IP family
            break
    return reports


def extract_ip_ansi_report(output, report_url):
    """Slice the final report verbatim; strip ANSI only for boundary detection.

    IP.Check.Place prints its complete colored report before its SVG URL. Keep
    LFCR/SGR intact, excluding download progress and later terminal clear codes.
    Each requested URL selects its own preceding report, including IPv6.
    """
    if report_url:
        end = output.find(report_url)
        if end < 0:
            raise ValueError('IP ANSI 日志缺少报告链接')
    else:
        # Lite reports deliberately do not upload. Require the full footer,
        # never manufacture a public URL or render an unfinished progress log.
        end = 0
        for line in output.splitlines(keepends=True):
            end += len(line)
            if re.search(r'感谢使用xy系列脚本|Thanks for running xy scripts!', strip_ansi(line)):
                break
        else:
            raise ValueError('IP ANSI 日志缺少完整报告结尾')
    prefix = output[:end]
    # Split only at LF: splitlines() treats upstream LFCR as two separate rows.
    lines = prefix.split('\n')
    titles = [i for i, line in enumerate(lines)
              if re.search(r'IP质量体检报告|IP QUALITY CHECK REPORT', strip_ansi(line))]
    if not titles:
        raise ValueError('IP ANSI 日志缺少完整报告标题')
    start_line = titles[-1]
    start = sum(len(line) + 1 for line in lines[:start_line])
    if start_line:
        previous = lines[start_line - 1]
        if re.fullmatch(r'\s*#{20,}\s*', strip_ansi(previous)):
            start -= len(previous) + 1
        else:
            # Standalone upstream finishes its progress spinner with CR, not
            # LF. The opening divider can share that physical line. Preserve
            # its exact SGR bytes while dropping only the preceding progress.
            sgr = r'\x1b\[[0-9;:]*m'
            divider = re.search(
                rf'\r(?:[ \t]|{sgr})*#{{20,}}(?:[ \t\r]|{sgr})*$', previous,
            )
            if divider:
                start -= len(previous) + 1 - divider.start()
    return output[start:end + len(report_url or '')] + '\x1b[0m\n'


async def run_ansi_subprocess(args, timeout=120, *, separate_stderr=False, env=None):
    """Own the renderer process group, including Chromium on timeout/cancel."""
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE if separate_stderr else asyncio.subprocess.STDOUT,
        start_new_session=True, env=env,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return proc.returncode, out.decode(errors='replace')
    finally:
        # Even a crashed Node may leave Chromium alive after its own exit.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await proc.wait()


async def render_ansi_png(raw_log, out_png, kind='ip'):
    """Render original terminal bytes locally; never fall back to SVG."""
    if kind not in {item[1] for item in NQ_ANSI_REPORTS} | {'stream'}:
        raise ValueError('未知 ANSI 报告类型')
    payload = raw_log.encode('utf-8') if isinstance(raw_log, str) else bytes(raw_log)
    if not payload or len(payload) > ANSI_MAX_BYTES:
        raise ValueError('ANSI 日志为空或超过 2MiB')
    renderer = Path('/app/render_ansi.js')
    if not renderer.is_file():
        renderer = Path(__file__).resolve().parent / 'render_ansi.js'
    async with ANSI_RENDER_SEMAPHORE:
        with tempfile.TemporaryDirectory(prefix='guko-ansi-') as td:
            raw_path = Path(td) / 'report.log'
            fd = os.open(raw_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as f:
                f.write(payload)
            out_png = Path(out_png)
            out_png.parent.mkdir(parents=True, exist_ok=True)
            # A failed process must not accidentally send a stale output file.
            out_png.unlink(missing_ok=True)
            code, out = await run_ansi_subprocess(
                ['node', str(renderer), str(raw_path), str(out_png), '--kind', kind],
                timeout=120,
            )
            if code != 0:
                out_png.unlink(missing_ok=True)
                raise RuntimeError(f'ANSI 渲染失败 ({code}): {out[-1000:]}')
            if not out_png.is_file() or out_png.stat().st_size <= 8:
                raise RuntimeError('ANSI 渲染器未生成 PNG')
            with out_png.open('rb') as f:
                if f.read(8) != b'\x89PNG\r\n\x1a\n':
                    out_png.unlink(missing_ok=True)
                    raise RuntimeError('ANSI 渲染器输出不是 PNG')


async def ensure_checkplace_renderer():
    if RENDER_CHECKPLACE.exists():
        return
    fallback = Path(__file__).resolve().parent / 'render_checkplace.py'
    if fallback.exists():
        return
    raise RuntimeError('Check.Place PNG 渲染器不存在。请确认镜像包含 /app/render_checkplace.py，或设置 RENDER_CHECKPLACE。')


async def render_checkplace_png(svg_url, out_png):
    await ensure_checkplace_renderer()
    renderer = RENDER_CHECKPLACE if RENDER_CHECKPLACE.exists() else Path(__file__).resolve().parent / 'render_checkplace.py'
    with tempfile.TemporaryDirectory() as td:
        svg_path = Path(td) / 'report.svg'
        def download():
            req = urllib.request.Request(
                svg_url,
                headers={
                    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36',
                    'Accept': 'image/svg+xml,text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                    'Referer': 'https://Report.Check.Place/',
                },
            )
            with urllib.request.urlopen(req, timeout=60) as r:
                svg_path.write_bytes(r.read())
        await asyncio.to_thread(download)
        code, out = await run_subprocess(['python', str(renderer), str(svg_path), str(out_png)], timeout=90)
        if code != 0:
            raise RuntimeError(out[-1000:])


TCPQUALITY_MAX_PNG_BYTES = 10 * 1024 * 1024


def urlopen_tcpquality(url, timeout=60):
    """Fetch an official TCPQuality report asset.

    Split out as a module-level function so tests can stub the network.
    """
    req = urllib.request.Request(
        url,
        headers={
            'User-Agent': 'GUKO/0.2 (+https://github.com/shui1iao/GUKO)',
            'Accept': 'image/png,image/*;q=0.8',
            'Referer': 'https://tcpquality.ibsgss.uk/',
        },
    )
    return urllib.request.urlopen(req, timeout=timeout)


async def fetch_tcpquality_png(image_url, out_png):
    """Download the official report PNG verbatim.

    Upstream started serving a real 2x-rendered PNG at `.png?section=...`
    (rv=...-rsvg-2x-20260726), so GUKO no longer fetches the SVG or does any
    local recolouring/cropping — 水饺 asked for the official image as-is.
    """
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)

    def download():
        with urlopen_tcpquality(image_url, timeout=60) as response:
            payload = response.read(TCPQUALITY_MAX_PNG_BYTES + 1)
        if len(payload) > TCPQUALITY_MAX_PNG_BYTES:
            raise RuntimeError('TCPQuality 报告图超过 10MB 限制')
        if not payload.startswith(b'\x89PNG\r\n\x1a\n'):
            raise RuntimeError('TCPQuality 图片接口没有返回 PNG')
        return payload

    payload = await asyncio.to_thread(download)
    out_png.write_bytes(payload)
    if out_png.stat().st_size <= 8:
        raise RuntimeError('TCPQuality PNG 保存后为空')


async def cleanup_nodequality_ansi_logs(s, work_dir):
    """Remove only our four copies, retaining upstream's result.zip policy."""
    validate_nodequality_work_dir(work_dir)
    paths = ' '.join(shlex.quote(work_dir + '/' + item[3]) for item in NQ_ANSI_REPORTS)
    remote = f'rm -f -- {paths}; rmdir -- {shlex.quote(work_dir)} 2>/dev/null || true'
    await run_subprocess(ssh_args(s, remote, tty=False), timeout=30, env=ssh_env_for(s))


async def read_nodequality_ansi_logs(s, work_dir, selected):
    """Read allowlisted original logs from this invocation's private directory."""
    validate_nodequality_work_dir(work_dir)
    logs = {}
    for _label, kind, bit, filename in NQ_ANSI_REPORTS:
        if not selected & bit:
            continue
        path = shlex.quote(work_dir + '/' + filename)
        # Bound transport too, not just renderer input. A symlink is not a log.
        remote = f'[ ! -L {path} ] && [ -f {path} ] && head -c {ANSI_MAX_BYTES + 1} -- {path}'
        # SSH host-key warnings are stderr, never terminal report content.
        code, raw = await run_ansi_subprocess(
            ssh_args(s, remote, tty=False), timeout=60,
            separate_stderr=True, env=ssh_env_for(s),
        )
        if code != 0 or not raw or len(raw.encode('utf-8')) > ANSI_MAX_BYTES:
            raise RuntimeError(f'{kind} 原始 ANSI 日志读取失败（缺失或超过 2MiB）')
        logs[kind] = raw
    return logs


def nodequality_stdout_logs(output, selected):
    """Best-effort original slices; titles/URLs are display aids, not gates.

    Official NodeQuality tees each selected subreport to this invocation's
    stdout. No sed of upstream code or watcher/cross-task log search required.
    If the optional extraction fails, the complete original stdout is relayed.
    """
    logs = {}
    for _label, kind, bit, _filename in NQ_ANSI_REPORTS:
        if not selected & bit:
            continue
        urls = all_report_urls(output, kind)
        if not urls:
            continue
        url = urls[-1]
        end = output.rfind(url)
        lines = output[:end].split('\n')
        headers = [i for i, line in enumerate(lines) if re.search(r'体检报告|QUALITY CHECK REPORT', strip_ansi(line), re.I)]
        if not headers:
            continue
        first = headers[-1]
        if first and re.fullmatch(r'\s*#{20,}\s*', strip_ansi(lines[first-1])):
            first -= 1
        start = sum(len(line)+1 for line in lines[:first])
        logs[kind] = output[start:end+len(url)]
    return logs


async def send_ansi_report_images(bot, chat_id, report_links, prefix, raw_logs, *, server, jid):
    kinds = {label: kind for label, kind, _bit, _filename in NQ_ANSI_REPORTS}
    job = JOBS[jid]
    with tempfile.TemporaryDirectory(prefix='guko-img-') as temp:
        for label, url in report_links:
            kind = kinds[label]
            raw = raw_logs.get(kind)
            if not raw:
                raise RuntimeError(f'{label} 缺少原始 ANSI 日志')
            png = Path(temp) / f'{kind}.png'
            await render_ansi_png(raw, png, kind=kind)
            try:
                saved = persist_result_file(server, 'nq', png, f'-{label}.png', clear=False, jid=jid)
                if saved:
                    job.setdefault('media_paths', []).append(saved)
                else:
                    job['artifact_error'] = '分项图片未能归档'
            except Exception:
                job['artifact_error'] = '分项图片未能归档'
            try:
                await send_telegram_photo(bot, chat_id, png)
            except Exception as exc:
                job['delivery_error'] = '分项图片发送失败'
                raise RuntimeError('分项图片发送失败') from exc


async def send_report_images(bot, chat_id, report_links, prefix):
    if not report_links:
        return []
    out_dir = Path('/tmp/guko-results')
    out_dir.mkdir(parents=True, exist_ok=True)
    sent = []
    for label, url in report_links:
        png = out_dir / f"{prefix}-{label}-{int(time.time())}.png"
        await render_checkplace_png(url, png)
        await send_telegram_photo(bot, chat_id, png)
        sent.append((label, url, png))
    return sent


def proxy_tool_config(kind):
    tool = PROXY_TOOLS.get(kind)
    if not tool:
        raise RuntimeError('未知工具')
    return tool


def proxy_menu_text(s, kind):
    tool = proxy_tool_config(kind)
    if kind in kat_proxy.KINDS:
        return (f"{safe(tool['button'])} <b>{safe(s.get('name'))} · {safe(tool['name'])}</b>\n\n"
                '只读发现本机全部受支持Kat实例，不检查更新、不改凭据、不启停服务。\n'
                '若完整确认所选协议未安装，会另给明确安装确认；缺依赖停止，不安装依赖或升级已有内核。')
    return (
        f"{safe(tool['button'])} <b>{safe(s.get('name'))} · {safe(tool['name'])}</b>\n\n"
        '已安装时只读取当前节点，不检查更新、不重装、不启动/重启，也不改变凭据。\n'
        '仅未安装时调用原管理脚本安装。\n'
        '查看只读取目标服务器当前配置并返回连接信息。'
    )


def proxy_markup(s, kind):
    sid = server_id(s)
    tool = proxy_tool_config(kind)
    if kind in kat_proxy.KINDS:
        return InlineKeyboardMarkup([
            [InlineKeyboardButton('读取全部Kat节点', callback_data=f'proxyrun:{kind}:view:{sid}')],
            [InlineKeyboardButton('↩️ 返回操作面板', callback_data=f'srv:{sid}')],
        ])
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"安装/读取 {tool['name']} 服务端", callback_data=f'proxyrun:{kind}:ensure:{sid}')],
        [InlineKeyboardButton('查看配置', callback_data=f'proxyrun:{kind}:view:{sid}')],
        [InlineKeyboardButton('↩️ 返回操作面板', callback_data=f'srv:{sid}')],
    ])


def proxy_answers(kind, port=None, mode=None):
    # Manager scripts are interactive for install: port/SNI/password prompts.
    # Empty password keeps the script default random password.
    port = str(port or '').strip()
    if kind == 'snell':
        return f"{port}\n\n"
    return "\n"


def proxy_extract_config(text, kind):
    clean = strip_ansi(text or '').replace('\r', '')
    markers = ['当前配置', 'Surge:', 'Mihomo:', 'URI:', '地址:', '端口:', '密码:', '加密:', '版本:', 'UUID:', 'PublicKey:', 'ShortId:', 'SNI:', '服务端配置:', '客户端 JSON:']
    lines = []
    keep = False
    for raw in clean.splitlines():
        line = raw.rstrip()
        if any(m in line for m in markers):
            keep = True
        if keep:
            lines.append(line)
    body = '\n'.join(lines).strip() or clean.strip()
    return trim_log(body, 3600)


def is_proxy_link_line(line):
    s = (line or '').strip()
    return s.startswith(('vless://', 'ss://', 'anytls://', 'snell://', 'VPS = ', '- {', '- {"', '{'))


def format_proxy_config_html(body):
    if not body:
        return '<code>无节点配置输出</code>'
    out = []
    block = []

    def flush_block():
        if block:
            out.append('<pre>' + safe('\n'.join(block)) + '</pre>')
            block.clear()

    for raw in str(body).splitlines():
        line = raw.rstrip()
        if is_proxy_link_line(line):
            block.append(line.strip())
        else:
            flush_block()
            out.append(safe(line))
    flush_block()
    return '\n'.join(out).strip()


def proxy_endpoint(s):
    cfg = ssh_config(s)
    host, port, user = cfg['host'], cfg['port'], cfg['user']
    if not host or not user or not 1 <= port <= 65535:
        raise ValueError('无效 SSH 目标')
    return host, port, user


def pinned_proxy_server(s, endpoint):
    # ssh_args and ssh_env_for reload inventory defaults independently. Never
    # let newly inherited settings redirect a later stage of this operation.
    host, port, user = endpoint
    return dict(s, ssh=dict(s.get('ssh') or {}, host=host, port=port, user=user))


def kat_binding(s, kind):
    return {'server_id':server_id(s), 'kind':kind, 'endpoint':proxy_endpoint(s),
            'host_hash':hashlib.sha256(str(s.get('host')).encode()).hexdigest(),
            'default_port':os.environ.get('GUKO_'+kind.upper()+'_DEFAULT_PORT', '').strip()}


def kat_snapshot_id(plan):
    # Do not put remote payloads, credentials or parsed configs into tickets.
    return plan['digest'], tuple(sorted(plan['config_hashes'].items()))


def kat_matches(s, decision):
    try:
        return bool(s) and all(decision.get(k) == v for k,v in kat_binding(s, decision['kind']).items())
    except Exception:
        return False


def check_kat_target(decision):
    current = find_server_by_id(decision['server_id'])
    if not kat_matches(current, decision) or decision.get('expires', float('inf')) <= time.time():
        kat_proxy.reject('服务器信息已变化或确认过期；请重新只读检查后确认')


def valid_kat_confirmation(token, user_id, chat_id):
    now = time.time()
    for key, item in list(KAT_INSTALL_CONFIRMATIONS.items()):
        if item['expires'] <= now:
            KAT_INSTALL_CONFIRMATIONS.pop(key, None)
    item = KAT_INSTALL_CONFIRMATIONS.get(token)
    if (not item or item['user_id'] != user_id or item['chat_id'] != chat_id
            or item['kind'] not in kat_proxy.KINDS or not item.get('snapshot_id')):
        return None
    return item


async def offer_kat_install(bot, chat_id, s, kind, requester, *, binding, plan):
    if requester is None:
        return
    kat_proxy.require_installable(plan)
    check_kat_target(binding)
    host, port, user = binding['endpoint']
    kat_proxy.install_arguments(kind, host, binding['default_port'])
    if len(KAT_INSTALL_CONFIRMATIONS) >= 128:
        oldest = min(KAT_INSTALL_CONFIRMATIONS, key=lambda key: KAT_INSTALL_CONFIRMATIONS[key]['expires'])
        KAT_INSTALL_CONFIRMATIONS.pop(oldest, None)
    token = os.urandom(16).hex()
    KAT_INSTALL_CONFIRMATIONS[token] = dict(binding, user_id=requester, chat_id=chat_id,
        snapshot_id=kat_snapshot_id(plan), expires=time.time()+600)
    address = '['+host+']' if ':' in host else host
    try:
        await bot.send_message(chat_id,
            f'{s.get("name")}：完整只读发现未找到Kat受管 {kind} 入站（附加入站不替代受管入站）。\n'
            f'SSH：{user}@{address}:{port} · 入站端口：{binding["default_port"] or "自动"}\n'
            '是否明确安装这个协议？仅追加缺失受管入站并热重载，无kat.service时才创建服务并启动；缺前置依赖停止，不安装依赖、不升级已有共享内核，不改变其它入站。\n'
            '确认仅对本服务器/本协议及本次快照有效，10分钟后失效。',
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton('✅ 确认新安装 Kat '+kind, callback_data='katinstall:'+token)],
                [InlineKeyboardButton('取消，返回操作面板', callback_data='srv:'+server_id(s))]]))
    except (Exception, asyncio.CancelledError):
        KAT_INSTALL_CONFIRMATIONS.pop(token, None)
        raise


async def kat_transport(s, command, *, timeout=180, limit=kat_proxy.MAX_WIRE):
    # Reuse the bounded/cancellation-safe existing SSH subprocess transport.
    code, out, _err = await stream_unified.process(
        ssh_args(s, command, tty=False), timeout=timeout, env=ssh_env_for(s), max_output=limit)
    return code, out


async def read_kat_snapshot(s, kind):
    code, raw = await kat_transport(s, kat_proxy.collector_command())
    if code != kat_proxy.SNAPSHOT_EXIT:
        kat_proxy.reject(kat_proxy.SETUP_ERRORS.get(code, kat_proxy.ERROR))
    plan = kat_proxy.discovery(raw)
    code, raw = await kat_transport(s, kat_proxy.config_command(plan))
    if code != kat_proxy.SNAPSHOT_EXIT:
        kat_proxy.reject(kat_proxy.SETUP_ERRORS.get(code, kat_proxy.ERROR))
    nodes = kat_proxy.parse_nodes(kind, plan, raw)
    paths = sorted({p for n in nodes if n.get('tls_paths') for p in n['tls_paths']})
    if paths:
        code, answer = await kat_transport(s, kat_proxy.tls_metadata_command(paths), limit=4096)
        if code != 0 or answer.strip() != 'GUKO_KAT_TLS_METADATA_OK':
            kat_proxy.reject('Kat证书引用/权限无法可靠确认；未生成猜测客户端项')
    return plan, nodes


async def send_kat_output(bot, chat_id, text):
    # Do not use shared send_long_text's legacy three-chunk cap or split HTML
    # tags. Kat-only chunks preserve every node; reject overlong single lines.
    if not isinstance(text, str) or len(text) > 200000:
        kat_proxy.reject('Kat完整输出超限，未静默截断')
    lines = text.splitlines()
    if any(len(safe(line)) > 3400 for line in lines):
        kat_proxy.reject('Kat单行客户端项超出Telegram安全限额，未静默截断')
    chunks, current = [], ''
    for line in lines:
        escaped = safe(line) + '\n'
        if len(current) + len(escaped) > 3400:
            chunks.append(current);current = ''
        current += escaped
    if current:
        chunks.append(current)
    for chunk in chunks:
        await bot.send_message(chat_id, '<pre>'+chunk+'</pre>', parse_mode=ParseMode.HTML)


async def proxy_delivery(job, send):
    try:
        await send
    except asyncio.CancelledError:
        job['delivery_error'] = '代理报告交付已取消；执行状态保留'
        raise
    except Exception:
        job['delivery_error'] = '代理报告或后续提示未完整发送；执行状态保留，不自动重做'


async def confirmed_kat_snapshot(s, decision):
    check_kat_target(decision)
    kind = decision['kind']
    plan, nodes = await read_kat_snapshot(s, kind)
    kat_proxy.require_installable(plan)
    if kat_snapshot_id(plan) != decision['snapshot_id'] or kat_proxy.is_installed(kind, plan, nodes):
        kat_proxy.reject('Kat初次快照已变化，安装确认失效；请重新只读检查后确认')
    return plan


async def install_kat_once(s, jid, decision):
    # The caller owns the cross-protocol lock through the independent readback.
    kind = decision['kind']
    host, port = decision['endpoint'][0], decision['default_port']
    plan = await confirmed_kat_snapshot(s, decision)
    code, answer = await kat_transport(s, kat_proxy.preflight_command(), limit=4096)
    if code != 0 or answer.strip() != 'GUKO_KAT_PREFLIGHT_OK':
        kat_proxy.reject(kat_proxy.SETUP_ERRORS.get(code, 'Kat前置条件探测失败；未安装'))
    source = await resolve_tool(jid, tool_sources.kat_install_source, plan['core'])
    source['installation_executed'] = False
    before = await confirmed_kat_snapshot(s, decision)
    check_kat_target(decision)
    probe = kat_proxy.capabilities_command(kind, host, port, before, source)
    try:
        code, answer = await kat_transport(s, probe, timeout=kat_proxy.PROBE_TIMEOUT, limit=kat_proxy.MAX_CAPABILITIES)
    except asyncio.TimeoutError:
        kat_proxy.reject('Kat能力探测会话超时；未安装')
    except Exception:
        kat_proxy.reject('Kat能力探测传输失败或输出越界；未安装')
    if code != 0:
        kat_proxy.reject(kat_proxy.SETUP_ERRORS.get(code, 'Kat能力探测会话异常；未安装'))
    digest = kat_proxy.validate_capabilities(answer, kind, host, port, existing=before['core'] is not None)
    command = kat_proxy.install_command(kind, host, port, before, source, digest)
    check_kat_target(decision)
    source.update(installation_attempted=True, installation_executed=None,
                  installer_exit_code=None, installation_result='unknown')
    # Missing or inconsistent SSH completion is not proof of a failed install,
    # even if a new node is visible. Never dispatch the command again.
    cancelled = False
    outcome = 'Kat安装结果未知（超时或传输中断）；不自动重试。'
    try:
        code, answer = await kat_transport(s, command, timeout=kat_proxy.INSTALL_TIMEOUT, limit=4096)
        match = re.fullmatch(r'GUKO_KAT_INSTALL_RC:([0-9]{1,3})\s*', answer)
        if match and int(match[1]) == code and code != 255:
            source.update(installation_executed=True, installer_exit_code=code)
            JOBS[jid]['exit_code'] = code
            if code not in (124, 137):
                source['installation_result'] = 'exited' if code == 0 else 'failed'
                outcome = '' if code == 0 else f'Kat安装命令退出码 {code}；不自动重试。'
        elif not match and code in kat_proxy.SETUP_ERRORS:
            # A truncated installer frame can share a setup failure's exit code.
            outcome = 'Kat安装结果未知（无完成标记）；不自动重试。准备阶段对应诊断：' + kat_proxy.SETUP_ERRORS[code]
    except asyncio.CancelledError:
        cancelled = True
    except Exception:
        pass  # Transport exception text may contain credentials.
    source['verification'] = 'unconfirmed'
    try:
        try:
            plan, nodes = await asyncio.wait_for(read_kat_snapshot(s, kind), kat_proxy.READBACK_TIMEOUT)
            expected = source['server']
            if (not plan['core'] or plan['core']['sha256'] != expected['sha256']
                    or plan['core']['version'] != expected['version'].lstrip('v')):
                kat_proxy.reject('安装后Kat内核身份未匹配冻结记录')
            kat_proxy.verify_install(kind, before, plan, nodes)
        except Exception as exc:
            reason = str(exc) if isinstance(exc, kat_proxy.KatError) else '限时只读回读未完成'
            kat_proxy.reject(outcome + 'Kat安装未核实：' + reason + '；请手动检查，不自动重试')
        expected['observed_after'] = {'version':plan['core']['version'], 'sha256':plan['core']['sha256']}
        source['verification'] = 'configuration verified'
        return plan, nodes, outcome
    finally:
        if cancelled:
            raise asyncio.CancelledError


async def run_kat_task(bot, chat_id, s, jid, kind, action, requester, ticket):
    key = (server_id(s), kind)
    job = JOBS[jid]
    try:
        if kind not in kat_proxy.KINDS or action not in ('view','ensure','install','kat-confirmed'):
            kat_proxy.reject('不支持的Kat动作，未执行远程命令')
        installing = action == 'kat-confirmed'
        if installing:
            decision = valid_kat_confirmation(ticket, requester, chat_id)
            if not decision or decision['kind'] != kind:
                kat_proxy.reject('Kat安装确认失效，未执行安装')
            KAT_INSTALL_CONFIRMATIONS.pop(ticket, None)
            if not kat_matches(s, decision):
                kat_proxy.reject('Kat安装目标变化，请重新只读检查后确认')
            check_kat_target(decision)
        else:
            decision = kat_binding(s, kind)
        endpoint = decision['endpoint']
        target = pinned_proxy_server(s, endpoint)
        if installing:
            # Different inventory IDs or users can reach the same kat.service.
            lock = KAT_WRITE_LOCKS.setdefault((endpoint[0].lower(), endpoint[1]), asyncio.Lock())
            async with lock:
                plan, nodes, outcome = await install_kat_once(target, jid, decision)
        else:
            plan, nodes = await read_kat_snapshot(target, kind)
        job['proxy_snapshot'] = {'backend':'kat', 'kernel_record':plan['core'],
            'instances':[{'unit':n['unit'],'config':n['path'],'inbound':n['index'],'state':n['state']} for n in nodes],
            'claim':'configuration files only; connectivity/effective credentials not verified'}
        if nodes:
            output, complete = kat_proxy.render(kind, endpoint[0], nodes)
        else:
            output, complete = '未发现所选Kat协议；本次仅完成只读检查，没有安装或修改。', True
        if installing:
            complete = complete and not outcome and all(n['state'] == 'active' for n in nodes)
            if outcome:
                output = outcome + '以下仅为已回读的当前配置，不代表安装成功。\n' + output
            else:
                output = ('Kat新安装后只读回读（非连通性测试）。\n' if complete else 'Kat安装后存在停止/unsupported状态，未宣称成功。\n') + output
        offer = not installing and not kat_proxy.is_installed(kind, plan, nodes)
        if offer:
            try:
                kat_proxy.require_installable(plan)
                check_kat_target(decision)
            except kat_proxy.KatError as exc:
                offer = False
                output += '\n' + str(exc)
        job.update(status='done' if complete else 'failed', log=output, target=action)
        if nodes:
            try:
                root = kind_result_dir(s, kind)
                root.mkdir(parents=True, exist_ok=True, mode=0o700)
                path = root/(jid+'.txt')
                with path.open('x', encoding='utf-8') as handle:
                    os.chmod(path, 0o600)
                    handle.write(output)
                job['proxy_report_path'] = str(path)
            except Exception:
                job['artifact_error'] = 'Kat完整历史报告未能保存；未重新运行或伪造历史'
        await proxy_delivery(job, send_kat_output(bot, chat_id, output))
        if offer and not job.get('delivery_error'):
            await proxy_delivery(job, offer_kat_install(bot, chat_id, s, kind, requester, binding=decision, plan=plan))
        if job.get('tool_source'):
            async def send_source():
                await bot.send_message(chat_id, tool_source_html(job), parse_mode=ParseMode.HTML, disable_web_page_preview=True)
            await proxy_delivery(job, send_source())
    except asyncio.CancelledError:
        if not job.get('delivery_error'):
            job.update(status='failed', log='Kat任务已取消；若已发出安装则结果未知，不自动重试，请只读检查', target=action)
        raise
    except Exception as exc:
        message = str(exc) if isinstance(exc, (kat_proxy.KatError, tool_sources.SourceError)) else 'Kat任务未完成；请只读检查，不回退旧后端或自动重试'
        job.update(status='failed', log=message, target=action)
        await proxy_delivery(job, bot.send_message(chat_id, '❌ '+message))
    finally:
        finish_job(jid, key)


async def snell_readback(s, code, out, *, new_install=False, expected_port=''):
    if new_install:
        code, out = await run_subprocess(ssh_args(s, snapshot_command('snell'), tty=False),
                                         timeout=90, env=ssh_env_for(s), stdout_only_codes=(SNAPSHOT_EXIT,))
    if code != SNAPSHOT_EXIT:
        raise ProxyReadError('新装未回读到有效配置' if new_install else ('未安装，暂无配置' if code == 10 else READ_ERROR))
    files = parse_snapshot('snell', out)
    host = s['ssh']['host']
    render_snapshot('snell', host, files)  # Validate before invoking even local -v.
    version_code, version_out = await run_subprocess(
        ssh_args(s, snell_version_command(), tty=False), timeout=15, env=ssh_env_for(s), stdout_only_codes=(0,))
    return render_snapshot('snell', host, files, version_out if version_code == 0 else '',
                           new_install=new_install, expected_port=expected_port)


async def run_proxy_tool_task(bot, chat_id, s, jid, kind, action, mode=None, requester=None, install_ticket=None):
    if kind in kat_proxy.KINDS:
        return await run_kat_task(bot, chat_id, s, jid, kind, action, requester, install_ticket)
    key = (server_id(s), kind)
    job = JOBS[jid]
    try:
        if kind != 'snell' or action not in ('view', 'ensure', 'install'):
            job.update(status='failed', log='未知代理操作，未执行远程命令')
            return
        tool = proxy_tool_config(kind)
        endpoint = proxy_endpoint(s)
        target = pinned_proxy_server(s, endpoint)
        code, out = await run_subprocess(ssh_args(target, snapshot_command(kind), tty=False),
                                         timeout=300, env=ssh_env_for(target), stdout_only_codes=(SNAPSHOT_EXIT,))
        new_install, outcome, port = False, '', ''
        if code == 10 and action != 'view':
            port = os.environ.get('GUKO_SNELL_DEFAULT_PORT', '').strip()
            if port and (not re.fullmatch('[0-9]{1,5}', port) or not 1 <= int(port) <= 65535):
                raise ProxyReadError('Snell 默认端口不合法，已停止')
            source = await resolve_tool(jid, tool_sources.script_source, kind)
            # Existing traces appearing during resolution bypass the manager.
            remote = remote_command(kind, action, tool['script_url'], proxy_answers(kind, port, mode),
                                    endpoint[0], mode, port, source=source)
            if proxy_endpoint(s) != endpoint:
                raise ProxyReadError('SSH 目标变化，已拒绝安装')
            try:
                code, out = await run_subprocess(ssh_args(target, remote, tty=False), timeout=1800,
                                                env=ssh_env_for(target), stdout_only_codes=(SNAPSHOT_EXIT,))
            except Exception:
                code, out = None, ''
            new_install = code != SNAPSHOT_EXIT
            if new_install:
                job['exit_code'] = code
                if code in (None, 124, 137, 255):
                    outcome = 'Snell 安装结果未知；不自动重试。'
                elif code != 0:
                    outcome = f'Snell 安装命令退出码 {code}；不自动重试。'
        try:
            output = await snell_readback(target, code, out, new_install=new_install, expected_port=port)
        except Exception as exc:
            reason = str(exc) if isinstance(exc, ProxyReadError) else '只读核验未完成'
            raise ProxyReadError(outcome + reason) from None
        if new_install:
            title = outcome or '新配置、端口和版本已核验；未核实服务启动或连通性'
        else:
            title = '当前配置'
        output = title + '\n' + output.split('\n', 1)[1]
        job.update(status='failed' if outcome else 'done', log=output, target=action)
        try:
            preserve_tool_output(s, jid, kind, output)
        except Exception:
            job['artifact_error'] = 'Snell 报告保存失败；执行状态保留'
        async def deliver_snell():
            msg = ('❌ ' if outcome else '✅ ') + safe(s.get('name')) + ' ' + format_proxy_config_html(output)
            if len(msg) <= 3500:
                await send_long_text(bot, chat_id, msg, parse_mode=ParseMode.HTML)
            else:
                await send_original_output(bot, chat_id, output, job=job)
        await proxy_delivery(job, deliver_snell())
    except asyncio.CancelledError:
        if not job.get('delivery_error'):
            job.update(status='failed', log='Snell 任务已取消；若已发出安装则结果未知，请只读检查，不自动重试', target=action)
        raise
    except Exception as exc:
        message = str(exc) if isinstance(exc, (ProxyReadError, tool_sources.SourceError)) else 'Snell 任务未完成；请只读检查，不自动重试'
        job.update(status='failed', log=message, target=action)
        await proxy_delivery(job, bot.send_message(chat_id, '❌ Snell：' + message))
    finally:
        finish_job(jid, key)


def preserve_tool_output(s, jid, kind, output):
    job = JOBS[jid]
    if not isinstance(output, str):
        raise ValueError('Tool output is not UTF8 text')
    body = output.encode('utf-8', errors='strict')
    if len(body) > ANSI_MAX_BYTES:
        raise ValueError('Tool output exceeds safety limit')
    try:
        root = kind_result_dir(s, kind) / hashlib.sha256(str(jid).encode()).hexdigest()[:24]
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = root / 'original-output.txt'
        with path.open('x', encoding='utf-8') as handle:
            os.chmod(path, 0o600)
            handle.write(output)
        job['raw_path'] = str(path)
    except Exception:
        job['artifact_error'] = '原始输出存档失败；检测执行状态未被替换'


async def send_original_output(bot, chat_id, output, *, job=None):
    # Untrusted text is HTML escaped. No three-chunk truncation, no guessed
    # business boundaries; used only when optional image/link extraction fails.
    plain = strip_ansi(output)
    if len(plain) > 3500 and hasattr(bot, 'send_document'):
        try:
            await bot.send_document(chat_id, document=io.BytesIO(plain.encode()), filename='GUKO-output.txt')
            return True
        except Exception:
            if job is not None:
                job['delivery_error'] = '原始报告文件发送失败；执行状态/存档保留'
            return False
    for start in range(0, len(plain), 500):
        try:
            await bot.send_message(chat_id, '<pre>'+safe(plain[start:start+500])+'</pre>', parse_mode=ParseMode.HTML)
        except asyncio.CancelledError:
            raise
        except Exception:
            if job is not None:
                job['delivery_error'] = '原始报告发送未完成；执行状态/存档保留'
            return False
    return True


def _measurement_issue(job, field, message):
    previous = job.get(field)
    job[field] = trim_log(f'{previous}；{message}' if previous else message, 1000)


def _measurement_cancelled(job):
    if job.get('status') in ('done', 'inconclusive', 'failed'):
        _measurement_issue(job, 'delivery_error', '任务后处理被取消，报告交付可能不完整')
    else:
        job['status'] = 'cancelled'


def _archive_measurement(s, jid, kind, output):
    # Storage failures (including size limits) never decide the tool outcome.
    try:
        preserve_tool_output(s, jid, kind, output)
    except Exception as exc:
        _measurement_issue(JOBS[jid], 'artifact_error', f'原输出存档失败：{type(exc).__name__}')


async def _measurement_message(job, bot, chat_id, text):
    try:
        await bot.send_message(chat_id, text, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    except Exception as exc:
        detail = type(exc).__name__ if job.get('kind') == 'gb5' else repr(exc)
        _measurement_issue(job, 'delivery_error', f'消息发送失败：{detail}')


async def _measurement_original(job, bot, chat_id, text):
    try:
        sent = await send_original_output(bot, chat_id, text, job=job)
        if not sent and not job.get('delivery_error'):
            job['delivery_error'] = '原报告未能完整发送'
        return sent
    except Exception as exc:
        _measurement_issue(job, 'delivery_error', f'原报告发送失败：{type(exc).__name__}')
        return False


async def _measurement_image(bot, chat_id, s, jid, kind, suffix, label, render):
    """One disposable local image; either storage or delivery can fail alone."""
    job = JOBS[jid]
    try:
        with tempfile.TemporaryDirectory(prefix=f'guko-{kind}-') as td:
            image = Path(td) / ('report' + suffix)
            await render(image)
            try:
                saved = persist_result_file(s, kind, image, suffix, clear=False, jid=jid)
                if not saved:
                    raise OSError('empty artifact')
                job.setdefault('media_paths', []).append(saved)
                if kind == 'gb5':
                    job['media_path'] = saved
            except Exception as exc:
                _measurement_issue(job, 'artifact_error', f'{label}图片存档失败：{type(exc).__name__}')
            try:
                await send_telegram_photo(bot, chat_id, image)
            except Exception as exc:
                _measurement_issue(job, 'delivery_error', f'{label}图片发送失败：{type(exc).__name__}')
    except Exception as exc:
        _measurement_issue(job, 'render_error', f'{label}图片生成失败：{type(exc).__name__}')


async def run_tcpquality_task(bot, chat_id, s, jid, mode='v4'):
    key = (server_id(s), 'tcpq')
    job = JOBS[jid]
    try:
        config = tcpquality_mode(mode)
        if config['family'] == 'v6' and not server_has_ipv6(s):
            raise RuntimeError('这台服务器没有配置 IPv6')
        label = config['label']
        source = await resolve_tool(jid, tool_sources.tcp_source)
        remote = tcpquality_remote_command(mode, source)
        code, out = await run_subprocess(
            ssh_args(s, remote, tty=False), timeout=7200 if mode == 'all' else 3600,
            env=ssh_env_for(s),
        )
        job.update(exit_code=code, log=out, selected=label, target=mode, media_paths=[])
        report = tcpquality_url(out) if config['report_required'] else None
        job['report_url'] = report
        _archive_measurement(s, jid, 'tcpq', out)
        title = f"{safe(s.get('name'))} TCPQuality"
        if not config['report_required']:
            clean = tcpquality_text_output(out)
            if code != 0 or not clean:
                job['status'] = 'failed'
                if not clean:
                    job['extraction_error'] = '未收到回程线路文本'
                await _measurement_message(job, bot, chat_id,
                    f'❌ {title} {safe(label)}失败，退出码 <code>{code}</code>。\n'
                    f'<pre>{safe(trim_log(clean or "未收到回程线路文本"))}</pre>')
                return
            job['status'] = 'done'
            await _measurement_message(job, bot, chat_id,
                f"✅ {title} 完成：{safe(label)}\n\n{script_command_html('tcpq', mode=mode, source=source)}")
            await _measurement_original(job, bot, chat_id, clean)
            return
        if not report:
            job.update(status='failed', extraction_error='未提取到官方报告URL，无法核实检测结果')
            await _measurement_message(job, bot, chat_id,
                f'⚠️ {title} 退出码 {code}；未提取到报告链接，无法核实检测结果。')
            await _measurement_original(job, bot, chat_id, out)
            return

        # Keep upstream's partial, already-published reports on subtest errors.
        # Timeout/signal/SSH disconnect is not a successful execution.
        interrupted = not 0 <= code < 124
        job['status'] = 'failed' if interrupted else 'done'
        for section in config['sections']:
            url = f'{report}.png?section={section}'
            await _measurement_image(bot, chat_id, s, jid, 'tcpq', f'-{section}.png', section,
                                     lambda png: fetch_tcpquality_png(url, png))
        msg = (f'✅ {title} 完成：{safe(label)}' if code == 0 else
               f'⚠️ {title} 退出码 {code}，仅保留已生成的报告：{safe(label)}')
        msg += f"\n\n{safe(report)}\n\n{script_command_html('tcpq', mode=mode, source=source)}"
        if job.get('render_error'):
            msg += '\n\n部分报告图未生成：' + safe(job['render_error'])
        if job.get('delivery_error'):
            msg += '\n\n' + safe(job['delivery_error'])
        await _measurement_message(job, bot, chat_id, msg)
    except asyncio.CancelledError:
        _measurement_cancelled(job)
        raise
    except Exception as exc:
        if job.get('status') == 'done':
            _measurement_issue(job, 'delivery_error', f'报告交付未完成：{type(exc).__name__}')
        else:
            job.update(status='failed', target=mode)
            job.setdefault('log', repr(exc))
            await _measurement_message(job, bot, chat_id,
                f"❌ {safe(s.get('name'))} TCPQuality 任务失败：<code>{safe(exc)}</code>")
    finally:
        finish_job(jid, key)


async def run_ip_quality_task(bot, chat_id, s, jid, ip_mode='4'):
    key = (server_id(s), 'ipq')
    job = JOBS[jid]
    try:
        endpoint = ssh_endpoint(s)
        source = await resolve_tool(jid, tool_sources.script_source, 'ipq')
        remote = '(' + IPV6_PROBE_COMMAND + '); ' + ipquality_remote_command(ip_mode, source=source)
        # A prefix seen while reading is never a completion signal, even for -4.
        code, out, _ = await run_until_report(
            ssh_args(s, remote, tty=False), timeout=1800 if ip_mode == '46' else 900,
            env=ssh_env_for(s), wait_for_exit=True,
        )
        job.update(exit_code=code, log=out, ip_mode=nq_ip_mode_text(ip_mode), media_paths=[])
        _archive_measurement(s, jid, 'ipq', out)
        ipv6_status = None
        try:
            ipv6_status = update_ipv6_from_output(s, out, expected_endpoint=endpoint)
        except Exception as exc:
            _measurement_issue(job, 'artifact_error', f'IPv6 状态更新失败：{type(exc).__name__}')
        reports = ipquality_ansi_reports(out)
        if ip_mode == '4':
            reports = reports[:1]
        # The upstream conditional IPv6 check can itself exit 1. Require
        # complete report evidence even on exit 0; never promote arbitrary text.
        missing_v6 = ipv6_status is not None and not ipv6_status[0]
        required = 2 if ip_mode == '46' and not missing_v6 else 1
        if len(reports) < required:
            job['extraction_error'] = f'仅核实 {len(reports)}/{required} 份完整 IP 质量报告'
        completed = code in (0, 1) and len(reports) >= required
        job['status'] = 'done' if completed else 'failed'
        result = '完成' if completed else f'未完成（退出码 {code}）'
        message = f"{'✅' if completed else '⚠️'} {safe(s.get('name'))} IP质量{result}（{safe(job['ip_mode'])}）\n"
        if not reports:
            message += '未识别到完整报告，无法核实检测结果。'
        for index, (url, raw_report) in enumerate(reports, 1):
            await _measurement_image(bot, chat_id, s, jid, 'ipq', f'-{index}.png', f'第 {index} 份',
                                     lambda png: render_ansi_png(raw_report, png, kind='ip'))
            message += (safe(url) if url else f'第 {index} 份报告：上游未提供公开链接。') + '\n'
        if len(reports) == 1 and required == 2:
            message += '\n双栈模式仅收到一份完整报告，另一协议未核实。'
        if reports:
            message += f"\n\n{script_command_html('ipq', ip_mode=ip_mode, source=source)}"
        if job.get('render_error') or job.get('delivery_error') or job.get('extraction_error'):
            for field in ('render_error', 'delivery_error'):
                if job.get(field):
                    message += '\n' + safe(job[field])
            if out.strip() and not await _measurement_original(job, bot, chat_id, out):
                message += '\n原始输出未能完整发送。'
        if missing_v6:
            message += '\n\n⚠️ 没有可用 IPv6，已更新服务器 IP 状态；本次仅测试 IPv4。'
        await _measurement_message(job, bot, chat_id, message)
    except asyncio.CancelledError:
        _measurement_cancelled(job)
        raise
    except Exception as exc:
        if job.get('status') == 'done':
            _measurement_issue(job, 'delivery_error', f'报告交付未完成：{type(exc).__name__}')
        else:
            job.update(status='failed')
            job.setdefault('log', repr(exc))
            await _measurement_message(job, bot, chat_id,
                f"❌ {safe(s.get('name'))} IP质量任务失败：<code>{safe(exc)}</code>")
    finally:
        finish_job(jid, key)


async def fetch_checkplace_svg_from_json(category, json_path):
    # Check.Place rejects replayed/masked JSON from nodequality.com exports, so this
    # is only a best-effort fallback for future unmasked JSON cases. Normal path
    # should parse the SVG printed by the live sub-script stdout.
    if not json_path.exists() or json_path.stat().st_size <= 0:
        return None
    script = (
        "json_file=$1; category=$2; "
        "curl -s -X POST https://upload.check.place "
        "-d type=$category --data-urlencode json@$json_file --data-urlencode content="
    )
    code, text = await run_subprocess(['bash', '-lc', script, 'bash', str(json_path), category], timeout=60)
    if code != 0:
        return None
    m = re.search(r'https://Report\.Check\.Place/[^\s<>"]+\.svg', text)
    return m.group(0) if m else None


def report_log_from_nodequality_url(text):
    token = None
    nq = nodequality_url(text)
    if nq:
        token = nq.rstrip('/').split('/')[-1]
    return f"https://api.nodequality.com/api/v1/record/{token}" if token else None


def nodequality_token(text):
    nq = nodequality_url(text)
    return nq.rstrip('/').split('/')[-1] if nq else None


async def upload_nodequality_result_from_remote(s):
    """Re-upload exactly like official NodeQuality.sh: base64(result.zip) as raw POST body."""
    remote = r'''set -e
z=""
for d in $(ls -td /root/.nodequality* /tmp/.nodequality* 2>/dev/null); do
  if [ -s "$d/result.zip" ]; then z="$d/result.zip"; break; fi
done
[ -n "$z" ] || exit 2
# Official NodeQuality.sh does: base64 result.zip | curl --data-binary @-
base64 "$z" | curl -fsS -X POST --data-binary @- https://api.nodequality.com/api/v1/record
'''
    code, out = await run_subprocess(ssh_args(s, remote, tty=False), timeout=120, env=ssh_env_for(s))
    if code != 0:
        return None
    return nodequality_url(out)


async def recover_report_links_from_remote(s, selected):
    cats = []
    for label, cat, bit in [('硬件', 'hardware', 1), ('IP质量', 'ip', 2), ('网络', 'net', 4), ('回程', 'backroute', 8)]:
        if selected & bit:
            cats.append((label, cat))
    if not cats:
        return []
    remote = """td=$(mktemp -d /tmp/nqrecover.XXXXXX)
for d in $(ls -td /root/.nodequality* /tmp/.nodequality* 2>/dev/null); do
  r=\"$d/BenchOs/result\"
  [ -d \"$r\" ] || { [ -s \"$d/result.zip\" ] && unzip -oq \"$d/result.zip\" -d \"$td\" && r=\"$td\" || continue; }
  for pair in hardware:hardware_quality.json ip:ip_quality.json net:net_quality.json backroute:backroute_trace.json; do
    cat=${pair%%:*}; fn=${pair#*:}; p=\"$r/$fn\"
    [ -s \"$p\" ] && printf '%s\t%s\n' \"$cat\" \"$p\"
  done
done || true"""
    code, out = await run_subprocess(ssh_args(s, remote, tty=False), timeout=30, env=ssh_env_for(s))
    if code != 0:
        return []
    mapping = {}
    for line in out.splitlines():
        if '\t' not in line:
            continue
        cat, path = line.split('\t', 1)
        mapping.setdefault(cat, path)
    recovered = []
    with tempfile.TemporaryDirectory() as td:
        for label, cat in cats:
            rp = mapping.get(cat)
            if not rp:
                continue
            local = Path(td) / f'{cat}.json'
            scp_args = scp_from_args(s, rp, str(local), inv=load_inventory())
            c, scp_out = await run_subprocess(scp_args, timeout=60, env=ssh_env_for(s))
            if c != 0:
                c, data = await run_subprocess(ssh_args(s, f"cat {shlex.quote(rp)}", tty=False), timeout=60, env=ssh_env_for(s))
                if c != 0:
                    continue
                local.write_text(data)
            try:
                u = await fetch_checkplace_svg_from_json(cat, local)
            except Exception:
                u = None
            if u:
                recovered.append((label, u))
    return recovered


def canonical_geekbench5_url(text):
    match = re.search(r'https://browser\.geekbench\.com/v5/cpu/([0-9]+)(?=$|[\s/?#<>])', str(text or ''), re.I)
    return f'https://browser.geekbench.com/v5/cpu/{match.group(1)}' if match else None


def sanitize_geekbench5_output(text):
    # Remove terminal hyperlink targets and embedded styling before matching.
    # Keep the public result ID only, regardless of query ordering or key case.
    clean = strip_osc(strip_ansi(str(text or '')))
    clean = re.sub(r'(https?://browser\.geekbench\.com/v5/cpu/[0-9]+)(?:/claim\b|[?#])\S*',
                   r'\1', clean, flags=re.I)
    return re.sub(r'(?i)(?:/claim\?|[?&](?:claim|key)=)\S*', '', clean)


def parse_geekbench5_scores(text):
    clean = strip_ansi(sanitize_geekbench5_output(text))
    scores = {}
    patterns = {
        'single': r'Single-Core Score\s+(\d+)',
        'multi': r'Multi-Core Score\s+(\d+)',
    }
    for key, pat in patterns.items():
        m = re.search(pat, clean, re.I)
        if m:
            scores[key] = m.group(1)
    url = canonical_geekbench5_url(clean)
    if url:
        scores['url'] = url
    return scores


def fetch_geekbench5_csv_scores(result_url):
    url = canonical_geekbench5_url(result_url)
    if not url:
        raise ValueError('invalid Geekbench 5 result URL')
    request = urllib.request.Request(
        url + '.csv',
        headers={'User-Agent': 'GUKO/Geekbench5'},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        raw = response.read(65536).decode('utf-8', errors='replace')
    rows = {}
    for row in csv.reader(raw.splitlines()):
        if len(row) >= 2 and row[0] not in rows:
            rows[row[0]] = row[1]
    single = str(rows.get('Single-Core') or '').strip()
    multi = str(rows.get('Multi-Core') or '').strip()
    if not single.isdigit() or not multi.isdigit():
        raise ValueError('Geekbench 5 CSV does not contain valid scores')
    return {
        'url': url,
        'single': single,
        'multi': multi,
        'model': str(rows.get('Model') or '').strip(),
        'processor': str(rows.get('Processor') or '').strip(),
        'platform': str(rows.get('Platform') or '').strip(),
    }

def gb5_result_image(s, scores, out_png):
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    width, height = 940, 520
    background = (245, 247, 250)
    white = (255, 255, 255)
    dark = (30, 41, 59)
    muted = (100, 116, 139)
    line = (226, 232, 240)
    blue = (47, 111, 191)
    blue_track = (219, 234, 254)
    green = (22, 163, 74)
    green_track = (220, 252, 231)
    try:
        font_title = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 28)
        font_summary = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 28)
        font_score = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 82)
        font_label = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 24)
    except Exception:
        font_title = font_summary = font_score = font_label = ImageFont.load_default()

    single = str(scores.get('single') or '-')
    multi = str(scores.get('multi') or '-')
    image = Image.new('RGB', (width, height), background)
    draw = ImageDraw.Draw(image)

    draw.rounded_rectangle([24, 20, width - 24, 275], radius=18, fill=white, outline=line, width=2)
    draw.text((55, 42), 'Geekbench 5 Score', fill=muted, font=font_title)
    draw.line([width // 2, 82, width // 2, 245], fill=line, width=2)
    draw.text((235, 115), single, fill=dark, font=font_score, anchor="ma")
    draw.text((705, 115), multi, fill=dark, font=font_score, anchor="ma")
    draw.text((235, 238), 'Single-Core Score', fill=muted, font=font_label, anchor="ma")
    draw.text((705, 238), 'Multi-Core Score', fill=muted, font=font_label, anchor="ma")

    try:
        single_value = max(0, int(single))
        multi_value = max(0, int(multi))
    except ValueError:
        single_value = multi_value = 0
    score_max = max(single_value, multi_value, 1)
    bar_left = 245
    bar_width = 520
    bar_height = 18
    single_fill = max(bar_height, round(bar_width * single_value / score_max))
    multi_fill = max(bar_height, round(bar_width * multi_value / score_max))

    draw.rounded_rectangle([24, 300, width - 24, 495], radius=18, fill=white, outline=line, width=2)
    draw.text((55, 322), 'Benchmark Summary', fill=dark, font=font_summary)
    for label, value, top, fill_width, track, fill in (
        ('Single-Core', single, 390, single_fill, blue_track, blue),
        ('Multi-Core', multi, 455, multi_fill, green_track, green),
    ):
        draw.text((55, top - 9), label, fill=muted, font=font_label)
        draw.rounded_rectangle(
            [bar_left, top, bar_left + bar_width, top + bar_height],
            radius=bar_height // 2,
            fill=track,
        )
        draw.rounded_rectangle(
            [bar_left, top, bar_left + min(bar_width, fill_width), top + bar_height],
            radius=bar_height // 2,
            fill=fill,
        )
        draw.text((875, top - 10), value, fill=dark, font=font_label, anchor='ra')

    image.save(out_png, quality=95)
    return out_png


GB5_CLEANUP_OK = '__GUKO_GB5_CLEANED__'
GB5_CLEANUP_FAILED = '__GUKO_GB5_RETAINED__'
GB5_OOM_NOTICE = '系统 OOM 计数在测试期间增加，无法据此确认 Geekbench 被终止。'


def _gb5_bundle(token):
    if not re.fullmatch('[0-9a-f]{32}', token):
        raise ValueError('无效的 GB5 任务目录标识')
    return '/root/guko-gb5.' + token


# Only an exact path in this task's newly created private directory may be
# disabled. Unreadable/malformed tables are not evidence that swap is inactive.
_GB5_SWAP_STATE = r'''
swap_state() {
    LC_ALL=C awk -v target="$swapfile" '
        NR == 1 { header = ($1 == "Filename" && $2 == "Type"); next }
        NF < 5 { invalid = 1 }
        $1 == target { active = 1 }
        END { if (!header || invalid) exit 1; print active ? "active" : "inactive" }
    ' /proc/swaps
}
'''

_GB5_CLEANUP = r'''
remove_bundle() {
    if [ -n "$swapfile" ]; then
        state=$(swap_state) || return 1
        if [ "$state" = active ]; then
            [ "$swap_owned" = 1 ] && [ -f "$swapfile" ] && [ ! -L "$swapfile" ] || return 1
            timeout -k 5 45 swapoff "$swapfile" || return 1
            state=$(swap_state) || return 1
        fi
        [ "$state" = inactive ] || return 1
    fi
    rm -rf -- "$bundle"
}
cleanup() {
    status=$?
    trap - EXIT
    trap '' HUP INT TERM
    if remove_bundle; then
        printf '\n%s\n' __CLEANED__
    else
        printf '\n%s %s\n' __RETAINED__ "$bundle/geekbench5.swap"
    fi
    exit "$status"
}
'''.replace('__CLEANED__', GB5_CLEANUP_OK).replace('__RETAINED__', GB5_CLEANUP_FAILED)


def gb5_remote_command(source, *, token=None):
    version = source['version']
    if not re.fullmatch(r'5\.[0-9]+\.[0-9]+', version):
        raise tool_sources.SourceError('不是可确认的Geekbench 5正式包，已停止。')
    bundle = _gb5_bundle(token if token is not None else os.urandom(16).hex())
    return (
        'set -e; umask 077; export TERM=xterm-256color; cd /root; '
        'case "$(uname -m)" in x86_64|amd64) :;; *) echo "GUKO: GB5 unsupported architecture"; exit 65;; esac; '
        + 'bundle=' + shlex.quote(bundle) + '; swapfile=; swap_owned=0; '
        + _GB5_SWAP_STATE + _GB5_CLEANUP
        + 'mkdir -m 700 -- "$bundle"; trap cleanup EXIT; trap \'exit 130\' HUP INT TERM; '
        + tool_sources.shell_download(source, '"$bundle/package.tar.gz"')
        + 'mkdir "$bundle/bench"; tar -xzf "$bundle/package.tar.gz" -C "$bundle/bench"; '
        + 'd="$bundle/bench/Geekbench-' + version + '-Linux"; '
        + '[ -x "$d/geekbench5" ] || exit 65; '
        + "mem_available_kb=$(awk '/MemAvailable:/ {print $2}' /proc/meminfo); "
        "swap_free_kb=$(awk '/SwapFree:/ {print $2}' /proc/meminfo); "
        "memory_headroom_kb=$((${mem_available_kb:-0} + ${swap_free_kb:-0})); "
        'if [ $memory_headroom_kb -lt 1500000 ]; then '
        'command -v timeout >/dev/null && command -v swapoff >/dev/null || exit 65; '
        'swapfile="$bundle/geekbench5.swap"; '
        '[ ! -e "$swapfile" ] && [ ! -L "$swapfile" ] && [ "$(swap_state)" = inactive ] || exit 65; '
        '(fallocate -l 2G "$swapfile" 2>/dev/null || dd if=/dev/zero of="$swapfile" bs=1M count=2048 status=none); '
        'chmod 600 "$swapfile"; mkswap "$swapfile" >/dev/null; swap_owned=1; swapon "$swapfile"; fi; '
        + "oom_before=$(awk '$1 == \"oom_kill\" {print $2}' /proc/vmstat 2>/dev/null || :); "
        + 'set +e; "$d/geekbench5" --upload 2>&1; rc=$?; '
        + "oom_after=$(awk '$1 == \"oom_kill\" {print $2}' /proc/vmstat 2>/dev/null || :); "
        + 'if [ -n "$oom_before" ] && [ -n "$oom_after" ] && [ "$oom_after" -gt "$oom_before" ]; '
        + 'then echo ' + shlex.quote(GB5_OOM_MARKER) + '; fi; exit $rc'
    )


async def _gb5_verify_cleanup(job, args, env, token):
    # Lost trap receipt: re-use the exact endpoint, never replay the benchmark,
    # remove files or disable swap from a second (potentially racing) session.
    bundle = _gb5_bundle(token)
    check = (_GB5_SWAP_STATE + 'bundle=' + shlex.quote(bundle) + '; swapfile="$bundle/geekbench5.swap"; '
             '[ "$(swap_state)" = inactive ] && [ ! -e "$bundle" ] && [ ! -L "$bundle" ] '
             '&& echo ' + GB5_CLEANUP_OK + ' || exit 66')
    job['cleanup_error'] = f'GB5 临时目录或 swap 未确认清理，请人工核实：{bundle}/geekbench5.swap'
    try:
        code, out = await run_subprocess([*args[:-1], check], timeout=20, env=env)
        if code == 0 and GB5_CLEANUP_OK in out.splitlines():
            job.pop('cleanup_error', None)
    except Exception:
        pass  # An unreachable check is unknown, not proof of cleanup.


async def run_gb5_task(bot, chat_id, s, jid):
    key = (server_id(s), 'gb5')
    job = JOBS[jid]
    try:
        source = await resolve_tool(jid, tool_sources.gb5_source)
        token = os.urandom(16).hex()
        remote = gb5_remote_command(source, token=token)
        args, env = ssh_args(s, remote, tty=False), ssh_env_for(s)
        try:
            code, out = await run_subprocess(args, timeout=3600, env=env)
        except (Exception, asyncio.CancelledError):
            await _gb5_verify_cleanup(job, args, env, token)
            raise
        # This is the only copy ever passed into the job, storage, parser or TG.
        out = sanitize_geekbench5_output(out)
        oom = GB5_OOM_MARKER in out
        out = out.replace(GB5_OOM_MARKER, GB5_OOM_NOTICE)
        cleaned = out.endswith('\n' + GB5_CLEANUP_OK + '\n')
        if cleaned:
            out = out.removesuffix('\n' + GB5_CLEANUP_OK + '\n')
        retained = GB5_CLEANUP_FAILED in out
        if retained:
            job['cleanup_error'] = f'GB5 清理失败，已保留任务目录，请人工核实：{_gb5_bundle(token)}/geekbench5.swap'
        scores = parse_geekbench5_scores(out)
        urls = [url for u in extract_urls(out) if (url := canonical_geekbench5_url(u))]
        if urls:
            scores['url'] = urls[-1]
        completed = code == 0 and bool(scores.get('url'))
        job.update(status='done' if completed else 'failed', exit_code=code, log=out,
                   media_paths=[], report_url=scores.get('url'))
        if not scores.get('url'):
            job['extraction_error'] = '未提取到 Geekbench 5 官方结果链接'
        _archive_measurement(s, jid, 'gb5', out)
        if not retained and not cleaned:
            await _gb5_verify_cleanup(job, args, env, token)
        title = f"{safe(s.get('name'))} GB5"
        notice = '\n⚠️ ' + GB5_OOM_NOTICE if oom else ''
        if job.get('cleanup_error'):
            notice += '\n⚠️ ' + safe(job['cleanup_error'])
        if not completed:
            reason = '未拿到结果链接' if not scores.get('url') else '任务未完整结束'
            await _measurement_message(job, bot, chat_id,
                f'❌ {title} {reason}（退出码 {code}）{notice}\n<pre>{safe(trim_log(out, 2600))}</pre>')
            return
        if not (scores.get('single') and scores.get('multi')):
            try:
                scores.update(await asyncio.to_thread(fetch_geekbench5_csv_scores, scores['url']))
            except Exception as exc:
                job['extraction_error'] = f'可选评分提取失败：{type(exc).__name__}'
        if scores.get('single') and scores.get('multi'):
            async def render(path):
                gb5_result_image(s, scores, path)
            await _measurement_image(bot, chat_id, s, jid, 'gb5', '.jpg', 'GB5 评分', render)
            if job.get('render_error') or job.get('delivery_error'):
                await _measurement_original(job, bot, chat_id, out)
        await _measurement_message(job, bot, chat_id, f"✅ {title} 完成\n{safe(scores['url'])}{notice}")
    except asyncio.CancelledError:
        _measurement_cancelled(job)
        raise
    except Exception as exc:
        # Transport exceptions may include unfiltered remote output. Only echo
        # fixed source diagnostics, never arbitrary exception payloads.
        detail = str(exc) if isinstance(exc, tool_sources.SourceError) else type(exc).__name__
        if job.get('status') == 'done':
            _measurement_issue(job, 'delivery_error', f'交付失败：{detail}')
        else:
            job.update(status='failed')
            job.setdefault('log', detail)
            warning = job.get('cleanup_error', '')
            await _measurement_message(job, bot, chat_id,
                f"❌ {safe(s.get('name'))} GB5任务失败：<code>{safe(detail)}</code>\n{safe(warning)}")
    finally:
        # Preserve the manual review path even on cancellation and in legacy
        # history readers which only retain the log tail for non-stream tasks.
        if job.get('cleanup_error'):
            job['log'] = (job.get('log') or '') + '\n' + job['cleanup_error']
        finish_job(jid, key)


def load_font(candidates, size):
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    return ImageFont.load_default()






def ansi_to_spans(text):
    palette = {
        30: (51, 65, 85), 90: (100, 116, 139),
        31: (220, 38, 38), 91: (220, 38, 38),
        32: (22, 163, 74), 92: (22, 163, 74),
        33: (202, 138, 4), 93: (202, 138, 4),
        34: (37, 99, 235), 94: (37, 99, 235),
        35: (192, 38, 211), 95: (192, 38, 211),
        36: (8, 145, 178), 96: (8, 145, 178),
        37: (30, 41, 59), 97: (15, 23, 42),
    }
    default = (30, 41, 59)
    spans = []
    color = default
    bold = False
    i = 0
    buf = ''
    while i < len(text):
        if text[i] == '\x1b' and i + 1 < len(text) and text[i + 1] == '[':
            m = re.match(r'\x1b\[([0-9;]*)m', text[i:])
            if m:
                if buf:
                    spans.append((buf, color, bold))
                    buf = ''
                codes = [int(x) if x else 0 for x in m.group(1).split(';')]
                if not codes:
                    codes = [0]
                for code in codes:
                    if code == 0:
                        color = default
                        bold = False
                    elif code == 1:
                        bold = True
                    elif code == 22:
                        bold = False
                    elif code in palette:
                        color = palette[code]
                i += len(m.group(0))
                continue
        buf += text[i]
        i += 1
    if buf:
        spans.append((buf, color, bold))
    return spans



def terminal_char_width(ch):
    o = ord(ch)
    if o == 0:
        return 0
    if o < 32 or 0x7f <= o < 0xa0:
        return 0
    # CJK / fullwidth ranges; enough for NextTrace Chinese geo/ISP labels.
    if (
        0x1100 <= o <= 0x115f or 0x2e80 <= o <= 0xa4cf or
        0xac00 <= o <= 0xd7a3 or 0xf900 <= o <= 0xfaff or
        0xfe10 <= o <= 0xfe19 or 0xfe30 <= o <= 0xfe6f or
        0xff00 <= o <= 0xff60 or 0xffe0 <= o <= 0xffe6
    ):
        return 2
    return 1


def terminal_text_width(text):
    return sum(terminal_char_width(ch) for ch in strip_ansi(text or ''))


def draw_terminal_spans(draw, x0, y, spans, *, cell_w, ascii_font, ascii_bold, cjk_font, cjk_bold):
    col = 0
    for text, color, bold in spans:
        for ch in text:
            w = terminal_char_width(ch)
            if w <= 0:
                continue
            is_cjk = w == 2
            font = (cjk_bold if bold else cjk_font) if is_cjk else (ascii_bold if bold else ascii_font)
            # Draw every glyph onto a fixed terminal grid. This keeps NextTrace's original column layout
            # while still letting CJK render with a CJK font.
            draw.text((x0 + col * cell_w, y), ch, fill=color, font=font)
            col += w

NEXTTRACE_MAX_COLS = 150
NEXTTRACE_PAGE_ROWS = 100
NEXTTRACE_MAX_PAGES = 5


def wrap_terminal_spans(spans, cols):
    """Split styled spans into rows of at most cols terminal cells, losing nothing."""
    rows, row, used = [], [], 0
    for text, color, bold in spans:
        part = ''
        for ch in text:
            width = terminal_char_width(ch)
            if used + width > cols:
                if part:
                    row.append((part, color, bold))
                rows.append(row)
                row, used, part = [], 0, ''
            part += ch
            used += width
        if part:
            row.append((part, color, bold))
    rows.append(row)
    return rows


def render_nexttrace_images(out, code, out_dir):
    """Draw the whole output as one or more pages. Blocking: call in a thread."""
    raw = (out or '').replace('\r\n', '\n').replace('\r', '\n')
    raw = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', lambda m: m.group(0) if m.group(0).endswith('m') else '', raw)
    lines = []
    for line in raw.split('\n'):
        if 'Generated by' in strip_ansi(line) or 'MapTrace URL:' in strip_ansi(line):
            continue
        lines.append(line.rstrip())
    while lines and not strip_ansi(lines[0]).strip():
        lines.pop(0)
    while lines and not strip_ansi(lines[-1]).strip():
        lines.pop()
    if not lines:
        lines = ['无输出']

    title_font = load_font([
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
    ], 42)
    mono_font = load_font([
        '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',
    ], 24)
    mono_bold = load_font([
        '/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf',
    ], 24)
    cjk_font = load_font([
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    ], 24)
    cjk_bold = load_font([
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',
    ], 24)

    dummy = Image.new('RGB', (1, 1))
    d0 = ImageDraw.Draw(dummy)
    char_w = max(13, int(d0.textlength('M', font=mono_font)))
    line_h = 34
    max_cols = min(NEXTTRACE_MAX_COLS, max(78, max(terminal_text_width(x) for x in lines)))
    W = max(1180, 2 * 68 + max_cols * char_w)
    rows = []
    for line in lines:
        plain = strip_ansi(line)
        header = plain.startswith('traceroute to') or 'hops max' in plain
        rows.extend((spans, header) for spans in wrap_terminal_spans(ansi_to_spans(line), max_cols))
        if len(rows) > NEXTTRACE_PAGE_ROWS * NEXTTRACE_MAX_PAGES:
            raise ValueError('NextTrace 输出超过绘图上限')
    pages = [rows[i:i + NEXTTRACE_PAGE_ROWS] for i in range(0, len(rows), NEXTTRACE_PAGE_ROWS)]

    bg = (248, 250, 252)
    panel = (255, 255, 255)
    border = (203, 213, 225)
    fg = (15, 23, 42)
    muted = (100, 116, 139)
    accent = (2, 132, 199)
    warn = (202, 138, 4)
    err = (220, 38, 38)

    paths = []
    for number, page in enumerate(pages, 1):
        H = 150 + len(page) * line_h + 42
        im = Image.new('RGB', (W, H), bg)
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((28, 24, W - 28, H - 28), radius=24, fill=panel, outline=border, width=2)
        d.rounded_rectangle((48, 44, W - 48, 118), radius=18, fill=(241, 245, 249), outline=(203, 213, 225), width=1)
        title = 'NextTrace' if len(pages) == 1 else f'NextTrace {number}/{len(pages)}'
        title_box = d.textbbox((0, 0), title, font=title_font)
        title_h = title_box[3] - title_box[1]
        title_y = 44 + (118 - 44 - title_h) / 2 - title_box[1]
        d.text((72, title_y), title, fill=accent, font=title_font)
        source_name = source_repo('nexttrace')
        source_w = d.textlength(source_name, font=mono_font)
        d.text((W - 72 - source_w, 72), source_name, fill=muted, font=mono_font)
        if code != 0:
            d.text((W - 260, 96), f'退出码 {code}', fill=warn, font=cjk_font)
        d.line((54, 126, W - 54, 126), fill=border, width=1)

        y = 148
        for spans, header in page:
            if header:
                d.rounded_rectangle((54, y - 4, W - 54, y + line_h - 2), radius=8, fill=(248, 250, 252), outline=(226, 232, 240), width=1)
            draw_terminal_spans(
                d, 68, y, spans,
                cell_w=char_w,
                ascii_font=mono_font,
                ascii_bold=mono_bold,
                cjk_font=cjk_font,
                cjk_bold=cjk_bold,
            )
            y += line_h
        # out_dir is owned by the task. Do not recreate it if the task was cancelled.
        path = Path(out_dir) / f'nexttrace-{number}.jpg'
        im.save(path, quality=95)
        paths.append(path)
    return paths


def nexttrace_prompt_text(s):
    return (
        f'🛣 <b>{safe(s.get("name"))} NextTrace</b>\n\n'
        '请直接发送要追踪的 <b>IP 或域名</b>。\n'
        '例如：<code>1.1.1.1</code> 或 <code>cloudflare.com</code>\n\n'
        '也可以用命令：<code>/nexttrace 服务器 目标IP或域名</code>'
    )


def format_nexttrace_output(s, target, out, code):
    clean = strip_ansi(out or '').replace('\r', '')
    lines = []
    for raw in clean.splitlines():
        line = raw.rstrip()
        if not line:
            continue
        skip = [
            'NextTrace', 'nali', 'MapTrace', 'IP Geo Data Provider',
            'traceroute to', 'Generated by', '请勿用于商业用途',
        ]
        if any(x.lower() in line.lower() for x in skip):
            continue
        lines.append(line)
    body = '\n'.join(lines).strip() or clean.strip() or '无输出'
    body = trim_log(body, 3200)
    title = f'🛣 <b>{safe(s.get("name"))} NextTrace</b> → <code>{safe(target)}</code>'
    if code != 0:
        title = '⚠️ ' + title + f'\n退出码：<code>{safe(code)}</code>'
    return title + '\n\n<pre>' + safe(body) + '</pre>'


async def execute_nexttrace(s, jid, target):
    # stderr may carry SSH notices; on success only stdout names the architecture.
    arch_code, arch = await run_subprocess(
        ssh_args(s, 'LC_ALL=C uname -m', tty=False), timeout=20, env=ssh_env_for(s), stdout_only_codes=(0,))
    if arch_code != 0 or not arch.strip():
        raise tool_sources.SourceError('NextTrace架构读取失败，已停止。')
    source = await resolve_tool(jid, tool_sources.nexttrace_source, arch.strip().splitlines()[-1].strip())
    # The quoted command is interpreted only after an owned directory exists.
    trace_cmd = '"$bundle/nexttrace" ' + shlex.quote(str(target))
    remote = (
        "set -eu; umask 077; export TERM=xterm-256color COLORTERM=truecolor CLICOLOR_FORCE=1 FORCE_COLOR=1; "
        'command -v script >/dev/null 2>&1 || exit 127; '
        'bundle=$(mktemp -d /tmp/guko-nexttrace.XXXXXXXX); export bundle; child=; '
        'cleanup(){ if [ -n "$child" ]; then kill -TERM "$child" 2>/dev/null || :; wait "$child" 2>/dev/null || :; fi; rm -rf "$bundle"; }; '
        "trap cleanup EXIT; trap 'exit 130' HUP INT TERM; "
        + tool_sources.shell_download(source['binary'], '"$bundle/nexttrace"')
        # Bounded remotely too: losing SSH must not leave the trace or its files behind.
        + 'chmod 700 "$bundle/nexttrace"; limit=; '
        + 'if command -v timeout >/dev/null 2>&1; then limit="timeout 270"; fi; '
        + '$limit script -qfec ' + shlex.quote(trace_cmd) + ' /dev/null 2>&1 & child=$!; '
        + 'set +e; wait "$child"; rc=$?; child=; exit "$rc"'
    )
    return await run_subprocess(ssh_args(s, remote, tty=False), timeout=300, env=ssh_env_for(s))


async def deliver_nexttrace(bot, chat_id, s, jid, target, out, code):
    job = JOBS[jid]
    delivered = False
    with tempfile.TemporaryDirectory(prefix='guko-nexttrace-', ignore_cleanup_errors=True) as td:
        images = []
        if strip_ansi(out).strip():
            try:
                images = await asyncio.to_thread(render_nexttrace_images, out, code, td)
            except Exception as exc:
                job['render_error'] = trim_log(str(exc) or type(exc).__name__, 300)
        saved = []
        for number, image in enumerate(images, 1):
            suffix = '.jpg' if len(images) == 1 else f'-{number}.jpg'
            path = archive_chart(s, 'nexttrace', jid, image, suffix, clear=number == 1)
            if path:
                saved.append(path)
        if saved:
            job.update(media_path=saved[0], media_paths=saved)
        try:
            for image in images:
                await send_telegram_photo(bot, chat_id, image)
            delivered = bool(images)
        except Exception as exc:
            job['delivery_error'] = f'图片发送失败：{type(exc).__name__}'
    if delivered:
        await notify_chart(bot, chat_id, jid, script_command_text('nexttrace', target=target, source=job.get('tool_source')))
        if code != 0:
            await notify_chart(bot, chat_id, jid, '提示：NextTrace 退出码不为 0，图片是已抓到的部分结果。')
        return
    await notify_chart(bot, chat_id, jid, format_nexttrace_output(s, target, out, code), parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    plain = strip_ansi(out).strip()
    if len(plain) > 3200:  # the message above only holds the tail
        try:
            await bot.send_document(chat_id, document=plain.encode('utf-8'), filename='nexttrace.txt')
        except Exception as exc:
            job.setdefault('delivery_error', f'完整输出发送失败：{type(exc).__name__}')


async def run_nexttrace_task(bot, chat_id, s, jid, target='1.1.1.1'):
    key = (server_id(s), 'nexttrace')
    try:
        try:
            # A domain is resolved by NextTrace on the traced server, not here.
            target = guko_chart_target.parse_chart_target(target)
            code, out = await execute_nexttrace(s, jid, target)
        except Exception as e:
            JOBS[jid].update({'status': 'failed', 'log': repr(e)})
            await notify_chart(bot, chat_id, jid, f"❌ {safe(s.get('name'))} NextTrace 失败：<code>{safe(e)}</code>", parse_mode=ParseMode.HTML)
            return
        done = code == 0 and bool(strip_ansi(out).strip())
        JOBS[jid].update({'status': 'done' if done else 'failed', 'log': out, 'target': target, 'exit_code': code})
        try:
            preserve_tool_output(s, jid, 'nexttrace', out)
        except Exception:
            JOBS[jid]['artifact_error'] = '原始输出存档失败；检测执行状态未被替换'
        await deliver_nexttrace(bot, chat_id, s, jid, target, out, code)
    finally:
        finish_job(jid, key)


async def run_stream_task(bot, chat_id, s, jid):
    """One native CLI measurement, one JSON/ANSI report and one image."""
    key = (server_id(s), 'stream')
    label = '实际出口自动地区'
    mode = str(JOBS[jid].get('ip_mode') or '4')
    if mode not in ('4', '6', 'auto'):
        mode = '4'
    token = hashlib.sha256(str(jid).encode()).hexdigest()[:24]
    job = JOBS[jid]
    job.update(region=label, selected='upstream original report', ip_mode=mode, proto='Whole-report address family requested: ' + mode,
               report_format='guko-unified-v1', json_path=None)
    try:
        job['tool_source'] = {}
        code, raw, stderr, cleanup_error = await stream_unified.remote_run(
            s, ssh_args, ssh_env_for, family=mode, identity_out=job['tool_source'])
        job.update(exit_code=code, stderr=stderr, log_tail=trim_log(strip_ansi(raw), 3500))
        if cleanup_error:
            job['cleanup_error'] = cleanup_error

        def archive_text(filename, contents, field=None):
            try:
                root = kind_result_dir(s, 'stream-unified') / token
                root.mkdir(parents=True, exist_ok=True, mode=0o700)
                path = root / filename
                path.write_text(contents, encoding='utf-8')
                if field:
                    job[field] = str(path)
            except Exception as exc:
                _measurement_issue(job, 'artifact_error', f'{filename} 存档失败：{type(exc).__name__}')

        archive_text('transport-output.txt', raw)
        archive_text('stderr.txt', stderr)
        report, terminal, inconclusive = stream_unified.validate_output(raw, code, family=mode)
        # Selection is untrusted raw upstream metadata, never reconstructed or
        # used as proof of counts, countries, verdicts or rendering semantics.
        if 'selection' in report:
            job['selection'] = report['selection']
        job.update(status='inconclusive' if inconclusive else 'done',
                   log=terminal, log_tail=trim_log(strip_ansi(terminal), 3500))
        archive_text('report.txt', terminal, 'raw_path')
        try:
            archive_text('report.json', json.dumps(report, ensure_ascii=False, allow_nan=False), 'json_path')
        except (TypeError, ValueError, RecursionError) as exc:
            _measurement_issue(job, 'artifact_error', f'JSON 序列化失败：{type(exc).__name__}')
        delivered = False
        try:
            with tempfile.TemporaryDirectory(prefix='guko-stream-unified-') as tmp:
                rendered = Path(tmp) / 'report.png'
                await render_ansi_png(terminal, rendered, kind='stream')
                image = rendered
                try:
                    root = kind_result_dir(s, 'stream-unified') / token
                    root.mkdir(parents=True, exist_ok=True, mode=0o700)
                    saved = root / 'report.png'
                    shutil.copy2(rendered, saved)
                    job.update(media_path=str(saved), media_paths=[str(saved)])
                except Exception as exc:
                    _measurement_issue(job, 'artifact_error', f'流媒体图片存档失败：{type(exc).__name__}')
                try:
                    if COMPACT_PHOTO_ONLY:
                        await send_telegram_photo(bot, chat_id, image)
                    else:
                        await send_telegram_photo(
                            bot, chat_id, image,
                            caption=f'🎬 <b>{safe(s.get("name"))} 流媒体完整报告</b>\n'
                                    f'{safe(label)}；内容/布局/地区与结论均为本次CLI原报告。\n'
                                    + stream_source_offer(job),
                            parse_mode=ParseMode.HTML,
                        )
                    delivered = True
                except Exception as exc:
                    job['delivery_error'] = repr(exc)
        except Exception as exc:
            job['render_error'] = repr(exc)
        if not delivered:
            await _measurement_message(job, bot, chat_id,
                f'🎬 <b>{safe(s.get("name"))} 流媒体完整报告（文本）</b>\n' + stream_source_offer(job))
            await _measurement_original(job, bot, chat_id, terminal)
        if cleanup_error:
            await _measurement_message(job, bot, chat_id, f'⚠️ 流媒体临时文件清理未核实：{safe(cleanup_error)}')
    except asyncio.CancelledError as exc:
        if getattr(exc, 'supplement_cleanup_error', None):
            job['cleanup_error'] = exc.supplement_cleanup_error
        _measurement_cancelled(job)
        raise
    except Exception as exc:
        if job.get('status') in ('done', 'inconclusive'):
            _measurement_issue(job, 'delivery_error', f'流媒体交付失败：{type(exc).__name__}')
            return
        detail = trim_log(str(exc) or type(exc).__name__, 700)
        job.update(status='failed', error=repr(exc), log=detail)
        if getattr(exc, 'supplement_cleanup_error', None):
            job['cleanup_error'] = exc.supplement_cleanup_error
        if job.get('cleanup_error'):
            detail += '\n临时文件清理未核实：' + job['cleanup_error']
        await _measurement_message(job, bot, chat_id,
            f'⚠️ <b>{safe(s.get("name"))} 新版完整检测未完成</b>：<code>{safe(detail)}</code>')
    finally:
        try:
            finish_job(jid, key)
        except Exception as exc:
            # History storage failure is separate from the completed probe result.
            job['artifact_error'] = repr(exc)
            RUNNING.discard(key)


def nodequality_post_cleanup_exit_1(code, out, *, nq=None, report_links=()):
    """Upstream LloydAsp/NodeQuality post_cleanup() ends with hardcoded `exit 1`
    even after all selected tests and upload_result() succeed. Accept exit code 1
    only when output proves normal post-run cleanup was reached with actual report
    output and without cleanup failure markers.
    """
    if code != 1 or not (nq or report_links):
        return False
    clean = strip_ansi(out or '')
    markers = ('安装后清理', 'Clean Up after Installation')
    pos = max((clean.rfind(marker) for marker in markers), default=-1)
    if pos < 0:
        return False
    tail = clean[pos:]
    error_markers = (
        '挂载未被清理干净',
        'mount was not cleaned up',
        'work_dir不包含',
        'work_dir does not contain',
    )
    return not any(err in tail for err in error_markers)


def nodequality_result_error(out, mask):
    """A combined URL and cleanup exit status do not prove any test ran."""
    clean = strip_ansi(out or '')
    failure = re.search(r'GUKO_NQ_(DOWNLOAD|INVALID)=([A-Za-z0-9_]+)', clean)
    if failure:
        reason = '下载失败' if failure[1] == 'DOWNLOAD' else '脚本内容或格式校验失败'
        return f'{failure[2]}：{reason}'
    if re.search(r'(?im)^(?:bash|/dev/fd/\d+|[^\n:]+\.sh): line \d+: syntax error|^\s*<\?xml\b', clean):
        return '检测脚本执行异常，可能收到错误页面'
    receipts = re.findall(r'(?m)^GUKO_NQ_RESULTS=(\d{1,2})\r?$', clean)
    if len(receipts) != 1 or int(receipts[0]) & ~mask:
        return '无法核实本次分项结果，请查看原始输出'
    missing = mask & ~int(receipts[0])
    if missing:
        return '缺少有效结果：' + '、'.join(label for _, label, _, _ in nq_selected(missing))
    return ''


async def run_nq_task(bot, chat_id, s, jid, mask=NQ_ALL_MASK, ip_mode='4'):
    key = (server_id(s), 'nq')
    work_dir = None
    try:
        selected_text = nq_selected_text(mask)
        ip_text = nq_ip_mode_text(ip_mode)
        endpoint = ssh_endpoint(s)
        source = await resolve_tool(jid, tool_sources.script_source, 'nq')
        work_dir = '/root/guko-nodequality-' + os.urandom(16).hex()
        remote = '(' + IPV6_PROBE_COMMAND + '); ' + nodequality_remote_command(s, mask, ip_mode, work_dir=work_dir, source=source)
        code, out = await run_subprocess(ssh_args(s, remote, tty=False), timeout=7200, env=ssh_env_for(s))
        preserve_tool_output(s, jid, 'nq', out)
        ipv6_status = update_ipv6_from_output(s, out, expected_endpoint=endpoint)
        JOBS[jid].update({'log': out, 'selected': selected_text, 'ip_mode': ip_text})
        nq = nodequality_url(out)
        gb_urls = geekbench_urls(out)
        # Keep the URL generated by the official NodeQuality script. Re-uploading
        # result.zip can create a record that opens with `bad token` / JSON parse
        # errors on nodequality.com, so do not replace the original link here.
        report_links = []
        for label, cat, bit in [('硬件', 'hardware', 1), ('IP质量', 'ip', 2), ('网络', 'net', 4), ('回程', 'backroute', 8)]:
            if not (mask & bit):
                continue
            urls = all_report_urls(out, cat)
            if urls:
                report_links.append((label, urls[-1]))
        image_ok = False
        image_error = ''
        result_error = nodequality_result_error(out, mask)
        if code == 65 and 'GUKO_NQ_' not in out:
            result_error = 'NodeQuality 主脚本下载或摘要校验失败'
        # Never render an empty failure as a report. Keep any real partial links.
        if mask != NQ_ALL_MASK and (not result_error or report_links):
            try:
                try:
                    raw_logs = await read_nodequality_ansi_logs(s, work_dir, mask)
                except Exception:
                    raw_logs = nodequality_stdout_logs(out, mask)
                image_entries = []
                for label, kind, bit, _filename in NQ_ANSI_REPORTS:
                    if not mask & bit:
                        continue
                    urls = all_report_urls(raw_logs.get(kind, ''), kind)
                    url = next((u for name, u in report_links if name == label), '')
                    if not url and urls:
                        url = urls[-1]
                        report_links.append((label, url))
                    image_entries.append((label, url))
                await send_ansi_report_images(bot, chat_id, image_entries, f"nq-{server_id(s)}", raw_logs, server=s, jid=jid)
                image_ok = True
            except Exception as e:
                image_error = str(e) or type(e).__name__
                if not JOBS[jid].get('delivery_error'):
                    JOBS[jid]['render_error'] = image_error

        final_ok = not result_error and (
            code == 0 or nodequality_post_cleanup_exit_1(code, out, nq=nq, report_links=report_links)
        )
        if result_error:
            JOBS[jid]['log'] = out + '\n' + result_error
        if (not nq and not report_links) or image_error:
            JOBS[jid]['extraction_error'] = image_error or '未提取既有展示链接；原输出保留'
            await send_original_output(bot, chat_id, out, job=JOBS[jid])
        JOBS[jid]['exit_code'] = code
        JOBS[jid].update({'status': 'done' if final_ok else 'failed'})
        msg = f"✅ {safe(s.get('name'))} NodeQuality 完成：{safe(selected_text)}；{safe(ip_text)}" if final_ok else f"❌ {safe(s.get('name'))} NodeQuality 失败：{safe(selected_text)}；{safe(ip_text)}"
        if ipv6_status is not None and not ipv6_status[0]:
            msg += '\n\n⚠️ 没有可用 IPv6，已更新服务器 IP 状态；本次仅测试 IPv4。'
        if result_error:
            msg += '\n\n' + safe(result_error)
        if nq:
            title = '上游链接（结果未通过核验）' if result_error else 'NodeQuality'
            msg += f"\n\n{title}:\n{safe(nq)}"
        if gb_urls:
            msg += "\n\nGeekbench:\n" + "\n".join(safe(u) for u in gb_urls)
        if (mask != NQ_ALL_MASK or result_error) and not image_ok:
            if report_links:
                msg += "\n\n分项报告：\n" + "\n".join(f"- {safe(label)}: {safe(url)}" for label, url in report_links)
            if image_error:
                msg += ('\n\n分项图片发送失败' if image_error == '分项图片发送失败' else f"\n\n转 PNG 失败：<code>{safe(image_error)}</code>")
        if not nq and not report_links:
            delivery = '原始输出未完整发送' if JOBS[jid].get('delivery_error') else '原始输出已转发'
            msg += f"\n\n未解析到既有展示链接，{delivery}；摘要：\n<pre>{safe(trim_log(out, 1800))}</pre>"
        msg += f"\n\n{script_command_html('nq', selected=selected_text, ip_mode=ip_text, source=JOBS[jid].get('tool_source'))}"
        await bot.send_message(chat_id, msg, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    except Exception as e:
        if JOBS[jid].get('status') == 'done':
            JOBS[jid]['delivery_error'] = type(e).__name__
            await bot.send_message(chat_id, 'NodeQuality 检测完成，结果发送失败，可从历史记录重发。')
            return
        else:
            JOBS[jid].update(status='failed')
            JOBS[jid].setdefault('log', repr(e))
        await bot.send_message(chat_id, f"❌ {safe(s.get('name'))} NQ任务失败：<code>{safe(e)}</code>", parse_mode=ParseMode.HTML)
    finally:
        try:
            if work_dir is not None:
                await cleanup_nodequality_ansi_logs(s, work_dir)
        except Exception:
            # A failed cleanup must not hide an already delivered result.
            pass
        finally:
            finish_job(jid, key)


def _history_file(s, kind, raw, limit):
    path = Path(raw)
    roots = [kind_result_dir(s, kind)]
    if kind == 'stream':
        roots.append(kind_result_dir(s, 'stream-unified'))
    try:
        if not path.is_symlink() and path.is_file() and 0 < path.stat().st_size <= limit:
            if any(path.resolve().is_relative_to(root.resolve()) for root in roots):
                return path
    except (OSError, ValueError):
        pass
    return None


async def _send_archived_text(bot, chat_id, s, item):
    kind = item['kind']
    proxy = kind in kat_proxy.KINDS and item.get('proxy_report_path')
    path = _history_file(s, kind, proxy or item['raw_path'], 800000 if proxy else ANSI_MAX_BYTES)
    if not path:
        await bot.send_message(chat_id, '历史输出不可安全读取；未重新执行或补造报告。')
        return False
    text = path.read_text(encoding='utf-8', errors='strict')
    if kind == 'gb5':
        # Pre-upgrade originals are read-only; never forward claim parameters.
        text = sanitize_geekbench5_output(text)
    if proxy and len(safe(text).encode('utf-16-le')) <= 6400:
        await send_kat_output(bot, chat_id, text)
        return True
    caption = f'{_short(KIND_NAME.get(kind, kind))} · {_short(item.get("job_id"))} · {_short(item.get("status"))} · 原始存档'
    return await bot.send_document(chat_id, document=text.encode('utf-8'), filename='original-output.txt', caption=caption) is not False


async def send_history_result(bot, chat_id, s, kind, jid=None, *, raw_only=False, item=None):
    if item is None:
        item = history_item_for(s, kind, jid) if jid is not None else history_item_for(s, kind)
    if not item or item.get('kind') != kind or (jid is not None and item.get('job_id') != jid):
        await bot.send_message(chat_id, '未找到唯一匹配的历史任务。')
        return False
    if kind in kat_proxy.KINDS and item.get('proxy_report_path'):
        return await _send_archived_text(bot, chat_id, s, item)
    if raw_only:
        return bool(item.get('raw_path')) and await _send_archived_text(bot, chat_id, s, item)
    if item.get('status') != 'done' and not (kind == 'stream' and item.get('status') == 'inconclusive'):
        await bot.send_message(chat_id, '该任务没有已确认的完整结果。')
        return False
    media_paths = []
    for x in item.get('media_paths') or []:
        path = Path(x)
        if not _usable_image(path):
            continue
        if item.get('job_store_v2') and not _history_file(s, kind, x, 64 * 2**20):
            continue
        media_paths.append(path)
    if item.get('raw_path') and (item.get('extraction_error') or not media_paths and not item.get('urls')):
        return await _send_archived_text(bot, chat_id, s, item)
    report = None
    if kind == 'tcpq':
        mode = str(item.get('target') or 'v4')
        config = TCPQUALITY_MODES.get(mode)
        selected = item.get('selected') or (config or {}).get('label') or '-'
        header = f'✅ {safe(_short(s.get("name")))} TCPQuality：{safe(_short(selected))}'
        command = script_command_html('tcpq', mode=mode if config else 'v4', source=item.get('tool_source'))
        if config and not config['report_required']:
            text = tcpquality_text_output(item.get('log_tail') or '')
            if not text:
                await bot.send_message(chat_id, '该任务没有可重发的回程识别结果。')
                return False
            await bot.send_message(chat_id, _html_lines([header, command]), parse_mode=ParseMode.HTML)
            if len(text.encode('utf-16-le')) <= 7600:
                return await bot.send_message(chat_id, text) is not False
            return await bot.send_document(chat_id, document=text.encode(), filename='history-tail.txt') is not False
        report = validated_tcpquality_url(item.get('report_url')) or next(
            (u for x in item.get('urls') or [] if (u := validated_tcpquality_url(x))), None)
        if not report:
            await bot.send_message(chat_id, '该任务没有有效的 TCPQuality 官方报告链接。')
            return False
    delivered = 0
    for media in media_paths:
        try:
            if await send_telegram_photo(bot, chat_id, media) is not False:
                delivered += 1
        except Exception:
            continue  # Other images, links or a raw report can still be sent.
    failed = delivered != len(item.get('media_paths') or [])
    if report:
        lines = [header, safe(report), command]
        if failed:
            lines.append('部分报告图缺失或重发失败。')
        return await bot.send_message(chat_id, _html_lines(lines), parse_mode=ParseMode.HTML, disable_web_page_preview=True) is not False
    if kind in ('ipq', 'nq') or not delivered or failed:
        text = history_detail_text(s, kind, item=item)
        if failed:
            text += '\n部分报告图缺失或重发失败。'
        sent = await bot.send_message(chat_id, text, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
        if not delivered and item.get('raw_path') and not item.get('urls'):
            return await _send_archived_text(bot, chat_id, s, item)
        if sent is not False and any(safe(url) in text for url in item.get('urls') or [] if url):
            return True
    return delivered > 0 and not failed


_HISTORY_PROBLEM = '历史存储不可用，请核对挂载、权限、文件格式和写前副本；未重置或重新执行。'


async def _on_history_button(q, bot, data):
    parts = data.split(':')
    action, sid = parts[:2]
    s = find_server_by_id(sid)
    if not s or not sid or str(server_id(s)) != sid:
        await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
        return
    back = [[InlineKeyboardButton('↩️ 返回历史记录', callback_data=f'hist:{sid}')],
            [InlineKeyboardButton('↩️ 返回操作面板', callback_data=f'srv:{sid}')]]
    markup = InlineKeyboardMarkup(back)
    text = '历史记录已变更或任务不存在，请刷新后重新选择。'
    try:
        if action == 'hist' and len(parts) == 2:
            items = server_history(s, None)
            text, markup = history_text(s, items), history_markup(s, items)
        elif action == 'histp' and len(parts) == 4 and re.fullmatch(r'[a-zA-Z0-9_-]{1,12}', parts[2]) and parts[3].isdigit():
            text, markup = _history_page(s, parts[2], int(parts[3]))
        elif action in ('histd', 'histj', 'histr') and len(parts) == 3:
            # histd is the previous latest-by-kind button. All newly rendered
            # job buttons are bound to a single record, never a page ordinal.
            item = history_item_for(s, parts[2]) if action == 'histd' else _history_by_token(s, parts[2])
            if item and item.get('kind'):
                kind = item['kind']
                jid = item.get('job_id')
                text = history_detail_text(s, kind, item=item)
                raw = action == 'histr'
                ready = (item.get('status') == 'done' or kind == 'stream' and item.get('status') == 'inconclusive')
                resend = (raw and item.get('raw_path') or kind in kat_proxy.KINDS and item.get('proxy_report_path')
                          or ready and (item.get('media_paths') or item.get('urls') or item.get('raw_path') or kind == 'tcpq'))
                if resend:
                    try:
                        sent = await send_history_result(bot, q.message.chat_id, s, kind, jid, raw_only=raw, item=item)
                    except Exception as exc:
                        print('历史交付失败', type(exc).__name__, flush=True)
                        sent = False
                    text += '\n已重发可用存档。' if sent else '\n未能完整重发，未重新执行。'
                rows = []
                if item.get('raw_path') and not raw:
                    rows.append([InlineKeyboardButton('📄 发送原始报告', callback_data=f'histr:{sid}:{_history_token(item)}')])
                if re.fullmatch(r'[a-zA-Z0-9_-]{1,12}', kind):
                    rows.append([InlineKeyboardButton('同类任务', callback_data=f'histp:{sid}:{kind}:0')])
                markup = InlineKeyboardMarkup(rows + back)
    except (ValueError, OSError, RecursionError):
        text = _HISTORY_PROBLEM
    await q.edit_message_text(text, parse_mode=ParseMode.HTML, disable_web_page_preview=True, reply_markup=markup)


async def send_or_edit(update: Update, text, markup=None):
    if update.callback_query:
        await update.callback_query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    else:
        await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    await send_or_edit(update, menu_text(), main_menu_markup())


async def version_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    await update.message.reply_text(f'GUKO v{GUKO_VERSION}')


async def list_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    await send_or_edit(update, menu_text(), main_menu_markup())


async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    await send_or_edit(update, menu_text(), main_menu_markup())


async def addserver_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update): return
    sess = add_session(update, 'add_start')
    await _prompt(update, sess, add_help_text(), add_start_markup(sess))


async def info_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    if not context.args:
        await update.message.reply_text('用法：/info <名字/IP/ID/别名>')
        return
    s = find_server(' '.join(context.args), load_inventory().get('servers', []))
    if not s:
        await update.message.reply_text('没找到这台。')
        return
    await update.message.reply_text(await server_detail_text_with_specs(s), parse_mode=ParseMode.HTML, reply_markup=server_markup(s))


async def export_config_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update): return
    data = redact_inventory(load_inventory())
    text = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
    await update.message.reply_document(document=io.BytesIO(text.encode()), filename='guko-servers-redacted.json', caption='已导出脱敏配置（密码已隐藏）。')


async def testall_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update): return
    servers = [s for s in load_inventory().get('servers', []) if s.get('host')]
    if not servers:
        await update.message.reply_text('当前没有服务器。')
        return
    msg = await update.message.reply_text(f'🧪 开始批量测试 SSH：{len(servers)} 台，并发 3。')
    sem = asyncio.Semaphore(3)
    results = []
    async def one(s):
        async with sem:
            ok, out = await test_server_login(s, timeout=12)
            results.append((s, ok, out))
    await asyncio.gather(*(one(s) for s in servers))
    lines = []
    for s, ok, out in results:
        mark = '✅' if ok else '❌'
        cfg = ssh_config(s)
        lines.append(f'{mark} {s.get("name")}  {cfg.get("user")}@{cfg.get("host")}:{cfg.get("port")}')
        if not ok:
            lines.append('   ' + (strip_ansi(out).splitlines() or ['无输出'])[-1][:120])
    report = '\n'.join(lines)
    if len(report.encode('utf-16-le')) > 7600:
        await update.message.reply_document(document=io.BytesIO(report.encode()), filename='GUKO-ssh.txt')
        await msg.edit_text(f'SSH 检查完成：{len(results)} 台，完整结果见附件。')
    else:
        await msg.edit_text('<pre>' + safe(report) + '</pre>', parse_mode=ParseMode.HTML)


async def testssh_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update): return
    if not context.args:
        await update.message.reply_text('用法：/testssh <名字/IP/ID/别名>')
        return
    s = find_server(' '.join(context.args), load_inventory().get('servers', []))
    if not s:
        await update.message.reply_text('没找到这台服务器。')
        return
    msg = await update.message.reply_text(f'🧪 正在测试 {safe(s.get("name"))} SSH…', parse_mode=ParseMode.HTML)
    ok, out = await test_server_login(s)
    await msg.edit_text(('✅ SSH 登录成功：' if ok else '⚠️ SSH 登录失败：') + '<pre>' + safe(out[-1200:]) + '</pre>', parse_mode=ParseMode.HTML)


async def history_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    if not context.args:
        await update.message.reply_text('用法：/history <名字/IP/ID/别名>')
        return
    s = find_server(' '.join(context.args), load_inventory().get('servers', []))
    if not s:
        await update.message.reply_text('没找到唯一的服务器。')
        return
    try:
        items = server_history(s, None)
    except (ValueError, OSError, RecursionError):
        await update.message.reply_text(_HISTORY_PROBLEM)
        return
    await update.message.reply_text(history_text(s, items), parse_mode=ParseMode.HTML, disable_web_page_preview=True,
                                    reply_markup=history_markup(s, items))


async def jobs_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    jobs = list(reversed(JOBS.items()))
    jobs.sort(key=lambda x: bool(x[1].get('_finished')))
    pages = max(1, (len(jobs) + 7) // 8)
    page = int(context.args[0]) if context.args and re.fullmatch(r'[0-9]{1,5}', context.args[0]) else 1
    page = min(max(1, page), pages)
    lines = [f'后台任务 {len(RUNNING)}/{MAX_RUNNING_JOBS} · 第 {page}/{pages} 页' if jobs else '暂无后台任务。']
    if _STORAGE_MESSAGE:
        lines.append(safe(_STORAGE_MESSAGE))
    for jid, job in jobs[(page-1)*8:page*8]:
        warning = ' ⚠️历史未确认' if job.get('history_error') else ' ⚠️交付异常' if job.get('delivery_error') else ''
        lines.append(f'<code>{safe(_short(jid, 48))}</code> {safe(_short(job.get("server"), 36))} '
                     f'{safe(_short(job.get("kind"), 20))} · {safe(_short(job.get("status"), 20))}{warning}')
    if page < pages:
        lines.append(f'下一页：/jobs {page+1}')
    await update.message.reply_text(_html_lines(lines), parse_mode=ParseMode.HTML)


async def _bulk_lines_prompt(update, sess, mode, shared=None):
    sess = add_session(update, 'bulk_lines', sess, auth_mode=mode, shared_auth=shared,
                       defaults=_defaults_snapshot())
    await _prompt(update, sess, bulk_lines_text(sess))


async def _receive_key(update, context, sess, content, filename='telegram-key'):
    if _active_session(update) is not sess or not is_admin(update):
        return
    try:
        path = save_private_key(update.effective_chat.id, content, filename)
    except (ValueError, OSError):
        await update.message.reply_text('无法保存私钥，请检查文件大小、编码及 BEGIN/END 标记后重试。')
        return
    sess['pending_key'] = path
    if sess['step'] == 'single_key_text':
        sess.update(key=path, auth_kind='key')
        await finish_single_add(update, context, sess)
    else:
        await _bulk_lines_prompt(update, sess, 'key', path)


async def document_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await admin_guard(update):
        clear_add_session(update)
        return
    sess = _input_session(update)
    if not sess or sess['step'] not in ('single_key_text', 'bulk_shared_key_text'):
        await update.message.reply_text('当前没有等待密钥上传，请先选择上传私钥。')
        return
    doc = update.message.document
    if not doc:
        return
    if doc.file_size and doc.file_size > 128 * 1024:
        await update.message.reply_text('密钥文件不能超过 128 KiB。')
        return
    await update.message.chat.send_action(ChatAction.TYPING)
    f = await doc.get_file()
    data = await f.download_as_bytearray()
    if len(data) > 128 * 1024:
        await update.message.reply_text('密钥文件不能超过 128 KiB。')
        return
    await _receive_key(update, context, sess, bytes(data), doc.file_name or 'telegram-key')


def _valid_port(text):
    return bool(re.fullmatch(r'[0-9]{1,5}', text) and 1 <= int(text) <= 65535)


def _edit_patch(field, text):
    val = text.strip()
    if not val or '\x00' in text or '\n' in text or '\r' in text:
        raise ValueError('请发送非空的单行内容。')
    if field == 'name':
        return {'name': val}
    if field == 'host':
        host, port = parse_host_port(val)
        if not is_valid_hostname(host) or (port is not None and not 1 <= port <= 65535):
            raise ValueError('请输入正确的 IP 或域名，可附加 :端口（1–65535）。')
        patch = {'host': host, 'ssh': {'host': host}}
        if port is not None:
            patch['ssh']['port'] = port
        return patch
    if field in ('port', 'user') and val == '默认':
        return {'ssh': {field: None}}
    if field == 'port':
        if not _valid_port(val):
            raise ValueError('端口必须是 1–65535 之间的整数。')
        return {'ssh': {'port': int(val)}}
    if field == 'user':
        if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*\$?', val):
            raise ValueError('请输入正确的 SSH 用户名。')
        return {'ssh': {'user': val}}
    if field == 'key':
        return {'ssh': {'auth': 'key', 'key': os.path.expanduser(val), 'password': None}}
    if field == 'password':
        return {'ssh': {'auth': 'password', 'password': text, 'key': None}}
    raise ValueError('未知编辑字段。')


def _preview_edit(s, patch):
    merged = {**s, **patch}
    ssh_patch = patch.get('ssh', {})
    merged['ssh'] = {**(s.get('ssh') or {}), **ssh_patch}
    for key, value in ssh_patch.items():
        if value is None:
            merged.pop(key, None)  # Explicit reset must not resurrect a legacy flat override.
            merged['ssh'].pop(key, None)
    return _endpoint(merged)


async def _apply_edit(update, sess, patch):
    try:
        with _INVENTORY_LOCK:
            if _active_session(update) is not sess or not is_admin(update):
                return
            current = _same_target(sess)
            if not current or ('preview' in sess and _preview_edit(current, patch) != sess['preview']):
                updated = None
            else:
                updated = update_server_by_id(sess['sid'], patch)
    except ValueError as exc:
        clear_add_session(update)
        await update.effective_message.reply_text('未更新，请检查配置冲突。\n' + str(exc)[:1000])
        return
    if not updated:
        await _changed(update)
        return
    clear_add_session(update)
    await send_or_edit(update, f'已更新：<b>{safe(updated.get("name"))}</b>\n'
                       f'<code>{safe(_endpoint_text(_endpoint(updated)))}</code>', server_markup(updated))


async def _edit_value(update, sess, text):
    current = _same_target(sess)
    if not current:
        await _changed(update)
        return
    try:
        patch = _edit_patch(sess['field'], text)
    except ValueError as exc:
        await update.message.reply_text(str(exc)[:300])
        return
    if sess['field'] in ('host', 'port', 'user'):
        endpoint = _preview_edit(current, patch)
        if endpoint != sess['endpoint']:
            sess = add_session(update, 'edit_confirm', sess, patch=patch, preview=endpoint)
            await _prompt(update, sess,
                          f'确认修改 <b>{safe(current.get("name"))}</b> 的 SSH 目标？\n'
                          f'原：<code>{safe(_endpoint_text(sess["endpoint"]))}</code>\n'
                          f'新：<code>{safe(_endpoint_text(endpoint))}</code>\n'
                          '沿用原认证设置。目标变化后旧的自动探测缓存将失效。',
                          _step_markup(sess, [[('✅ 确认修改', 'add:confirm')], _CANCEL]))
            return
    await _apply_edit(update, sess, patch)


async def _nexttrace_input(update, context, sess, text):
    clear_add_session(update)
    if not tool_enabled('nexttrace'):
        await update.message.reply_text('NextTrace 已停用。')
        return
    s = _same_target(sess)
    if not s:
        await _changed(update)
        return
    target = text.strip()
    try:
        target = guko_chart_target.parse_chart_target(target)
    except ValueError:
        await update.message.reply_text('请使用完整的 IPv4 或域名，已取消这次 NextTrace。')
        return
    chat_id = update.effective_chat.id
    jid = launch_job(s, 'nexttrace', run_nexttrace_task, context.bot, chat_id, s, target, target=target)
    await bot_task_started_notice(context.bot, chat_id, s, f'NextTrace {safe(target)}', jid is not None)


async def fallback_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        clear_add_session(update)
        return
    sess = _input_session(update)
    if not sess:
        return
    text = update.message.text or ''
    step = sess['step']
    if step == 'nexttrace':
        await _nexttrace_input(update, context, sess, text)
        return
    if not await admin_guard(update): return
    if step == 'single_basic':
        # Use the same quote, host, port, optional user and excess-column rules
        # as bulk import. Do not materialize inherited user/port as root/22.
        items, errors = await asyncio.to_thread(parse_bulk_lines, text) if len(text.splitlines()) == 1 else ([], [])
        if _active_session(update) is not sess:
            return
        if errors or len(items) != 1:
            await update.message.reply_text('请只发送一行：名称 IP [端口] [用户]。端口为 1–65535。\n'
                                            + '\n'.join(errors[:1])[:300])
            return
        item = items[0]
        ssh = item.get('ssh') or {}
        inv = load_inventory()
        sess = add_session(update, 'single_auth', sess, name=item['name'], host=item['host'],
                           port=ssh.get('port'), user=ssh.get('user'), defaults=_defaults_snapshot(inv))
        await _prompt(update, sess, f'登录目标：<code>{safe(_endpoint_text(_endpoint(item, inv)))}</code>\n'
                      '请选择认证方式。保存后会通过 SSH 探测 IPv6。', add_auth_markup(sess))
    elif step in ('single_key_text', 'bulk_shared_key_text'):
        await _receive_key(update, context, sess, text)
    elif step in ('single_password', 'bulk_shared_password', 'single_key_path'):
        if not text.strip() or any(c in text for c in '\x00\r\n'):
            await update.message.reply_text('请发送非空的单行内容。')
            return
        if step == 'bulk_shared_password':
            await _bulk_lines_prompt(update, sess, 'password', text)
            return
        if step == 'single_password':
            sess.update(password=text, auth_kind='password')
        else:
            sess.update(key=os.path.expanduser(text.strip()), auth_kind='key')
        await finish_single_add(update, context, sess)
    elif step == 'bulk_port':
        if not _valid_port(text.strip()):
            await update.message.reply_text('端口必须是 1–65535 之间的整数。')
            return
        sess = add_session(update, 'bulk_auth', sess, same_port=int(text.strip()))
        await _prompt(update, sess, f'统一端口 {sess["same_port"]}。请选择认证方式：', bulk_auth_markup(sess))
    elif step == 'bulk_lines':
        await finish_bulk_add(update, context, sess, text)
    elif step == 'edit_value':
        await _edit_value(update, sess, text)


async def post_init(app: Application):
    commands = [
        BotCommand('start', '打开 GUKO 面板'),
        BotCommand('list', '服务器列表'),
        BotCommand('status', '总览状态'),
        BotCommand('addserver', '添加/批量导入服务器'),
        BotCommand('testssh', '测试服务器 SSH'),
        BotCommand('testall', '批量测试 SSH'),
        BotCommand('exportconfig', '导出脱敏配置'),
        BotCommand('info', '查看单台操作面板：/info 名字/IP/ID'),
        BotCommand('jobs', '查看后台任务'),
        BotCommand('history', '查看测试历史：/history 服务器'),
        BotCommand('ip', 'IP/域名工具：/ip 1.1.1.1'),
        BotCommand('nexttrace', '路由追踪：/nexttrace 服务器 目标'),
        BotCommand('version', '查看 GUKO 版本'),
    ]
    await app.bot.set_my_commands(commands)


async def ip_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    if not context.args:
        await update.message.reply_text('用法：/ip <IPv4 或域名>')
        return
    if not (tool_enabled('ippure') or tool_enabled('bgp')):
        await update.message.reply_text('IP 图像工具未启用。')
        return
    target = ' '.join(context.args)
    try:
        ip, host = await resolve_target_to_ipv4(target)
        suffix = f'{safe(host)} → <code>{safe(ip)}</code>' if host else f'<code>{safe(ip)}</code>'
        await update.message.reply_text(f'识别到 {suffix}，选一个生成：', parse_mode=ParseMode.HTML, reply_markup=ip_tools_markup(ip))
    except Exception as e:
        await update.message.reply_text(f'解析失败：{safe(e)}', parse_mode=ParseMode.HTML)


async def nexttrace_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    if not tool_enabled('nexttrace'):
        await update.message.reply_text('NextTrace 未启用。')
        return
    if not context.args:
        await update.message.reply_text('用法：/nexttrace <服务器名/IP/ID/别名> [目标IP或域名]\n例：/nexttrace 海创 1.1.1.1')
        return
    s = find_server(context.args[0], load_inventory().get('servers', []))
    if not s:
        await update.message.reply_text('没找到这台服务器。')
        return
    target = context.args[1] if len(context.args) > 1 else '1.1.1.1'
    try:
        target = guko_chart_target.parse_chart_target(target)
    except ValueError:
        await update.message.reply_text('目标需要是完整的 IPv4 或域名。')
        return
    jid = launch_job(s, 'nexttrace', run_nexttrace_task, context.bot, update.effective_chat.id, s, target, target=target)
    await bot_task_started_notice(context.bot, update.effective_chat.id, s, f'NextTrace {safe(target)}', jid is not None)


BUTTONS = panel_callbacks.ButtonStore(lambda: panel_callbacks.endpoint_map(load_inventory(), server_id))


async def dispatch_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Sole PTB callback entry. Never dispatch client-provided raw action text.
    if not await guard(update): return
    q = update.callback_query
    data = BUTTONS.resolve(q.message.chat_id, q.data) if q.message and isinstance(q.data, str) else None
    if not data:
        await q.answer('此按钮已失效或服务器已变化，请用 /list 重新打开。', show_alert=True)
        return
    state = {'id': q.id, 'answered': False}
    token = panel_callbacks.ack.set(state)
    async def acknowledge():
        if not state['answered']:
            try:
                await q.answer()
            except Exception as exc:
                print('callback acknowledgement failed:', type(exc).__name__, flush=True)
    finished = asyncio.Event()
    async def delayed_ack():
        try:
            await asyncio.wait_for(finished.wait(), 1)
        except asyncio.TimeoutError:
            pass
        await acknowledge()
    timer = asyncio.create_task(delayed_ack())
    try:
        await on_button(update, context, decoded=data)
    finally:
        finished.set()
        panel_callbacks.ack.reset(token)
        await timer


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE, *, decoded=None):
    if not await guard(update): return
    q = update.callback_query
    data = decoded if decoded is not None else (q.data or '')
    tool = panel_callbacks.tool_for(data, KAT_INSTALL_CONFIRMATIONS)
    if tool and not tool_enabled(tool):
        await q.answer('该功能未启用', show_alert=True)
        return
    chat_id = q.message.chat_id if q.message else update.effective_chat.id
    data, sess = await session_button(update, data, chat_id)
    if data is None:
        return
    if data == 'add:start':
        if not await admin_guard(update): return
        sess = add_session(update, 'add_start')
        await _prompt(update, sess, add_help_text(), add_start_markup(sess))
    elif data == 'add:one':
        sess = add_session(update, 'single_basic', sess)
        await _prompt(update, sess,
                      '➕ 发送一行服务器信息：\n<code>名称 IP [端口] [用户]</code>\n\n'
                      '例：<code>hk-01 192.0.2.1 22 root</code>\n'
                      '或：<code>hk-01 example.com:53580 admin</code>\n'
                      '端口为 1–65535。省略用户或端口则继承默认设置。')
    elif data == 'add:bulk':
        if not await admin_guard(update): return
        sess = add_session(update, 'bulk_choose_port', sess)
        await _prompt(update, sess, bulk_help_text(), bulk_mode_markup(sess))
    elif data == 'add:cancel':
        clear_add_session(update)
        await q.edit_message_text('已取消本次操作。', reply_markup=main_menu_markup())
    elif data == 'add:confirm':
        await _apply_edit(update, sess, sess['patch'])
    elif data in ('addauth:default', 'addauth:skip'):
        sess['auth_kind'] = 'default' if data == 'addauth:default' else None
        await finish_single_add(update, context, sess)
    elif data == 'addauth:keypath':
        sess = add_session(update, 'single_key_path', sess)
        await _prompt(update, sess, '请发送已有 SSH 私钥路径，例如 <code>/data/keys/id_ed25519</code>。')
    elif data in ('addauth:key', 'bulkauth:key'):
        step = 'single_key_text' if data == 'addauth:key' else 'bulk_shared_key_text'
        sess = add_session(update, step, sess)
        await _prompt(update, sess, '请发送 SSH 私钥文本或上传不超过 128 KiB 的文件，需包含 BEGIN/END 标记。请勿在群聊发送私钥。')
    elif data in ('addauth:password', 'bulkauth:password'):
        step = 'single_password' if data == 'addauth:password' else 'bulk_shared_password'
        sess = add_session(update, step, sess)
        await _prompt(update, sess, '请发送 SSH 密码。请勿在群聊发送密码。')
    elif data == 'bulkport:same':
        sess = add_session(update, 'bulk_port', sess)
        await _prompt(update, sess, '请输入所有服务器共用的 SSH 端口（1–65535），例如 <code>22</code>。')
    elif data == 'bulkport:per':
        sess = add_session(update, 'bulk_auth', sess, same_port=None)
        await _prompt(update, sess, '每台服务器分别指定端口。请选择认证方式：', bulk_auth_markup(sess))
    elif data in ('bulkauth:per', 'bulkauth:skip'):
        await _bulk_lines_prompt(update, sess, data.split(':')[1])
    elif data == 'noop':
        await q.answer('该功能未启用', show_alert=True)
    elif data == 'act:list':
        await send_or_edit(update, menu_text(), main_menu_markup())
    elif data.startswith('listpage:'):
        await send_or_edit(update, menu_text(), main_menu_markup(int(data.split(':')[1])))
    elif data.startswith('sortpage:'):
        if not await admin_guard(update): return
        await send_or_edit(update, '↕️ <b>调整服务器顺序</b>\n\n点击箭头后立即保存。',
                           server_sort_markup(load_inventory().get('servers', []), int(data.split(':')[1])))
    elif data.startswith('sort:'):
        if not await admin_guard(update): return
        if data == 'sort:stay':
            return
        if data != 'sort:list':
            parts = data.split(':', 2)
            if len(parts) != 3 or parts[1] not in ('up', 'down') or not parts[2]:
                return
            if not move_server_by_id(parts[2], parts[1]):
                return
        servers = load_inventory().get('servers', [])
        await q.edit_message_text(
            '↕️ <b>调整服务器顺序</b>\n\n点击箭头后立即保存。',
            parse_mode=ParseMode.HTML,
            reply_markup=server_sort_markup(servers, 0 if data == 'sort:list' else next(
                (i//24 for i, entry in enumerate(servers) if server_id(entry) == parts[2]), 0)),
        )
    elif data.startswith('edit:'):
        if not await admin_guard(update): return
        sid = data.split(':', 1)[1]
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=main_menu_markup())
            return
        sess = add_session(update, 'edit_choose', sid=sid, endpoint=_endpoint(s))
        await _prompt(update, sess,
                      f'✏️ 编辑 <b>{safe(s.get("name"))}</b>\n<code>{safe(_endpoint_text(sess["endpoint"]))}</code>',
                      edit_markup(s, sess))
    elif data.startswith('editfield:'):
        if not _same_target(sess):
            await _changed(update)
            return
        field = data.rsplit(':', 1)[1]
        labels = {'name': '新名称', 'host': '新 IP/域名（可带 :端口）',
                  'port': '新端口（1–65535，发送“默认”恢复继承）', 'user': '新 SSH 用户名（发送“默认”恢复继承）',
                  'key': '新密钥路径', 'password': '新密码（请勿在群聊发送）'}
        sess = add_session(update, 'edit_value', sess, field=field)
        await _prompt(update, sess, f'<code>{safe(_endpoint_text(sess["endpoint"]))}</code>\n请发送{labels[field]}：')
    elif data.startswith('editdefault:'):
        await _apply_edit(update, sess, {'ssh': {'auth': 'key', 'key': None, 'password': None}})
    elif data.startswith('jobsrv:'):
        sid = data.split(':', 1)[1]
        s = find_server_by_id(sid)
        if not s or not sid or str(server_id(s)) != sid:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        await q.edit_message_text(
            job_status_text(s),
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton('🔄 刷新任务', callback_data=f'jobsrv:{sid}')],
                [InlineKeyboardButton('↩️ 返回操作面板', callback_data=f'srv:{sid}')],
            ]),
        )
    elif data.startswith(('hist:', 'histd:', 'histp:', 'histj:', 'histr:')):
        await _on_history_button(q, context.bot, data)
    elif data.startswith('testssh:'):
        if not await admin_guard(update): return
        sid = data.split(':', 1)[1]
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        await q.edit_message_text(f'🧪 正在测试 {safe(s.get("name"))} SSH…', parse_mode=ParseMode.HTML)
        ok, out = await test_server_login(s)
        await q.edit_message_text(
            (f'✅ <b>{safe(s.get("name"))}</b> SSH 登录成功：' if ok else f'⚠️ <b>{safe(s.get("name"))}</b> SSH 登录失败：') + '<pre>' + safe(out[-1200:]) + '</pre>',
            parse_mode=ParseMode.HTML,
            reply_markup=server_markup(s),
        )
    elif data.startswith('delask:'):
        if not await admin_guard(update): return
        sid = data.split(':', 1)[1]
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        cfg = ssh_config(s)
        await q.edit_message_text(
            '⚠️ 确认删除这台服务器？\n\n'
            f'<b>{safe(s.get("name"))}</b>\n'
            f'<code>{safe(cfg.get("user"))}@{safe(cfg.get("host"))}:{safe(cfg.get("port"))}</code>\n\n'
            '只会从 GUKO 配置删除，不会动远端机器。',
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton('✅ 确认删除', callback_data=f'delconfirm:{sid}')],
                [InlineKeyboardButton('❌ 取消删除', callback_data=f'srv:{sid}')],
            ]),
        )
    elif data.startswith('delconfirm:'):
        if not await admin_guard(update): return
        sid = data.split(':', 1)[1]
        removed = delete_server_by_id(sid)
        if not removed:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=main_menu_markup())
            return
        await q.edit_message_text(f'已从配置删除：<b>{safe(removed.get("name"))}</b>', parse_mode=ParseMode.HTML, reply_markup=main_menu_markup())
    elif data.startswith(('proxy:vless:', 'proxyrun:vless:', 'vlessmode:')) or data in ('proxy:vless', 'proxyrun:vless'):
        await q.edit_message_text('VLESS入口已移除；远端既有服务和历史记录未改变。')
        return
    elif data.startswith('katinstall:'):
        token = data.split(':', 1)[1]
        decision = valid_kat_confirmation(token, update.effective_user.id, q.message.chat_id)
        if not decision:
            await q.edit_message_text('Kat安装确认已失效，请重新只读检查后确认。')
            return
        s = find_server_by_id(decision['server_id'])
        if not kat_matches(s, decision):
            KAT_INSTALL_CONFIRMATIONS.pop(token, None)
            await q.edit_message_text('服务器信息已变化，原Kat安装确认失效。')
            return
        kind = decision['kind']
        jid = launch_job(s, kind, run_proxy_tool_task, context.bot, q.message.chat_id,
                         s, kind, 'kat-confirmed', None, update.effective_user.id, token, target='confirmed install')
        await bot_task_started_notice(context.bot, q.message.chat_id, s, 'Kat明确确认新安装', jid is not None)
    elif data.startswith('proxy:'):
        parts = data.split(':', 2)
        kind = parts[1]
        sid = parts[2] if len(parts) > 2 else ''
        s = find_server_by_id(sid)
        if kind not in PROXY_TOOLS or not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        if kind in kat_proxy.KINDS:
            tool = proxy_tool_config(kind)
            jid = launch_job(s, kind, run_proxy_tool_task, context.bot, q.message.chat_id, s, kind, 'view', None, update.effective_user.id, target='view')
            await bot_task_started_notice(context.bot, q.message.chat_id, s, f"{safe(tool['name'])} 查看配置", jid is not None)
            return
        await q.edit_message_text(proxy_menu_text(s, kind), parse_mode=ParseMode.HTML, reply_markup=proxy_markup(s, kind))
    elif data.startswith('proxyrun:'):
        parts = data.split(':', 3)
        kind = parts[1] if len(parts) > 1 else ''
        action = parts[2] if len(parts) > 2 else ''
        sid = parts[3] if len(parts) > 3 else ''
        s = find_server_by_id(sid)
        if kind not in PROXY_TOOLS or action not in ('install', 'ensure', 'view') or not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        tool = proxy_tool_config(kind)
        task = f"{safe(tool['name'])} {'安装/读取检查' if action in ('install', 'ensure') else '查看配置'}"
        # Old ensure/install callbacks for Kat ONLY read. They never authorize installation.
        if kind in kat_proxy.KINDS:
            action = 'view'
        jid = launch_job(s, kind, run_proxy_tool_task, context.bot, q.message.chat_id, s, kind, action, None, update.effective_user.id, target=action)
        await bot_task_started_notice(context.bot, q.message.chat_id, s, task, jid is not None)

    elif data.startswith('tqask:'):
        sid = data.split(':', 1)[1]
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        await q.edit_message_text(
            tcpquality_menu_text(s),
            parse_mode=ParseMode.HTML,
            reply_markup=tcpquality_markup(s),
        )
    elif data.startswith('tqmode:'):
        parts = data.split(':', 2)
        sid = parts[1] if len(parts) > 1 else ''
        category = parts[2] if len(parts) > 2 else ''
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        try:
            modes = tcpquality_available_modes(s, category)
        except ValueError:
            await q.answer('未知 TCPQuality 检测项目', show_alert=True)
            return
        if len(modes) == 1:
            mode = modes[0]
            config = tcpquality_mode(mode)
            jid = launch_job(
                s,
                'tcpq',
                run_tcpquality_task,
                context.bot,
                q.message.chat_id,
                s,
                mode,
                selected=config['label'],
                target=mode,
            )
            await bot_task_started_notice(
                context.bot,
                q.message.chat_id,
                s,
                f"TCPQuality（{safe(config['label'])}）",
                jid is not None,
            )
            return
        markup = tcpquality_family_markup(s, category)
        text = tcpquality_family_menu_text(s, category)
        await q.edit_message_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
    elif data.startswith('tqrun:'):
        parts = data.split(':', 2)
        sid = parts[1] if len(parts) > 1 else ''
        mode = parts[2] if len(parts) > 2 else 'v4'
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        try:
            config = tcpquality_mode(mode)
        except ValueError:
            await q.answer('未知 TCPQuality 模式', show_alert=True)
            return
        if config['family'] == 'v6' and not server_has_ipv6(s):
            await q.answer('这台服务器没有配置 IPv6', show_alert=True)
            return
        jid = launch_job(
            s,
            'tcpq',
            run_tcpquality_task,
            context.bot,
            q.message.chat_id,
            s,
            mode,
            selected=config['label'],
            target=mode,
        )
        await bot_task_started_notice(
            context.bot,
            q.message.chat_id,
            s,
            f"TCPQuality（{safe(config['label'])}）",
            jid is not None,
        )
    elif data.startswith(('ipq:', 'ipqproto:', 'ipqrun:')):
        parts = data.split(':')
        action, sid = parts[:2]
        ip_mode = parts[2] if len(parts) > 2 else '4'
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        if ip_mode not in NQ_IP_MODES:
            await q.answer('未知 IP质量协议选项', show_alert=True)
            return
        ipv6_status = stored_ipv6_status(s)
        blocked = ip_mode == '46' and not ipv6_status[0]
        if action == 'ipq' and not ipv6_status[0]:
            ip_mode = '4'
            ip_text = nq_ip_mode_text(ip_mode)
            jid = launch_job(s, 'ipq', run_ip_quality_task, context.bot, q.message.chat_id, s, ip_mode, ip_mode=ip_text)
            await bot_task_started_notice(context.bot, q.message.chat_id, s, f'IP质量任务（{safe(ip_text)}）', jid is not None)
            return
        if action != 'ipqrun' or blocked:
            await q.edit_message_text(ipquality_menu_text(s, ip_mode, ipv6_status), parse_mode=ParseMode.HTML,
                                      reply_markup=ipquality_markup(s, ip_mode, ipv6_status))
            return
        ip_text = nq_ip_mode_text(ip_mode)
        jid = launch_job(s, 'ipq', run_ip_quality_task, context.bot, q.message.chat_id, s, ip_mode, ip_mode=ip_text)
        await bot_task_started_notice(context.bot, q.message.chat_id, s, f'IP质量任务（{safe(ip_text)}）', jid is not None)
    elif data.startswith('gb5:'):
        sid = data.split(':', 1)[1]
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        jid = launch_job(s, 'gb5', run_gb5_task, context.bot, q.message.chat_id, s)
        await bot_task_started_notice(context.bot, q.message.chat_id, s, 'GB5', jid is not None)
    elif data.startswith(('stream:', 'streamrun:')):
        sid = data.split(':', 1)[1]
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        region_label = 'IPv4 · 实际出口自动地区'
        jid = launch_job(s, 'stream', run_stream_task, context.bot, q.message.chat_id, s, region=region_label, ip_mode='4')
        await bot_task_started_notice(context.bot, q.message.chat_id, s, f'流媒体检测（{safe(region_label)}）', jid is not None)
    elif data.startswith('ntask:'):
        if not tool_enabled('nexttrace'):
            await q.edit_message_text('NextTrace 已停用。', reply_markup=main_menu_markup())
            return
        sid = data.split(':', 1)[1]
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=main_menu_markup())
            return
        sess = add_session(update, 'nexttrace', sid=sid, endpoint=_endpoint(s))
        await _prompt(update, sess, nexttrace_prompt_text(s) +
                      f'\n\n起点：<code>{safe(_endpoint_text(sess["endpoint"]))}</code>（10 分钟内有效）',
                      _step_markup(sess, [_BACK, _CANCEL]))
    # No issued menu contains ntrun. session_button rejects these legacy callbacks.
    elif data.startswith('bgp:'):
        sid = data.split(':', 1)[1]
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        jid = launch_job(s, 'bgp', run_bgp_task, context.bot, q.message.chat_id, s)
        await bot_task_started_notice(context.bot, q.message.chat_id, s, 'BGP 图任务', jid is not None)
    elif data.startswith('ippure:'):
        sid = data.split(':', 1)[1]
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        jid = launch_job(s, 'ippure', run_ippure_task, context.bot, q.message.chat_id, s)
        await bot_task_started_notice(context.bot, q.message.chat_id, s, 'IPPure 图任务', jid is not None)
    elif data.startswith(('bgpip:', 'ippureip:')):
        action, ip = data.split(':', 1)
        if not is_ipv4(ip):
            await q.answer('无效 IPv4', show_alert=True)
            return
        pseudo = {'id': f'ip-query:{ip}', 'name': ip, 'host': ip}
        if action == 'bgpip':
            jid = launch_job(pseudo, 'bgp', run_bgp_task, context.bot, q.message.chat_id, pseudo, False)
            label = 'BGP 图任务'
        else:
            jid = launch_job(pseudo, 'ippure', run_ippure_task, context.bot, q.message.chat_id, pseudo)
            label = 'IPPure 图任务'
        await bot_task_started_notice(context.bot, q.message.chat_id, pseudo, label, jid is not None)
    elif data.startswith('nqask:'):
        sid = data.split(':', 1)[1]
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        mask = NQ_DEFAULT_MASK
        ipv6_status = stored_ipv6_status(s)
        await q.edit_message_text(
            nq_menu_text(s, mask, '4', ipv6_status),
            parse_mode=ParseMode.HTML, reply_markup=confirm_nq_markup(s, mask, '4', ipv6_status)
        )
    elif data.startswith('nqtoggle:') or data.startswith('nqsel:') or data.startswith('nqproto:'):
        parts = data.split(':')
        _kind, sid = parts[0], parts[1]
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        try:
            mask = int(parts[2]) & NQ_ALL_MASK
        except Exception:
            mask = NQ_DEFAULT_MASK
        ip_mode = parts[3] if len(parts) > 3 else '4'
        ipv6_status = stored_ipv6_status(s)
        await q.edit_message_text(
            nq_menu_text(s, mask, ip_mode, ipv6_status),
            parse_mode=ParseMode.HTML, reply_markup=confirm_nq_markup(s, mask, ip_mode, ipv6_status)
        )
    elif data.startswith('nqrun:'):
        parts = data.split(':')
        sid = parts[1]
        try:
            mask = int(parts[2]) & NQ_ALL_MASK if len(parts) > 2 else NQ_DEFAULT_MASK
        except Exception:
            mask = NQ_DEFAULT_MASK
        ip_mode = parts[3] if len(parts) > 3 else '4'
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        ipv6_status = stored_ipv6_status(s)
        if ip_mode == '46':
            if not ipv6_status[0]:
                await q.edit_message_text(nq_menu_text(s, mask, ip_mode, ipv6_status), parse_mode=ParseMode.HTML,
                                          reply_markup=confirm_nq_markup(s, mask, ip_mode, ipv6_status))
                return
        if mask == 0:
            await q.answer('至少选一项', show_alert=True)
            await q.edit_message_text(
                nq_menu_text(s, mask, ip_mode, ipv6_status) + '\n\n至少选一项才能开始。',
                parse_mode=ParseMode.HTML, reply_markup=confirm_nq_markup(s, mask, ip_mode, ipv6_status)
            )
            return
        selected_text = nq_selected_text(mask)
        ip_text = nq_ip_mode_text(ip_mode)
        jid = launch_job(s, 'nq', run_nq_task, context.bot, q.message.chat_id, s, mask, ip_mode, selected=selected_text, ip_mode=ip_text)
        await bot_task_started_notice(context.bot, q.message.chat_id, s, f'NodeQuality（{safe(selected_text)}；{safe(ip_text)}）', jid is not None)
    elif data.startswith('srv:'):
        sid = data.split(':', 1)[1]
        s = find_server_by_id(sid)
        if not s:
            await q.edit_message_text('这台服务器不在当前清单里。', reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('↩️ 返回列表', callback_data='act:list')]]))
            return
        if not format_server_specs(s.get('specs')):
            await q.edit_message_text(server_detail_text(s) + '\n正在读取配置…', parse_mode=ParseMode.HTML)
            context.application.create_task(_show_server_details(q, s), update=update)
            return
        await q.edit_message_text(await server_detail_text_with_specs(s), parse_mode=ParseMode.HTML, reply_markup=server_markup(s))


async def _show_server_details(q, server):
    # Do not put controls for a replacement endpoint under old connection text.
    before = _endpoint(server)
    text = await server_detail_text_with_specs(server)
    current = find_server_by_id(server_id(server))
    if not current or _endpoint(current) != before or current.get('name') != server.get('name'):
        await q.edit_message_text('服务器信息已变化，请重新选择。', reply_markup=main_menu_markup())
        return
    await q.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=server_markup(current))


async def cancel_input_on_command(update, context):
    if allowed(update):
        clear_add_session(update)


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    # Never log user text, credentials, transport URLs or the Telegram token.
    query = getattr(update, 'callback_query', None)
    stage = 'callback' if query else ('message' if update else 'polling')
    print(f'bot error: {stage} {type(context.error).__name__}', flush=True)
    if update and allowed(update) and getattr(update, 'effective_message', None):
        try:
            await update.effective_message.reply_text('处理请求时发生错误，请先查看任务状态，或用 /list 重新打开。')
        except Exception:
            pass


def build_application(**bot_options):
    app = Application.builder().bot(panel_callbacks.PanelBot(BOT_TOKEN, BUTTONS, **bot_options)).post_init(post_init).build()
    app.add_handler(MessageHandler(filters.COMMAND, cancel_input_on_command), group=-1)
    app.add_handler(CommandHandler(['start', 'help'], start))
    app.add_handler(CommandHandler('version', version_cmd))
    app.add_handler(CommandHandler('list', list_cmd))
    app.add_handler(CommandHandler('status', status_cmd))
    app.add_handler(CommandHandler('addserver', addserver_cmd))
    app.add_handler(CommandHandler('testssh', testssh_cmd, block=False))
    app.add_handler(CommandHandler('testall', testall_cmd, block=False))
    app.add_handler(CommandHandler('exportconfig', export_config_cmd))
    app.add_handler(CommandHandler('info', info_cmd, block=False))
    app.add_handler(CommandHandler('jobs', jobs_cmd))
    app.add_handler(CommandHandler('history', history_cmd))
    app.add_handler(CommandHandler('ip', ip_cmd, block=False))
    app.add_handler(CommandHandler('nexttrace', nexttrace_cmd))
    app.add_handler(CallbackQueryHandler(dispatch_button))
    app.add_handler(MessageHandler(filters.Document.ALL, document_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, fallback_panel))
    app.add_error_handler(error_handler)
    return app


def main():
    startup_check()
    app = build_application()
    print(f'guko telegram bot started v{GUKO_VERSION}', flush=True)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()

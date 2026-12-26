#!/usr/bin/env python3
import base64
import hashlib
import http.cookiejar
import ipaddress
import json
import os
import socket
import ssl
import sys
import tempfile
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

from guko_inventory import (
    allocate_id, check_conflicts, inventory_path, read_inventory, save_snapshot,
    server_id, unique_server,
)

OUT = inventory_path()
PANEL = os.environ.get('NEZHA_URL', os.environ.get('NEZHA_PANEL', '')).strip().removeprefix('https://').removeprefix('http://').rstrip('/')
WS_PATH = os.environ.get('NEZHA_WS_PATH', '/api/v1/ws/server')
SERVICE_URL = f'https://{PANEL}/api/v1/service' if PANEL else ''
SERVER_URL = f'https://{PANEL}/api/v1/server' if PANEL else ''
LOGIN_URL = f'https://{PANEL}/api/v1/login' if PANEL else ''
NEZHA_USER = os.environ.get('NEZHA_USER', '')
NEZHA_PASSWORD = os.environ.get('NEZHA_PASSWORD', '')
ALIASES = json.loads(os.environ.get('GUKO_ALIASES_JSON') or os.environ.get('VPSPILOT_ALIASES_JSON') or '{}')
MAX_MESSAGE = 8 * 1024 * 1024
MAX_HEADER = 64 * 1024


def now_iso():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def fetch_json(url, opener=None, data=None):
    req = urllib.request.Request(url)
    if data is not None:
        req.add_header('Content-Type', 'application/json')
        req.data = json.dumps(data).encode()
    open_url = opener.open if opener is not None else urllib.request.urlopen
    with open_url(req, timeout=10) as r:
        raw = r.read(MAX_MESSAGE + 1)
        if len(raw) > MAX_MESSAGE:
            raise ValueError('Nezha response too large')
        return json.loads(raw)


def fetch_admin_servers():
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    login = fetch_json(LOGIN_URL, opener, {'username': NEZHA_USER, 'password': NEZHA_PASSWORD})
    if login.get('success') is not True:
        raise RuntimeError('Nezha login failed')
    data = fetch_json(SERVER_URL, opener)
    if data.get('success') is not True:
        raise RuntimeError('Nezha server API failed')
    return data.get('data')


def ws_read_one(host=PANEL, path=WS_PATH):
    key = base64.b64encode(os.urandom(16)).decode()
    ctx = ssl.create_default_context()
    sock = ctx.wrap_socket(socket.create_connection((host, 443), timeout=10), server_hostname=host)
    buf = bytearray()
    deadline = time.monotonic() + 20

    def receive():
        if time.monotonic() >= deadline:
            raise TimeoutError('Nezha WebSocket timeout')
        chunk = sock.recv(4096)
        if not chunk:
            raise EOFError('Nezha WebSocket closed before snapshot')
        buf.extend(chunk)

    def take(n):
        while len(buf) < n:
            receive()
        result = bytes(buf[:n])
        del buf[:n]
        return result

    try:
        req = (
            f'GET {path} HTTP/1.1\r\n'
            f'Host: {host}\r\n'
            'Upgrade: websocket\r\n'
            'Connection: Upgrade\r\n'
            f'Sec-WebSocket-Key: {key}\r\n'
            'Sec-WebSocket-Version: 13\r\n'
            f'Origin: https://{host}\r\n\r\n'
        )
        sock.sendall(req.encode())
        while b'\r\n\r\n' not in buf:
            receive()
            if len(buf) > MAX_HEADER:
                raise ValueError('Nezha WebSocket header too large')
        head = take(buf.index(b'\r\n\r\n') + 4).splitlines()
        accept = base64.b64encode(hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
        if (head[0].split()[1:2] != [b'101'] or not any(
                line.lower().startswith(b'sec-websocket-accept:') and line.split(b':', 1)[1].strip() == accept
                for line in head[1:])):
            raise RuntimeError('Nezha WebSocket handshake failed')
        b1, b2 = take(2)
        if b1 not in (0x81, 0x82) or b2 & 0x80:
            raise ValueError('unsupported Nezha WebSocket frame')
        length = b2 & 0x7f
        if length >= 126:
            length = int.from_bytes(take(2 if length == 126 else 8), 'big')
        if length > MAX_MESSAGE:
            raise ValueError('Nezha WebSocket message too large')
        return json.loads(take(length).decode())
    finally:
        sock.close()


def fetch_service_stats():
    data = fetch_json(SERVICE_URL)
    stats = data.get('data', {}).get('cycle_transfer_stats', {}) if data.get('success') else {}
    by_sid = {}
    for item in stats.values():
        names = item.get('server_name') or {}
        transfers = item.get('transfer') or {}
        nexts = item.get('next_update') or {}
        for sid in names:
            try:
                sid_i = int(sid)
            except (TypeError, ValueError):
                continue
            by_sid[sid_i] = {
                'traffic_name': item.get('name'),
                'cycle_from': item.get('from'),
                'cycle_to': item.get('to'),
                'traffic_max': item.get('max'),
                'traffic_used': transfers.get(sid),
                'next_update': nexts.get(sid),
            }
    return by_sid


def _sid(value):
    if not str(value).isascii() or not str(value).isdigit() or int(value) <= 0:
        raise ValueError('invalid Nezha ID')
    return int(value)


def validate_snapshot(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError('empty or invalid Nezha snapshot; refusing to write')
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('name'), str) or not row['name'].strip():
            raise ValueError('invalid Nezha record')
        sid = _sid(row.get('id'))
        if sid in seen:
            raise ValueError('duplicate Nezha ID')
        seen.add(sid)
        for obj in (row.get('host'), row.get('geoip'), row.get('state')):
            if obj is not None and not isinstance(obj, dict):
                raise ValueError('invalid Nezha metadata')


def merge_snapshot(inv, rows, traffic):
    validate_snapshot(rows)
    source = f'nezha:{PANEL}'
    existing = {}
    for item in inv['servers']:
        if item.get('source') != source:
            continue
        sid = _sid(item.get('nezha_id'))
        if sid in existing or unique_server(server_id(item), inv['servers']) is None:
            raise ValueError('ambiguous Nezha inventory ID')
        existing[sid] = item

    # No pruning or reordering. Do not treat a manual node or another panel
    # with a matching number as the same server. Remote data never selects
    # replacement credentials or silently moves a saved SSH destination.
    for row in rows:
        sid = _sid(row['id'])
        geo = row.get('geoip') or {}
        ip = geo.get('ip') or {}
        if not isinstance(ip, dict):
            raise ValueError('invalid Nezha address metadata')
        address = ip.get('ipv4_addr')
        ipv6 = ip.get('ipv6_addr')
        if address:
            address = str(ipaddress.IPv4Address(address))
        if ipv6:
            ipv6 = str(ipaddress.IPv6Address(ipv6))
        item = existing.get(sid)
        if item is None:
            item = {
                'id': allocate_id(inv), 'source': source, 'nezha_id': sid,
                'role': 'nezha', 'risk': 'normal', 'name': row['name'].strip(),
                'host': address, 'state': {},
            }
            aliases = ALIASES.get(str(sid)) or ALIASES.get(sid)
            if aliases:
                item['aliases'] = aliases
            check_conflicts(item, inv)
            inv['servers'].append(item)
        else:
            if row.get('uuid') and item.get('uuid') and item['uuid'] != row['uuid']:
                raise ValueError(f'Nezha ID {sid}: UUID changed; manual review required')
            if address and item.get('host') and address != item['host']:
                raise ValueError(f'Nezha ID {sid}: address changed; manual review required')
        if ipv6 and not item.get('ipv6_status'):
            item.setdefault('ipv6', ipv6)
        country = geo.get('country_code') or row.get('country_code')
        if country:
            item.setdefault('country', country)
        host = row.get('host') or {}
        metadata = {key: host.get(key) for key in ('platform', 'platform_version', 'arch', 'virtualization', 'mem_total', 'disk_total')}
        if host.get('cpu'):
            metadata['cpu'] = ', '.join(host['cpu'])
        metadata.update({key: row.get(key) for key in ('display_index', 'last_active', 'uuid', 'public_note')})
        metadata.update(traffic.get(sid, {}))
        item.update({k: v for k, v in metadata.items() if v is not None and v != ''})
        if row.get('state'):
            item['state'] = {**(item.get('state') or {}), **row['state']}


def _replace_json(path, data, mode):
    # Do not truncate a bind-mounted inventory if atomic replacement fails.
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            os.fchmod(f.fileno(), mode)
            json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def main():
    if not PANEL:
        raise SystemExit('NEZHA_URL is not configured')
    if NEZHA_USER or NEZHA_PASSWORD:
        if not NEZHA_USER or not NEZHA_PASSWORD:
            raise ValueError('incomplete Nezha credentials')
        rows = fetch_admin_servers()
        now, online = int(time.time() * 1000), None
    else:
        ws = ws_read_one()
        rows = ws.get('servers')
        now, online = ws.get('now'), ws.get('online')
    validate_snapshot(rows)
    traffic = fetch_service_stats()
    inv = read_inventory(OUT, missing={'servers': [], 'source': f'nezha:{PANEL}'})
    merge_snapshot(inv, rows, traffic)
    inv['updated_at'] = now_iso()
    if now is not None:
        inv['now'] = now
    inv['online'] = online if online is not None else sum(bool(row.get('last_active')) for row in rows)
    save_snapshot(OUT, inv, _replace_json)
    print(f'updated {OUT}: {len(rows)} received, {len(inv["servers"])} retained')


if __name__ == '__main__':
    main()

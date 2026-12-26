"""GUKO Kat SS/AnyTLS adapter, AGPL-3.0-only. No import-time I/O.

The remote side is a bounded, read-only POSIX collector. Never run Kat, a
manager, jq/Python or an API to read nodes. Unknown authority fails closed.
"""
import base64
import hashlib
import ipaddress
import json
import re
import shlex
from urllib.parse import quote

KINDS = ('ss', 'anytls')
PROTOCOL = {'ss': 'shadowsocks', 'anytls': 'anytls'}
METHODS = {'2022-blake3-aes-128-gcm': 16, '2022-blake3-aes-256-gcm': 32,
           '2022-blake3-chacha20-poly1305': 32, 'aes-128-gcm': 0,
           'aes-256-gcm': 0, 'chacha20-ietf-poly1305': 0}
from tool_sources import valid_core_version
MAX_FILE = 1 << 20
MAX_TOTAL = 4 << 20
MAX_WIRE = 18 << 20
SNAPSHOT_EXIT = 20
ERROR = 'Kat发现不完整、配置不受支持或存在后端冲突；已拒绝安装/修改，请手动检查'
MIGRATE = '存在旧布局Kat单元；GUKO不发起安装，请先在机器上运行 kat manage migrate（需要 Kat ≥0.9.0）'
MANAGE_REQUIRED = '该机 Kat 内核不支持内置管理，请先升级内核（kat manage update 或手动升级到 ≥0.9.0）'
MANAGE_UNSUPPORTED = 'Kat 内核内置管理能力不兼容，已拒绝新装；需要 Kat-Server ≥0.9.0 的 kat manage（按实际能力校验，不按版本放行）'
MAX_CAPABILITIES = 16384
# Both SSH sessions may fetch two assets (shell_download: 180s each).
# Reserve time for discovery/hash checks, forced termination and SSH teardown.
CAPABILITY_SECONDS = 15
INSTALL_SECONDS = 1500
PROBE_TIMEOUT = 2 * 180 + CAPABILITY_SECONDS + 120
INSTALL_TIMEOUT = PROBE_TIMEOUT + INSTALL_SECONDS + 120
READBACK_TIMEOUT = 180
CAPABILITY_INVALID = 'Kat管理能力响应格式异常或超限，无法确认是否支持；未安装'
SETUP_ERRORS = {
    23: 'Kat发现/内核身份不完整或状态变化，已停止；请重新只读检查',
    65: 'Kat冻结资产下载或摘要校验失败，已停止',
    66: 'Kat管理能力命令执行失败，无法确认是否支持；未安装',
    67: 'Kat管理能力探测超时，未安装',
    68: 'Kat管理能力摘要变化，已停止；请重新只读确认',
    69: CAPABILITY_INVALID,
    75: 'Kat共享实例写锁不可用或已有安装进行中；请稍后只读检查',
    77: 'Kat权限、临时目录或可执行权限检查失败；已停止',
    78: 'Kat新装缺前置条件：需要 Linux amd64/systemd 及已有下载和 flock 工具；未变更服务',
}
CONFIG = '/etc/kat/config.json'
# Separately installed, not owned by kat manage. Never use it for installation.
STANDALONE = 'kat-dw-ready.service'
STANDALONE_EXE = '/usr/local/lib/kat-dw-ready/kat'
STANDALONE_CONFIG = '/etc/kat-dw-ready/ss.json'
INBOUND_NAME = r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}'
HEAD = 'GUKO_KAT_V1\n'
TAIL = 'GUKO_KAT_END\n'


class KatError(ValueError):
    """Only fixed secret-free text crosses the bot boundary."""


def reject(message=ERROR):
    raise KatError(message)


# No writes, temp files, eval, sourced configuration or network on this path.
SHELL = r'''
export LC_ALL=C
bad() { printf '%s\n' 'GUKO_STATUS:Kat发现不完整或配置变化，已拒绝安装/修改' >&2; exit 23; }
for t in systemctl stat od readlink sha256sum sort awk tr dirname id uname; do
 command -v "$t" >/dev/null 2>&1 || bad
done
[ "$(id -u)" = 0 ] || exit 77
[ -d /proc/1 ] || bad
secure() {
 p=$1
 case "$p" in /*) :;; *) bad;; esac
 case "$p" in *[!A-Za-z0-9_./+@:-]*|*/../*|*/./*|*//*) bad;; esac
 [ -f "$p" ] && [ ! -L "$p" ] || bad
 mode=$(stat -c %a -- "$p") || bad
 [ -r "$p" ] && [ "$((0$mode & 0444))" -ne 0 ] || exit 77
 while [ "$p" != / ]; do
  [ ! -L "$p" ] || bad
  [ "$(stat -c %u -- "$p")" = 0 ] || exit 77
  mode=$(stat -c %a -- "$p") || bad
  [ "$((0$mode & 0022))" -eq 0 ] || exit 77
  p=$(dirname -- "$p") || bad
 done
}
emit() {
 key=$1; name=$2; value=$3
 nh=$(printf '%s' "$name" | od -An -v -tx1 | tr -d ' \n') || bad
 printf 'KAT_RECORD %s %s\n' "$key" "$nh"
 printf '%s' "$value" | od -An -v -tx1 || bad
 printf '\nKAT_END\n'
}
file_record() {
 typ=$1; name=$2; path=$3
 secure "$path"
 sig=$(stat -c '%d:%i:%s:%Y:%Z:%a:%u:%g' -- "$path") || bad
 size=$(stat -c %s -- "$path") || bad
 [ "$size" -le 1048576 ] || bad
 total=$((total + size)); [ "$total" -le 4194304 ] || bad
 sum=$(sha256sum -- "$path"); sum=${sum%% *}
 nh=$(printf '%s' "$name" | od -An -v -tx1 | tr -d ' \n') || bad
 printf 'KAT_RECORD %s %s\n' "$typ" "$nh"
 od -An -v -tx1 -N 1048577 -- "$path" || bad
 printf '\nKAT_END\n'
 [ "$sig" = "$(stat -c '%d:%i:%s:%Y:%Z:%a:%u:%g' -- "$path")" ] || bad
 after=$(sha256sum -- "$path"); after=${after%% *}; [ "$sum" = "$after" ] || bad
}
props() {
 properties=$(systemctl show --no-pager -p Id -p LoadState -p ActiveState -p SubState -p MainPID -p FragmentPath -p DropInPaths -p NeedDaemonReload -p UnitFileState -p ExecStart -- "$1" 2>/dev/null)
 rc=$?
 if [ "$rc" -ne 0 ]; then
  case "$properties" in *'LoadState=not-found'*) :;; *) bad;; esac
 fi
}
discover() {
 total=0
 [ ! -L /etc/kat ] || bad
 # A partial installation of the unowned standalone service is not absence.
 for trace in /usr/local/lib/kat-dw-ready /etc/kat-dw-ready /etc/systemd/system/kat-dw-ready.service; do
  if [ -e "$trace" ] || [ -L "$trace" ]; then
   [ -f /etc/kat-dw-ready/ss.json ] && [ -f /usr/local/lib/kat-dw-ready/kat ] || bad
  fi
 done
 list1=$(systemctl list-unit-files --type=service --no-legend --no-pager 'kat.service' 'kat-*.service' 2>/dev/null) || bad
 list2=$(systemctl list-units --all --type=service --no-legend --no-pager --plain 'kat.service' 'kat-*.service' 2>/dev/null) || bad
 units=$(printf '%s\n%s\nkat.service\nkat-ss.service\nkat-anytls.service\n' "$list1" "$list2" | awk 'NF {print $1}')
 # Include custom-named active services, anchored ONLY by an actual Kat exe.
 proc_count=0; standalone_pid=0
 for proc in /proc/[0-9]*; do
  proc_count=$((proc_count+1)); [ "$proc_count" -le 8192 ] || bad
  [ -L "$proc/exe" ] || continue
  exe=$(readlink -- "$proc/exe" 2>/dev/null) || {
   [ ! -d "$proc" ] && continue
   # A reaped task, kernel thread or single-thread zombie has no executable.
   # Parse after the last ')' (comm may contain spaces, ')' or newlines).
   flags=$(awk 'END {if (!sub(/^.*\) /, "")) exit 1;
     if ($1 == "Z" && $18 == 1 && $7 ~ /^[0-9]+$/) print "zombie"; else print $7}' "$proc/stat" 2>/dev/null) || {
    [ ! -d "$proc" ] && continue
    bad
   }
   case "$flags" in zombie) continue;; ''|*[!0-9]*) bad;; esac
   [ "$((flags & 2097152))" -ne 0 ] && continue
   bad
  }
  case "$exe" in
   /usr/local/bin/kat|/usr/local/lib/kat-dw-ready/kat) :;;
   */kat|*'/kat (deleted)') bad;;
   *) continue;;
  esac
  cg=$(od -An -v -tx1 -N 16385 -- "$proc/cgroup" 2>/dev/null) || bad
  [ "$(stat -c %s -- "$proc/cgroup")" -le 16384 ] || bad
  unit=$(awk -F/ '{for(i=1;i<=NF;i++) if($i ~ /\.service$/) print $i}' "$proc/cgroup" | sort -u) || bad
  case "$unit" in ''|*'
'*) bad;; esac
  if [ "$exe" = /usr/local/lib/kat-dw-ready/kat ]; then
   [ "$unit" = kat-dw-ready.service ] && [ "$standalone_pid" = 0 ] || bad
   standalone_pid=${proc##*/}
  fi
  units=$(printf '%s\n%s\n' "$units" "$unit")
 done
 units=$(printf '%s\n' "$units" | sort -u)
 count=0
 for unit in $units; do
  case "$unit" in *[!A-Za-z0-9_.@:-]*|''|[!A-Za-z0-9]*) bad;; esac
  case "$unit" in *.service) :;; *) bad;; esac
  count=$((count+1)); [ "$count" -le 32 ] || bad
  props "$unit"; emit unit "$unit" "$properties"
  fragment=$(printf '%s\n' "$properties" | awk -F= '$1=="FragmentPath" {print substr($0,14)}')
  pid=$(printf '%s\n' "$properties" | awk -F= '$1=="MainPID" {print $2}')
  case "$pid" in ''|*[!0-9]*) bad;; esac
  if [ -n "$fragment" ]; then
   canonical=$(readlink -f -- "$fragment") || bad
   # Permit the ordinary /lib -> /usr/lib system alias, not redirected units.
   case "$fragment" in /lib/systemd/system/*) :;; *) [ "$canonical" = "$fragment" ] || bad;; esac
   file_record unitfile "$unit" "$canonical"
  fi
  binary=/usr/local/bin/kat
  if [ "$unit" = kat-dw-ready.service ]; then
   [ "$pid" -gt 0 ] && [ "$pid" = "$standalone_pid" ] || bad
   binary=/usr/local/lib/kat-dw-ready/kat
   secure "$binary"
   [ "$(stat -c %s "$binary")" -le 268435456 ] || bad
  fi
  if [ "$pid" -gt 0 ]; then
   [ "$(readlink -- "/proc/$pid/exe")" = "$binary" ] || bad
   disk=$(sha256sum "$binary") || bad; disk=${disk%% *}
   live=$(sha256sum "/proc/$pid/exe") || bad; live=${live%% *}; [ "$live" = "$disk" ] || bad
   if [ "$unit" = kat-dw-ready.service ]; then emit standalone "$unit" "$disk"; fi
   # proc files have st_size=0: use bounded od, then bound bytes in bot parser.
   printf 'KAT_RECORD cmdline '; printf '%s' "$unit" | od -An -v -tx1 | tr -d ' \n'; printf '\n'
   od -An -v -tx1 -N 16385 -- "/proc/$pid/cmdline" || bad
   printf '\nKAT_END\n'
   cg=$(od -An -v -tx1 -N 16385 -- "/proc/$pid/cgroup") || bad
   emit cgroup "$unit" "$cg"
   props "$unit"
   [ "$(printf '%s\n' "$properties" | awk -F= '$1=="MainPID" {print $2}')" = "$pid" ] || bad
  fi
 done
 for kind in ss anytls; do
  legacy=anytls; bin=anytls-server; config=/etc/systemd/system/anytls.service; dir=/etc/anytls
  if [ "$kind" = ss ]; then legacy=ss-rust; bin=ss-rust; config=/etc/ss-rust/config.json; dir=/etc/ss-rust; fi
  props "$legacy.service"; emit legacy "$kind" "$properties"
  trace=0
  for f in "/usr/local/bin/$bin" "$config" "$dir" "/etc/systemd/system/$legacy.service" "/usr/lib/systemd/system/$legacy.service" "/lib/systemd/system/$legacy.service"; do
   if [ -e "$f" ] || [ -L "$f" ]; then trace=1; fi
  done
  emit legacy_trace "$kind" "$trace"
 done
 if [ -e /usr/local/bin/kat ] || [ -L /usr/local/bin/kat ]; then
  secure /usr/local/bin/kat
  [ "$(stat -c %s /usr/local/bin/kat)" -le 268435456 ] || bad
  sum=$(sha256sum /usr/local/bin/kat); emit binary kat "${sum%% *}"
 else emit binary kat absent; fi
 if [ -e /var/lib/kat-manager/kernel.json ] || [ -L /var/lib/kat-manager/kernel.json ]; then
  file_record kernel kat /var/lib/kat-manager/kernel.json
 else emit kernel kat absent; fi
 count=0
 for f in /etc/kat/*.json /etc/kat-dw-ready/ss.json; do
  if [ -e "$f" ] || [ -L "$f" ]; then
   count=$((count+1)); [ "$count" -le 32 ] || bad
   secure "$f"; [ "$(stat -c %s -- "$f")" -le 1048576 ] || bad
   emit configpath "$f" "$f"
   sig=$(stat -c '%d:%i:%s:%Y:%Z:%a:%u:%g' -- "$f") || bad
   hash=$(sha256sum -- "$f"); hash=${hash%% *}
   emit configsig "$f" "$sig:$hash"
  fi
 done
 # Partial standard-unit traces never count as clean absence.
 for d in /etc/systemd/system /usr/lib/systemd/system /lib/systemd/system; do
  for f in "$d"/kat.service.d "$d"/kat-*.service.d; do
   if [ -e "$f" ] || [ -L "$f" ]; then bad; fi
  done
 done
}
'''


def collector_command():
    return SHELL + "\nprintf 'GUKO_KAT_V1\\n'\ndiscover\nprintf 'GUKO_KAT_END\\n'\nexit 20\n"


def safe_path(value):
    if not isinstance(value, str) or not re.fullmatch(r'/[A-Za-z0-9_./+@:-]+', value) or any(x in value.split('/') for x in ('..', '.')) or '//' in value:
        reject()
    return value


def records(raw):
    if not isinstance(raw, str) or len(raw) > MAX_WIRE or not raw.startswith(HEAD) or not raw.endswith(TAIL):
        reject()
    body = raw[len(HEAD):-len(TAIL)]
    result = {}
    for block in body.split('KAT_END\n')[:-1]:
        header, sep, encoded = block.partition('\n')
        match = re.fullmatch(r'KAT_RECORD ([a-z_]+) ([0-9a-f]+)', header)
        if not sep or not match or not re.fullmatch(r'[0-9a-f \n]*', encoded):
            reject()
        try:
            name = bytes.fromhex(match[2]).decode('utf-8')
            data = bytes.fromhex(encoded)
        except (ValueError, UnicodeError):
            reject()
        key = (match[1], name)
        if key in result or len(name) > 256 or len(data) > MAX_FILE:
            reject()
        result[key] = data
    if not body.endswith('KAT_END\n') or body.split('KAT_END\n')[-1] or len(result) > 240:
        reject()
    return result


def text(data):
    try:
        value = data.decode('utf-8')
    except (UnicodeError, AttributeError):
        reject()
    if any(ord(c) < 32 and c not in '\n\t' or ord(c) == 127 for c in value):
        reject()
    return value


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            reject()
        result[key] = value
    return result


def loads(data):
    try:
        return json.loads(text(data), object_pairs_hook=unique, parse_constant=lambda _: reject())
    except (ValueError, TypeError, RecursionError):
        reject()


def properties(data):
    result = {}
    for line in text(data).splitlines():
        key, sep, value = line.partition('=')
        if not sep or key in result:
            reject()
        result[key] = value
    return result


def unit_config(raw, consolidated=False, standalone=False):
    allowed = {'Description', 'After', 'Wants', 'Type', 'User', 'Group', 'ExecStart',
               'Restart', 'RestartSec', 'LimitNOFILE', 'WantedBy'}
    if consolidated:
        allowed.add('ExecReload')
    if standalone:
        allowed.update({'ExecStartPre','ExecStopPost','Environment','BindReadOnlyPaths',
                        'RestrictAddressFamilies','NoNewPrivileges','PrivateTmp','ProtectSystem','ProtectHome'})
    seen, marks, start, section = set(), {}, None, None
    for line in text(raw).splitlines():
        if not line or line.startswith('#'):
            if line.startswith('# KatManager'):
                key, sep, value = line[12:].partition('=')
                # The layout keeps a legacy unit's adoption stamp per inbound (or once, globally).
                valid = (key in ('SHA256', 'Adopted') or re.fullmatch(r'(TLS|SNI|Adopted)\.' + INBOUND_NAME, key)) if consolidated else key in ('SHA256', 'TLS', 'SNI', 'Adopted')
                if not sep or not valid or key in marks:
                    reject()
                if key.partition('.')[0] == 'Adopted' and not re.fullmatch(r'[0-9]{8}T[0-9]{6}Z', value):
                    reject()
                marks[key] = value
            continue
        if line.startswith('['):
            if line not in ('[Unit]', '[Service]', '[Install]'):
                reject()
            section = line
            continue
        key, sep, value = line.partition('=')
        if not sep or key not in allowed or key in seen:
            reject()
        seen.add(key)
        if key == 'ExecReload' and (section != '[Service]' or value != '/bin/kill -HUP $MAINPID'):
            reject()
        if key == 'ExecStart':
            if section != '[Service]':
                reject()
            try:
                start = shlex.split(value)
            except ValueError:
                reject()
    if standalone:
        if marks or start != [STANDALONE_EXE, 'run', STANDALONE_CONFIG]:
            reject()
        return STANDALONE_CONFIG, {}, start
    if not start or len(start) != 3 or start[:2] != ['/usr/local/bin/kat', 'run']:
        reject()
    if consolidated and (start[2] != CONFIG or 'ExecReload' not in seen or 'SHA256' not in marks):
        reject()
    return safe_path(start[2]), marks, start


def discovery(raw):
    r = records(raw)
    allowed = {'unit','unitfile','cmdline','cgroup','legacy','legacy_trace','binary','kernel','configpath','configsig'}
    if any(k not in allowed and (k, name) != ('standalone', STANDALONE) for k, name in r):
        reject()
    try:
        digest = text(r['binary', 'kat'])
        kernel_raw = r['kernel', 'kat']
        core = None if kernel_raw == b'absent' else loads(kernel_raw)
        if digest == 'absent':
            if core is not None:
                reject()
        elif not re.fullmatch(r'[0-9a-f]{64}', digest) or not isinstance(core, dict) or core.get('sha256') != digest or not valid_core_version(core.get('version')):
            reject('Kat内核记录/内容不一致或版本标识不合法，已停止；不接管或升级内核')
        instances, paths = [], set()
        for (typ, name), data in r.items():
            if typ == 'configpath':
                if text(data) != name:
                    reject()
                paths.add(safe_path(name))
            if typ != 'unit':
                continue
            p = properties(data)
            if p.get('LoadState') == 'not-found':
                if p.get('FragmentPath') or p.get('MainPID') not in ('0', ''):
                    reject()
                continue
            if p.get('LoadState') != 'loaded' or p.get('Id') != name or p.get('DropInPaths') or p.get('NeedDaemonReload') != 'no':
                reject()
            state = p.get('ActiveState')
            if state not in ('active', 'inactive', 'failed') or state == 'active' and p.get('SubState') != 'running':
                reject()
            standalone = name == STANDALONE
            path, marks, argv = unit_config(r['unitfile', name], name == 'kat.service', standalone)
            if name in ('kat.service', STANDALONE) and p.get('FragmentPath') != '/etc/systemd/system/' + name:
                reject()
            if standalone:
                if state != 'active' or not re.fullmatch(rb'[0-9a-f]{64}', r['standalone', name]):
                    reject()
            elif not p.get('FragmentPath') or core is None:
                reject()
            # systemd structured ExecStart includes dynamic timestamps; only a
            # single exact executable/argv and no ignored failures are allowed.
            start = p.get('ExecStart', '')
            exe = re.escape(argv[0])
            match = re.fullmatch(r'\{ path=' + exe + r' ; argv\[\]=' + exe + r' run ([/A-Za-z0-9_.+@:-]+) ; ignore_errors=no ;[^{}]*\}', start)
            if not match or match[1] != path:
                reject()
            if 'SHA256' in marks and marks['SHA256'] != digest:
                reject()
            if state == 'active':
                args = r['cmdline', name]
                if len(args) > 16384 or not args.endswith(b'\0') or args.split(b'\0')[:-1] != [v.encode() for v in argv]:
                    reject()
                cg_hex = text(r['cgroup', name])
                cg = text(bytes.fromhex(cg_hex))
                if len(cg) > 16384 or not any(line.endswith('/' + name) for line in cg.splitlines()):
                    reject()
            elif p.get('MainPID') != '0':
                reject()
            instances.append({'unit': name, 'path': path, 'state': state, 'markers': marks})
            paths.add(path)
        standalone = any(i['unit'] == STANDALONE for i in instances)
        if standalone or STANDALONE_CONFIG in paths or ('standalone', STANDALONE) in r:
            if (not standalone or len(instances) != 1 or core is not None or paths != {STANDALONE_CONFIG}
                    or ('configsig', STANDALONE_CONFIG) not in r):
                reject()
        consolidated = any(i['unit'] == 'kat.service' for i in instances)
        if consolidated and len(instances) != 1:
            reject('新旧Kat布局混存，已拒绝安装/导出；请先在机器上运行 kat manage migrate（需要 Kat ≥0.9.0）')
        # Check ownership before filtering by protocol, even in old layouts.
        if paths != {i['path'] for i in instances} or len(paths) != len(instances):
            reject('存在无唯一权威Kat服务对应的配置，已拒绝安装/导出')
        if consolidated and paths != {CONFIG}:
            reject()
        legacy = {}
        for kind in KINDS:
            p = properties(r['legacy', kind])
            trace = text(r['legacy_trace', kind])
            if trace not in ('0', '1'):
                reject()
            active = p.get('ActiveState')
            if active not in ('active', 'inactive', 'failed'):
                reject()
            legacy[kind] = {'trace': trace == '1' or p.get('LoadState') != 'not-found',
                            'conflict': active != 'inactive' or p.get('UnitFileState', '') not in ('', 'disabled', 'not-found', 'masked')}
        return {'digest': hashlib.sha256(raw.encode()).hexdigest(), 'records': r,
                'instances': instances, 'paths': sorted(paths), 'core': core, 'legacy': legacy,
                'layout': 'standalone' if standalone else 'consolidated' if consolidated else 'legacy' if instances else 'absent'}
    except KatError:
        raise
    except (KeyError, ValueError, TypeError, UnicodeError):
        reject()


def config_command(plan):
    if len(plan['paths']) > 32 or not re.fullmatch(r'[0-9a-f]{64}', plan['digest']):
        reject()
    result = SHELL + '\nfirst=$(discover) || bad\n'
    result += 'sum=$(printf "%s\\n" "GUKO_KAT_V1" "$first" "GUKO_KAT_END" | sha256sum); sum=${sum%% *}\n'
    result += '[ "$sum" = ' + shlex.quote(plan['digest']) + ' ] || bad\n'
    result += 'printf "GUKO_KAT_V1\\n"\nprintf "%s\\n" "$first"\ntotal=0\n'
    for index, path in enumerate(plan['paths']):
        q = shlex.quote(safe_path(path))
        var = 'hash' + str(index)
        result += var+'=$(sha256sum '+q+'); '+var+'=${'+var+'%% *}\n'
        result += 'file_record config ' + q + ' ' + q + '\n'
    result += 'last=$(discover) || bad\n[ "$first" = "$last" ] || bad\n'
    for index, path in enumerate(plan['paths']):
        result += 'h=$(sha256sum '+shlex.quote(path)+'); h=${h%% *}; [ "$h" = "$hash'+str(index)+'" ] || bad\n'
    result += 'printf "GUKO_KAT_END\\n"\nexit 20\n'
    return result


def checked_string(value):
    if not isinstance(value, str) or not 1 <= len(value.encode()) <= 4096 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        reject()
    return value


def endpoint(value):
    value = checked_string(value)
    match = re.fullmatch(r'(\[[^\]]+\]|[^:]+):([0-9]+)', value)
    if not match:
        reject()
    host = match[1].strip('[]')
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        reject()
    if (ip.version == 6) != match[1].startswith('[') or not 1 <= int(match[2]) <= 65535:
        reject()
    return ip, int(match[2])


def validate_consolidated(data, marks):
    """Names are the v0.2 authority; never apply one inbound's TLS to another."""
    names = {}
    managed = dict(PROTOCOL, trojan='trojan', socks5='socks5')
    for inbound in data['inbounds']:
        if not isinstance(inbound, dict):
            reject()
        name = inbound.get('name')
        if not isinstance(name, str) or not re.fullmatch(INBOUND_NAME, name) or name in names:
            reject()
        if name in managed and inbound.get('protocol') != managed[name]:
            reject()
        names[name] = inbound
    for key, value in marks.items():
        if not isinstance(key, str) or not isinstance(value, str):
            reject()
        if key == 'SHA256':
            continue
        if key == 'Adopted':
            if not re.fullmatch(r'[0-9]{8}T[0-9]{6}Z', value):
                reject()
            continue
        marker, sep, name = key.partition('.')
        if not sep or marker not in ('TLS', 'SNI', 'Adopted') or name not in names:
            reject()
        if marker == 'Adopted':
            if not re.fullmatch(r'[0-9]{8}T[0-9]{6}Z', value):
                reject()
            continue
        if not value or names[name].get('protocol') not in ('anytls', 'trojan'):
            reject()
        if marker == 'SNI':
            tls = names[name].get('tls')
            if names[name]['protocol'] != 'trojan' or not isinstance(tls, dict) or set(tls) != {'cert', 'key'}:
                reject()
            safe_path(tls['cert']); safe_path(tls['key'])
    for name, inbound in names.items():
        if inbound.get('protocol') in ('anytls', 'trojan') and 'TLS.' + name not in marks:
            reject()


def inbound_markers(owner, inbound):
    if owner['unit'] != 'kat.service':
        return owner['markers']
    return {key: owner['markers'][key + '.' + inbound['name']]
            for key in ('TLS', 'SNI') if key + '.' + inbound['name'] in owner['markers']}


def is_installed(kind, plan, nodes):
    if kind not in KINDS:
        reject()
    if plan['layout'] == 'consolidated':
        return any(n['name'] == kind for n in nodes)
    return bool(nodes)


def require_installable(plan):
    if plan['layout'] == 'standalone':
        reject('独立 Kat 实例仅支持读取，不自动安装或修改。')
    if plan['layout'] == 'legacy':
        reject(MIGRATE)
    if plan['layout'] not in ('absent', 'consolidated'):
        reject()
    if plan['layout'] == 'absent' and plan['paths']:
        reject('存在无权威Kat服务对应的配置，已拒绝安装')
    if any(plan.get('legacy', {}).get(k) != {'trace': False, 'conflict': False} for k in KINDS):
        reject('存在旧后端痕迹或状态不明；仅允许读取可确认的Kat配置，不自动安装')


def verify_install(kind, before, after, nodes):
    """Require exactly one new managed addition, preserving ALL previous content."""
    require_installable(before)
    if kind not in KINDS or after['layout'] != 'consolidated':
        reject('安装后未发现新布局的受管Kat入站，未宣称成功；请手动检查')
    require_installable(after)
    current = after['configs'][CONFIG]
    previous = before['configs'][CONFIG] if before['layout'] == 'consolidated' else {'inbounds': []}
    old_names = {i['name'] for i in previous['inbounds']}
    added = [i for i in current['inbounds'] if i['name'] not in old_names]
    if (len(added) != 1 or added[0]['name'] != kind
            or added[0]['protocol'] != PROTOCOL[kind]
            or not any(n['name'] == added[0]['name'] for n in nodes)):
        reject('安装后未发现唯一预期Kat新入站，未宣称成功；请手动检查')
    name = added[0]['name']
    if before['layout'] == 'consolidated':
        rest = dict(current, inbounds=[i for i in current['inbounds'] if i['name'] != name])
        old_marks = before['instances'][0]['markers']
        new_marks = {key: value for key, value in after['instances'][0]['markers'].items()
                     if key not in ('TLS.' + name, 'SNI.' + name)}
        if (json.dumps(rest, sort_keys=True, separators=(',', ':')) != json.dumps(previous, sort_keys=True, separators=(',', ':'))
                or new_marks != old_marks):
            reject('安装后其它Kat入站/全局配置/TLS标记发生变化，未宣称成功；请手动检查')


def parse_nodes(kind, plan, raw):
    if kind not in KINDS:
        reject()
    r = records(raw)
    for key, value in plan['records'].items():
        if r.get(key) != value:
            reject()
    configs = {name: loads(data) for (typ, name), data in r.items() if typ == 'config'}
    if set(configs) != set(plan['paths']) or len(r) != len(plan['records']) + len(configs):
        reject()
    nodes = []
    for path, data in configs.items():
        owners = [item for item in plan['instances'] if item['path'] == path]
        if len(owners) != 1:
            reject('存在无唯一权威Kat服务对应的协议配置，已拒绝安装/导出')
        if not isinstance(data, dict) or not isinstance(data.get('inbounds'), list) or not 1 <= len(data['inbounds']) <= 64:
            reject()
        # We do not interpret or execute routing/provider/API blocks. The
        # supported export contract is the explicit validated inbound shape, not a version.
        known_root = {'inbounds','limits','dns','routing','udp_bind_ipv4','udp_bind_ipv6','providers','outbounds','groups','rule_sets','geoip','geosite','asn','log','stats','api','security','direct'}
        if data.keys() - known_root:
            reject()
        for key in data.keys() - {'inbounds','udp_bind_ipv4','udp_bind_ipv6'}:
            expected = list if key in ('providers','outbounds','groups','rule_sets') else dict
            if not isinstance(data[key], expected):
                reject()
        if plan['layout'] == 'standalone':
            if any(not isinstance(i, dict) or i.get('protocol') != 'shadowsocks' for i in data['inbounds']):
                reject()
            if not text(r['configsig', path]).endswith(':' + hashlib.sha256(r['config', path]).hexdigest()):
                reject()
        if plan['layout'] == 'consolidated':
            validate_consolidated(data, plan['instances'][0]['markers'])
        for index, inbound in enumerate(data['inbounds']):
            if not isinstance(inbound, dict) or inbound.get('protocol') not in ('shadowsocks','anytls','trojan','socks5','snell','vless'):
                reject()
            ip, port = endpoint(inbound.get('listen'))
            if inbound['protocol'] != PROTOCOL[kind]:
                continue
            if inbound.keys() - {'protocol','listen','users','tls','allow_insecure','ss','anytls','tcp_fast_open','sources','name','sniff'}:
                reject()
            if any(key in inbound and not isinstance(inbound[key],dict) for key in ('sources','sniff')):
                reject()
            if inbound.get('users', []) != [] or type(inbound.get('tcp_fast_open', False)) is not bool or type(inbound.get('allow_insecure', False)) is not bool:
                reject()
            for owner in owners:
                if owner['unit'] in ('kat-ss.service', 'kat-anytls.service') and owner['unit'] != 'kat-' + kind + '.service':
                    reject()
                node = dict(owner, index=index+1, bind=str(ip), port=port,
                            name=checked_string(inbound['name']) if 'name' in inbound else '')
                if kind == 'ss':
                    if 'tls' in inbound or 'anytls' in inbound or not isinstance(inbound.get('ss'), dict):
                        reject()
                    ss = inbound['ss'];method = ss.get('method')
                    if method not in METHODS or ss.keys() - {'method','key','password','tcp_salts','salts_2017','sessions','udp_rcvbuf_2017'}:
                        reject()
                    field, other = ('key','password') if METHODS[method] else ('password','key')
                    password = checked_string(ss.get(field))
                    if other in ss:
                        reject()
                    if METHODS[method]:
                        try:
                            decoded = base64.b64decode(password, validate=True)
                        except ValueError:
                            reject()
                        if len(decoded) != METHODS[method] or base64.b64encode(decoded).decode() != password:
                            reject()
                    capacities = {'tcp_salts':1<<20,'sessions':1<<20,'salts_2017':32<<20,'udp_rcvbuf_2017':1048576}
                    for key in ss.keys()-{'method','key','password'}:
                        if type(ss[key]) is not int or not 0 <= ss[key] <= capacities[key]:
                            reject()
                    if ss.get('udp_rcvbuf_2017',0) not in (0,1048576) or METHODS[method] and ss.get('udp_rcvbuf_2017',0):
                        reject()
                    node.update(method=method, password=password, tls_supported=True)
                else:
                    options = inbound.get('anytls')
                    if 'ss' in inbound or not isinstance(options, dict) or options.keys() - {'password','padding_scheme','max_sessions','max_streams','session_streams','stream_bytes','session_bytes','slow_timeout'}:
                        reject()
                    node['password'] = checked_string(options.get('password'))
                    if 'slow_timeout' in options and not isinstance(options['slow_timeout'],str):
                        reject()
                    if 'padding_scheme' in options and not isinstance(options['padding_scheme'], str):
                        reject()
                    capacities = {'max_sessions':65536,'max_streams':65536,'session_streams':64,'stream_bytes':4<<20,'session_bytes':16<<20}
                    for key in capacities:
                        if key in options and (type(options[key]) is not int or not 0 <= options[key] <= capacities[key]):
                            reject()
                    if options.get('stream_bytes',0) and options['stream_bytes'] < 65542:
                        reject()
                    if (options.get('session_bytes') or 1048576) < (options.get('stream_bytes') or 131072):
                        reject()
                    marks = inbound_markers(owner, inbound)
                    policy = marks.get('TLS')
                    if 'SNI' in marks or policy not in (None,'random-insecure','legacy-insecure'):
                        reject()
                    if 'tls' not in inbound:
                        if policy not in (None, 'random-insecure'):
                            reject()
                        node['tls_supported'] = True
                    else:
                        tls = inbound['tls']
                        if not isinstance(tls, dict) or not tls:
                            reject()
                        if policy == 'random-insecure':
                            reject()
                        pair = set(tls) == {'cert','key'}
                        if pair:
                            safe_path(tls['cert']);safe_path(tls['key'])
                        node['tls_supported'] = pair and policy == 'legacy-insecure'
                        if node['tls_supported']:
                            node['tls_paths'] = [(tls['cert'],False),(tls['key'],True)]
                nodes.append(node)
    plan['config_hashes'] = {path: hashlib.sha256(r['config',path]).hexdigest() for path in configs}
    # Kept only in this in-process snapshot for semantic post-install checks.
    # Never included in job logs or source metadata.
    plan['configs'] = configs
    legacy = plan['legacy'][kind]
    if legacy['conflict'] or not nodes and legacy['trace']:
        reject('存在旧后端运行/残留或状态不明；不回退旧配置、不自动安装')
    if not nodes:
        # Standard/custom instance for this protocol must not be mistaken for
        # absence just because it points to another protocol's JSON.
        if any(i['unit'] == 'kat-' + kind + '.service' or i['unit'].startswith('kat-' + kind + '-') for i in plan['instances']):
            reject()
    return nodes


def quote_surge(value):
    return '"' + value.replace('\\','\\\\').replace('"','\\"') + '"'


def render(kind, host, nodes):
    host = checked_string(host)
    if not re.fullmatch(r'[A-Za-z0-9.:_-]+', host):
        reject()
    address = '[' + host + ']' if ':' in host and not host.startswith('[') else host
    lines = ['Kat实例配置文件中的节点信息，未验证连接/当前生效凭据。']
    complete = True
    for n in nodes:
        label = n['unit'] + '/' + str(n['index']) + (('/' + n['name']) if n['name'] else '')
        lines += ['-'*42, 'Kat ' + kind + ' · ' + label,
                  '配置: ' + n['path'], '状态: ' + n['state'], '地址: ' + host, '端口: ' + str(n['port'])]
        ip = ipaddress.ip_address(n['bind'])
        if not n['tls_supported'] or (not ip.is_unspecified and (ip.is_loopback or ip.is_private or ip.is_link_local)):
            complete = False
            lines.append('unsupported：TLS验证/SNI或绑定可达性无法确定，未生成完整客户端项。')
            continue
        p, password = str(n['port']), n['password']
        lines += ['密码: ' + password]
        if kind == 'ss':
            method = n['method']
            auth = method + ':' + quote(password,safe='') if METHODS[method] else base64.urlsafe_b64encode((method+':'+password).encode()).decode().rstrip('=')
            lines += ['加密: ' + method, 'Surge:', 'VPS = ss, '+address+', '+p+', encrypt-method='+method+', password='+quote_surge(password)+', udp-relay=true',
                      'URI:', 'ss://'+auth+'@'+address+':'+p+'#'+quote(label,safe='')]
        else:
            entry = {'name':label,'type':'anytls','server':host,'port':n['port'],'password':password,'skip-cert-verify':True,'udp':True}
            lines += ['Surge:', 'VPS = anytls, '+address+', '+p+', password='+quote_surge(password)+', skip-cert-verify=true, udp-relay=true',
                      'Mihomo:', '- '+json.dumps(entry,ensure_ascii=False,separators=(',',':')),
                      'URI:', 'anytls://'+quote(password,safe='')+'@'+address+':'+p+'?security=tls&type=tcp&allowInsecure=1&insecure=1#'+quote(label,safe='')]
    if len('\n'.join(lines)) > 200000:
        reject('Kat节点输出超出安全限额，未静默截断；请缩小实例范围后人工检查')
    return '\n'.join(lines), complete


PREFLIGHT = r'''
for t in bash curl sha256sum mktemp timeout flock; do
 command -v "$t" >/dev/null 2>&1 || exit 78
done
[ "$(uname -s)" = Linux ] || exit 78
case "$(uname -m)" in x86_64|amd64) :;; *) exit 78;; esac
[ -d /run/systemd/system ] || exit 78
printf 'GUKO_KAT_PREFLIGHT_OK\n'
'''


def preflight_command():
    return SHELL + '\n' + PREFLIGHT


def install_arguments(kind, host, default_port):
    if kind not in KINDS:
        reject()
    host = checked_string(host)
    if not re.fullmatch(r'[A-Za-z0-9.:_-]+', host):
        reject()
    if default_port and (not str(default_port).isascii() or not str(default_port).isdigit() or not 1 <= int(default_port) <= 65535):
        reject('Kat默认端口不合法，已停止')
    args = ['manage', 'install', kind, '--host', host, '--name', kind]
    if default_port:
        args += ['--port', str(default_port)]
    return args


def validate_capabilities(raw, kind, host, default_port, *, existing=False):
    """Strict bounded JSON parsing stays in GUKO, never requires remote Python/jq."""
    message = MANAGE_REQUIRED if existing else MANAGE_UNSUPPORTED
    args = install_arguments(kind, host, default_port)
    required = {arg for arg in args if arg.startswith('--')} | {'--sha256', '--yes'}
    try:
        if not isinstance(raw, str) or len(raw.encode('utf-8')) > MAX_CAPABILITIES or len(raw.splitlines()) != 1:
            reject()
        data = loads(raw.encode('utf-8'))
        if (not isinstance(data, dict) or type(data.get('manage_api')) is not int
                or not isinstance(data.get('layout'), str)):
            reject()
        for key in ('kinds', 'actions', 'install_flags'):
            if not isinstance(data.get(key), list) or any(not isinstance(v, str) for v in data[key]):
                reject()
    except (KatError, UnicodeError):
        reject(CAPABILITY_INVALID)
    if (data['manage_api'] != 1 or data['layout'] != 'kat.service+config.json'
            or kind not in data['kinds'] or 'install' not in data['actions']
            or not required.issubset(data['install_flags'])):
        reject(message)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def install_guard(plan):
    """Both discovery identity and the parsed configuration bytes must match."""
    if not re.fullmatch(r'[0-9a-f]{64}', plan['digest']) or set(plan['paths']) != set(plan.get('config_hashes', {})):
        reject()
    command = '\nfirst=$(discover) || exit $?\nsum=$(printf "%s\\n" "GUKO_KAT_V1" "$first" "GUKO_KAT_END" | sha256sum); sum=${sum%% *}\n'
    command += '[ "$sum" = ' + shlex.quote(plan['digest']) + ' ] || bad\n'
    for path, digest in plan.get('config_hashes', {}).items():
        q = shlex.quote(safe_path(path))
        if not re.fullmatch(r'[0-9a-f]{64}', digest):
            reject()
        command += 'secure '+q+'; sum=$(sha256sum '+q+'); sum=${sum%% *}; [ "$sum" = '+shlex.quote(digest)+' ] || bad\n'
    return command


def manage_setup(plan, source):
    """Self-cleaning probe/install sessions; no persistent executable handoff."""
    from tool_sources import shell_download, validate_kat_source
    require_installable(plan)
    validate_kat_source(source)
    core = source['server']
    if plan['core'] is None:
        if core['mode'] != 'new':
            reject()
    elif (core['mode'] != 'reuse' or core['sha256'] != plan['core']['sha256']
          or core['version'] != plan['core']['version']):
        reject()
    command = SHELL + '\n' + PREFLIGHT.replace("printf 'GUKO_KAT_PREFLIGHT_OK\\n'", '') + install_guard(plan)
    command += 'umask 077; work=$(mktemp -d /tmp/guko-kat-install.XXXXXXXX) || exit 77\ntrap \'rm -rf -- "$work"\' EXIT\ntrap \'exit 130\' HUP INT TERM\n'
    if core['mode'] == 'new':
        command += '[ ! -e /usr/local/bin/kat ] && [ ! -L /usr/local/bin/kat ] || bad\n'
        command += shell_download(core['checksum'], '"$work/kat-checksum"', retry=False) + '\n'
        command += shell_download(core['binary'], '"$work/kat"', retry=False) + '\n'
        checksum_line = core['sha256'] + '  kat-' + core['version'].removeprefix('v') + '-linux-amd64'
        command += 'checksum=$(cat "$work/kat-checksum") || bad\n[ "$checksum" = ' + shlex.quote(checksum_line) + ' ] || bad\n'
        command += 'chmod 700 "$work/kat" || exit 77\nbinary="$work/kat"\n'
    else:
        command += 'binary=/usr/local/bin/kat\nsecure "$binary"\n'
    command += 'sum=$(sha256sum "$binary"); sum=${sum%% *}; [ "$sum" = ' + shlex.quote(core['sha256']) + ' ] || bad\n'
    # Bound disk output too, not just SSH stdout. Never transmit stderr/logs.
    command += '[ -x "$binary" ] || exit 77\n'
    command += ('(ulimit -f 16 || exit 77; timeout -k 5 ' + str(CAPABILITY_SECONDS)
                + ' "$binary" manage capabilities >"$work/capabilities.json" 2>/dev/null) 2>/dev/null\n'
                'case "$?" in 0) :;; 77|126) exit 77;; 124|137) exit 67;; 153) exit 69;; *) exit 66;; esac\n')
    command += '[ "$(stat -c %s "$work/capabilities.json")" -le ' + str(MAX_CAPABILITIES) + ' ] || exit 69\n'
    return command


def capabilities_command(kind, host, default_port, plan, source):
    install_arguments(kind, host, default_port)
    return manage_setup(plan, source) + 'cat "$work/capabilities.json"\n'


def install_command(kind, host, default_port, plan, source, capabilities_sha256):
    """Install only after local capability approval, with final remote race guards.

    Each session owns and removes its temp directory. A missing core is downloaded
    again from the SAME frozen assets; byte-identical capabilities are required.
    No retained remote temp binary/session can be substituted between SSH calls.
    """
    args = install_arguments(kind, host, default_port)
    if not isinstance(capabilities_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', capabilities_sha256):
        reject()
    command = manage_setup(plan, source)
    command += 'sum=$(sha256sum "$work/capabilities.json"); sum=${sum%% *}; [ "$sum" = ' + shlex.quote(capabilities_sha256) + ' ] || exit 68\n'
    # Also serialize aliases, other workers and a prior disconnected SSH session.
    # Keep the inode: unlinking it while held would permit a second writer.
    command += ('lock=/run/guko-kat-install.lock\n'
                '[ ! -L "$lock" ] && { [ ! -e "$lock" ] || [ -f "$lock" ]; } || exit 77\n'
                'exec 9>>"$lock"\nflock -n 9 || exit 75\n')
    command += install_guard(plan)
    if source['server']['mode'] == 'new':
        command += '[ ! -e /usr/local/bin/kat ] && [ ! -L /usr/local/bin/kat ] || bad\n'
    command += 'sum=$(sha256sum "$binary"); sum=${sum%% *}; [ "$sum" = ' + shlex.quote(source['server']['sha256']) + ' ] || bad\n'
    args += ['--sha256', source['server']['sha256'], '--yes']
    # Credentials from the installer never cross SSH/history/error boundaries.
    command += 'timeout -k 10 ' + str(INSTALL_SECONDS) + ' "$binary" ' + shlex.join(args) + ' >/dev/null 2>&1\nrc=$?\nprintf "GUKO_KAT_INSTALL_RC:%s\\n" "$rc"\nexit "$rc"\n'
    return command


def tls_metadata_command(paths):
    if len(paths) > 64:
        reject()
    command = SHELL + '\n'
    for path, is_key in paths:
        q = shlex.quote(safe_path(path))
        # Only stat metadata. Never read/hash private key or certificate bytes.
        command += 'secure ' + q + '\n'
        if is_key:
            command += 'mode=$(stat -c %a '+q+'); [ "$((0$mode & 0077))" -eq 0 ] || bad\n'
    return command + "printf 'GUKO_KAT_TLS_METADATA_OK\\n'\n"

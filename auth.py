import ipaddress
import os
import re
import shlex
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_KEY = os.environ.get('GUKO_DEFAULT_KEY') or os.environ.get('VPSPILOT_DEFAULT_KEY') or os.environ.get('JIAOOPS_DEFAULT_KEY', '/data/keys/id_ed25519')
DEFAULT_PORT = int(os.environ.get('GUKO_DEFAULT_PORT') or os.environ.get('VPSPILOT_DEFAULT_PORT') or os.environ.get('JIAOOPS_DEFAULT_PORT', '22'))
DEFAULT_USER = os.environ.get('GUKO_DEFAULT_USER') or os.environ.get('VPSPILOT_DEFAULT_USER') or os.environ.get('JIAOOPS_DEFAULT_USER', 'root')


def ssh_port(value) -> int:
    if not re.fullmatch(r'[0-9]{1,5}', str(value)) or not 1 <= int(value) <= 65535:
        raise ValueError('SSH 端口必须在 1–65535 之间')
    return int(value)


def ssh_user(value) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'[a-zA-Z_][a-zA-Z0-9_.-]*\$?', value):
        raise ValueError('SSH 用户名无效')
    return value


def ssh_host(value, *, allow_short=False) -> str:
    if not isinstance(value, str) or not value or len(value) > 254 or '%' in value:
        raise ValueError('SSH 地址无效')
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        pass
    domain = value.removesuffix('.')
    labels = domain.split('.')
    if (len(domain) > 253 or (not allow_short and len(labels) < 2)
            or re.fullmatch(r'[0-9.]+', domain)
            or not all(re.fullmatch(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?', part)
                       for part in labels)):
        raise ValueError('SSH 地址无效')
    return value


def _settings(entry: dict) -> dict:
    # An explicit null in ssh shadows a legacy flat value (reset to defaults).
    nested = entry.get('ssh') or {}
    settings = {k: nested.get(k, entry.get(k)) for k in ('user', 'port', 'key', 'password', 'auth')}
    if 'auth' not in nested:
        if nested.get('password'):
            settings['auth'] = 'password'
        elif nested.get('key'):
            settings['auth'] = 'key'
    return settings


def inventory_defaults(inv: dict | None = None) -> dict:
    settings = _settings((inv or {}).get('defaults') or {})
    settings['user'] = settings['user'] or DEFAULT_USER
    settings['port'] = ssh_port(DEFAULT_PORT if settings['port'] is None else settings['port'])
    settings['key'] = settings['key'] or DEFAULT_KEY
    return settings


def resolve_ssh(server: dict, inv: dict | None = None) -> dict:
    """Resolve nested, legacy flat and inherited settings in that order."""
    defaults = inventory_defaults(inv)
    settings = _settings(server)
    auth = settings['auth']
    if not auth:
        if settings['password']:
            auth = 'password'
        elif settings['key']:
            auth = 'key'
        else:
            auth = defaults['auth'] or ('password' if defaults['password'] else 'key')
    if auth not in ('key', 'password'):
        raise ValueError('未知的 SSH 认证方式')
    host = (server.get('ssh') or {}).get('host') or server.get('host')
    key = settings['key'] or defaults['key']
    password = settings['password'] if settings['password'] is not None else defaults['password']
    return {
        'host': host,
        'user': settings['user'] or defaults['user'],
        'port': ssh_port(defaults['port'] if settings['port'] is None else settings['port']),
        'auth': auth,
        'key': os.path.expanduser(str(key)) if key and auth == 'key' else None,
        'password': password if auth == 'password' else None,
    }


def known_hosts_path() -> Path:
    # Share the existing persistent BGP relay trust store (mounted TMP_DIR).
    data = Path(os.environ.get('DATA_DIR', '/data'))
    return Path(os.environ.get('TMP_DIR', data / 'tmp')) / 'ssh_known_hosts'


def prepare_known_hosts():
    path = known_hosts_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    os.close(fd)


def _base_ssh_options(cfg: dict, *, tty=False, scp=False) -> list[str]:
    ssh_host(cfg['host'], allow_short=True)
    ssh_user(cfg['user'])
    password = cfg['auth'] == 'password'
    if password and not cfg['password']:
        raise ValueError('缺少 SSH 密码')
    # Check pre-existing OpenSSH records too; new pins go to the first file.
    path = str(known_hosts_path().absolute())
    if any(c in path for c in '\n\r"\\%'):
        raise ValueError('无效的 SSH known_hosts 路径')
    known_hosts = f'"{path}"' if ' ' in path else path
    args = [
        '-o', f"BatchMode={'no' if password else 'yes'}",
        '-o', 'ConnectTimeout=10',
        '-o', 'ServerAliveInterval=30',
        '-o', 'ServerAliveCountMax=6',
        '-o', 'StrictHostKeyChecking=accept-new',
        '-o', f'UserKnownHostsFile={known_hosts} ~/.ssh/known_hosts ~/.ssh/known_hosts2',
        '-P' if scp else '-p', str(cfg['port']),
    ]
    if password:
        args += ['-o', 'PubkeyAuthentication=no', '-o', 'PreferredAuthentications=password,keyboard-interactive']
    else:
        args += ['-o', 'PreferredAuthentications=publickey']
        if cfg['key']:
            args += ['-o', 'IdentitiesOnly=yes', '-i', cfg['key']]
    if tty:
        args.append('-tt')
    return args


def ssh_args(server: dict, remote: str, *, tty=False, inv: dict | None = None) -> list[str]:
    cfg = resolve_ssh(server, inv)
    args = ['ssh'] + _base_ssh_options(cfg, tty=tty)
    args += ['--', f"{cfg['user']}@{cfg['host']}", remote]
    return ['sshpass', '-e'] + args if cfg['auth'] == 'password' else args


def scp_from_args(server: dict, remote_path: str, local_path: str, *, inv: dict | None = None) -> list[str]:
    cfg = resolve_ssh(server, inv)
    args = ['scp'] + _base_ssh_options(cfg, scp=True)
    host = f"[{cfg['host']}]" if ':' in cfg['host'] else cfg['host']
    args += ['--', f"{cfg['user']}@{host}:{remote_path}", local_path]
    return ['sshpass', '-e'] + args if cfg['auth'] == 'password' else args


def ssh_display(server: dict, inv: dict | None = None) -> str:
    cfg = resolve_ssh(server, inv)
    host = cfg['host'] or '<no-host>'
    if ':' in host:
        host = f'[{host}]'
    return f"{cfg['user']}@{host}:{cfg['port']} ({cfg['auth']})"


def shell_join(args: list[str]) -> str:
    return ' '.join(shlex.quote(str(x)) for x in args)

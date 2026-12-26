#!/usr/bin/env python3
import argparse
import os
import shlex
import subprocess
import sys

from auth import prepare_known_hosts, resolve_ssh, ssh_args, ssh_display
from guko_inventory import find_server, inventory_path, read_inventory, server_id

INV = inventory_path()


def load_inventory():
    return read_inventory(INV)


def ssh_env_for(s, inv):
    cfg = resolve_ssh(s, inv)
    if cfg.get('auth') == 'password' and cfg.get('password'):
        env = os.environ.copy()
        env['SSHPASS'] = str(cfg['password'])
        return env
    return None


def health_cmd():
    return r'''set -e
printf 'host='; hostname
printf 'uptime='; uptime -p || true
printf 'load='; awk '{print $1,$2,$3}' /proc/loadavg
printf 'mem='; free -h | awk '/Mem:/ {print $3 "/" $2}'
printf 'disk='; df -h / | awk 'NR==2 {print $3 "/" $2 " (" $5 ")"}'
printf 'kernel='; uname -r
printf 'ssh='; ss -ltnp 2>/dev/null | grep -E ':(22|53580) ' || true
systemctl is-active nezha-agent >/dev/null 2>&1 && echo 'nezha=active' || echo 'nezha=inactive-or-missing'
'''


def health(servers, inv):
    failures = 0
    for s in servers:
        print(f"\n== {s.get('name') or server_id(s)} ==")
        try:
            print(ssh_display(s, inv))
            args = ssh_args(s, health_cmd(), inv=inv)
            r = subprocess.run(args, text=True, errors='replace', stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=30, env=ssh_env_for(s, inv))
            print((r.stdout or '').rstrip())
            if not r.returncode:
                continue
            print(f'failed: exit={r.returncode}')
        except subprocess.TimeoutExpired:
            print('failed: timed out')
        except (OSError, ValueError) as exc:
            print(f'failed: {exc}')
        failures += 1
    print(f'total={len(servers)} ok={len(servers) - failures} failed={failures}')
    return int(bool(failures))


def main(argv=None):
    p = argparse.ArgumentParser(prog='guko', description='GUKO server manager')
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('list')
    sub.add_parser('health')
    runp = sub.add_parser('run')
    runp.add_argument('name')
    runp.add_argument('command', nargs=argparse.REMAINDER)
    args = p.parse_args(argv)
    print(f'inventory: {INV.absolute()}', file=sys.stderr)
    try:
        inv = load_inventory()
        servers = inv['servers']
        if args.cmd == 'list':
            if not servers:
                print('no servers in inventory')
            for s in servers:
                extra = f" nezha_id={s['nezha_id']}" if s.get('nezha_id') is not None else ''
                print(f"{s.get('name','?')} {ssh_display(s, inv)} {s.get('role','')} id={server_id(s)}{extra}")
            return 0
        if args.cmd == 'health':
            if servers:
                prepare_known_hosts()
            return health(servers, inv)
        target = find_server(args.name, servers)
        if target is None:
            raise ValueError(f'not found or ambiguous: {args.name}')
        if not args.command:
            raise ValueError('missing command')
        remote = args.command[0] if len(args.command) == 1 else shlex.join(args.command)
        command = ssh_args(target, remote, inv=inv)
        prepare_known_hosts()
        r = subprocess.run(command, check=False, env=ssh_env_for(target, inv))
        return r.returncode if r.returncode >= 0 else 128 - r.returncode
    except (OSError, ValueError) as exc:
        print(f'guko: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

"""Only fresh readback can establish success. Installer output is not evidence.

Runs the generated remote command in a fake host through the real
run_subprocess transport. No SSH, Telegram, network or real proxy files.
"""
import ast
import asyncio
import os
from pathlib import Path
import re
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch

from test_anytls_existing import ROOT, load

KINDS = ('snell',)  # Kat installs require separate confirmation; see test_kat_proxy.py
PATHS = r'/usr/local/(?:bin|etc)(?=/|[\"\'])|/(?:usr/)?lib/systemd/system|/etc(?=/|[\"\'])|/root(?=[/;\s])'
PROMPT_ONLY = '''#!/bin/bash
cat >/dev/null
echo "▶ 下载 fixture"
echo "progress-noise 100 12.7M" >&2
echo "请选择加密方式 progress-noise" >&2
echo "Created symlink progress-noise" >&2
echo "✓ 已安装并启动"
echo "Snell 当前配置"
echo "fixture-config-line"
'''
SUCCESS = PROMPT_ONLY + r'''
mkdir -p "$MOCK_ROOT/etc/snell" "$MOCK_ROOT/usr/local/bin"
printf '[snell-server]\nlisten=0.0.0.0:443\npsk=from-readback\n' > "$MOCK_ROOT/etc/snell/snell-server.conf"
printf '#!/bin/sh\necho snell-server v6.1.0\n' > "$MOCK_ROOT/usr/local/bin/snell-server"
chmod 700 "$MOCK_ROOT/usr/local/bin/snell-server"
'''
FAILURE = '''#!/bin/bash
cat >/dev/null
echo "▶ 下载 fixture"
echo "curl: (22) The requested URL returned error: 503" >&2
exit 22
'''


def run_install(kind, manager_text):
    path = ROOT / 'telegram-bot/bot.py'
    ns = load(path)
    tree = ast.parse(path.read_text())
    node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'run_subprocess')
    ns['asyncio'] = asyncio
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), ns)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / 'root').mkdir()
        fakebin = root / 'fakebin'
        fakebin.mkdir()
        manager = root / 'manager.sh'
        manager.write_text(manager_text)
        wrappers = {
            'curl': '#!/bin/bash\nwhile [[ $# -gt 0 ]]; do [[ "$1" == -o ]] && { cp "$MANAGER" "$2"; exit; }; shift; done\nexit 99\n',
            'ss': '#!/bin/bash\nexit 0\n',
        }
        for name, content in wrappers.items():
            (fakebin / name).write_text(content)
            (fakebin / name).chmod(0o755)
        ns['fixture_source'] = {'url':'https://raw.githubusercontent.com/shui1iao/Snell-Manager/frozen/snell.sh',
                                'sha256':__import__('hashlib').sha256(manager.read_bytes()).hexdigest()}
        env = dict(os.environ, PATH=str(fakebin) + ':' + os.environ['PATH'], MANAGER=str(manager), MOCK_ROOT=td)

        def ssh(s, remote, tty=False):
            remote = re.sub(PATHS, lambda m: td + m[0], remote)
            # Local SSH client warnings arrive on stderr before any remote output.
            return ['sh', '-c', 'echo "Warning: Permanently added fixture host." >&2; ' + remote]

        captured = {}

        async def send(*args, **kwargs):
            captured['message'] = args[-1]

        ns.update(ssh_args=ssh, ssh_env_for=lambda s: env, send_long_text=send)
        with patch.dict(os.environ, GUKO_SNELL_DEFAULT_PORT='443'):
            asyncio.run(ns['run_proxy_tool_task'](types.SimpleNamespace(send_message=send), 1,
                                           {'name': 'test', 'host': '192.0.2.1'}, 'job', kind, 'ensure'))
        return ns['JOBS']['job'], captured.get('message', '')


class InstallReadbackTests(unittest.TestCase):
    def test_install_only_sends_readback_not_manager_output(self):
        job, message = run_install('snell', SUCCESS)
        self.assertEqual(job['status'], 'done', job)
        self.assertIn('from-readback', message)
        self.assertIn('version=6', message)
        self.assertIn('未核实服务启动', message)
        for ignored in ('fixture-config-line', 'progress-noise', 'Warning:', '已安装并启动'):
            self.assertNotIn(ignored, message + job['log'])

    def test_prompt_or_success_banner_without_real_config_fails(self):
        for script in ('#!/bin/bash\necho GUKO_STATUS:未安装，开始安装\nexit 0\n', PROMPT_ONLY):
            job, message = run_install('snell', script)
            self.assertEqual(job['status'], 'failed')
            self.assertIn('未回读到有效配置', message)
            self.assertNotIn('fixture-config-line', message + job['log'])

    def test_bad_port_version_or_manager_status_cannot_succeed(self):
        for script in (SUCCESS.replace(':443', ':444'), SUCCESS.replace('v6.1.0', 'unknown'),
                       SUCCESS + 'exit 22\n', SUCCESS + 'exit 20\n'):
            job, message = run_install('snell', script)
            self.assertEqual(job['status'], 'failed', job)
            self.assertNotIn('已核验', message)

    def test_transport_ambiguity_and_failed_delivery_do_not_rerun_or_change_execution(self):
        config = '[snell-server]\nlisten=0.0.0.0:443\npsk=from-readback\n'
        raw = 'GUKO_SNAPSHOT_V1:snell\nconfig:ok\n'+config.encode().hex()+'\nGUKO_END_FILE\nGUKO_END_SNAPSHOT\n'
        for install, expected in ((asyncio.TimeoutError(), 'failed'), ((0, 'banner'), 'done')):
            ns = load(ROOT/'telegram-bot/bot.py')
            remote = AsyncMock(side_effect=[(10,''), install, (20,raw), (0,'v6.1.0\nGUKO_VERSION_RC:0\n')])
            ns.update(run_subprocess=remote, remote_command=Mock(return_value='only-install'),
                      fixture_source={}, preserve_tool_output=Mock(side_effect=OSError()),
                      send_long_text=AsyncMock(side_effect=OSError('private-error')))
            with patch.dict(os.environ, GUKO_SNELL_DEFAULT_PORT='443'):
                asyncio.run(ns['run_proxy_tool_task'](types.SimpleNamespace(send_message=AsyncMock()), 1,
                    {'name':'test'}, 'job', 'snell', 'ensure'))
            job = ns['JOBS']['job']
            self.assertEqual(job['status'],expected)
            self.assertIn('artifact_error',job)
            self.assertIn('delivery_error',job)
            self.assertEqual('结果未知' in job['log'],expected == 'failed')
            self.assertNotIn('private-error',str(job))
            self.assertEqual([call.args[0] for call in remote.await_args_list].count('only-install'),1)
            self.assertEqual(remote.await_count,4)

    def test_failed_install_only_reports_fixed_error_with_exit_code(self):
        job, message = run_install('snell', FAILURE)
        self.assertEqual(job['status'], 'failed', job)
        self.assertIn('退出码 22', message)
        self.assertNotIn('curl: (22)', message + job['log'])


if __name__ == '__main__':
    unittest.main()

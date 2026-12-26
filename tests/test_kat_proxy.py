"""Kat contract regressions.

In-memory bounded transport fixtures, no SSH/Telegram/Manager/kernel/network.
These are protocol fixtures, never presented as live fleet evidence.
"""
import ast
import base64
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import kat_proxy as k
import tool_sources as sources


def frame(items):
    return k.HEAD + ''.join('KAT_RECORD '+typ+' '+name.encode().hex()+'\n'+data.hex()+'\nKAT_END\n'
                           for (typ,name),data in items.items()) + k.TAIL


def encode(value):
    return json.dumps(value,separators=(',',':')).encode()


def inbound(kind, port=443):
    if kind=='ss':
        return {'protocol':'shadowsocks','listen':'0.0.0.0:'+str(port),
                'ss':{'method':'2022-blake3-aes-128-gcm','key':base64.b64encode(b'x'*16).decode()}}
    return {'protocol':'anytls','listen':'[::]:'+str(port),'anytls':{'password':'test/@secret'}}


def fixture(kind='anytls', state='active', extra=False):
    digest='a'*64
    core={'version':'0.7.1','sha256':digest,'source':'release'}
    notfound=b'Id=none.service\nLoadState=not-found\nActiveState=inactive\nMainPID=0\nUnitFileState=\n'
    r={('binary','kat'):digest.encode(),('kernel','kat'):encode(core)}
    for old in k.KINDS:
        r['legacy',old]=notfound;r['legacy_trace',old]=b'0'
    names=['kat-'+kind+'.service']+(['kat-'+kind+'-taipei101.service'] if extra else [])
    configs={}
    for i,name in enumerate(names):
        path='/etc/kat/'+kind+('' if i==0 else '-second')+'.json'
        argv='/usr/local/bin/kat run '+path
        props={'Id':name,'LoadState':'loaded','ActiveState':state,'SubState':'running' if state=='active' else 'dead',
               'MainPID':str(101+i) if state=='active' else '0','FragmentPath':'/etc/systemd/system/'+name,
               'DropInPaths':'','NeedDaemonReload':'no','UnitFileState':'enabled',
               'ExecStart':'{ path=/usr/local/bin/kat ; argv[]='+argv+' ; ignore_errors=no ; pid=0 }'}
        r['unit',name]='\n'.join(key+'='+value for key,value in props.items()).encode()
        marks='# KatManagerSHA256='+digest+'\n'
        if kind=='anytls':marks+='# KatManagerTLS=random-insecure\n'
        r['unitfile',name]=(marks+'[Service]\nExecStart='+argv+'\n').encode()
        if state=='active':
            r['cmdline',name]=b'\0'.join(v.encode() for v in argv.split())+b'\0'
            r['cgroup',name]=('0::/system.slice/'+name+'\n').encode().hex().encode()
        r['configpath',path]=path.encode()
        configs[path]={'inbounds':[inbound(kind,443+i)],'limits':{}}
    raw=frame(r);plan=k.discovery(raw)
    packet=dict(r)
    packet.update({('config',path):encode(data) for path,data in configs.items()})
    return plan,packet,configs


def named_inbound(kind, name=None, port=None):
    return dict(inbound(kind, port or (8443 if kind == 'ss' else 443)), name=name or kind)


def consolidated_fixture(entries=None, state='active', marks=None):
    old_plan, _, _ = fixture('ss', state)
    r = {key: value for key, value in old_plan['records'].items()
         if key[0] in ('binary', 'kernel', 'legacy', 'legacy_trace')}
    unit = 'kat.service'
    props = old_plan['records']['unit', 'kat-ss.service'].decode().replace('kat-ss.service', unit).replace('/etc/kat/ss.json', k.CONFIG)
    r['unit', unit] = props.encode()
    entries = [named_inbound('anytls'), named_inbound('ss')] if entries is None else entries
    markers = {'SHA256': 'a'*64}
    markers.update({'TLS.' + i['name']: 'random-insecure' for i in entries if i['protocol'] in ('anytls', 'trojan')})
    if marks is not None:
        markers.update(marks)
    raw_marks = ''.join('# KatManager' + key + '=' + value + '\n' for key, value in markers.items())
    r['unitfile', unit] = (raw_marks + '[Unit]\nDescription=Kat\nAfter=network.target\n'
                          '[Service]\nType=simple\nUser=root\nExecStart=/usr/local/bin/kat run ' + k.CONFIG + '\n'
                          'ExecReload=/bin/kill -HUP $MAINPID\nRestart=on-failure\nRestartSec=3\n'
                          'LimitNOFILE=1048576\n[Install]\nWantedBy=multi-user.target\n').encode()
    if state == 'active':
        r['cmdline', unit] = b'/usr/local/bin/kat\0run\0' + k.CONFIG.encode() + b'\0'
        r['cgroup', unit] = ('0::/system.slice/' + unit + '\n').encode().hex().encode()
    r['configpath', k.CONFIG] = k.CONFIG.encode()
    configs = {k.CONFIG: {'inbounds': entries, 'limits': {}}}
    plan = k.discovery(frame(r))
    packet = dict(r)
    packet['config', k.CONFIG] = encode(configs[k.CONFIG])
    return plan, packet, configs


def capabilities(**changes):
    data = {'manage_api': 1, 'version': '0.9.0', 'layout': 'kat.service+config.json',
            'kinds': ['ss', 'anytls', 'trojan', 'socks5'], 'actions': ['install'],
            'install_flags': ['--host', '--name', '--port', '--sha256', '--yes']}
    data.update(changes)
    return json.dumps(data, separators=(',', ':')) + '\n'


def reuse_source(version='0.7.1', sha256='a'*64):
    return {'repository': 'shui1iao/Kat-Server',
            'server': {'mode': 'reuse', 'version': version, 'sha256': sha256}}


def new_source(binary=b'OFFLINE core', version='0.9.0'):
    digest = hashlib.sha256(binary).hexdigest()
    asset = 'kat-' + version + '-linux-amd64'
    base = 'https://github.com/shui1iao/Kat-Server/releases/download/v' + version + '/'
    checksum = (digest + '  ' + asset + '\n').encode()
    return {'repository': 'shui1iao/Kat-Server',
            'server': {'mode': 'new', 'version': 'v' + version, 'sha256': digest,
                       'binary': {'url': base + asset, 'sha256': digest},
                       'checksum': {'url': base + asset + '.sha256', 'sha256': hashlib.sha256(checksum).hexdigest()}}}


class KatContractTests(unittest.TestCase):
    def test_all_same_protocol_inbounds_and_second_service_are_independent(self):
        plan,packet,configs=fixture(extra=True)
        path=next(iter(configs));configs[path]['inbounds'].append(inbound('anytls',8443))
        packet['config',path]=encode(configs[path])
        nodes=k.parse_nodes('anytls',plan,frame(packet))
        self.assertEqual(len(nodes),3)
        self.assertEqual({n['port'] for n in nodes},{443,444,8443})
        text,complete=k.render('anytls','2001:db8::1',nodes)
        self.assertTrue(complete);self.assertEqual(text.count('Surge:'),3)
        self.assertIn('taipei101',text)
        self.assertIn('test%2F%40secret@',text)
        self.assertIn('"udp":true',text)
        self.assertIn('未验证连接/当前生效凭据',text)

    def test_ss2022_exact_key_and_2017_password_not_mixed(self):
        plan,packet,configs=fixture('ss')
        nodes=k.parse_nodes('ss',plan,frame(packet))
        output,_=k.render('ss','example.invalid',nodes)
        self.assertIn('ss://2022-blake3-aes-128-gcm:',output)
        self.assertEqual(nodes[0]['password'],base64.b64encode(b'x'*16).decode())
        path=next(iter(configs));configs[path]['inbounds'][0]['ss']['password']='wrong'
        packet['config',path]=encode(configs[path])
        with self.assertRaises(k.KatError):k.parse_nodes('ss',plan,frame(packet))

    def test_nonempty_users_and_malformed_credentials_fail_closed(self):
        for kind in k.KINDS:
            plan,packet,configs=fixture(kind);path=next(iter(configs))
            configs[path]['inbounds'][0]['users']=[{'password':'do-not-leak'}]
            packet['config',path]=encode(configs[path])
            with self.assertRaises(k.KatError) as result:k.parse_nodes(kind,plan,frame(packet))
            self.assertNotIn('do-not-leak',str(result.exception))
        plan,packet,configs=fixture('ss');path=next(iter(configs))
        configs[path]['inbounds'][0]['ss']['key']='invalid-key'
        packet['config',path]=encode(configs[path])
        with self.assertRaises(k.KatError):k.parse_nodes('ss',plan,frame(packet))

    def test_tls_missing_is_not_null_and_unknown_tls_is_not_forced_insecure(self):
        plan,packet,configs=fixture();path=next(iter(configs))
        configs[path]['inbounds'][0]['tls']=None;packet['config',path]=encode(configs[path])
        with self.assertRaises(k.KatError):k.parse_nodes('anytls',plan,frame(packet))
        plan,packet,configs=fixture();path=next(iter(configs))
        owner=plan['instances'][0];owner['markers'].pop('TLS')
        configs[path]['inbounds'][0]['tls']={'acme':{'domains':['example.invalid']}}
        packet['config',path]=encode(configs[path])
        nodes=k.parse_nodes('anytls',plan,frame(packet));out,complete=k.render('anytls','example.invalid',nodes)
        self.assertFalse(complete);self.assertIn('unsupported',out)
        self.assertNotIn('Surge:',out);self.assertNotIn('insecure=1',out)

    def test_old_inactive_residue_does_not_replace_kat_but_active_old_refuses(self):
        plan,packet,_=fixture();plan['legacy']['anytls']['trace']=True
        self.assertEqual(len(k.parse_nodes('anytls',plan,frame(packet))),1)
        plan['legacy']['anytls']['conflict']=True
        with self.assertRaises(k.KatError):k.parse_nodes('anytls',plan,frame(packet))

    def test_orphan_target_config_is_not_absent(self):
        plan,packet,configs=fixture()
        plan['instances']=[]
        with self.assertRaises(k.KatError):k.parse_nodes('anytls',plan,frame(packet))

    def test_inactive_is_installed_not_started(self):
        plan,packet,_=fixture(state='inactive')
        nodes=k.parse_nodes('anytls',plan,frame(packet))
        self.assertEqual(nodes[0]['state'],'inactive')
        self.assertNotIn('enable',k.collector_command())

    def test_snapshot_schema_truncation_extra_record_duplicate_json_and_controls(self):
        plan,packet,configs=fixture();path=next(iter(configs))
        for raw in (frame(packet)[:-4],frame(packet)+'extra',k.HEAD+'KAT_RECORD config 61\nff\nKAT_END\n'+k.TAIL):
            with self.assertRaises(k.KatError):k.parse_nodes('anytls',plan,raw)
        for raw in (b'{"inbounds":[],"inbounds":[]}', b'{"inbounds":NaN}',b'\xff'):
            with self.assertRaises(k.KatError):k.loads(raw)
        packet['extra','bad']=b'do-not-leak'
        with self.assertRaises(k.KatError) as result:k.parse_nodes('anytls',plan,frame(packet))
        self.assertNotIn('do-not-leak',str(result.exception))

    def test_collector_no_remote_python_manager_api_write_or_unbounded_file(self):
        command=k.collector_command()
        for forbidden in ('python3','jq ', 'curl ', 'mktemp ', 'chmod ', 'daemon-reload', ' restart ', 'kat check','kat.sh','eval ','source '):
            self.assertNotIn(forbidden,command)
        for required in ('/proc/', 'cgroup','MainPID','NeedDaemonReload','DropInPaths','od -An -v -tx1 -N 1048577','-le 8192'):
            self.assertIn(required,command)

    def test_install_only_frozen_set_reuses_core_never_updates_or_bootstraps(self):
        plan,packet,_=consolidated_fixture([named_inbound('anytls')]);k.parse_nodes('ss',plan,frame(packet))
        digest = k.validate_capabilities(capabilities(), 'ss', 'example.invalid', '12345', existing=True)
        command = k.install_command('ss', 'example.invalid', '12345', plan, reuse_source(), digest)
        self.assertIn('manage install ss --host example.invalid --name ss --port 12345 --sha256 '+('a'*64)+' --yes', command)
        self.assertIn('binary=/usr/local/bin/kat', command)
        self.assertIn('"$binary" manage capabilities', command)
        self.assertIn(plan['digest'], command)
        self.assertNotIn('python3', k.preflight_command())
        for forbidden in ('apt-get', 'apk add', ' update ', '/usr/local/bin/kat run', '--help',
                          'python3', 'kat_manager.py', 'kat_config.py', 'kat.sh', 'curl -', 'Kat-Manager'):
            self.assertNotIn(forbidden, command)

    def test_vless_live_surface_removed_history_retained(self):
        source=(ROOT/'telegram-bot/bot.py').read_text();tree=ast.parse(source)
        assignment=next(n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='PROXY_TOOLS' for t in n.targets))
        self.assertEqual(set(ast.literal_eval(assignment.value)),{'ss','anytls','snell'})
        self.assertIn('VLESS入口已移除',source)
        self.assertIn("'vless': 'VLESS（历史）'",source)
        start=source.index("    elif data.startswith(('proxy:vless:'")
        end=source.index("    elif data.startswith('katinstall:')",start)
        for forbidden in ('launch_job','ssh_args','resolve_tool'):
            self.assertNotIn(forbidden,source[start:end])
        from proxy_nodes import render_snapshot,ProxyReadError
        with self.assertRaises(ProxyReadError):render_snapshot('vless','example.invalid',{})


class KatOwnershipTests(unittest.TestCase):
    def standalone_records(self):
        old, _, _ = fixture('ss')
        records = {key: value for key,value in old['records'].items() if key[0] in ('legacy','legacy_trace')}
        records['binary','kat'] = records['kernel','kat'] = b'absent'
        records['standalone',k.STANDALONE] = b'f'*64
        for field in ('unit','cmdline','cgroup'):
            data = old['records'][field,'kat-ss.service']
            if field == 'cgroup':
                data = bytes.fromhex(data.decode())
            data = (data.replace(b'kat-ss.service', k.STANDALONE.encode())
                    .replace(b'/usr/local/bin/kat',k.STANDALONE_EXE.encode())
                    .replace(b'/etc/kat/ss.json',k.STANDALONE_CONFIG.encode()))
            records[field,k.STANDALONE] = data.hex().encode() if field == 'cgroup' else data
        records['unitfile',k.STANDALONE] = ('[Service]\nExecStart='+k.STANDALONE_EXE+' run '+k.STANDALONE_CONFIG+'\nPrivateTmp=true\n').encode()
        data = encode({'inbounds':[inbound('ss')]})
        records['configpath',k.STANDALONE_CONFIG] = k.STANDALONE_CONFIG.encode()
        records['configsig',k.STANDALONE_CONFIG] = b'1:2:'+hashlib.sha256(data).hexdigest().encode()
        return records, data

    def test_standalone_exact_active_ss_only_and_always_read_only(self):
        records, data = self.standalone_records()
        plan = k.discovery(frame(records))
        records['config',k.STANDALONE_CONFIG] = data
        self.assertEqual(plan['layout'],'standalone')
        self.assertEqual(k.parse_nodes('ss',plan,frame(records))[0]['unit'],k.STANDALONE)
        self.assertEqual(k.parse_nodes('anytls',plan,frame(records)),[])
        with self.assertRaisesRegex(k.KatError,'独立'):
            k.install_command('anytls','example.invalid','',plan,{},'a'*64)
        for bad in [data+b' ', encode({'inbounds':[inbound('anytls')]})]:
            records['config',k.STANDALONE_CONFIG] = bad
            with self.assertRaises(k.KatError):
                k.parse_nodes('ss',plan,frame(records))

    def test_standalone_mixed_core_wrong_argv_stopped_or_missing_signature_refused(self):
        for mode in ('mixed','argv','stopped','signature'):
            records,_ = self.standalone_records()
            if mode == 'mixed':
                records.update(consolidated_fixture()[0]['records'])
            if mode == 'argv':
                records['cmdline',k.STANDALONE] += b'other\0'
            if mode == 'stopped':
                records['unit',k.STANDALONE] = records['unit',k.STANDALONE].replace(b'=active',b'=inactive')
            if mode == 'signature':
                records.pop(('configsig',k.STANDALONE_CONFIG))
            with self.subTest(mode=mode), self.assertRaises(k.KatError):
                k.discovery(frame(records))

    def test_additional_only_with_dormant_backend_can_read_but_not_install(self):
        for kind in k.KINDS:
            plan,packet,_ = consolidated_fixture([named_inbound(kind, kind+'-extra')])
            plan['legacy'][kind]['trace'] = True
            nodes = k.parse_nodes(kind,plan,frame(packet))
            self.assertEqual(len(nodes),1)
            self.assertFalse(k.is_installed(kind,plan,nodes))
            with self.assertRaisesRegex(k.KatError,'旧后端'):
                k.require_installable(plan)

    def test_other_protocol_orphan_blocks_legacy_discovery(self):
        records = fixture('ss')[0]['records']
        records['configpath','/etc/kat/anytls.json'] = b'/etc/kat/anytls.json'
        with self.assertRaisesRegex(k.KatError,'权威'):
            k.discovery(frame(records))


class ConsolidatedKatTests(unittest.TestCase):
    def test_discovery_and_all_named_nodes_including_migrated_ipv6(self):
        entries = [named_inbound('ss'), named_inbound('ss', 'ss-extra', 8444),
                   named_inbound('anytls'), named_inbound('anytls', 'anytls-taipei101', 9443)]
        plan, packet, _ = consolidated_fixture(entries)
        self.assertEqual(plan['layout'], 'consolidated')
        self.assertEqual(plan['paths'], [k.CONFIG])
        for kind in k.KINDS:
            nodes = k.parse_nodes(kind, plan, frame(packet))
            out, complete = k.render(kind, '2001:db8::1', nodes)
            self.assertTrue(complete)
            self.assertEqual(out.count('Surge:'), 2)
            self.assertIn('kat.service/', out)
            self.assertIn(k.CONFIG, out)
            self.assertIn('[2001:db8::1]', out)
        self.assertEqual(nodes[1]['bind'], '::')
        self.assertIn('anytls-taipei101', out)
        self.assertIn('test%2F%40secret@', out)
        self.assertIn('kat.service.d', k.SHELL)
        self.assertIn("'kat.service' 'kat-*.service'", k.SHELL)

    def test_named_tls_policy_is_per_inbound_and_trojan_sni_does_not_leak(self):
        extra = dict(named_inbound('anytls', 'anytls-old', 9443),
                     tls={'cert': '/etc/kat/anytls/old.crt', 'key': '/etc/kat/anytls/old.key'})
        trojan = {'name': 'trojan', 'protocol': 'trojan', 'listen': '[::]:444',
                  'tls': {'cert': '/etc/kat/trojan/cert.pem', 'key': '/etc/kat/trojan/key.pem'}}
        plan, packet, _ = consolidated_fixture([named_inbound('anytls'), extra, trojan],
                        marks={'TLS.anytls-old': 'legacy-insecure', 'TLS.trojan': 'provided', 'SNI.trojan': 'example.invalid'})
        nodes = k.parse_nodes('anytls', plan, frame(packet))
        self.assertTrue(all(n['tls_supported'] for n in nodes))
        self.assertNotIn('tls_paths', nodes[0])
        self.assertEqual(nodes[1]['tls_paths'][1], ('/etc/kat/anytls/old.key', True))
        plan['instances'][0]['markers']['TLS.anytls-old'] = 'random-insecure'
        with self.assertRaises(k.KatError): k.parse_nodes('anytls', plan, frame(packet))

    def test_ss_adopted_marker_allows_ss_and_anytls_reads(self):
        plan, packet, _ = consolidated_fixture(marks={'Adopted.ss': '20261211T012438Z'})
        for kind in k.KINDS:
            with self.subTest(kind=kind):
                nodes = k.parse_nodes(kind, plan, frame(packet))
                self.assertEqual(len(nodes), 1)
                self.assertTrue(k.is_installed(kind, plan, nodes))

    def test_socks5_adopted_marker_has_no_tls_protocol_requirement(self):
        socks = {'name': 'socks5', 'protocol': 'socks5', 'listen': '[::]:1080',
                 'socks5': {'username': 'fixture-user', 'password': 'fixture-password'}}
        entries = [named_inbound('ss'), named_inbound('anytls'), socks]
        plan, packet, _ = consolidated_fixture(entries, marks={'Adopted.socks5': '20261211T012438Z'})
        for kind in k.KINDS:
            self.assertEqual(len(k.parse_nodes(kind, plan, frame(packet))), 1)

    def test_global_adopted_marker_is_separate_from_scoped_tls(self):
        plan, packet, _ = consolidated_fixture(marks={'Adopted': '20261211T012438Z'})
        for kind in k.KINDS:
            self.assertEqual(len(k.parse_nodes(kind, plan, frame(packet))), 1)
        self.assertEqual(plan['instances'][0]['markers']['Adopted'], '20261211T012438Z')

    def test_migrated_all_inbounds_adopted_preserve_tls_and_named_exports(self):
        entries = [named_inbound('ss'), named_inbound('ss', 'ss-extra', 8444),
                   named_inbound('anytls'), named_inbound('anytls', 'anytls-taipei101', 9443),
                   {'name': 'socks5', 'protocol': 'socks5', 'listen': '[::]:1080'},
                   {'name': 'trojan', 'protocol': 'trojan', 'listen': '[::]:444',
                    'tls': {'cert': '/etc/kat/trojan/cert.pem', 'key': '/etc/kat/trojan/key.pem'}}]
        marks = {'Adopted.' + entry['name']: '20261211T012438Z' for entry in entries}
        marks.update({'Adopted': '20261210T000000Z', 'TLS.trojan': 'provided', 'SNI.trojan': 'example.invalid'})
        plan, packet, _ = consolidated_fixture(entries, marks=marks)
        for kind in k.KINDS:
            nodes = k.parse_nodes(kind, plan, frame(packet))
            self.assertEqual({node['name'] for node in nodes}, {entry['name'] for entry in entries if entry['protocol'] == k.PROTOCOL[kind]})
            self.assertTrue(all(node['tls_supported'] for node in nodes))
        self.assertEqual(plan['instances'][0]['markers']['SNI.trojan'], 'example.invalid')

    def test_invalid_adopted_stamp_or_scope_always_raises_kat_error(self):
        for marker in ('Adopted', 'Adopted.ss', 'Adopted.anytls'):
            for stamp in ('', 'invalid-secret', '2026-12-11T012438Z', '20261211T012438',
                          '20261211t012438z', '２０２６１２１１T012438Z'):
                with self.subTest(marker=marker, stamp=stamp), self.assertRaises(k.KatError):
                    plan, packet, _ = consolidated_fixture(marks={marker: stamp})
                    k.parse_nodes('anytls', plan, frame(packet))
        for marker in ('Adopted.not-here', 'Adopted.', 'AdoptedX'):
            with self.subTest(marker=marker), self.assertRaises(k.KatError):
                plan, packet, _ = consolidated_fixture(marks={marker: '20261211T012438Z'})
                k.parse_nodes('anytls', plan, frame(packet))
        # The shape validator itself must not expose split()/regex type errors.
        data = {'inbounds': [named_inbound('ss')]}
        for marks in ({'Adopted': 'bad'}, {'Adopted.ss': None}, {'unscoped': 'bad'}, {None: 'bad'}):
            with self.subTest(marks=marks), self.assertRaises(k.KatError):
                k.validate_consolidated(data, marks)

    def test_consolidated_shape_and_markers_fail_closed(self):
        for mode in ('missing-name', 'duplicate-name', 'reserved-mismatch', 'unknown-marker', 'unscoped-marker',
                     'missing-tls', 'wrong-sni', 'wrong-config', 'missing-reload', 'wrong-fragment', 'missing-hash'):
            plan, packet, configs = consolidated_fixture()
            data = configs[k.CONFIG]
            if mode == 'missing-name': data['inbounds'][0].pop('name')
            if mode == 'duplicate-name': data['inbounds'].append(copy.deepcopy(data['inbounds'][0]))
            if mode == 'reserved-mismatch': data['inbounds'][0]['name'] = 'ss'
            if mode == 'unknown-marker': packet['unitfile', 'kat.service'] += b'# KatManagerTLS.not-here=random-insecure\n'
            if mode == 'unscoped-marker': packet['unitfile', 'kat.service'] += b'# KatManagerTLS=random-insecure\n'
            if mode == 'missing-tls': packet['unitfile', 'kat.service'] = packet['unitfile', 'kat.service'].replace(b'# KatManagerTLS.anytls=random-insecure\n', b'')
            if mode == 'wrong-sni': packet['unitfile', 'kat.service'] += b'# KatManagerSNI.anytls=example.invalid\n'
            if mode == 'wrong-config': packet['unitfile', 'kat.service'] = packet['unitfile', 'kat.service'].replace(k.CONFIG.encode(), b'/etc/kat/ss.json')
            if mode == 'missing-reload': packet['unitfile', 'kat.service'] = packet['unitfile', 'kat.service'].replace(b'ExecReload=/bin/kill -HUP $MAINPID\n', b'')
            if mode == 'wrong-fragment': packet['unit', 'kat.service'] = packet['unit', 'kat.service'].replace(b'/etc/systemd/system/kat.service', b'/usr/lib/systemd/system/kat.service')
            if mode == 'missing-hash': packet['unitfile', 'kat.service'] = packet['unitfile', 'kat.service'].replace(('# KatManagerSHA256=' + 'a'*64 + '\n').encode(), b'')
            packet['config', k.CONFIG] = encode(data)
            discovery_packet = {key: value for key, value in packet.items() if key[0] != 'config'}
            with self.subTest(mode=mode), self.assertRaises(k.KatError):
                plan = k.discovery(frame(discovery_packet))
                k.parse_nodes('anytls', plan, frame(packet))

    def test_new_and_old_units_or_orphan_configs_refuse(self):
        for state in ('active', 'inactive', 'failed'):
            new, _, _ = consolidated_fixture()
            old, _, _ = fixture('ss', state)
            mixed = dict(new['records'])
            mixed.update({key: value for key, value in old['records'].items()
                          if key[0] in ('unit', 'unitfile', 'cmdline', 'cgroup', 'configpath')})
            with self.subTest(state=state), self.assertRaisesRegex(k.KatError, 'migrate'):
                k.discovery(frame(mixed))
        plan, _, _ = consolidated_fixture()
        raw = dict(plan['records']); raw['configpath', '/etc/kat/ss.json'] = b'/etc/kat/ss.json'
        with self.assertRaises(k.KatError): k.discovery(frame(raw))

    def test_managed_name_not_protocol_or_state_defines_installed(self):
        for kind in k.KINDS:
            for state in ('active', 'inactive', 'failed'):
                plan, packet, _ = consolidated_fixture([named_inbound(kind, kind + '-extra')], state)
                nodes = k.parse_nodes(kind, plan, frame(packet))
                self.assertFalse(k.is_installed(kind, plan, nodes))
                plan, packet, _ = consolidated_fixture([named_inbound(kind)], state)
                nodes = k.parse_nodes(kind, plan, frame(packet))
                self.assertTrue(k.is_installed(kind, plan, nodes))

    def test_clean_host_readback_and_invalid_install_source(self):
        initial, _, _ = consolidated_fixture()
        raw = {key: value for key, value in initial['records'].items()
               if key[0] in ('binary', 'kernel', 'legacy', 'legacy_trace')}
        raw['binary', 'kat'] = raw['kernel', 'kat'] = b'absent'
        before = k.discovery(frame(raw))
        self.assertEqual(k.parse_nodes('ss', before, frame(raw)), [])
        with self.assertRaises(sources.SourceError):
            k.install_command('ss', 'example.invalid', '', before, {}, 'c'*64)
        for kind in k.KINDS:
            after, packet, _ = consolidated_fixture([named_inbound(kind)])
            nodes = k.parse_nodes(kind, after, frame(packet))
            k.verify_install(kind, before, after, nodes)
            extra, packet, _ = consolidated_fixture()
            nodes = k.parse_nodes(kind, extra, frame(packet))
            with self.assertRaises(k.KatError): k.verify_install(kind, before, extra, nodes)

    def test_old_layout_installation_refuses(self):
        plan, packet, _ = fixture('anytls', state='inactive')
        k.parse_nodes('ss', plan, frame(packet))
        with self.assertRaisesRegex(k.KatError, 'kat manage migrate'):
            k.install_command('ss', 'example.invalid', '', plan, {}, 'c'*64)

    def test_readback_requires_only_managed_addition_and_preserves_everything_else(self):
        before, packet, _ = consolidated_fixture([named_inbound('anytls'), named_inbound('ss', 'ss-extra', 8444)])
        k.parse_nodes('ss', before, frame(packet))
        after, packet, configs = consolidated_fixture([named_inbound('anytls'), named_inbound('ss', 'ss-extra', 8444), named_inbound('ss')])
        nodes = k.parse_nodes('ss', after, frame(packet))
        k.verify_install('ss', before, after, nodes)
        for mode in ('other-password', 'other-name', 'global', 'marker', 'missing-managed'):
            bad = copy.deepcopy(after)
            if mode == 'other-password': bad['configs'][k.CONFIG]['inbounds'][0]['anytls']['password'] = 'changed'
            if mode == 'other-name': bad['configs'][k.CONFIG]['inbounds'][1]['name'] = 'renamed'
            if mode == 'global': bad['configs'][k.CONFIG]['limits'] = {'max_connections': 1}
            if mode == 'marker': bad['instances'][0]['markers']['TLS.anytls'] = 'legacy-insecure'
            with self.subTest(mode=mode), self.assertRaises(k.KatError):
                k.verify_install('ss', before, bad, [] if mode == 'missing-managed' else nodes)

    def test_readback_rejects_auto_named_addition_instead_of_managed_kind(self):
        for kind in k.KINDS:
            entries = [named_inbound(kind, kind + '-taipei101', 9443)]
            before, packet, _ = consolidated_fixture(entries)
            k.parse_nodes(kind, before, frame(packet))
            for name in (kind + '-2', kind + '-3'):
                after, packet, _ = consolidated_fixture(entries + [named_inbound(kind, name)])
                nodes = k.parse_nodes(kind, after, frame(packet))
                with self.subTest(kind=kind, name=name), self.assertRaises(k.KatError):
                    k.verify_install(kind, before, after, nodes)

    def test_new_layout_snapshot_and_command_authority_checks_remain_strict(self):
        for field, bad_value in (('DropInPaths=', 'DropInPaths=/etc/systemd/system/kat.service.d/x.conf'),
                                 ('NeedDaemonReload=no', 'NeedDaemonReload=yes')):
            plan, _, _ = consolidated_fixture()
            raw = dict(plan['records'])
            raw['unit', 'kat.service'] = raw['unit', 'kat.service'].replace(field.encode(), bad_value.encode())
            with self.assertRaises(k.KatError): k.discovery(frame(raw))
        plan, packet, _ = consolidated_fixture()
        packet['configsig', k.CONFIG] = b'changed'
        with self.assertRaises(k.KatError): k.parse_nodes('anytls', plan, frame(packet))


if __name__=='__main__':unittest.main()

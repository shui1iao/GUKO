"""Kat task/confirmation regressions. Isolated mocks/sentinels, no SSH or nodes."""
import asyncio
import copy
import hashlib
import html
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock,patch
from test_kat_proxy import fixture,consolidated_fixture,named_inbound,capabilities,reuse_source,new_source,frame,encode,k,ROOT
os.environ.setdefault('BOT_TOKEN','123456:test-token');os.environ.setdefault('ALLOWED_USERS','1')
spec=importlib.util.spec_from_file_location('kat_task_actual_bot',ROOT/'telegram-bot/bot.py')
bot=importlib.util.module_from_spec(spec);spec.loader.exec_module(bot)
SERVER={'id':'offline-kat','name':'OFFLINE','host':'example.invalid'}

def state(kind='anytls'):
    plan,packet,_=consolidated_fixture();nodes=k.parse_nodes(kind,plan,frame(packet));return plan,nodes

def absent(kind='ss'):
    other='anytls' if kind=='ss' else 'ss';plan,packet,_=consolidated_fixture([named_inbound(other)])
    return plan,k.parse_nodes(kind,plan,frame(packet))

def clean():
    plan, _, _ = consolidated_fixture()
    records = {key: value for key, value in plan['records'].items()
               if key[0] in ('binary', 'kernel', 'legacy', 'legacy_trace')}
    records['binary', 'kat'] = records['kernel', 'kat'] = b'absent'
    plan = k.discovery(frame(records))
    return plan, k.parse_nodes('ss', plan, frame(records))


def source():
    return reuse_source()

class KatTaskTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.api=SimpleNamespace(send_message=AsyncMock())
        self.stack=__import__('contextlib').ExitStack()
        self.stack.enter_context(patch.dict(bot.JOBS,{'job':{}},clear=True))
        self.stack.enter_context(patch.dict(bot.KAT_INSTALL_CONFIRMATIONS,{},clear=True))
        self.stack.enter_context(patch.object(bot,'finish_job'))
        self.inventory = {'defaults': {'ssh': {'user':'root', 'port':22}}, 'servers':[SERVER]}
        self.stack.enter_context(patch.object(bot,'load_inventory',return_value=self.inventory))
        self.lookup = self.stack.enter_context(patch.object(bot,'find_server_by_id',return_value=SERVER))
        self.stack.enter_context(patch.dict(os.environ, {'GUKO_SS_DEFAULT_PORT':'','GUKO_ANYTLS_DEFAULT_PORT':''}))
        self.stack.enter_context(patch.object(bot,'kind_result_dir',return_value=Path(self.temp.name)))
    async def asyncTearDown(self):self.stack.close();self.temp.cleanup()
    async def ticket(self,kind='ss',plan=None,server=SERVER):
        await bot.offer_kat_install(self.api,7,server,kind,11,
            binding=bot.kat_binding(server,kind),plan=plan or absent(kind)[0])
        return next(reversed(bot.KAT_INSTALL_CONFIRMATIONS))
    async def test_existing_read_never_resolves_or_executes_installer(self):
        with patch.object(bot,'read_kat_snapshot',AsyncMock(return_value=state())),patch.object(bot,'resolve_tool',AsyncMock()) as resolve,patch.object(bot,'kat_transport',AsyncMock()) as remote:
            await bot.run_kat_task(self.api,7,SERVER,'job','anytls','view',11,None)
        resolve.assert_not_awaited();remote.assert_not_awaited();self.assertEqual(bot.JOBS['job']['status'],'done')
        p=Path(bot.JOBS['job']['proxy_report_path']);self.assertEqual(p.stat().st_mode&0o777,0o600)
    async def test_old_ensure_is_only_read_and_offer_not_install(self):
        with patch.object(bot,'read_kat_snapshot',AsyncMock(return_value=absent())),patch.object(bot,'resolve_tool',AsyncMock()) as resolve,patch.object(bot,'kat_transport',AsyncMock()) as remote:
            await bot.run_kat_task(self.api,7,SERVER,'job','ss','ensure',11,None)
        resolve.assert_not_awaited();remote.assert_not_awaited();self.assertEqual(len(bot.KAT_INSTALL_CONFIRMATIONS),1)
        self.assertIn('确认新安装',str(self.api.send_message.call_args.kwargs['reply_markup']))
    async def test_user_chat_expiry_host_kind_and_replay_rejected_before_ssh(self):
        for mode in ('user','chat','expiry','host','kind','replay'):
            bot.KAT_INSTALL_CONFIRMATIONS.clear();token=await self.ticket();uid,chat=11,7
            if mode=='user':uid=12
            if mode=='chat':chat=8
            if mode=='expiry':bot.KAT_INSTALL_CONFIRMATIONS[token]['expires']=time.time()-1
            if mode=='host':bot.KAT_INSTALL_CONFIRMATIONS[token]['host_hash']='wrong'
            if mode=='kind':bot.KAT_INSTALL_CONFIRMATIONS[token]['kind']='vless'
            if mode=='replay':bot.KAT_INSTALL_CONFIRMATIONS.pop(token)
            with self.subTest(mode=mode),patch.object(bot,'read_kat_snapshot',AsyncMock()) as read,patch.object(bot,'kat_transport',AsyncMock()) as remote:
                await bot.run_kat_task(self.api,chat,SERVER,'job','ss','kat-confirmed',uid,token)
                read.assert_not_awaited();remote.assert_not_awaited();self.assertEqual(bot.JOBS['job']['status'],'failed')
    async def test_missing_preflight_stops_before_source_resolution_or_download(self):
        token=await self.ticket()
        with patch.object(bot,'read_kat_snapshot',AsyncMock(return_value=absent())),patch.object(bot,'kat_transport',AsyncMock(return_value=(23,'private-upstream-data'))) as remote,patch.object(bot,'resolve_tool',AsyncMock()) as resolve:
            await bot.run_kat_task(self.api,7,SERVER,'job','ss','kat-confirmed',11,token)
        resolve.assert_not_awaited();self.assertEqual(remote.await_count,1);self.assertNotIn('private-upstream-data',bot.JOBS['job']['log']);self.assertNotIn(token,bot.KAT_INSTALL_CONFIRMATIONS)
    async def test_race_to_existing_after_resolution_only_reads_never_installs(self):
        token=await self.ticket()
        async def resolve(jid,*args):bot.JOBS[jid]['tool_source']=source();return bot.JOBS[jid]['tool_source']
        with patch.object(bot,'read_kat_snapshot',AsyncMock(side_effect=[absent(),state('ss')])),patch.object(bot,'kat_transport',AsyncMock(return_value=(0,'GUKO_KAT_PREFLIGHT_OK'))) as remote,patch.object(bot,'resolve_tool',side_effect=resolve),patch.object(k,'install_command',side_effect=AssertionError('No installation after race')):
            await bot.run_kat_task(self.api,7,SERVER,'job','ss','kat-confirmed',11,token)
        self.assertEqual(remote.await_count,1);self.assertFalse(bot.JOBS['job']['tool_source']['installation_executed'])
    async def test_changed_snapshot_hash_stops_before_install_command(self):
        token=await self.ticket();a=absent();b=copy.deepcopy(a);b[0]['digest']='f'*64
        async def resolve(jid,*args):bot.JOBS[jid]['tool_source']=source();return bot.JOBS[jid]['tool_source']
        with patch.object(bot,'read_kat_snapshot',AsyncMock(side_effect=[a,b])),patch.object(bot,'kat_transport',AsyncMock(return_value=(0,'GUKO_KAT_PREFLIGHT_OK'))),patch.object(bot,'resolve_tool',side_effect=resolve),patch.object(k,'install_command',side_effect=AssertionError('No installation after identity conflict')):
            await bot.run_kat_task(self.api,7,SERVER,'job','ss','kat-confirmed',11,token)
        self.assertEqual(bot.JOBS['job']['status'],'failed')
    async def test_installer_text_or_nonzero_never_claims_success_always_readback(self):
        for answer,rc in [('success private-password',0),('GUKO_KAT_INSTALL_RC:1\n',1),('GUKO_KAT_INSTALL_RC:0\n',0)]:
            bot.KAT_INSTALL_CONFIRMATIONS.clear();token=await self.ticket();bot.JOBS['job']={}
            async def resolve(jid,*args):bot.JOBS[jid]['tool_source']=source();return bot.JOBS[jid]['tool_source']
            with patch.object(bot,'read_kat_snapshot',AsyncMock(side_effect=[absent(),absent(),state('ss')])) as read,patch.object(bot,'kat_transport',AsyncMock(side_effect=[(0,'GUKO_KAT_PREFLIGHT_OK'),(0,capabilities()),(rc,answer)])) as remote,patch.object(bot,'resolve_tool',side_effect=resolve):
                await bot.run_kat_task(self.api,7,SERVER,'job','ss','kat-confirmed',11,token)
            self.assertEqual(read.await_count,3);self.assertEqual(remote.await_count,3)
            self.assertEqual(bot.JOBS['job']['status'],'done' if answer=='GUKO_KAT_INSTALL_RC:0\n' else 'failed')
            self.assertNotIn('private-password',bot.JOBS['job']['log'])
    async def test_vless_stale_callbacks_do_not_find_server_launch_or_ssh(self):
        for data in ('proxy:vless:gone','proxyrun:vless:ensure:gone','vlessmode:gone:reality'):
            q=SimpleNamespace(data=data,answer=AsyncMock(),edit_message_text=AsyncMock(),message=SimpleNamespace(chat_id=7))
            with patch.object(bot,'guard',AsyncMock(return_value=True)),patch.object(bot,'find_server_by_id',side_effect=AssertionError('No lookup')),patch.object(bot,'launch_job') as launch,patch.object(bot,'kat_transport',AsyncMock()) as remote:
                await bot.on_button(SimpleNamespace(callback_query=q),SimpleNamespace(bot=self.api))
            launch.assert_not_called();remote.assert_not_awaited();self.assertIn('VLESS入口已移除',q.edit_message_text.call_args.args[0])
    async def test_kat_long_text_all_nodes_and_no_three_message_truncation(self):
        value='\n'.join('unit-'+str(i)+'\n'+('x'*3000) for i in range(8))
        await bot.send_kat_output(self.api,7,value)
        self.assertGreater(self.api.send_message.await_count,3)
        recovered=''.join(html.unescape(c.args[1][5:-6]) for c in self.api.send_message.call_args_list)
        self.assertEqual(recovered,value+'\n')

    async def test_old_layout_never_offers_or_starts_install_and_explains_migrate(self):
        plan, packet, _ = fixture('anytls', state='inactive')
        old = plan, k.parse_nodes('ss', plan, frame(packet))
        token = await self.ticket()
        bot.KAT_INSTALL_CONFIRMATIONS.pop(token)
        with patch.object(bot, 'read_kat_snapshot', AsyncMock(return_value=old)), patch.object(bot, 'resolve_tool', AsyncMock()) as resolve, patch.object(bot, 'kat_transport', AsyncMock()) as remote:
            await bot.run_kat_task(self.api, 7, SERVER, 'job', 'ss', 'view', 11, None)
        self.assertFalse(bot.KAT_INSTALL_CONFIRMATIONS)
        self.assertIn('kat manage migrate', bot.JOBS['job']['log'])
        token = await self.ticket()
        with patch.object(bot, 'read_kat_snapshot', AsyncMock(return_value=old)), patch.object(bot, 'resolve_tool', AsyncMock()) as resolve, patch.object(bot, 'kat_transport', AsyncMock()) as remote:
            await bot.run_kat_task(self.api, 7, SERVER, 'job', 'ss', 'kat-confirmed', 11, token)
        remote.assert_not_awaited(); resolve.assert_not_awaited()
        self.assertIn('kat manage migrate', bot.JOBS['job']['log'])

    async def test_existing_old_kernel_refuses_capabilities_without_download_or_install(self):
        token = await self.ticket()
        prior = absent(); prior[0]['core']['version'] = '0.8.4'
        async def resolve(jid, resolver, core):
            bot.JOBS[jid]['tool_source'] = bot.tool_sources.kat_install_source(core)
            return bot.JOBS[jid]['tool_source']
        with patch.object(bot, 'read_kat_snapshot', AsyncMock(side_effect=[prior, copy.deepcopy(prior)])), patch.object(bot, 'resolve_tool', side_effect=resolve), patch.object(bot.tool_sources, 'fetch', side_effect=AssertionError('Existing core must not download')), patch.object(bot, 'kat_transport', AsyncMock(side_effect=[(0, 'GUKO_KAT_PREFLIGHT_OK'), (66, 'unknown command manage: private-data')])) as remote:
            await bot.run_kat_task(self.api, 7, SERVER, 'job', 'ss', 'kat-confirmed', 11, token)
        self.assertEqual(remote.await_count, 2)
        self.assertNotIn('curl -', remote.await_args_list[1].args[1])
        self.assertNotIn('private-data', bot.JOBS['job']['log'])
        self.assertEqual(bot.JOBS['job']['log'], k.SETUP_ERRORS[66])
        self.assertEqual(bot.JOBS['job']['status'], 'failed')

    async def test_latest_084_without_manage_refuses_safely_after_download_probe(self):
        token = await self.ticket(plan=clean()[0]); meta = new_source(version='0.8.4')
        async def resolve(jid, *args):
            bot.JOBS[jid]['tool_source'] = meta; return meta
        with patch.object(bot, 'read_kat_snapshot', AsyncMock(side_effect=[clean(), clean()])), patch.object(bot, 'resolve_tool', side_effect=resolve), patch.object(bot, 'kat_transport', AsyncMock(side_effect=[(0, 'GUKO_KAT_PREFLIGHT_OK'), (66, 'unknown command: manage private-data')])) as remote:
            await bot.run_kat_task(self.api, 7, SERVER, 'job', 'ss', 'kat-confirmed', 11, token)
        self.assertEqual(remote.await_count, 2)
        probe = remote.await_args_list[1].args[1]
        self.assertIn('kat-0.8.4-linux-amd64.sha256', probe)
        self.assertIn('sha256sum -c -', probe)
        self.assertIn('"$binary" manage capabilities', probe)
        self.assertNotIn('manage install', probe)
        self.assertEqual(bot.JOBS['job']['log'], k.SETUP_ERRORS[66])
        self.assertEqual(bot.JOBS['job']['status'], 'failed')

    async def test_missing_core_uses_frozen_download_and_capability_approved_install(self):
        token = await self.ticket(plan=clean()[0]); meta = new_source()
        # A clean-host installer adds just the selected inbound.
        plan, packet, _ = consolidated_fixture([named_inbound('ss')])
        post = plan, k.parse_nodes('ss', plan, frame(packet))
        post[0]['core'].update(version='0.9.0', sha256=meta['server']['sha256'])
        async def resolve(jid, resolver, core):
            self.assertIsNone(core)
            bot.JOBS[jid]['tool_source'] = meta; return meta
        with patch.object(bot, 'read_kat_snapshot', AsyncMock(side_effect=[clean(), clean(), post])), patch.object(bot, 'resolve_tool', side_effect=resolve), patch.object(bot, 'kat_transport', AsyncMock(side_effect=[(0, 'GUKO_KAT_PREFLIGHT_OK'), (0, capabilities()), (0, 'GUKO_KAT_INSTALL_RC:0\n')])) as remote:
            await bot.run_kat_task(self.api, 7, SERVER, 'job', 'ss', 'kat-confirmed', 11, token)
        self.assertEqual(remote.await_count, 3)
        install = remote.await_args_list[2].args[1]
        self.assertIn('kat-0.9.0-linux-amd64.sha256', install)
        self.assertIn('manage install ss --host example.invalid --name ss --sha256 ' + meta['server']['sha256'] + ' --yes', install)
        self.assertNotIn('python3', install)
        self.assertEqual(bot.JOBS['job']['status'], 'done')

    async def test_malformed_or_incompatible_capabilities_never_reach_install(self):
        for answer in ('bad JSON private-data', capabilities(manage_api=2), capabilities(install_flags=['--host']), 'x' * (k.MAX_CAPABILITIES + 1)):
            bot.KAT_INSTALL_CONFIRMATIONS.clear(); token = await self.ticket()
            async def resolve(jid, *args):
                bot.JOBS[jid]['tool_source'] = source(); return bot.JOBS[jid]['tool_source']
            with patch.object(bot, 'read_kat_snapshot', AsyncMock(side_effect=[absent(), absent()])), patch.object(bot, 'resolve_tool', side_effect=resolve), patch.object(bot, 'kat_transport', AsyncMock(side_effect=[(0, 'GUKO_KAT_PREFLIGHT_OK'), (0, answer)])) as remote, patch.object(k, 'install_command', side_effect=AssertionError('No install before valid capabilities')):
                await bot.run_kat_task(self.api, 7, SERVER, 'job', 'ss', 'kat-confirmed', 11, token)
            self.assertEqual(remote.await_count, 2)
            self.assertEqual(bot.JOBS['job']['status'], 'failed')
            self.assertEqual(bot.JOBS['job']['log'], k.MANAGE_REQUIRED if answer.startswith('{') else k.CAPABILITY_INVALID)

    async def test_auto_named_readback_is_refused_and_never_claimed_success(self):
        for kind in k.KINDS:
            bot.KAT_INSTALL_CONFIRMATIONS.clear(); token = await self.ticket(kind)
            other = 'ss' if kind == 'anytls' else 'anytls'
            before, packet, _ = consolidated_fixture([named_inbound(other)])
            prior = before, k.parse_nodes(kind, before, frame(packet))
            after, packet, _ = consolidated_fixture([named_inbound(other), named_inbound(kind, kind + '-2')])
            post = after, k.parse_nodes(kind, after, frame(packet))
            async def resolve(jid, *args):
                bot.JOBS[jid]['tool_source'] = source(); return bot.JOBS[jid]['tool_source']
            with patch.object(bot, 'read_kat_snapshot', AsyncMock(side_effect=[prior, copy.deepcopy(prior), post])), patch.object(bot, 'resolve_tool', side_effect=resolve), patch.object(bot, 'kat_transport', AsyncMock(side_effect=[(0, 'GUKO_KAT_PREFLIGHT_OK'), (0, capabilities()), (0, 'GUKO_KAT_INSTALL_RC:0\n')])):
                await bot.run_kat_task(self.api, 7, SERVER, 'job', kind, 'kat-confirmed', 11, token)
            self.assertEqual(bot.JOBS['job']['status'], 'failed')
            self.assertFalse(bot.KAT_INSTALL_CONFIRMATIONS)
            self.assertIn('未发现唯一预期Kat新入站', bot.JOBS['job']['log'])

    async def test_additional_nodes_do_not_hide_missing_managed_name(self):
        plan, packet, _ = consolidated_fixture([named_inbound('ss', 'ss-extra')])
        extra = plan, k.parse_nodes('ss', plan, frame(packet))
        with patch.object(bot, 'read_kat_snapshot', AsyncMock(return_value=extra)), patch.object(bot, 'resolve_tool', AsyncMock()) as resolve, patch.object(bot, 'kat_transport', AsyncMock()) as remote:
            await bot.run_kat_task(self.api, 7, SERVER, 'job', 'ss', 'view', 11, None)
        remote.assert_not_awaited(); resolve.assert_not_awaited()
        self.assertEqual(len(bot.KAT_INSTALL_CONFIRMATIONS), 1)
        self.assertIn('ss-extra', bot.JOBS['job']['log'])

    async def test_additional_only_install_uses_managed_name_and_next_view_offers_no_install(self):
        for kind in k.KINDS:
            with self.subTest(kind=kind):
                bot.JOBS['job'] = {}
                entries = [named_inbound(kind, kind + '-taipei101', 9443)]
                before, packet, _ = consolidated_fixture(entries)
                prior = before, k.parse_nodes(kind, before, frame(packet))
                token = await self.ticket(kind, before)
                after, packet, _ = consolidated_fixture(entries + [named_inbound(kind)])
                post = after, k.parse_nodes(kind, after, frame(packet))
                async def resolve(jid, *args):
                    bot.JOBS[jid]['tool_source'] = source(); return bot.JOBS[jid]['tool_source']
                with patch.object(bot, 'read_kat_snapshot', AsyncMock(side_effect=[prior, copy.deepcopy(prior), post])), patch.object(bot, 'resolve_tool', side_effect=resolve), patch.object(bot, 'kat_transport', AsyncMock(side_effect=[(0, 'GUKO_KAT_PREFLIGHT_OK'), (0, capabilities()), (0, 'GUKO_KAT_INSTALL_RC:0\n')])) as remote:
                    await bot.run_kat_task(self.api, 7, SERVER, 'job', kind, 'kat-confirmed', 11, token)
                self.assertEqual(bot.JOBS['job']['status'], 'done')
                self.assertIn('manage install ' + kind + ' --host example.invalid --name ' + kind,
                              remote.await_args_list[2].args[1])
                self.assertEqual(len(bot.JOBS['job']['proxy_snapshot']['instances']), 2)
                self.assertEqual(after['configs'][k.CONFIG]['inbounds'][:-1], entries)
                self.assertTrue(k.is_installed(kind, *post))
                self.assertFalse(bot.KAT_INSTALL_CONFIRMATIONS)
                # A later view must see the exact managed name and never offer another install.
                bot.JOBS['job'] = {}
                with patch.object(bot, 'read_kat_snapshot', AsyncMock(return_value=post)), patch.object(bot, 'resolve_tool', AsyncMock()) as resolve, patch.object(bot, 'kat_transport', AsyncMock()) as remote, patch.object(bot, 'offer_kat_install', AsyncMock()) as offer:
                    await bot.run_kat_task(self.api, 7, SERVER, 'job', kind, 'view', 11, None)
                self.assertEqual(bot.JOBS['job']['status'], 'done')
                offer.assert_not_awaited(); remote.assert_not_awaited(); resolve.assert_not_awaited()
                self.assertFalse(bot.KAT_INSTALL_CONFIRMATIONS)

    async def test_post_install_rejects_changes_to_other_inbounds(self):
        token = await self.ticket()
        after, packet, configs = consolidated_fixture()
        configs[k.CONFIG]['inbounds'][0]['anytls']['password'] = 'changed-secret'
        packet['config', k.CONFIG] = encode(configs[k.CONFIG])
        post = after, k.parse_nodes('ss', after, frame(packet))
        async def resolve(jid, *args):
            bot.JOBS[jid]['tool_source'] = source(); return bot.JOBS[jid]['tool_source']
        with patch.object(bot, 'read_kat_snapshot', AsyncMock(side_effect=[absent(), absent(), post])), patch.object(bot, 'resolve_tool', side_effect=resolve), patch.object(bot, 'kat_transport', AsyncMock(side_effect=[(0, 'GUKO_KAT_PREFLIGHT_OK'), (0, capabilities()), (0, 'GUKO_KAT_INSTALL_RC:0\n')])):
            await bot.run_kat_task(self.api, 7, SERVER, 'job', 'ss', 'kat-confirmed', 11, token)
        self.assertEqual(bot.JOBS['job']['status'], 'failed')
        self.assertIn('其它Kat入站', bot.JOBS['job']['log'])
        self.assertNotIn('changed-secret', bot.JOBS['job']['log'])


    async def test_offer_binds_resolved_target_and_invalidates_nested_or_default_changes(self):
        nested = dict(SERVER, ssh={'host':'nested.invalid', 'port':2201, 'user':'ops'})
        self.lookup.return_value = nested
        token = await self.ticket(server=nested)
        self.assertIn('ops@nested.invalid:2201', self.api.send_message.await_args.args[1])
        decision = bot.KAT_INSTALL_CONFIRMATIONS[token]
        self.assertNotIn('test/@secret', str(decision))
        for field, value in [('host','changed.invalid'),('port',2202),('user','other')]:
            self.assertFalse(bot.kat_matches(dict(nested, ssh=dict(nested['ssh'], **{field:value})), decision))
        self.lookup.return_value = SERVER
        with patch.object(bot,'read_kat_snapshot',AsyncMock()) as read:
            await bot.run_kat_task(self.api,7,nested,'job','ss','kat-confirmed',11,token)
            read.assert_not_awaited()
            token = await self.ticket()
            self.inventory['defaults']['ssh']['port'] = 2222
            await bot.run_kat_task(self.api,7,SERVER,'job','ss','kat-confirmed',11,token)
            read.assert_not_awaited()
        self.assertFalse(bot.KAT_INSTALL_CONFIRMATIONS)

    async def test_snapshot_change_between_offer_and_execution_stops_before_probe(self):
        for field in ('digest','config_hashes'):
            token = await self.ticket()
            prior = absent()
            prior[0][field] = 'b'*64 if field == 'digest' else {k.CONFIG:'c'*64}
            with patch.object(bot,'read_kat_snapshot',AsyncMock(return_value=prior)), patch.object(bot,'kat_transport',AsyncMock()) as remote:
                await bot.run_kat_task(self.api,7,SERVER,'job','ss','kat-confirmed',11,token)
            remote.assert_not_awaited()
            self.assertIn('初次快照', bot.JOBS['job']['log'])

    async def test_unknown_transport_has_one_bounded_readback_no_second_install(self):
        for error, post in [(asyncio.TimeoutError(), state('ss')), (OSError('private-data'), asyncio.TimeoutError()),
                            ((124, 'GUKO_KAT_INSTALL_RC:124\n'), state('ss')), ((255,''), state('ss'))]:
            bot.JOBS['job'] = {}
            token = await self.ticket()
            async def resolve(jid, *args):
                bot.JOBS[jid]['tool_source'] = source()
                return bot.JOBS[jid]['tool_source']
            responses = [(0,'GUKO_KAT_PREFLIGHT_OK'),(0,capabilities()),error]
            with patch.object(bot,'resolve_tool',side_effect=resolve), patch.object(bot,'read_kat_snapshot',AsyncMock(side_effect=[absent(),absent(),post])) as read, patch.object(bot,'kat_transport',AsyncMock(side_effect=responses)) as remote:
                await bot.run_kat_task(self.api,7,SERVER,'job','ss','kat-confirmed',11,token)
            self.assertEqual(read.await_count,3)
            self.assertEqual(remote.await_count,3)
            self.assertGreater(remote.await_args.kwargs['timeout'], 2*180 + 15 + 1500)
            self.assertFalse(bot.KAT_INSTALL_CONFIRMATIONS)
            job = bot.JOBS['job']
            self.assertEqual(job['status'],'failed')
            self.assertIn('结果未知',job['log'])
            self.assertNotIn('private-data',str(job))
            self.assertEqual(job['tool_source']['verification'], 'unconfirmed' if isinstance(post,Exception) else 'configuration verified')

    async def test_shared_endpoint_lock_serializes_and_rechecks_after_waiting(self):
        token = await self.ticket('ss',clean()[0])
        second = await self.ticket('anytls',clean()[0])
        bot.JOBS['other'] = {}
        entered, release = asyncio.Event(), asyncio.Event()
        reads = []
        async def read(s, kind):
            reads.append(kind)
            if kind == 'ss':
                entered.set()
                await release.wait()
                raise k.KatError('first stopped')
            return absent('anytls')  # Changed since the ticket was issued.
        with patch.object(bot,'read_kat_snapshot',side_effect=read), patch.object(bot,'kat_transport',AsyncMock()) as remote:
            first = asyncio.create_task(bot.run_kat_task(self.api,7,SERVER,'job','ss','kat-confirmed',11,token))
            await asyncio.wait_for(entered.wait(), 2)
            other = asyncio.create_task(bot.run_kat_task(self.api,7,SERVER,'other','anytls','kat-confirmed',11,second))
            await asyncio.sleep(0)
            try:
                self.assertEqual(reads,['ss'])
            finally:
                release.set()
                await asyncio.gather(first,other)
        self.assertEqual(reads,['ss','anytls'])
        self.assertIn('初次快照',bot.JOBS['other']['log'])
        remote.assert_not_awaited()

    async def test_verified_install_retained_when_archive_and_send_fail(self):
        token = await self.ticket()
        self.api.send_message.side_effect = RuntimeError('private-error')
        async def resolve(jid,*args):
            bot.JOBS[jid]['tool_source'] = source()
            return bot.JOBS[jid]['tool_source']
        responses = [(0,'GUKO_KAT_PREFLIGHT_OK'), (0,capabilities()), (0,'GUKO_KAT_INSTALL_RC:0\n')]
        with patch.object(bot,'kind_result_dir',side_effect=OSError()), patch.object(bot,'resolve_tool',side_effect=resolve), patch.object(bot,'read_kat_snapshot',AsyncMock(side_effect=[absent(),absent(),state('ss')])), patch.object(bot,'kat_transport',AsyncMock(side_effect=responses)) as remote:
            await bot.run_kat_task(self.api,7,SERVER,'job','ss','kat-confirmed',11,token)
        job = bot.JOBS['job']
        self.assertEqual(job['status'],'done')
        self.assertIn('delivery_error',job)
        self.assertIn('artifact_error',job)
        self.assertNotIn('private-error',str(job))
        self.assertEqual(remote.await_count,3)

    async def test_probe_failures_do_not_misreport_an_old_kernel(self):
        for rc in (23,65,66,67,77):
            token = await self.ticket()
            with patch.object(bot,'read_kat_snapshot',AsyncMock(return_value=absent())), patch.object(bot,'resolve_tool',AsyncMock(return_value=source())), patch.object(bot,'kat_transport',AsyncMock(side_effect=[(0,'GUKO_KAT_PREFLIGHT_OK'),(rc,'private')])) as remote:
                await bot.run_kat_task(self.api,7,SERVER,'job','ss','kat-confirmed',11,token)
            self.assertEqual(bot.JOBS['job']['log'], k.SETUP_ERRORS[rc])
            self.assertEqual(remote.await_count,2)


class KatSentinelShellTest(unittest.TestCase):
    def test_final_snapshot_guard_runs_before_any_download(self):
        p,_=absent();p['digest']='0'*64
        # Only replace the discovery source with a bounded sentinel; execute the
        # real generated final compare before real shell_download instructions.
        shell="bad(){ exit 23; }; discover(){ printf 'changed\\n'; }; curl(){ echo DOWNLOAD-MUST-NOT-RUN; exit 90; };"
        with patch.object(k,'SHELL',shell),patch.object(k,'PREFLIGHT',''):
            cmd=k.install_command('ss','example.invalid','443',p,source(), 'c'*64)
        result=subprocess.run(['sh','-c',cmd],capture_output=True,text=True)
        self.assertEqual(result.returncode,23);self.assertNotIn('DOWNLOAD',result.stdout)
    def test_missing_curl_preflight_never_bootstraps(self):
        shell='bad(){ exit 23; }; command(){ [ "$2" != curl ]; };'
        with patch.object(k,'SHELL',shell):cmd=k.preflight_command()
        result=subprocess.run(['sh','-c',cmd],capture_output=True,text=True)
        self.assertEqual(result.returncode,78);self.assertNotIn('PREFLIGHT_OK',result.stdout)
        for forbidden in ('apt-get','apk add','pip install'):self.assertNotIn(forbidden,cmd)
    def test_zombie_and_kernel_threads_skipped_but_unreadable_userspace_is_error(self):
        start=k.SHELL.index('  exe=$(readlink');end=k.SHELL.index('  case "$exe"',start)
        snippet=k.SHELL[start:end]
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            for state, flags, threads, expected in (('S',2097152,1,0),('S',0,1,23),('Z',0,1,0),('Z',0,2,23)):
                # After comm: state is $1, flags $7 and num_threads $18.
                (p/'stat').write_text('9 (offline )\nweird name) '+state+' 1 1 1 0 0 '+str(flags)+' 0'*10+' '+str(threads)+' 0\n')
                script='bad(){ exit 23; }; readlink(){ return 1; }; for proc in "$1"; do\n'+snippet+'\nexit 99; done'
                result=subprocess.run(['sh','-c',script,'test',td],capture_output=True,text=True)
                self.assertEqual(result.returncode,expected)

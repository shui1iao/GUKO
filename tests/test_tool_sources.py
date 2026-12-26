"""Official source protocol regressions, all HTTP is injected in memory.
No live endpoints, platform probes, account actions or real installers.
"""
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
import unittest.mock
from unittest.mock import patch
import zipfile
import tool_sources as t
SHA='a'*40

def digest(data):return hashlib.sha256(data).hexdigest()
def source_zip():
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w') as z:
        for f in ('go.mod','go.sum','LICENSE','LICENSES/AGPL-3.0.txt','vendor/modules.txt'):z.writestr('source/'+f,'OFFLINE MOCK licensed source')
    return b.getvalue()

class OfficialHTTP:
    """Frozen official-shaped metadata and bytes, not evidence of a live version."""
    def __init__(self,repo='shui1iao/service-unlock',tag='v0.5.8',payloads=None):
        self.repo=repo;self.tag=tag;self.calls=[];self.fail_latest=False
        self.payloads=payloads or {'service-unlock_linux_amd64':b'OFFLINE native', 'service-unlock-v0.5.8-source.zip':source_zip()}
        self.payloads['SHA256SUMS']=''.join(digest(b)+'  '+n+'\n' for n,b in self.payloads.items()).encode()
        self.release={'id':123,'tag_name':tag,'draft':False,'prerelease':False,'assets':[
            {'name':n,'size':len(b),'digest':'sha256:'+digest(b),'browser_download_url':self.url(n)} for n,b in self.payloads.items()]}
    def url(self,name):return f'https://github.com/{self.repo}/releases/download/{self.tag}/{name}'
    def fetch(self,url,limit=4<<20,**kw):
        url=url.split('?',1)[0]
        self.calls.append(url)
        prefix='https://api.github.com/repos/'+self.repo
        if url==prefix+'/releases/latest':
            if self.fail_latest:raise t.SourceError('offline latest unavailable')
            return json.dumps(self.release).encode(),url
        if url.startswith(prefix+'/commits/'):return json.dumps({'sha':SHA}).encode(),url
        for name,body in self.payloads.items():
            if url==self.url(name):return body,url
        raise AssertionError('Unexpected outbound URL in offline test')

class FrozenSourceTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.env=patch.dict(os.environ,TMP_DIR=self.temp.name);self.env.start()
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def http_error(self, code, **headers):
        return t.urllib.error.HTTPError('https://api.github.com/x', code, 'x', {k.replace('_', '-'): v for k, v in headers.items()}, None)

    def test_exhausted_api_quota_reads_the_same_commit_over_git(self):
        A, B, C = 'a'*40, 'b'*40, 'c'*40
        refs = ('001e# service=git-upload-pack\n0000' + f'00f0{A} HEAD\0multi_ack symref=HEAD:refs/heads/main\n003d{A} refs/heads/main\n'
                f'003d{B} refs/heads/both\n003d{B} refs/tags/both\n003d{C} refs/tags/v2\n0040{B} refs/tags/v2^{{}}\n003d{C} refs/tags/v1\n0000').encode()
        def get(url, *args, **kwargs):
            if url.startswith('https://api.github.com/'):
                raise t.RateLimitError('quota')
            if url.endswith('/info/refs?service=git-upload-pack'):
                return refs, url
            if url.endswith('/releases/latest'):
                return b'<html>', url.replace('/latest', '/tag/v2')
            return b'#!/bin/sh\n:\n', url
        with patch.object(t, 'fetch', side_effect=get):
            self.assertEqual([t.commit_for('o/r', x) for x in ('main', 'v2', 'v1')], [A, B, C])
            for ref in ('both', 'missing', 'v2^{}x'):
                with self.assertRaises(t.SourceError):
                    t.commit_for('o/r', ref)
            source = t.tcp_source()
            self.assertEqual((source['version'], source['commit']), ('v2', B))
            self.assertIn(B, source['files']['runTcpQuality.sh']['url'])
            # These need the API's asset digests, so they stop with the reason.
            for resolver in (lambda: t.nexttrace_source('x86_64'), lambda: t.stream_source('amd64')):
                with self.assertRaises(t.RateLimitError):
                    resolver()

    def test_every_tool_retries_only_the_failed_get(self):
        for kind in ('nq', 'ipq', 'snell'):
            entry, repo, filename = t.ENTRIES[kind]
            fixed = f'https://raw.githubusercontent.com/{repo}/{SHA}/{filename}'
            attempts = []
            def once(url, limit, *, hosts):
                attempts.append(url)
                if url == fixed and attempts.count(fixed) < 3:
                    try:
                        raise self.http_error(503)
                    except t.urllib.error.HTTPError:
                        raise t.SourceError('unavailable') from None
                return b'#!/bin/bash\necho ok\n', url if url == fixed else fixed.replace(SHA, 'main')
            with self.subTest(kind=kind), patch.object(t, '_fetch_once', side_effect=once), \
                    patch.object(t, 'commit_for', return_value=SHA), patch.object(t.time, 'sleep') as delay:
                self.assertEqual(t.script_source(kind)['commit'], SHA)
                self.assertEqual(attempts, [entry, fixed, fixed, fixed])
                self.assertEqual([c.args[0] for c in delay.call_args_list], [1, 2])

    def test_transient_errors_are_retried_and_others_explained(self):
        import socket, ssl, http.client
        U = t.urllib.error.URLError
        cases = [(self.http_error(502), 5, 'HTTP 502'), (self.http_error(521), 5, 'HTTP 521'),
                 (self.http_error(403, Retry_After='2'), 5, 'HTTP 403'),
                 (self.http_error(503, Retry_After='600'), 1, 'HTTP 503'),
                 (self.http_error(403, X_RateLimit_Remaining='0'), 1, '限额已用完.*60 分钟'), (self.http_error(404), 1, 'HTTP 404'),
                 (U(socket.gaierror(socket.EAI_AGAIN, 'x')), 5, '域名解析'), (U(socket.gaierror(socket.EAI_NONAME, 'x')), 1, '域名解析'),
                 (U(ssl.SSLEOFError()), 5, '连接中断'), (U(ssl.SSLCertVerificationError()), 1, '证书'),
                 (http.client.RemoteDisconnected(), 5, '连接中断'), (TimeoutError(), 5, '连接中断')]
        for error, count, text in cases:
            opener = unittest.mock.Mock(); opener.open.side_effect = error
            with self.subTest(error=repr(error)), patch.object(t.urllib.request, 'build_opener', return_value=opener), patch.object(t.time, 'sleep'):
                with self.assertRaisesRegex(t.SourceError, text):
                    t.fetch('https://api.github.com/secret-path')
                self.assertEqual(opener.open.call_count, count)
        with patch.object(t, '_fetch_once', side_effect=t.CloudflareChallengeError('cf')) as once:
            with self.assertRaises(t.CloudflareChallengeError):
                t.fetch('https://api.github.com/x')
            once.assert_called_once()

    def test_each_task_rechecks_latest_cache_only_saves_bytes_and_failure_never_reuses(self):
        h=OfficialHTTP()
        with patch.object(t,'fetch',side_effect=h.fetch):
            a,m=t.stream_source('amd64');b,n=t.stream_source('amd64')
            self.assertEqual(a,b);self.assertFalse(m['binary']['download_cache']);self.assertTrue(n['binary']['download_cache'])
            self.assertEqual(h.calls.count('https://api.github.com/repos/shui1iao/service-unlock/releases/latest'),2)
            self.assertEqual(sum(x==h.url('service-unlock_linux_amd64') for x in h.calls),1)
            self.assertEqual(m['commit'],SHA);self.assertIn('/v0.5.8/',m['source_offer'])
            h.fail_latest=True
            with self.assertRaises(t.SourceError):t.stream_source('amd64')
    def test_missing_source_wrong_asset_url_bad_digest_and_sums_fail_closed(self):
        for mode in ('missing','url','digest','sums','future'):
            h=OfficialHTTP()
            if mode=='missing':h.release['assets']=[a for a in h.release['assets'] if 'source.zip' not in a['name']]
            elif mode=='url':h.release['assets'][0]['browser_download_url']='https://evil.invalid/binary'
            elif mode=='digest':h.release['assets'][0]['digest']='sha256:'+'f'*64
            elif mode=='future':h.release['tag_name']='v0.5.9'
            else:
                h.payloads['SHA256SUMS']=b'0'*64+b'  service-unlock_linux_amd64\n'
                a=next(a for a in h.release['assets'] if a['name']=='SHA256SUMS');a.update(size=len(h.payloads['SHA256SUMS']),digest='sha256:'+digest(h.payloads['SHA256SUMS']))
            with self.subTest(mode=mode),patch.object(t,'fetch',side_effect=h.fetch):
                with self.assertRaises(t.SourceError):t.stream_source('amd64')
    def test_cache_tamper_and_symlink_are_not_fallbacks(self):
        h=OfficialHTTP()
        with patch.object(t,'fetch',side_effect=h.fetch):
            _,m=t.stream_source('amd64');p=Path(m['binary']['path']);p.write_bytes(b'broken')
            with self.assertRaises(t.SourceError):t.stream_source('amd64')
            p.unlink();p.symlink_to(Path(self.temp.name)/'absent')
            with self.assertRaises(t.SourceError):t.stream_source('amd64')
    def test_api_rejects_duplicate_keys_nonfinite_and_private_redirect(self):
        for raw in (b'{"sha":1,"sha":2}',b'{"sha":NaN}'):
            with patch.object(t,'fetch',return_value=(raw,'https://api.github.com')):
                with self.assertRaises(t.SourceError):t.api('repo/commits/main')
        for url in ('http://github.com/a','https://github.com@evil.invalid/a','https://token@github.com/a','https://github.com:444/a'):
            with self.assertRaises(t.SourceError):t._url(url,t.OFFICIAL_HOSTS)
    def test_tcp_wrapper_core_use_same_commit_and_incompatible_stops(self):
        calls=[]
        def fetch(url,*a,**kw):
            calls.append(url)
            return ((b'#!/bin/sh\n--no-rootfs runTcpQuality-core.sh TCPQUALITY_RAW_BASE' if url.endswith('/runTcpQuality.sh') else b'#!/bin/sh\nTCPQUALITY'),url)
        release={'repository':'ibsgss/TcpQuality','version':'v-test','commit':SHA,'assets':[]}
        with patch.object(t,'latest_release',return_value=release),patch.object(t,'fetch',side_effect=fetch):m=t.tcp_source()
        self.assertEqual(len(calls),2);self.assertTrue(all('/'+SHA+'/' in u for u in calls))
        self.assertEqual(m['raw_base'],'https://raw.githubusercontent.com/ibsgss/TcpQuality/'+SHA)
        with patch.object(t,'latest_release',return_value=release),patch.object(t,'fetch',return_value=(b'not a shell script','https://raw.githubusercontent.com')):
            with self.assertRaises(t.SourceError):t.tcp_source()
    def test_script_current_entry_must_equal_same_commit_and_correct_repository(self):
        body=b'#!/bin/sh\nReport.Check.Place\n';entry,repo,file=t.ENTRIES['ipq'];fixed=f'https://raw.githubusercontent.com/{repo}/{SHA}/{file}'
        def fetch(url,**kw):return (body,'https://raw.githubusercontent.com/'+repo+'/main/'+file) if url==entry else (body,fixed)
        with patch.object(t,'commit_for',return_value=SHA),patch.object(t,'fetch',side_effect=fetch):m=t.script_source('ipq')
        self.assertEqual(m['url'],fixed);self.assertEqual(m['repository'],'xykt/IPQuality')
        for bad in ('repo','changed'):
            def broken(url,**kw):
                if url==entry:return body,'https://raw.githubusercontent.com/'+('evil/repo' if bad=='repo' else repo)+'/main/'+file
                return b'#!/bin/sh\nchanged',fixed
            with self.subTest(bad=bad),patch.object(t,'commit_for',return_value=SHA),patch.object(t,'fetch',side_effect=broken):
                with self.assertRaises(t.SourceError):t.script_source('ipq')
    def test_gb5_official_failure_or_only_gb6_never_probes_guessed_packages(self):
        with patch.object(t,'fetch',side_effect=t.SourceError('offline')) as fetch:
            with self.assertRaises(t.SourceError):t.gb5_source()
            self.assertEqual(fetch.call_count,1)
        with patch.object(t,'fetch',return_value=(b'Geekbench 6 https://cdn.geekbench.com/Geekbench-6.6.6-Linux.tar.gz','https://www.geekbench.com/download/legacy/')) as fetch:
            with self.assertRaises(t.SourceError):t.gb5_source()
            self.assertEqual(fetch.call_count,1)
    def test_gb5_cloudflare_challenge_uses_official_cdn_551_with_live_sha256(self):
        archive=b'fake-gb5-tarball'
        cdn_url='https://cdn.geekbench.com/Geekbench-5.5.1-Linux.tar.gz'
        with patch.object(t,'fetch',side_effect=t.CloudflareChallengeError('cf challenge')) as listing, \
             patch.object(t.urllib.request,'build_opener') as opener:
            response=opener.return_value.open.return_value.__enter__.return_value
            response.geturl.return_value=cdn_url
            response.headers={'Content-Length':str(len(archive))}
            response.read.side_effect=[archive[:4],archive[4:],b'']
            meta=t.gb5_source()
        self.assertEqual(listing.call_count,1)
        self.assertEqual(opener.return_value.open.call_args.args[0].full_url,cdn_url)
        self.assertEqual(response.read.call_count,3)
        self.assertTrue(all(0 < call.args[0] <= 65536 for call in response.read.call_args_list))
        self.assertEqual(meta['version'],'5.5.1')
        self.assertEqual(meta['url'],cdn_url)
        self.assertEqual(meta['sha256'],digest(archive))
        self.assertIsNone(meta['listing_sha256'])
    def test_gb5_streaming_refuses_empty_oversized_truncated_or_redirected_archive(self):
        cdn='https://cdn.geekbench.com/Geekbench-5.5.1-Linux.tar.gz'
        for final,chunks,headers in ((cdn,[b''],{}),(cdn,[b'ab',b'cd',b''],{}),
                                     (cdn,[b'a',b''],{'Content-Length':'2'}),
                                     ('https://example.invalid/file',[b'ab',b''],{})):
            with self.subTest(final=final,chunks=chunks),patch.object(t,'_GB5_ARCHIVE_LIMIT',3), \
                 patch.object(t.urllib.request,'build_opener') as opener:
                response=opener.return_value.open.return_value.__enter__.return_value
                response.headers=headers
                response.geturl.return_value=final
                response.read.side_effect=chunks
                with self.assertRaises(t.SourceError):t._gb5_archive_digest(cdn)
    def test_gb5_each_task_checks_listing_and_digest_in_download_slot(self):
        url='https://cdn.geekbench.com/Geekbench-5.6.0-Linux.tar.gz'
        listing=('Geekbench 5 '+url).encode()
        with patch.object(t,'_GB5_DOWNLOADS') as slots,patch.object(t,'fetch',return_value=(listing,'https://www.geekbench.com/download/legacy/')) as lookup, \
             patch.object(t,'_gb5_archive_digest',side_effect=[('a'*64,url),('b'*64,url)]) as read:
            for sha in ('a'*64,'b'*64):
                source=t.gb5_source()
                self.assertEqual(source['sha256'],sha)
                self.assertIn(sha,t.shell_download(source,'archive'))
        self.assertEqual((slots.__enter__.call_count,slots.__exit__.call_count,lookup.call_count,read.call_count),(2,2,2,2))
    def test_nexttrace_asset_is_task_local_and_unknown_arch_stops(self):
        r={'repository':'nxtrace/NTrace-core','version':'v-test','commit':SHA,'assets':[]}
        with patch.object(t,'latest_release',return_value=r),patch.object(t,'release_asset',return_value=(b'bin',{'path':'/task/cache/hash','sha256':'a'*64})) as asset:
            m=t.nexttrace_source('aarch64');self.assertEqual(m['arch'],'arm64');self.assertEqual(asset.call_args.args[1],'nexttrace_linux_arm64')
            with self.assertRaises(t.SourceError):t.nexttrace_source('unsupported')
            self.assertEqual(asset.call_count,1)
    def test_kat_existing_core_does_not_query_or_download_anything(self):
        with patch.object(t, 'fetch', side_effect=AssertionError('No network for existing core')), patch.object(t, 'latest_release', side_effect=AssertionError('No upgrade')):
            meta = t.kat_install_source({'version': '99.12.34', 'sha256': 'a'*64})
        self.assertEqual(meta['repository'], 'shui1iao/Kat-Server')
        self.assertEqual(meta['server']['mode'], 'reuse')
        self.assertNotIn('binary', meta['server'])
        self.assertEqual(meta['version'], '99.12.34')
        for core in ({'version': '0.8.4', 'sha256': ''}, {'version': 'unknown', 'sha256': 'a'*64}):
            with self.assertRaises(t.SourceError): t.kat_install_source(core)

    def test_kat_official_latest_same_release_binary_and_checksum_no_version_gate(self):
        for version in ('0.8.4', '0.9.0', '99.12.34'):
            asset = 'kat-' + version + '-linux-amd64'; binary = b'OFFLINE core'
            h = OfficialHTTP(repo='shui1iao/Kat-Server', tag='v' + version,
                             payloads={asset: binary, asset + '.sha256': (digest(binary) + '  ' + asset + '\n').encode()})
            with self.subTest(version=version), patch.object(t, 'fetch', side_effect=h.fetch):
                meta = t.kat_install_source()
            self.assertEqual(meta['server']['sha256'], digest(binary))
            self.assertEqual(meta['server']['mode'], 'new')
            self.assertEqual(meta['server']['version'], 'v' + version)
            self.assertTrue(meta['server']['checksum']['url'].endswith(asset + '.sha256'))
            self.assertTrue(any(u.endswith('/releases/latest') for u in h.calls))

    def test_kat_checksum_mismatch_and_foreign_source_refuse(self):
        asset = 'kat-0.9.0-linux-amd64'
        h = OfficialHTTP(repo='shui1iao/Kat-Server', tag='v0.9.0',
                         payloads={asset: b'OFFLINE core', asset + '.sha256': ('f'*64 + '  ' + asset).encode()})
        with patch.object(t, 'fetch', side_effect=h.fetch), self.assertRaisesRegex(t.SourceError, 'binary/SHA'):
            t.kat_install_source()
        from test_kat_proxy import new_source
        for field in ('binary', 'checksum'):
            meta = new_source(); meta['server'][field]['url'] = 'https://github.com/other/repo/releases/download/v0.9.0/kat'
            with self.assertRaises(t.SourceError): t.validate_kat_source(meta)
        with self.assertRaises(t.SourceError): t.validate_kat_source({})

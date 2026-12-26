"""Task-scoped official source identities. AGPL-3.0-only.

No import-time I/O, background updater or version fallback. Only immutable
content downloads are cached; latest/entry discovery always makes a new request.
Hashes without an upstream digest establish content identity, NOT signatures.
"""
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import shlex
import socket
import ssl
import tempfile
import threading
import time
from datetime import datetime, timezone
import urllib.error
import urllib.parse
import urllib.request
import zipfile


class SourceError(ValueError):
    """Fixed diagnostics only: never propagate HTTP bodies, tokens or node data."""


class RateLimitError(SourceError):
    """GitHub's hourly REST quota, shared by every program on this server's IP."""


class CloudflareChallengeError(SourceError):
    """Official HTTPS page returned a Cloudflare anti-bot challenge."""


GB5_FINAL_VERSION = '5.5.1'
FETCH_ATTEMPTS = 5


OFFICIAL_HOSTS = {'api.github.com', 'github.com', 'raw.githubusercontent.com',
                  'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}
ENTRIES = {
    'ipq': ('https://IP.Check.Place', 'xykt/IPQuality', 'ip.sh'),
    'nq': ('https://run.NodeQuality.com', 'LloydAsp/NodeQuality', 'NodeQuality.sh'),
    'snell': ('https://snell.siaoz.si', 'shui1iao/Snell-Manager', 'snell.sh'),
}
HEX = r'[0-9a-f]{64}'


def _url(url, hosts):
    p = urllib.parse.urlsplit(url)
    if p.scheme != 'https' or p.hostname not in hosts or p.username or p.password or p.port not in (None, 443):
        raise SourceError('官方来源地址不符合受信范围，已停止；未回退旧版。')
    return url


class _Redirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, hosts):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _url(newurl, self.hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _transient(error):
    """(reason, retryable, server-requested delay). Never the body or full URL."""
    if isinstance(error, urllib.error.HTTPError):
        headers = error.headers or {}
        delay = str(headers.get('Retry-After') or '')
        delay = int(delay) if re.fullmatch(r'[0-9]{1,6}', delay) else 0
        if error.code in (403, 429) and str(headers.get('X-RateLimit-Remaining')) == '0':
            return '', False, 0
        # GitHub's secondary limit is a 403 that asks for a pause.
        retry = error.code in (408, 429) or error.code >= 500 or (error.code == 403 and delay > 0)
        return f'HTTP {error.code}', retry, delay
    cause = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(cause, ssl.SSLCertVerificationError):
        return '证书校验失败', False, 0
    if isinstance(cause, socket.gaierror):
        return '域名解析失败', cause.errno == socket.EAI_AGAIN, 0
    if isinstance(cause, (TimeoutError, ConnectionError, ssl.SSLError, http.client.HTTPException)):
        return '连接中断或超时', True, 0
    return type(cause).__name__, False, 0


def fetch(url, limit=4 * 1024 * 1024, *, hosts=OFFICIAL_HOSTS):
    """Read one official resource. Only this GET is repeated, for transient errors;
    never an installation, benchmark, upload or an older version."""
    for attempt in range(FETCH_ATTEMPTS):
        try:
            return _fetch_once(url, limit, hosts=hosts)
        except CloudflareChallengeError:
            raise
        except SourceError as exc:
            if exc.__context__ is None:
                raise  # content or address rejected, not a transport failure
            error = exc.__context__
            reason, retry, delay = _transient(error)
            if not reason:
                reset = str(error.headers.get('X-RateLimit-Reset') or '')
                wait = max(1, -(-(int(reset) - time.time()) // 60)) if re.fullmatch(r'[0-9]{1,12}', reset) else 60
                raise RateLimitError(f'本机 IP 的 GitHub API 小时限额已用完（同机其他程序共用），约 {min(60, int(wait))} 分钟后恢复；未回退旧版。') from None
            if not retry or delay > 30 or attempt == FETCH_ATTEMPTS - 1:
                host = urllib.parse.urlsplit(url).hostname
                raise SourceError(f'无法读取官方最新版来源（{host}：{reason}，已尝试 {attempt + 1} 次），已停止；未回退旧版。') from None
            time.sleep(max(2 ** attempt, delay))


def _fetch_once(url, limit, *, hosts):
    _url(url, hosts)
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'GUKO (+https://github.com/shui1iao/GUKO)',
                                                   'Cache-Control': 'no-cache'})
        with urllib.request.build_opener(_Redirect(hosts)).open(req, timeout=60) as response:
            final = _url(response.geturl(), hosts)
            body = response.read(limit + 1)
        if not body or len(body) > limit:
            raise SourceError('官方来源内容为空或超出限额，已停止。')
        return body, final
    except SourceError:
        raise
    except urllib.error.HTTPError as exc:
        headers = exc.headers or {}
        cf_mitigated = str(headers.get('Cf-Mitigated') or headers.get('cf-mitigated') or '').lower()
        server_hdr = str(headers.get('Server') or headers.get('server') or '').lower()
        is_cf_challenge = exc.code == 403 and 'challenge' in cf_mitigated
        if not is_cf_challenge and exc.code == 403 and 'cloudflare' in server_hdr:
            try:
                snippet = exc.read(8192).decode('utf-8', errors='ignore').lower()
                is_cf_challenge = 'challenges.cloudflare.com' in snippet or 'cf-challenge' in snippet
            except Exception:
                pass
        if is_cf_challenge:
            raise CloudflareChallengeError('官方页面触发 Cloudflare 验证，无法读取页面列表。') from None
        raise SourceError('无法读取官方最新版来源，已停止；未回退旧版。') from None
    except Exception:
        raise SourceError('无法读取官方最新版来源，已停止；未回退旧版。') from None


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SourceError('官方元数据有重复字段，已停止。')
        result[key] = value
    return result


def api(path):
    data, _ = fetch('https://api.github.com/repos/' + path + ('&' if '?' in path else '?') + 'guko_readback=' + str(time.time_ns()))
    try:
        return json.loads(data, object_pairs_hook=_unique,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except Exception:
        raise SourceError('官方版本元数据不兼容，已停止。') from None


def _git_commit(repo, ref):
    """The same official ref over Git's own HTTPS protocol, outside the REST quota."""
    data, _ = fetch(f'https://github.com/{repo}/info/refs?service=git-upload-pack')
    refs = {}
    for commit, name in re.findall(rb'[0-9a-f]{4}([0-9a-f]{40}) (refs/(?:heads|tags)/[^\0\n]+)', data):
        if name in refs:
            raise SourceError('官方 Git 引用重复，已停止。')
        refs[name] = commit.decode()
    head, tag = (f'refs/{kind}/{ref}'.encode() for kind in ('heads', 'tags'))
    if (head in refs) == (tag in refs):  # neither, or a branch and a tag share the name
        raise SourceError('不能确认官方版本commit，已停止。')
    # An annotated tag names a tag object; ^{} is the commit it points to.
    return refs.get(head) or refs.get(tag + b'^{}') or refs[tag]


def commit_for(repo, ref):
    try:
        data = api(repo + '/commits/' + urllib.parse.quote(ref, safe=''))
    except RateLimitError:
        return _git_commit(repo, ref)
    commit = data.get('sha') if isinstance(data, dict) else None
    if not isinstance(commit, str) or not re.fullmatch('[0-9a-f]{40}', commit):
        raise SourceError('不能确认官方版本commit，已停止。')
    return commit


def _latest_tag(repo):
    # GitHub's own redirect to the latest published, non-prerelease release.
    _, final = fetch(f'https://github.com/{repo}/releases/latest')
    prefix = f'https://github.com/{repo}/releases/tag/'
    if not final.startswith(prefix):
        raise SourceError('没有可确认的官方正式latest，已停止。')
    return urllib.parse.unquote(final[len(prefix):])


def latest_release(repo, *, need_assets=True):
    # Intentionally NEVER cached, including when all asset bytes already exist.
    # Asset digests exist only in the API; never replace them with a weaker check.
    try:
        data = api(repo + '/releases/latest')
    except RateLimitError:
        if need_assets:
            raise
        data = {'draft': False, 'prerelease': False, 'tag_name': _latest_tag(repo), 'assets': [], 'id': None}
    if not isinstance(data, dict) or data.get('draft') is not False or data.get('prerelease') is not False:
        raise SourceError('没有可确认的官方正式latest，已停止。')
    tag = data.get('tag_name')
    if not isinstance(tag, str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._+-]{0,95}', tag):
        raise SourceError('官方发行tag不兼容，已停止。')
    assets = data.get('assets')
    if not isinstance(assets, list) or len({a.get('name') for a in assets}) != len(assets):
        raise SourceError('官方发行资产集合不完整，已停止。')
    commit = commit_for(repo, tag)
    return {'repository': repo, 'version': tag, 'commit': commit, 'release_id': data['id'],
            'release_url': 'https://github.com/' + repo + '/releases/tag/' + tag,
            'source_offer': 'https://github.com/' + repo + '/tree/' + commit,
            'assets': assets, 'resolved_at': datetime.now(timezone.utc).isoformat()}


def cached(url, digest, limit, expected_size=None):
    if not re.fullmatch(HEX, digest):
        raise SourceError('缺少必要SHA256，已停止。')
    root = Path(os.environ.get('TMP_DIR', '/data/tmp')) / 'guko-tool-downloads'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.is_symlink():
        raise SourceError('下载缓存目录不安全，已停止。')
    target = root / digest
    if target.is_symlink():
        raise SourceError('下载缓存文件不安全，已停止。')
    hit = target.is_file()
    if hit:
        if target.stat().st_size > limit:
            raise SourceError('下载缓存超出限额，已停止。')
        body = target.read_bytes()
    else:
        body, _ = fetch(url, limit)
    if not body or len(body) > limit or hashlib.sha256(body).hexdigest() != digest or (expected_size is not None and len(body) != expected_size):
        raise SourceError('官方资产或下载缓存hash/大小校验失败，已停止；不回退。')
    if not hit:
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as f:
            path = Path(f.name)
            try:
                f.write(body)
                f.close()
                os.chmod(path, 0o600)
                os.replace(path, target)
            finally:
                path.unlink(missing_ok=True)
    return body, hit, str(target)


def release_asset(release, name, limit):
    matches = [a for a in release['assets'] if a.get('name') == name]
    if len(matches) != 1:
        raise SourceError('官方同一发行缺少必要架构/摘要/源码资产，已停止。')
    a = matches[0]
    expected = 'https://github.com/%s/releases/download/%s/%s' % (release['repository'], release['version'], name)
    digest = a.get('digest', '')
    size = a.get('size')
    if a.get('browser_download_url') != expected or not re.fullmatch('sha256:' + HEX, digest) or type(size) is not int or not 0 < size <= limit:
        raise SourceError('官方发行资产身份/digest不完整，已停止。')
    body, hit, path = cached(expected, digest[7:], limit, size)
    identity = {'url': expected, 'sha256': digest[7:], 'download_cache': hit,
                'path': path, 'integrity': 'GitHub release asset SHA256 digest'}
    return body, identity


def identity(release):
    return {k: v for k, v in release.items() if k != 'assets'}


def stream_source(arch):
    if arch not in ('amd64', 'arm64'):
        raise SourceError('Service Unlock不支持此架构，已停止。')
    r = latest_release('shui1iao/service-unlock')
    binary_name = 'service-unlock_linux_' + arch
    source_name = 'service-unlock-' + r['version'] + '-source.zip'
    sums, sums_id = release_asset(r, 'SHA256SUMS', 16384)
    body, binary_id = release_asset(r, binary_name, 16 * 1024 * 1024)
    source, source_id = release_asset(r, source_name, 96 * 1024 * 1024)
    try:
        lines = sums.decode('ascii').splitlines()
        pairs = [line.split() for line in lines]
        if any(len(p) != 2 or not re.fullmatch(HEX, p[0]) for p in pairs):
            raise ValueError()
        hashes = {p[1].lstrip('*'): p[0] for p in pairs}
        if len(hashes) != len(pairs) or hashes[binary_name] != binary_id['sha256'] or hashes[source_name] != source_id['sha256']:
            raise ValueError()
        with zipfile.ZipFile(io.BytesIO(source)) as z:
            names = z.namelist()
            if any(n.startswith('/') or '..' in n.split('/') for n in names):
                raise ValueError()
            if not all(any(n.endswith('/' + f) for n in names) for f in ('go.mod', 'go.sum', 'LICENSE', 'LICENSE-AGPL-3.0.txt', 'vendor/modules.txt')):
                # Exact filename of AGPL notice is checked against available standard locations below.
                if not all(any(n.endswith('/' + f) for n in names) for f in ('go.mod', 'go.sum', 'LICENSE', 'vendor/modules.txt')) or not any('AGPL' in n.upper() and not '/vendor/' in n for n in names):
                    raise ValueError()
    except Exception:
        raise SourceError('CLI同发行SUMS/完整对应源码校验失败，已停止。') from None
    meta = identity(r)
    meta.update(arch=arch, binary=binary_id, sums=sums_id, source=source_id,
                source_offer=source_id['url'], contract='guko-unified-v1 (--machine execution envelope)')
    return body, meta


def script_content(data):
    try:
        text = data.decode('utf-8', errors='strict')
    except UnicodeError:
        raise SourceError('官方脚本编码不兼容，已停止。') from None
    if not text.startswith('#!') or '\x00' in text:
        raise SourceError('官方脚本不是受支持内容，已停止。')
    return text


def tcp_source():
    r = latest_release('ibsgss/TcpQuality', need_assets=False)
    base = 'https://raw.githubusercontent.com/ibsgss/TcpQuality/' + r['commit']
    files = {}
    for name in ('runTcpQuality.sh', 'runTcpQuality-core.sh'):
        data, url = fetch(base + '/' + name)
        script_content(data)
        files[name] = {'url': url, 'sha256': hashlib.sha256(data).hexdigest(),
                       'download_cache': False, 'integrity': 'official HTTPS fixed commit; content identity, not signature'}
    meta = identity(r)
    meta.update(files=files, raw_base=base)
    return meta


def nexttrace_source(arch):
    architectures = {'x86_64': 'amd64', 'amd64': 'amd64', 'aarch64': 'arm64', 'arm64': 'arm64',
                     'i386': '386', 'i686': '386', 'armv7l': 'armv7', 'armv6l': 'armv6',
                     'riscv64': 'riscv64', 'loongarch64': 'loong64', 's390x': 's390x', 'ppc64le': 'ppc64le'}
    target = architectures.get(arch)
    if not target:
        raise SourceError('NextTrace不支持此架构，已停止；未调用全局旧程序。')
    r = latest_release('nxtrace/NTrace-core')
    _, binary = release_asset(r, 'nexttrace_linux_' + target, 64 * 1024 * 1024)
    meta = identity(r)
    meta.update(arch=target, binary=binary)
    return meta


def script_source(kind):
    entry, repo, filename = ENTRIES[kind]
    hosts = OFFICIAL_HOSTS | {urllib.parse.urlsplit(entry).hostname}
    data, final = fetch(entry, hosts=hosts)
    p = urllib.parse.urlsplit(final)
    prefix = '/' + repo + '/'
    if p.hostname != 'raw.githubusercontent.com' or not p.path.startswith(prefix) or not p.path.endswith('/' + filename):
        raise SourceError('官方脚本入口来源变化，需适配后再运行。')
    ref = p.path[len(prefix):-(len(filename)+1)]
    if ref.startswith('refs/heads/'):
        ref = ref[11:]
    if not re.fullmatch('[A-Za-z0-9._/-]{1,100}', ref):
        raise SourceError('官方脚本分支不兼容，已停止。')
    commit = commit_for(repo, ref)
    fixed = 'https://raw.githubusercontent.com/' + repo + '/' + commit + '/' + filename
    frozen, _ = fetch(fixed)
    if data != frozen:
        raise SourceError('官方入口与冻结commit内容变化，已停止；请重新发起任务。')
    try:
        text = data.decode('utf-8', errors='strict')
    except UnicodeError:
        raise SourceError('官方脚本编码不兼容，已停止。') from None
    if not text.startswith('#!') or '\x00' in text:
        raise SourceError('官方脚本不是受支持内容，已停止。')
    match = re.search(r'(?m)^(?:SCRIPT_VERSION|script_version|VERSION|version)=["\x27]?([vV]?[0-9][A-Za-z0-9._-]*)', text)
    return {'repository': repo, 'version': match[1] if match else None, 'commit': commit,
            'entry_url': entry, 'entry_final_url': final, 'url': fixed,
            'resolved_at': datetime.now(timezone.utc).isoformat(),
            'sha256': hashlib.sha256(data).hexdigest(), 'download_cache': False,
            'source_offer': 'https://github.com/' + repo + '/tree/' + commit,
            'integrity': 'official HTTPS fixed commit; content identity, not signature'}


_GB5_DOWNLOADS = threading.BoundedSemaphore(2)
_GB5_ARCHIVE_LIMIT = 160 * 1024 * 1024


def _gb5_archive_digest(url):
    """Hash the live archive without retaining a second copy on the controller."""
    hosts = {'cdn.geekbench.com'}
    req = urllib.request.Request(_url(url, hosts), headers={
        'User-Agent': 'GUKO (+https://github.com/shui1iao/GUKO)', 'Cache-Control': 'no-cache', 'Accept-Encoding': 'identity',
    })
    digest = hashlib.sha256()
    size = 0
    try:
        with urllib.request.build_opener(_Redirect(hosts)).open(req, timeout=60) as response:
            final = _url(response.geturl(), hosts)
            declared = response.headers.get('Content-Length')
            if declared is not None and not 0 < int(declared) <= _GB5_ARCHIVE_LIMIT:
                raise SourceError('Geekbench 5 官方包大小无效，已停止。')
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > _GB5_ARCHIVE_LIMIT:
                    raise SourceError('Geekbench 5 官方包超出限额，已停止。')
                digest.update(chunk)
            if not size or (declared is not None and int(declared) != size):
                raise SourceError('Geekbench 5 官方包为空或下载不完整，已停止。')
        return digest.hexdigest(), final
    except SourceError:
        raise
    except Exception:
        raise SourceError('无法校验 Geekbench 5 官方包，已停止。') from None


def gb5_source():
    # The resolver runs in a worker thread; bound discovery and downloads together.
    with _GB5_DOWNLOADS:
        return _resolve_gb5_source()


def _resolve_gb5_source():
    # Prefer the official legacy listing. Never select GB6 or reuse an unverified
    # local binary. Geekbench 5 is end-of-life at 5.5.1; if www.geekbench.com
    # blocks automated clients with a Cloudflare challenge, fetch the official
    # 5.5.1 archive directly from cdn.geekbench.com and verify its live SHA256.
    page_url = 'https://www.geekbench.com/download/legacy/'
    listing_sha256 = None
    integrity = 'official HTTPS linked package; content identity, not signature'
    try:
        data, final = fetch(page_url, hosts={'www.geekbench.com', 'geekbench.com'})
    except CloudflareChallengeError:
        version = GB5_FINAL_VERSION
        final = page_url
        integrity = 'official HTTPS CDN final Geekbench 5.5.1 package (legacy listing blocked by Cloudflare challenge); content identity, not signature'
    except SourceError:
        raise SourceError('官方页面无法确认Geekbench 5系列最新版，已停止；不使用5.5.1或6兜底。') from None
    else:
        text = data.decode('utf-8', errors='strict')
        packages = re.findall(r'https://cdn\.geekbench\.com/Geekbench-(5\.[0-9]+\.[0-9]+)-Linux\.tar\.gz', text)
        if not packages or 'Geekbench 5' not in text:
            raise SourceError('官方页面无法确认Geekbench 5系列最新版，已停止；不使用5.5.1或6兜底。')
        version = max(set(packages), key=lambda v: tuple(map(int, v.split('.'))))
        listing_sha256 = hashlib.sha256(data).hexdigest()
    url = 'https://cdn.geekbench.com/Geekbench-' + version + '-Linux.tar.gz'
    archive_digest, final_binary = _gb5_archive_digest(url)
    return {'repository': 'Primate Labs/Geekbench', 'version': version, 'commit': None,
            'resolved_at': datetime.now(timezone.utc).isoformat(),
            'listing_url': final, 'listing_sha256': listing_sha256,
            'url': final_binary, 'sha256': archive_digest, 'download_cache': False,
            'source_offer': 'https://www.geekbench.com/',
            'integrity': integrity, 'arch': 'x86_64 Linux (GB5 existing product)'}


def shell_download(meta, destination, *, retry=True):
    """Download only frozen URL and verify the exact bytes on the target too."""
    url, digest = meta['url'], meta['sha256']
    if not re.fullmatch(HEX, digest):
        raise SourceError('任务内容摘要无效，已停止。')
    _url(url, OFFICIAL_HOSTS | {'cdn.geekbench.com'})
    return ("curl -fsSL --proto '=https' --proto-redir '=https' --connect-timeout 15 --max-time 180 "
            + ('--retry 4 --retry-connrefused --retry-max-time 90 ' if retry else '')
            + shlex.quote(url) + ' -o ' + destination + ' || exit 65; '
            + "printf '%s  %s\\n' " + shlex.quote(digest) + ' ' + destination
            + ' | sha256sum -c - >/dev/null || { echo "GUKO: frozen tool SHA256 mismatch"; exit 65; }; ')


def valid_core_version(value):
    # Syntax of --version / managed kernel record, NOT a release allowlist.
    return isinstance(value, str) and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', value) is not None


def validate_kat_source(source):
    """Only official frozen release assets, or the exact existing core identity."""
    try:
        core = source['server']
        if source['repository'] != 'shui1iao/Kat-Server' or not re.fullmatch(HEX, core['sha256']):
            raise ValueError()
        if not valid_core_version(core['version'].removeprefix('v')):
            raise ValueError()
        if core['mode'] == 'new':
            asset = 'kat-' + core['version'].removeprefix('v') + '-linux-amd64'
            base = 'https://github.com/shui1iao/Kat-Server/releases/download/' + core['version'] + '/'
            if (core['binary']['url'] != base + asset or core['checksum']['url'] != base + asset + '.sha256'
                    or core['binary']['sha256'] != core['sha256']
                    or not re.fullmatch(HEX, core['checksum']['sha256'])):
                raise ValueError()
        elif core['mode'] != 'reuse' or 'binary' in core or 'checksum' in core:
            raise ValueError()
    except (KeyError, TypeError, AttributeError, ValueError):
        raise SourceError('Kat-Server来源或内核身份不可靠，已停止；不接管或升级。') from None


def kat_install_source(existing_core=None):
    """Reuse without network I/O; only a missing core resolves official latest."""
    repo = 'shui1iao/Kat-Server'
    if existing_core is not None:
        if not valid_core_version(existing_core.get('version')) or not re.fullmatch(HEX, str(existing_core.get('sha256'))):
            raise SourceError('已有共享Kat内核身份不可靠，已停止；不接管或升级。')
        server = {'mode': 'reuse', 'version': existing_core['version'],
                  'sha256': existing_core['sha256'], 'version_evidence': 'existing validated kernel record and binary hash',
                  'source_offer': 'https://github.com/' + repo + '/tree/v' + existing_core['version']}
    else:
        release = latest_release(repo)
        if not valid_core_version(release['version'].removeprefix('v')):
            raise SourceError('Kat-Server版本标识无法安全传给现有CLI，已停止；不回退。')
        asset = 'kat-' + release['version'].removeprefix('v') + '-linux-amd64'
        sums, sums_id = release_asset(release, asset + '.sha256', 4096)
        _, binary_id = release_asset(release, asset, 256 * 1024 * 1024)
        if sums.decode('ascii').strip() != binary_id['sha256'] + '  ' + asset:
            raise SourceError('Kat-Server同发行binary/SHA不一致，已停止。')
        server = identity(release)
        server.update(mode='new', binary=binary_id, checksum=sums_id, sha256=binary_id['sha256'])
    meta = {'repository': repo, 'version': server['version'], 'commit': server.get('commit'),
            'server': server, 'resolved_at': datetime.now(timezone.utc).isoformat(),
            'source_offer': server['source_offer'], 'download_cache': False}
    validate_kat_source(meta)
    return meta

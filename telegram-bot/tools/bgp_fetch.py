#!/usr/bin/env python3
import argparse, gzip, ipaddress, json, re, shlex, subprocess, sys, tempfile, time, socket, zlib, signal
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from html.parser import HTMLParser
from http.client import HTTPException
from xml.etree import ElementTree

if __name__ == '__main__':
    # /app/tools/ in the image; telegram-bot/tools/ in a source checkout.
    parent = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(parent.parent if parent.name == 'telegram-bot' else parent))
from guko_chart_target import resolve_chart_target

# Bot allows 120s. Leave room for startup, cleanup and error delivery.
TOOL_BUDGET = 100.0
RENDER_RESERVE = 15.0


class BudgetExpired(BaseException):
    """The CLI wall clock must also interrupt converters' fallback handlers."""


def expire_budget(*_args):
    raise BudgetExpired()


OUTDIR = Path('/data/media/bgp')
MAX_SVG_BYTES = 5 * 1024 * 1024
HEADERS = {
    'User-Agent': 'IP-Tools-Telegram-Bot/0.1.8 (+https://github.com/shui1iao/IP-Tools-Telegram-Bot)',
    'Accept': 'image/svg+xml,text/html;q=0.8,*/*;q=0.5',
    'Accept-Encoding': 'gzip, deflate',
    'Referer': 'https://bgp.tools/',
}

class TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts=[]
    def handle_data(self, data):
        if data and data.strip(): self.parts.append(data.strip())
    def text(self): return '\n'.join(self.parts)

def resolve_target(s):
    try:
        return resolve_chart_target(s)
    except (ValueError, socket.gaierror) as exc:
        raise SystemExit(f'ERROR: {exc}') from exc


def fallback_prefixes(ip):
    return [ipaddress.IPv4Network(f'{ip}/{bits}', strict=False) for bits in (24, 23)]


def prefixes(ip, timeout=20):
    # Prefer real visible prefixes from bgp.tools, sorted by visibility.
    real = search_prefixes(ip, timeout=timeout)
    return [net for net, _, _ in real] or fallback_prefixes(ip)


def search_prefixes(ip, timeout=20):
    url=f'https://bgp.tools/search?q={ip}'
    html,_=fetch(url, timeout=timeout)
    rows=[]
    text=html.decode('utf-8','ignore')
    visibility_rank={'high': 3, 'medium': 2, 'low': 1}
    seen=set()
    for rm in re.finditer(r'<tr\b[^>]*>(.*?)</tr>', text, re.I | re.S):
        row=rm.group(1)
        pm=re.search(r'/prefix/(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})', row)
        if not pm:
            continue
        try:
            net=ipaddress.IPv4Network(pm.group(1), strict=False)
        except Exception:
            continue
        if ip not in net or net in seen:
            continue
        seen.add(net)
        am=re.search(r'/as/(\d+)', row, re.I)
        asn=f'AS{am.group(1)}' if am else ''
        cells=re.findall(r'<td\b[^>]*>(.*?)</td>', row, re.I | re.S)
        cell_text=[re.sub(r'<[^>]+>', ' ', c).strip() for c in cells]
        visibility=''
        for c in reversed(cell_text):
            lc=re.sub(r'\s+', ' ', c).strip().lower()
            if lc in visibility_rank:
                visibility=lc
                break
        rows.append((net, visibility, asn, visibility_rank.get(visibility, 0), len(rows)))
    # bgp.tools search may show route objects (e.g. RADB) without /prefix links or
    # visibility cells. Include those containing prefixes so /21-/16 announcements
    # are not missed when the visibility table is absent/noisy.
    for m in re.finditer(r'\b(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})\b', text):
        try:
            net=ipaddress.IPv4Network(m.group(1), strict=False)
        except Exception:
            continue
        if ip not in net or net in seen:
            continue
        seen.add(net)
        # Unknown visibility ranks below explicit High/Medium/Low rows, but above blind fallback.
        rows.append((net, 'unknown', '', 0, len(rows)))
    rows.sort(key=lambda x: (x[3], x[0].prefixlen, -x[4]), reverse=True)
    return [(net, visibility, asn) for net, visibility, asn, _rank, _idx in rows]


def _inflate_limited(data, wbits):
    decompressor = zlib.decompressobj(wbits)
    output = bytearray()
    pending = data
    while pending:
        remaining = MAX_SVG_BYTES + 1 - len(output)
        if remaining <= 0:
            raise ValueError('decompressed response exceeds SVG size limit')
        output.extend(decompressor.decompress(pending, remaining))
        if len(output) > MAX_SVG_BYTES:
            raise ValueError('decompressed response exceeds SVG size limit')
        pending = decompressor.unconsumed_tail
    remaining = MAX_SVG_BYTES + 1 - len(output)
    output.extend(decompressor.flush(remaining))
    if len(output) > MAX_SVG_BYTES:
        raise ValueError('decompressed response exceeds SVG size limit')
    if not decompressor.eof or decompressor.unused_data:
        raise zlib.error('incomplete or concatenated compressed response')
    return bytes(output)


def decompress_limited(data, encoding):
    if encoding == 'gzip':
        return _inflate_limited(data, zlib.MAX_WBITS | 16)
    if encoding == 'deflate':
        try:
            return _inflate_limited(data, zlib.MAX_WBITS)
        except zlib.error:
            return _inflate_limited(data, -zlib.MAX_WBITS)
    return data


def fetch(url, timeout=20):
    req=Request(url, headers=HEADERS)
    with urlopen(req, timeout=timeout) as r:
        try:
            data = r.read(MAX_SVG_BYTES + 1)
        except HTTPException as exc:  # e.g. a truncated chunked body; not an OSError
            raise URLError(f'incomplete response: {type(exc).__name__}') from exc
        if len(data) > MAX_SVG_BYTES:
            raise URLError('response exceeds SVG size limit')
        enc = (r.headers.get('content-encoding') or '').lower()
        try:
            data = decompress_limited(data, enc)
        except (ValueError, zlib.error) as exc:
            raise URLError(str(exc)) from exc
        return data, r.headers.get('content-type','')

def placeholder(svg: bytes):
    txt = svg[:20000].decode('utf-8', 'ignore')
    return 'Not_Visible' in txt and 'in_DFZ' in txt


def is_svg_document(data: bytes):
    try:
        root = ElementTree.fromstring(data)
    except (ElementTree.ParseError, ValueError):
        return False
    return root.tag in ('svg', '{http://www.w3.org/2000/svg}svg')


def valid_ssh_host(host):
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return bool(
            len(host) <= 253
            and re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?', host)
            and '..' not in host
        )


def fetch_via_managed_server(url, relay_config, timeout=40):
    try:
        raw = json.loads(Path(relay_config).read_text())
        user = str(raw.get('user') or '')
        host = str(raw.get('host') or '')
        key = Path(str(raw.get('key') or ''))
        known_hosts = Path(str(raw.get('known_hosts') or ''))
        port = int(raw.get('port'))
    except (OSError, TypeError, ValueError):
        return None
    if (
        not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]*', user)
        or not valid_ssh_host(host)
        or not key.is_file()
        or not known_hosts.is_file()
        or not 1 <= port <= 65535
    ):
        return None
    remote = (
        f'curl -fsSL --max-time {min(timeout, 25):.3f} --max-filesize {MAX_SVG_BYTES} '
        '-A "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122 Safari/537.36" '
        '-H "Referer: https://bgp.tools/" '
        '-H "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8" '
        + shlex.quote(url)
    )
    try:
        with tempfile.TemporaryFile() as output:
            result = subprocess.run(
                [
                    'ssh', '-i', str(key),
                    '-o', 'BatchMode=yes',
                    '-o', 'IdentitiesOnly=yes',
                    '-o', 'PasswordAuthentication=no',
                    '-o', 'StrictHostKeyChecking=accept-new',
                    '-o', f'UserKnownHostsFile={known_hosts}',
                    '-o', f'ConnectTimeout={max(1, min(12, int(timeout)))}',
                    '-p', str(port), f'{user}@{host}', remote,
                ],
                stdout=output,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=timeout,
            )
            output.seek(0, 2)
            if output.tell() > MAX_SVG_BYTES:
                return None
            output.seek(0)
            data = output.read(MAX_SVG_BYTES + 1)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError('BGP relay timed out') from exc
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode == 28:  # remote curl timeout
        raise TimeoutError('BGP relay timed out')
    if (
        result.returncode
        or len(data) > MAX_SVG_BYTES
        or not is_svg_document(data)
    ):
        return None
    return data, 'image/svg+xml'

TELEGRAM_SAFE_DIM_SUM = 9600
TELEGRAM_MAX_ASPECT_RATIO = 20.0


def _parse_svg_length(value):
    if not value:
        return None
    m = re.match(r'^\s*([0-9]+(?:\.[0-9]+)?)', str(value))
    if not m:
        return None
    val = float(m.group(1))
    return val if val > 0 else None


def svg_target_width(svg_path: Path, default_width: int = 2400, max_dim_sum: int = TELEGRAM_SAFE_DIM_SUM) -> int:
    try:
        root = ElementTree.fromstring(svg_path.read_bytes())
        w = h = None
        vb = root.attrib.get('viewBox')
        if vb:
            parts = [float(x) for x in re.split(r'[\s,]+', vb.strip()) if x]
            if len(parts) == 4 and parts[2] > 0 and parts[3] > 0:
                w, h = parts[2], parts[3]
        if not (w and h):
            w = _parse_svg_length(root.attrib.get('width'))
            h = _parse_svg_length(root.attrib.get('height'))
        if w and h:
            ratio = h / w
            if default_width * (1.0 + ratio) > max_dim_sum:
                return max(200, int(max_dim_sum / (1.0 + ratio)))
    except Exception:
        pass
    return default_width


def clamp_png_dimensions(png_path: Path, max_dim_sum: int = TELEGRAM_SAFE_DIM_SUM):
    try:
        from PIL import Image
    except Exception:
        return
    try:
        with Image.open(png_path) as im:
            w, h = im.size
            if w <= 0 or h <= 0 or (w + h) <= max_dim_sum:
                return
            if max(w, h) / max(1, min(w, h)) > TELEGRAM_MAX_ASPECT_RATIO:
                return
            scale = max_dim_sum / float(w + h)
            new_w = max(1, int(w * scale))
            new_h = max(1, int(h * scale))
            resample = getattr(Image, 'Resampling', Image).LANCZOS
            resized = im.resize((new_w, new_h), resample)
            tmp_path = png_path.with_suffix('.tmp.png')
            resized.save(tmp_path, format='PNG', optimize=True)
            tmp_path.replace(png_path)
    except Exception:
        pass


def svg_to_png(svg_path: Path, png_path: Path):
    # Try every available renderer. A single sharp/cairosvg failure must not
    # prevent the bundled librsvg fallback from producing the BGP image.
    import subprocess, shutil

    errors = []
    target_width = svg_target_width(svg_path)

    def valid_output():
        return png_path.is_file() and png_path.stat().st_size > 0

    def reset_output():
        try:
            png_path.unlink()
        except FileNotFoundError:
            pass

    try:
        import cairosvg
        reset_output()
        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), output_width=target_width)
        if valid_output():
            clamp_png_dimensions(png_path)
            return
        raise RuntimeError('converter produced an empty PNG')
    except Exception as e:
        errors.append(f'cairosvg: {e}')
        reset_output()

    node_converter = Path(__file__).with_name('svg_to_png.js')
    if node_converter.exists() and shutil.which('node'):
        try:
            subprocess.check_call(['node', str(node_converter), str(svg_path), str(png_path)])
            if valid_output():
                clamp_png_dimensions(png_path)
                return
            raise RuntimeError('converter produced an empty PNG')
        except Exception as e:
            errors.append(f'sharp: {e}')
            reset_output()

    if shutil.which('rsvg-convert'):
        try:
            subprocess.check_call(['rsvg-convert', '-w', str(target_width), '-f', 'png',
                                   '-o', str(png_path), str(svg_path)])
            if valid_output():
                clamp_png_dimensions(png_path)
                return
            raise RuntimeError('converter produced an empty PNG')
        except Exception as e:
            errors.append(f'librsvg: {e}')
            reset_output()

    if shutil.which('magick'):
        try:
            subprocess.check_call(['magick', '-density', '300', str(svg_path),
                                   '-resize', f'{target_width}x>', str(png_path)])
            if valid_output():
                clamp_png_dimensions(png_path)
                return
            raise RuntimeError('converter produced an empty PNG')
        except Exception as e:
            errors.append(f'imagemagick: {e}')
            reset_output()

    detail = '; '.join(errors) if errors else 'no converter executable found'
    raise RuntimeError(f'failed to convert SVG to PNG: {detail}')

def service_failure(timed_out):
    if timed_out:
        print('TIMEOUT\nREASON=bgp.tools request or task deadline exceeded')
        return 4
    print('UNAVAILABLE\nREASON=bgp.tools service unavailable or invalid response')
    return 5


def timed_out(exc):
    return isinstance(getattr(exc, 'reason', exc), TimeoutError)


def fetch_bgp(ip, domain=None, outdir=OUTDIR, relay_config=None, *, deadline=None):
    if deadline is None:
        deadline = time.monotonic() + TOOL_BUDGET
    stop = deadline - RENDER_RESERVE
    outdir.mkdir(parents=True, exist_ok=True)
    remaining = stop - time.monotonic()
    if remaining <= 0:
        return service_failure(True)
    failed = timeout_seen = False
    try:
        candidates = prefixes(ip, timeout=min(20, remaining / 3))
    except OSError as exc:
        # Try the same blind fallbacks; a search outage isn't proof of no route.
        candidates = fallback_prefixes(ip)
        failed, timeout_seen = True, timed_out(exc)
    ph = None
    for index, net in enumerate(candidates):
        now = time.monotonic()
        if now >= stop:
            return service_failure(True)
        share = (stop - now) / (len(candidates) - index)
        candidate_end = now + share
        pfx = str(net)
        url = 'https://bgp.tools/pathimg/rt-' + pfx.replace('/', '_')
        data = None
        try:
            data, _ = fetch(url, timeout=min(20, share / (2 if relay_config else 1)))
        except OSError as exc:
            if isinstance(exc, HTTPError) and exc.code == 404:
                continue
            timeout_seen |= timed_out(exc)
        if data is None or not is_svg_document(data):
            left = candidate_end - time.monotonic()
            relayed = None
            if relay_config and left >= 0.1:
                try:
                    relayed = fetch_via_managed_server(url, relay_config, timeout=min(40, left))
                except TimeoutError:
                    timeout_seen = True
            if not relayed:
                failed = True
                timeout_seen |= left <= 0
                continue
            data, _ = relayed
        if placeholder(data):
            ph = pfx
            continue
        if time.monotonic() >= deadline:
            return service_failure(True)
        stamp=int(time.time())
        base=f'bgp-{str(net).replace("/","_")}-{stamp}'
        svg=outdir/(base+'.svg')
        png=outdir/(base+'.png')
        target_safe=re.sub(r'[^A-Za-z0-9_.-]+', '_', str(domain or ip)).strip('_') or 'target'
        latest=outdir/(f'latest-{target_safe}.png')
        svg.write_bytes(data)
        svg_to_png(svg, png)
        if time.monotonic() >= deadline:
            return service_failure(True)
        latest.write_bytes(png.read_bytes())
        try: svg.unlink()
        except Exception: pass
        print(f'OK\nTARGET={domain or ip}\nIP={ip}\nPREFIX={pfx}\nPNG={png}\nLATEST={latest}\nURL=https://bgp.tools/prefix/{pfx}')
        return 0
    if time.monotonic() >= stop or timeout_seen:
        return service_failure(True)
    if failed:
        return service_failure(False)
    if ph:
        print(f'PLACEHOLDER\nTARGET={domain or ip}\nIP={ip}\nPREFIX={ph}\nURL=https://bgp.tools/prefix/{ph}\nREASON=bgp.tools temporarily returned no path image; please retry once')
        return 2
    pfx=str(candidates[0]) if candidates else ''
    print(f'NONE\nTARGET={domain or ip}\nIP={ip}\nPREFIX={pfx}\nURL=https://bgp.tools/prefix/{pfx}\nREASON=no usable BGP path image found')
    return 3

def tld(domain):
    parts=domain.split('.')
    return '.'.join(parts[-2:]) if len(parts)>=2 else domain

def fetch_dns(ip, domain=None, *, deadline=None):
    if deadline is None:
        deadline = time.monotonic() + TOOL_BUDGET
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return service_failure(True)
    try:
        candidates = prefixes(ip, timeout=min(20, remaining / 3))
    except OSError as exc:
        return service_failure(timed_out(exc))
    failed = timeout_seen = False
    for index, net in enumerate(candidates):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return service_failure(True)
        pfx=str(net)
        url=f'https://bgp.tools/prefix/{pfx}#dns'
        try:
            html,_=fetch(url, timeout=min(20, remaining / (len(candidates) - index)))
        except OSError as exc:
            failed = True
            timeout_seen |= timed_out(exc)
            continue
        parser=TextParser(); parser.feed(html.decode('utf-8','ignore'))
        text=parser.text()
        rows=re.findall(r'(\d{1,3}(?:\.\d{1,3}){3})\s+([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})', text)
        counts={}
        for _,d in rows: counts[tld(d)]=counts.get(tld(d),0)+1
        lines=[f'{a}\t{d}' for a,d in rows if counts.get(tld(d),0)<=2]
        if lines:
            print('OK_DNS')
            print(f'TARGET={domain or ip}\nIP={ip}\nPREFIX={pfx}\nURL={url}')
            print('DNS_LINES_BEGIN')
            print('\n'.join(lines[:80]))
            print('DNS_LINES_END')
            return 0
    if failed:
        return service_failure(timeout_seen)
    print(f'NONE_DNS\nTARGET={domain or ip}\nIP={ip}\nREASON=no DNS records found')
    return 3

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--dns', action='store_true')
    ap.add_argument('--outdir', default=str(OUTDIR), help='directory for generated BGP images')
    ap.add_argument('--relay-config', help='mode-0600 resolved key-only SSH relay config')
    ap.add_argument('ip')
    args=ap.parse_args()
    # urlopen bounds inactivity, not a slow-drip body. This wall clock also covers
    # parsing, converters and the relay. Python delivers it between bytecodes, so a
    # blocking C call (getaddrinfo) can delay it; the bot's 120s kill is the hard stop.
    deadline = time.monotonic() + TOOL_BUDGET
    previous = signal.signal(signal.SIGALRM, expire_budget)
    signal.setitimer(signal.ITIMER_REAL, TOOL_BUDGET)
    try:
        ip, domain = resolve_target(args.ip)
        if args.dns:
            return fetch_dns(ip, domain, deadline=deadline)
        return fetch_bgp(ip, domain, Path(args.outdir),
                         Path(args.relay_config) if args.relay_config else None,
                         deadline=deadline)
    except BudgetExpired:
        return service_failure(True)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


if __name__ == '__main__':
    raise SystemExit(main())

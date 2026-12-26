"""Target grammar shared by the bot and standalone BGP tool."""
import ipaddress
import re
import socket
from urllib.parse import urlsplit


_LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')


def parse_chart_target(value):
    """Return only the literal IPv4 or DNS name. Never scan path/query/body for IPs."""
    text = str(value or '').strip()
    invalid = '需要完整的 IPv4 地址或域名'
    if not text or re.search(r'[\s\x00-\x1f\x7f\\]', text):
        raise ValueError(invalid)
    url = text if re.match(r'^https?://', text, re.I) else '//' + text
    try:
        parts = urlsplit(url)
        host = parts.hostname or ''
        if (not parts.netloc.isascii() or '@' in parts.netloc or '[' in parts.netloc
                or parts.netloc.endswith(':') or parts.port == 0):
            raise ValueError(invalid)
    except ValueError:
        raise ValueError(invalid) from None
    try:
        address = str(ipaddress.IPv4Address(host))
    except ipaddress.AddressValueError:
        pass
    else:
        # A bare "192.0.2.0/24" is a network, not the address 192.0.2.0.
        if url.startswith('//') and (parts.path or parts.query or parts.fragment):
            raise ValueError(invalid)
        return address
    host = host.removesuffix('.')
    labels = host.split('.')
    if (len(host) > 253 or len(labels) < 2 or not all(_LABEL.fullmatch(x) for x in labels)
            or not re.fullmatch(r'[a-z]{2,}|xn--[a-z0-9-]+', labels[-1])):
        raise ValueError(invalid)
    return host


def resolve_chart_target(value):
    host = parse_chart_target(value)
    try:
        return ipaddress.IPv4Address(host), None
    except ipaddress.AddressValueError:
        pass
    infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
    if not infos:
        raise ValueError('域名没有解析到 IPv4')
    return ipaddress.IPv4Address(infos[0][4][0]), host

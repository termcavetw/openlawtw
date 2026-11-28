#!/usr/bin/env python3
"""Why can't the sync reach a host? Resolve it, then try a TCP connection to every address (IPv4 and IPv6
separately) and one HTTPS request, and print what happened. Used by the probe workflow and in sync failure reasons.

    python scripts/probe-hosts.py law.tycg.gov.tw glrslaw.e-land.gov.tw
    python scripts/probe-hosts.py --from-report data/sync-report.json
"""
import argparse, json, socket, ssl, sys, time, urllib.parse, urllib.request


def tcp(addr, family, timeout):
    t = time.monotonic()
    s = socket.socket(family, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(addr)
        return f'connected in {time.monotonic() - t:.1f}s'
    except socket.timeout:
        return f'timed out after {timeout}s (no answer: packets dropped)'
    except OSError as error:
        return f'{type(error).__name__}: {error.strerror or error}'
    finally:
        s.close()


def diagnose(host, port=443, timeout=10):
    """One line per address, e.g. 'IPv4 163.29.253.71: timed out after 10s; IPv6 2001:…: OSError: Network is unreachable'."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        return f'DNS failed: {error}'
    seen, parts = set(), []
    for family, _, _, _, addr in infos:
        if addr[0] in seen:
            continue
        seen.add(addr[0])
        name = 'IPv6' if family == socket.AF_INET6 else 'IPv4'
        parts.append(f'{name} {addr[0]}: {tcp(addr, family, timeout)}')
    return '; '.join(parts)


def https(url, timeout=20):
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'OpenLawTW/official-source-snapshot'})
        with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
            return f'HTTP {r.status}, {len(r.read())} bytes'
    except Exception as error:  # noqa: BLE001 - report whatever happened
        return f'{type(error).__name__}: {error}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('hosts', nargs='*')
    ap.add_argument('--from-report')
    a = ap.parse_args()
    urls = {}
    if a.from_report:
        rep = json.load(open(a.from_report, encoding='utf-8'))
        for f in rep.get('localFailures', []):
            u = f.get('url') or ''
            h = urllib.parse.urlsplit(u).hostname
            if h and h not in urls:
                urls[h] = u
    for h in a.hosts:
        urls.setdefault(h, f'https://{h}/')
    try:
        ip = urllib.request.urlopen('https://api.ipify.org', timeout=10).read().decode()
    except Exception as error:  # noqa: BLE001
        ip = f'unknown ({error})'
    print(f'runner public IPv4: {ip}')
    for h, u in sorted(urls.items()):
        print(f'{h}\n  tcp: {diagnose(h)}\n  get: {https(u)}')
        sys.stdout.flush()


if __name__ == '__main__':
    main()

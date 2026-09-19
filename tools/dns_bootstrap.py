#!/usr/bin/env python3
"""dns_bootstrap.py — public-DNS fallback for hosts the local resolver fails.

CONTEXT (2026-09-04 DNS outage): `www.sportybet.com` failed with
`getaddrinfo failed` ALL DAY while the apex `sportybet.com`, `mobile.`
and the gismo host `stats.fn.sportradar.com` resolved fine. The record IS
healthy — public resolvers (8.8.8.8 / 1.1.1.1) answer it instantly with a
CloudFront CNAME — so the outage is LOCAL-RESOLVER-ONLY. This module makes
every ORACLE process self-heal that failure class:

  1. `ensure(hosts)` — probes local resolution per host; for the ones the
     local resolver cannot answer, resolves via public DNS (pure-python UDP
     queries, no third-party deps) and installs a process-wide
     `socket.getaddrinfo` override so plain-HTTP clients (urllib/requests —
     e.g. scrape_fixtures.py's gismo + factsCenter enrichment) transparently
     use the public-DNS IPs.
  2. `chromium_args()` — Playwright/Chromium does NOT go through
     socket.getaddrinfo, so the IP map is ALSO surfaced as
     `--host-resolver-rules=MAP host ip` launch args for the browser path.

Honesty rules: overrides are only installed when local resolution actually
FAILS and a public answer exists; if public DNS also fails, nothing is
patched and callers degrade exactly as before (never fabricated). All
overrides are logged to stdout so the evidence trail shows which hosts
were healed. Idempotent — safe to call at the top of main() and again in
nested entry points.

Usage:
    import dns_bootstrap
    dns_bootstrap.ensure(["www.sportybet.com"])   # patch getaddrinfo
    args = dns_bootstrap.chromium_args()          # ["--host-resolver-rules=..."]
"""
from __future__ import annotations

import ipaddress
import random
import socket
import struct
import sys
import threading
from typing import Dict, List, Optional, Tuple

# Public resolvers in priority order (local resolver keeps priority — we only
# step in when it demonstrably fails).
DNS_SERVERS: Tuple[str, ...] = ("8.8.8.8", "1.1.1.1", "9.9.9.9")

_LOCK = threading.Lock()
_PATCHED = False
_ORIG_GETADDRINFO = socket.getaddrinfo
_OVERRIDES: Dict[str, List[str]] = {}   # host -> [ip, ...] from public DNS


# ── pure-python DNS A-query over UDP (no external deps) ──────────────────────
def build_query(host: str, qid: Optional[int] = None) -> bytes:
    """Wire-format DNS query (RD=1, single A question). Pure function."""
    if qid is None:
        qid = random.randint(0, 0xFFFF)
    qname = b"".join(
        bytes([len(label)]) + label.encode("ascii") for label in host.split(".")
    ) + b"\x00"
    header = struct.pack(">HHHHHH", qid & 0xFFFF, 0x0100, 1, 0, 0, 0)
    return header + qname + struct.pack(">HH", 1, 1)  # QTYPE=A, QCLASS=IN


def _read_name(data: bytes, off: int) -> Tuple[str, int]:
    """Decode a (possibly compression-pointer) DNS name. Returns (name, next_off)."""
    labels: List[str] = []
    jumped = False
    end = off
    seen: set = set()
    while True:
        if off >= len(data):
            raise ValueError("truncated name")
        length = data[off]
        if length == 0:
            off += 1
            break
        if length & 0xC0 == 0xC0:  # compression pointer
            if off + 1 >= len(data):
                raise ValueError("truncated pointer")
            ptr = ((length & 0x3F) << 8) | data[off + 1]
            if not jumped:
                end = off + 2
            if ptr in seen:  # loop guard
                raise ValueError("pointer loop")
            seen.add(ptr)
            off = ptr
            jumped = True
            continue
        if length & 0xC0:
            raise ValueError("bad label length")
        off += 1
        labels.append(data[off : off + length].decode("ascii", "replace"))
        off += length
    if not jumped:
        end = off
    return ".".join(labels), end


def parse_response(data: bytes) -> Tuple[Optional[str], List[str]]:
    """Parse a DNS response → (cname_target | None, [A-record ips]).

    Raises ValueError on malformed payloads so callers can try the next
    resolver server. Only honest A records are returned — never guessed.
    """
    if len(data) < 12:
        raise ValueError("short response")
    _qid, flags, qd, an, _ns, _ar = struct.unpack(">HHHHHH", data[:12])
    if not flags & 0x8000:
        raise ValueError("not a response")
    rcode = flags & 0x0F
    off = 12
    for _ in range(qd):
        _n, off = _read_name(data, off)
        off += 4  # qtype + qclass
    cname: Optional[str] = None
    a_records: List[str] = []
    for _ in range(an):
        _name, off = _read_name(data, off)
        if off + 10 > len(data):
            raise ValueError("truncated rr")
        rtype, _rclass, _ttl, rdlen = struct.unpack(">HHIH", data[off : off + 10])
        off += 10
        if rtype == 1 and rdlen == 4:
            a_records.append(str(ipaddress.IPv4Address(data[off : off + 4])))
        elif rtype == 5 and cname is None:
            cname, _ = _read_name(data, off)
        off += rdlen
    if rcode != 0 and not a_records:
        raise ValueError(f"rcode={rcode}")
    return cname, a_records


def query_server(server: str, host: str, timeout: float = 4.0) -> List[str]:
    """One A-query against one resolver; returns honest A records ([] = none)."""
    packet = build_query(host)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.sendto(packet, (server, 53))
        for _ in range(2):
            data, _addr = s.recvfrom(4096)
            try:
                cname, a_records = parse_response(data)
            except ValueError:
                continue
            if a_records:
                return a_records
            if cname and cname != host:
                # follow the CNAME chain against the same resolver once
                return query_server(server, cname, timeout)
            return []
    return []


def resolve_public(
    host: str, servers: Tuple[str, ...] = DNS_SERVERS, timeout: float = 4.0
) -> Optional[List[str]]:
    """Resolve `host` via public DNS. Returns IPs or None when every server
    fails (NOT a fabricated empty list — None means unresolved)."""
    for srv in servers:
        try:
            ips = query_server(srv, host, timeout=timeout)
        except (OSError, ValueError):
            continue
        if ips:
            return ips
    return None


def _install_patch() -> None:
    """Wrap socket.getaddrinfo so overridden hosts resolve to the public-DNS
    IPs without touching the wire. Process-wide, one-time, thread-safe."""
    global _PATCHED
    if _PATCHED:
        return
    orig = socket.getaddrinfo

    def _patched(host, port=None, family=0, type=0, proto=0, flags=0):
        ips = _OVERRIDES.get(host)
        if ips:
            try:
                port_num = int(port) if port is not None else 0
            except (TypeError, ValueError):
                port_num = 0
            results = []
            for ip in ips:
                for socktype, pr in ((socket.SOCK_STREAM, 6), (socket.SOCK_DGRAM, 17)):
                    if type in (0, socktype) and proto in (0, pr):
                        results.append((socket.AF_INET, socktype, pr, "", (ip, port_num)))
            if results:
                return results
            # no match for the requested family/type/proto → honest fallback
        return orig(host, port, family, type, proto, flags)

    socket.getaddrinfo = _patched  # type: ignore[assignment]
    _PATCHED = True


def _local_resolves(host: str) -> bool:
    """Does the LOCAL resolver answer `host` for a real TCP connection?

    [2026-09-19] The probe used to call socket.gethostbyname(), which is
    IPv4-only (AF_INET) and happily accepted a sinkhole answer. Both failure
    modes were observed live on 2026-09-19 for www.sportybet.com:
      * gethostbyname() returned a real CloudFront IP (108.156.221.124) while
        Chromium got net::ERR_NAME_NOT_RESOLVED, and
      * Resolve-DnsName showed `www.sportybet.com A 0.0.0.0`.
    So ensure() skipped the heal, run_playwright_scrapers launched Chromium with
    NO --host-resolver-rules, and the crawl could silently lose the whole card.
    getaddrinfo(AF_UNSPEC, SOCK_STREAM) is the call requests/urllib make (and
    what the OS resolver hands Chromium), and a 0.0.0.0/:: answer is treated as
    a blocklist sinkhole rather than a success.
    """
    try:
        infos = socket.getaddrinfo(host, 443, socket.AF_UNSPEC, socket.SOCK_STREAM)
    except OSError:
        return False
    for info in infos:
        sockaddr = info[4] if len(info) > 4 else None
        ip = (sockaddr[0] if sockaddr else "") or ""
        if ip in ("0.0.0.0", "::"):
            continue  # sinkhole / blocklist answer — not a usable address
        return True
    return False


def ensure(
    hosts: List[str], servers: Tuple[str, ...] = DNS_SERVERS, verbose: bool = True
) -> Dict[str, List[str]]:
    """Probe local resolution per host; for local failures install a public-DNS
    getaddrinfo override. Idempotent per host. Returns the effective IP map.

    - Local resolution works → untouched (the outage may have self-healed).
    - Local fails, public works → override installed (outage class fixed).
    - Both fail → nothing installed; the caller fails exactly as before.
    """
    with _LOCK:
        newly: Dict[str, List[str]] = {}
        for h in hosts:
            if h in _OVERRIDES:
                continue
            if _local_resolves(h):
                continue  # local resolver fine — no override needed
            ips = resolve_public(h, servers=servers)
            if ips:
                _OVERRIDES[h] = ips
                newly[h] = ips
        if _OVERRIDES:
            _install_patch()
        if verbose:
            for h, ips in newly.items():
                extra = f" (+{len(ips) - 1} more)" if len(ips) > 1 else ""
                print(f"[dns-bootstrap] {h}: local resolver FAILED -> "
                      f"public-DNS {ips[0]}{extra}", flush=True)
        return {h: list(ips) for h, ips in _OVERRIDES.items()}


def chromium_args() -> List[str]:
    """Playwright launch args pinning overridden hosts to their public-DNS IPs
    (Chromium bypasses socket.getaddrinfo, so the patch can't reach it).
    First IP per host — CloudFront serves all edges identically via SNI."""
    with _LOCK:
        if not _OVERRIDES:
            return []
        rules = ";".join(f"MAP {h} {ips[0]}" for h, ips in _OVERRIDES.items() if ips)
    if not rules:
        return []
    return [f"--host-resolver-rules={rules}"]


def _reset_for_tests() -> None:
    """Test-only: undo every override and restore the stock getaddrinfo."""
    global _PATCHED
    with _LOCK:
        _OVERRIDES.clear()
        _PATCHED = False
        socket.getaddrinfo = _ORIG_GETADDRINFO  # type: ignore[assignment]


if __name__ == "__main__":
    _hosts = sys.argv[1:] or ["www.sportybet.com"]
    got = ensure(_hosts)
    if not got:
        print("[dns-bootstrap] no overrides installed (local DNS fine everywhere)")
    else:
        print(f"[dns-bootstrap] overrides: {got}")
        print(f"[dns-bootstrap] chromium args: {chromium_args()}")

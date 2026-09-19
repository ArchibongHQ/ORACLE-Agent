#!/usr/bin/env python3
"""Tests for dns_bootstrap.py — public-DNS fallback for local-resolver outages.

Run: python tools/test_dns_bootstrap.py
The packet builder/parser tests are pure (no network); the ensure() tests use
mocked resolvers. One optional LIVE test (skipped when DNS is fine or the
network is unavailable) validates the real 8.8.8.8 query path.
"""
import socket
import struct
import unittest
from unittest import mock

import dns_bootstrap


def _canned_response(host="www.sportybet.com", cname="d.cloudfront.net",
                     ips=("108.156.221.124", "13.224.83.86")) -> bytes:
    """Hand-build a realistic DNS reply: CNAME + 2 A records (CloudFront shape)."""
    def enc_name(name: str) -> bytes:
        out = b""
        for part in name.split("."):
            out += bytes([len(part)]) + part.encode()
        return out + b"\x00"

    header = struct.pack(">HHHHHH", 0x1234, 0x8180, 1, 3, 0, 0)
    question = enc_name(host) + struct.pack(">HH", 1, 1)
    ans = b""
    ans += enc_name(host) + struct.pack(">HHIH", 5, 1, 300, len(enc_name(cname)))
    ans += enc_name(cname)
    for ip in ips:
        ans += enc_name(cname) + struct.pack(">HHIH", 1, 1, 60, 4)
        ans += bytes(int(p) for p in ip.split("."))
    return header + question + ans


class TestBuildQuery(unittest.TestCase):
    def test_header_shape(self):
        q = dns_bootstrap.build_query("www.sportybet.com", qid=0x4242)
        qid, flags, qd, an, ns, ar = struct.unpack(">HHHHHH", q[:12])
        self.assertEqual(qid, 0x4242)
        self.assertEqual(flags, 0x0100)  # RD=1
        self.assertEqual((qd, an, ns, ar), (1, 0, 0, 0))
        self.assertTrue(q.endswith(struct.pack(">HH", 1, 1)))  # A/IN

    def test_deterministic(self):
        self.assertEqual(
            dns_bootstrap.build_query("a.b", qid=7),
            dns_bootstrap.build_query("a.b", qid=7),
        )


class TestParseResponse(unittest.TestCase):
    def test_cloudfront_shape(self):
        cname, ips = dns_bootstrap.parse_response(_canned_response())
        self.assertEqual(cname, "d.cloudfront.net")
        self.assertEqual(ips, ["108.156.221.124", "13.224.83.86"])

    def test_garbage_raises(self):
        for junk in (b"", b"\x00" * 5, b"\x12\x34\x00\x00\x00\x01"):
            with self.assertRaises(ValueError):
                dns_bootstrap.parse_response(junk)


class TestEnsureAndPatch(unittest.TestCase):
    def tearDown(self):
        dns_bootstrap._reset_for_tests()

    def test_ensure_patches_failed_host(self):
        with mock.patch.object(dns_bootstrap, "_local_resolves", return_value=False), \
             mock.patch.object(dns_bootstrap, "resolve_public",
                               return_value=["1.2.3.4", "5.6.7.8"]):
            got = dns_bootstrap.ensure(["www.sportybet.com"])
        self.assertEqual(got, {"www.sportybet.com": ["1.2.3.4", "5.6.7.8"]})
        infos = socket.getaddrinfo("www.sportybet.com", 443, socket.AF_INET,
                                   socket.SOCK_STREAM)
        self.assertEqual(infos[0][4], ("1.2.3.4", 443))

    def test_ensure_idempotent(self):
        with mock.patch.object(dns_bootstrap, "_local_resolves", return_value=False), \
             mock.patch.object(dns_bootstrap, "resolve_public",
                               return_value=["1.2.3.4"]) as rp:
            dns_bootstrap.ensure(["h1.example"])
            dns_bootstrap.ensure(["h1.example", "h2.example"])
        self.assertEqual(rp.call_count, 2)  # h1 resolved once, h2 once
        self.assertEqual(set(dns_bootstrap._OVERRIDES), {"h1.example", "h2.example"})

    def test_ensure_untouched_when_local_ok(self):
        with mock.patch.object(dns_bootstrap, "_local_resolves", return_value=True), \
             mock.patch.object(dns_bootstrap, "resolve_public") as rp:
            got = dns_bootstrap.ensure(["ok.example"])
        self.assertEqual(got, {})
        rp.assert_not_called()

    def test_ensure_honest_when_public_also_fails(self):
        with mock.patch.object(dns_bootstrap, "_local_resolves", return_value=False), \
             mock.patch.object(dns_bootstrap, "resolve_public", return_value=None):
            got = dns_bootstrap.ensure(["dead.example"])
        self.assertEqual(got, {})
        self.assertNotIn("dead.example", dns_bootstrap._OVERRIDES)

    def test_reset_restores(self):
        with mock.patch.object(dns_bootstrap, "_local_resolves", return_value=False), \
             mock.patch.object(dns_bootstrap, "resolve_public",
                               return_value=["1.2.3.4"]):
            dns_bootstrap.ensure(["x.example"])
        dns_bootstrap._reset_for_tests()
        self.assertFalse(dns_bootstrap._PATCHED)
        self.assertEqual(dns_bootstrap._OVERRIDES, {})

    def test_chromium_args_empty(self):
        self.assertEqual(dns_bootstrap.chromium_args(), [])


class TestLocalResolves(unittest.TestCase):
    """[2026-09-19] The probe is the signal ensure() gates on — it must not use
    gethostbyname(), which is IPv4-only and accepts a sinkhole answer."""

    def test_sinkhole_answer_is_not_resolution(self):
        # Resolve-DnsName showed `www.sportybet.com A 0.0.0.0` on 2026-09-19 —
        # a 0.0.0.0/:: answer must be treated as failure, not success.
        infos = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("0.0.0.0", 443))]
        with mock.patch.object(socket, "getaddrinfo", return_value=infos):
            self.assertFalse(dns_bootstrap._local_resolves("sinkholed.example"))

    def test_ipv6_sinkhole_answer_is_not_resolution(self):
        infos = [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::", 443, 0, 0))]
        with mock.patch.object(socket, "getaddrinfo", return_value=infos):
            self.assertFalse(dns_bootstrap._local_resolves("sinkholed6.example"))

    def test_sinkhole_plus_real_answer_resolves(self):
        infos = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("0.0.0.0", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("108.156.221.124", 443)),
        ]
        with mock.patch.object(socket, "getaddrinfo", return_value=infos):
            self.assertTrue(dns_bootstrap._local_resolves("mixed.example"))

    def test_getaddrinfo_failure_is_not_resolution(self):
        # The live 2026-09-19 signature: gethostbyname() succeeded while
        # getaddrinfo() (what requests/urllib and Chromium need) failed.
        with mock.patch.object(socket, "getaddrinfo", side_effect=OSError("nope")):
            self.assertFalse(dns_bootstrap._local_resolves("dead.example"))

    def test_ensure_heals_when_gethostbyname_lies(self):
        # Regression for the observed failure: gethostbyname() returns a real IP
        # (so the OLD probe said "local fine") while getaddrinfo() fails — the
        # heal must still install, otherwise Chromium gets no resolver rules.
        with mock.patch.object(socket, "gethostbyname",
                               return_value="108.156.221.124"), \
             mock.patch.object(socket, "getaddrinfo",
                               side_effect=OSError("nope")), \
             mock.patch.object(dns_bootstrap, "resolve_public",
                               return_value=["1.2.3.4"]):
            got = dns_bootstrap.ensure(["www.sportybet.com"])
        self.assertEqual(got, {"www.sportybet.com": ["1.2.3.4"]})


class TestChromiumArgs(unittest.TestCase):
    def tearDown(self):
        dns_bootstrap._reset_for_tests()

    def test_format(self):
        with mock.patch.object(dns_bootstrap, "_local_resolves", return_value=False), \
             mock.patch.object(dns_bootstrap, "resolve_public",
                               return_value=["1.2.3.4", "5.6.7.8"]):
            dns_bootstrap.ensure(["www.sportybet.com"])
        args = dns_bootstrap.chromium_args()
        self.assertEqual(args, ["--host-resolver-rules=MAP www.sportybet.com 1.2.3.4"])


class TestLiveResolution(unittest.TestCase):
    """LIVE (skipped cleanly): real 8.8.8.8 query for www.sportybet.com."""

    def setUp(self):
        if dns_bootstrap._local_resolves("www.sportybet.com"):
            self.skipTest("local DNS already resolves www.sportybet.com")

    def test_public_dns_resolves_sportybet(self):
        ips = dns_bootstrap.resolve_public("www.sportybet.com", timeout=3.0)
        self.assertIsNotNone(ips, "public DNS must answer www.sportybet.com")
        self.assertTrue(all(p.count(".") == 3 for p in (ips or [])))


if __name__ == "__main__":
    unittest.main(verbosity=2)

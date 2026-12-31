"""Salida simulada: ni el nombre ni los contadores los vuelve a interpretar el transporte."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))

from egress import target
from protocol import Run
from proxy import Peer, serve

NAME = "repo.example:443"
PUBLIC = "93.184.216.34"
V6 = "2606:4700:4700::1111"
GB = 1_000_000_000


class Simulated:
    def __init__(self):
        self.queries = []
        self.connections = []
        self.closed = []
        self.stopped = False
        self.answers = [PUBLIC, V6]

    def resolve(self, name):
        self.queries.append(name)
        answers, self.answers = self.answers, ["127.0.0.1"]
        return answers

    def connect(self, ip, port):
        self.connections.append((ip, port))
        number = len(self.connections)
        return lambda: self.closed.append(number)

    def stop(self):
        self.stopped = True


class Proxy(unittest.TestCase):
    def setUp(self):
        self.cancelled = False
        self.run_info = Run("simulado", time.monotonic() + 300, {}, lambda: self.cancelled)
        self.net = Simulated()
        self.peer = Peer(self.run_info)
        self.gateway = serve(self.run_info, self.peer, self.net)
        self.gateway.open("fetch")

    def request(self, name=NAME):
        return self.gateway.request(self.peer, name, name)

    def isolated(self):
        run_info = Run("simulado", time.monotonic() + 300, {}, lambda: False)
        net = Simulated()
        peer = Peer(run_info)
        gateway = serve(run_info, peer, net)
        gateway.open("fetch")
        return net, peer, gateway

    def test_mixed_answers(self):
        for ip in ("127.0.0.1", "10.2.3.4", "169.254.1.1", "172.20.0.1", "192.168.0.1", "100.64.0.1",
                   "224.1.1.1", "240.0.0.1", "198.18.0.1", "192.0.2.1", "192.88.99.1", "0.0.0.0",
                   "::", "::1", "fc00::1", "fe80::1", "ff02::1", "2001:db8::1", "3fff::1", "2002:abcd::1",
                   "::ffff:808:808", "64:ff9b::808:808", V6 + "%1", "fe80::1%lo0", "2001::1"):
            with self.subTest(ip=ip):
                net, peer, gateway = self.isolated()
                net.resolve = lambda name, ip=ip: [PUBLIC, ip]
                self.assertIsNone(gateway.request(peer, NAME, NAME))
                self.assertEqual(gateway.events[-1].result, "nonpublic")
                self.assertFalse(gateway.incomplete)
                self.assertFalse(net.stopped)
                self.assertFalse(net.connections)

    def test_malformed_answers_are_contract_errors(self):
        for answers in (["not-an-ip"], [PUBLIC] * 65, None, ["not-an-ip", None]):
            with self.subTest(answers=answers):
                net, peer, gateway = self.isolated()
                net.resolve = lambda name, answers=answers: answers
                self.assertIsNone(gateway.request(peer, NAME, NAME))
                self.assertEqual(gateway.events[-1].result, "error")
                self.assertTrue(gateway.incomplete)
                self.assertTrue(net.stopped)
                self.assertFalse(net.connections)

    def test_deadline_without_phase_does_not_mark_incomplete(self):
        self.gateway.close()
        self.run_info.deadline = time.monotonic()
        self.assertFalse(self.gateway.poll())
        self.assertFalse(self.gateway.incomplete)

    def test_changes_after_check(self):
        self.assertIsNotNone(self.request())
        self.assertEqual(self.net.queries, ["repo.example"])
        self.assertEqual(self.net.connections, [(PUBLIC, 443)])
        self.assertIsNone(self.request())
        self.assertEqual(len(self.net.connections), 1)
        self.assertEqual(self.gateway.events[-1].result, "nonpublic")

    def test_authorities(self):
        for name in ("repo.example:22", "repo.example:0443", "repo.example:443:443", "repo.example.:443",
                     "x.local:443", "localhost:443", "127.1:443", "0x7f000001:443", "0177.0.0.1:443",
                     "repo.example:443\n", "secret@" + NAME, NAME + "/secret", "[::1%1]:443",
                     "2606:4700::1:443", "[repo.example]:443", "a" * 300 + ":80", None):
            self.assertIsNone(self.request(name))
        for other in ("other.example:443", "repo.example:80", None, NAME + ", " + NAME):
            self.assertIsNone(self.gateway.request(self.peer, NAME, other))
        self.assertNotIn("secret", repr(self.gateway.events))
        self.assertFalse(self.net.queries)
        self.assertFalse(self.net.connections)
        for port in (443.0, True, 0, 22):
            with self.assertRaises(ValueError):
                target("repo.example", port, self.net.resolve)

    def test_literals(self):
        self.assertIsNone(self.request("127.0.0.1:80"))
        self.assertIsNotNone(self.request("[" + V6 + "]:443"))
        self.assertIsNotNone(self.request(PUBLIC + ":80"))
        self.assertFalse(self.net.queries)
        self.assertEqual(self.net.connections, [(V6, 443), (PUBLIC, 80)])

    def test_channel(self):
        self.assertIsNone(self.gateway.request(Peer(self.run_info), NAME, NAME))
        self.gateway.close()
        self.assertIsNone(self.request())
        self.gateway.revoke()
        self.assertFalse(self.gateway.open("install"))
        self.assertIsNone(self.request())
        self.assertFalse(self.net.queries)
        with self.assertRaises(ValueError):
            serve(self.run_info, self.peer, self.net)

    def test_download_budgets(self):
        for phase, size in (("fetch", GB - 2), ("read", 1), ("packages", 1)):
            self.gateway.close()
            self.assertTrue(self.gateway.open(phase))
            tunnel = self.request(PUBLIC + ":80")
            self.assertTrue(self.gateway.transfer(tunnel, sent=8, received=size))
        self.assertFalse(self.gateway.transfer(tunnel, received=1))
        self.assertIsNone(self.request())
        self.gateway.close()
        self.assertTrue(self.gateway.open("install"))
        one, two = self.request(PUBLIC + ":80"), self.request(PUBLIC + ":80")
        self.assertTrue(self.gateway.transfer(one, received=2 * GB - 1))
        self.assertFalse(self.gateway.transfer(two, received=-1))
        self.assertTrue(self.gateway.transfer(one, received=1))
        self.assertFalse(self.gateway.transfer(one, received=1))
        self.assertIsNone(self.request())
        self.assertEqual(sorted(self.net.closed), [1, 2, 3, 4, 5])

    def test_overflow(self):
        tunnel = self.request()
        self.assertTrue(self.gateway.transfer(tunnel, sent=4, received=2))
        self.assertFalse(self.gateway.transfer(tunnel, received=GB))
        self.assertEqual(self.gateway.events[-1], ("fetch", "repo.example", "limit", 4, 2))
        self.gateway.close()
        self.gateway.open("packages")
        self.assertIsNone(self.request(PUBLIC + ":80"))

    def test_no_new_flow_at_zero(self):
        tunnel = self.request()
        self.assertTrue(self.gateway.transfer(tunnel, received=GB))
        self.assertIsNone(self.request(PUBLIC + ":80"))
        self.assertFalse(self.gateway.transfer(tunnel, sent=1))
        self.assertEqual(len(self.net.connections), 1)

    def test_exact_finish_then_denial(self):
        tunnel = self.request(PUBLIC + ":80")
        self.assertTrue(self.gateway.transfer(tunnel, received=GB))
        self.gateway.finish(tunnel)
        self.assertIsNone(self.gateway.request(Peer(self.run_info), NAME, NAME))
        self.assertFalse(self.gateway.incomplete)
        self.assertEqual(self.gateway.events, (("fetch", PUBLIC, "ok", 0, GB),))
        self.assertIsNone(self.request())
        self.assertTrue(self.gateway.incomplete)
        self.assertEqual(self.gateway.events, (("fetch", PUBLIC, "ok", 0, GB), ("fetch", "repo.example", "limit", 0, 0)))
        self.assertFalse(self.net.queries)
        self.assertEqual(len(self.net.connections), 1)
        self.assertTrue(self.gateway.open("install"))

    def test_finished_and_retry(self):
        tunnel = self.request()
        self.assertTrue(self.gateway.transfer(tunnel, sent=10, received=20))
        self.gateway.finish(tunnel)
        self.assertFalse(self.gateway.transfer(tunnel, received=1))
        self.assertEqual(self.gateway.events[-1], ("fetch", "repo.example", "ok", 10, 20))
        self.gateway.revoke()
        peer = Peer(self.run_info)
        other = serve(self.run_info, peer, Simulated())
        self.assertTrue(other.open("read"))
        self.assertIsNone(other.request(self.peer, NAME, NAME))
        self.assertFalse(other.transfer(other.request(peer, NAME, NAME), received=GB - 19))

    def test_rejected_port_keeps_only_name(self):
        self.assertIsNone(self.request("repo.example:8080"))
        self.assertEqual(self.gateway.events[-1], ("fetch", "repo.example", "invalid", 0, 0))
        self.assertFalse(self.net.queries)

    def test_cancel_during_connect(self):
        connect = self.net.connect

        def interrupted(ip, port):
            self.cancelled = True
            return connect(ip, port)

        self.net.connect = interrupted
        self.assertIsNone(self.request())
        self.assertEqual(self.net.closed, [1])
        self.assertTrue(self.net.stopped)

    def test_expired(self):
        tunnel = self.request()
        self.run_info.deadline = time.monotonic()
        self.assertFalse(self.gateway.transfer(tunnel, received=1))
        self.assertIsNone(self.request())
        self.assertEqual(self.net.closed, [1])
        self.assertEqual(len(self.net.queries), 1)

    def test_cancel(self):
        self.request()
        self.request(PUBLIC + ":80")
        self.cancelled = True
        self.assertFalse(self.gateway.poll())
        self.assertTrue(self.net.stopped)
        self.assertEqual(sorted(self.net.closed), [1, 2])

    def test_cancel_during_resolution(self):
        def resolve(name):
            self.cancelled = True
            return [PUBLIC]

        self.net.resolve = resolve
        self.assertIsNone(self.request())
        self.assertFalse(self.net.connections)
        self.assertTrue(self.net.stopped)
        self.assertEqual(self.gateway.events, (("fetch", "repo.example", "revoked", 0, 0),))

    def test_nonpublic_survives_cancellation(self):
        def resolve(name):
            self.cancelled = True
            return [PUBLIC, "127.0.0.1"]

        self.net.resolve = resolve
        self.assertIsNone(self.request())
        self.assertEqual(self.gateway.events, (("fetch", "repo.example", "nonpublic", 0, 0),))
        self.assertFalse(self.net.connections)
        self.assertTrue(self.net.stopped)
        self.assertTrue(self.gateway.incomplete)

    def test_invalid_close(self):
        self.net.connect = lambda ip, port: "secret"
        self.assertIsNone(self.request())
        self.assertTrue(self.gateway.incomplete)
        self.assertTrue(self.net.stopped)
        self.assertEqual(self.gateway.events, (("fetch", "repo.example", "error", 0, 0),))

    def test_bounded_errors(self):
        def broken(name):
            raise OSError("secret")

        self.net.resolve = broken
        for _ in range(5001):
            self.assertIsNone(self.request())
        self.assertNotIn("secret", repr(self.gateway.events))
        self.assertLessEqual(len(self.gateway.events), 5000)
        self.assertTrue(self.gateway.incomplete)
        self.assertTrue(self.net.stopped)

    def test_dns_failure_is_not_fatal(self):
        def broken(name):
            raise OSError("secret")
        self.net.resolve = broken
        self.assertIsNone(self.request())
        self.assertEqual(self.gateway.events[-1], ("fetch", "repo.example", "error", 0, 0))
        self.assertFalse(self.gateway.incomplete)
        self.assertFalse(self.net.stopped)
        self.net.resolve = lambda name: [PUBLIC]
        self.assertIsNotNone(self.request())

    def test_empty_resolution_is_not_fatal(self):
        self.net.resolve = lambda name: []
        self.assertIsNone(self.request())
        self.assertEqual(self.gateway.events[-1], ("fetch", "repo.example", "error", 0, 0))
        self.assertFalse(self.gateway.incomplete)
        self.assertFalse(self.net.stopped)
        self.net.resolve = lambda name: [PUBLIC]
        self.assertIsNotNone(self.request())

    def test_connect_failure_is_not_fatal(self):
        def refused(ip, port):
            raise OSError("secret")
        self.net.connect = refused
        self.assertIsNone(self.request())
        self.assertEqual(self.gateway.events[-1], ("fetch", "repo.example", "error", 0, 0))
        self.assertFalse(self.gateway.incomplete)
        self.assertFalse(self.net.stopped)
        self.net.resolve = lambda name: [PUBLIC]
        self.net.connect = lambda ip, port: (lambda: None)
        self.assertIsNotNone(self.request())

    def test_closed_phase_settles_pending(self):
        def closing(name):
            self.gateway.close()
            return [PUBLIC]
        self.net.resolve = closing
        self.assertIsNone(self.request())
        self.assertEqual(self.gateway.events[-1], ("fetch", "repo.example", "closed", 0, 0))
        self.assertFalse(self.net.connections)
        self.assertFalse(self.net.stopped)

    def test_expired_phase_allows_next(self):
        tunnel = self.request()
        self.run_info.deadline = time.monotonic()
        self.assertFalse(self.gateway.poll())
        self.assertTrue(self.gateway.incomplete)
        self.assertFalse(self.net.stopped)
        self.assertEqual(self.net.closed, [1])
        self.run_info.deadline = time.monotonic() + 300
        self.assertTrue(self.gateway.open("install"))
        self.assertIsNotNone(self.request(PUBLIC + ":80"))

    def test_cancelled_open_reports_cancelled(self):
        self.cancelled = True
        self.assertFalse(self.gateway.open("install"))
        self.assertEqual(self.gateway.refusal, "cancelled")
        self.assertTrue(self.gateway.incomplete)
        self.assertTrue(self.net.stopped)

    def test_refusal_reasons(self):
        run_info = Run("simulado", time.monotonic() + 300, {}, lambda: False)
        net = Simulated()
        gateway = serve(run_info, Peer(run_info), net)
        self.assertFalse(gateway.open("otro"))
        self.assertEqual(gateway.refusal, "invalid")
        run_info.budgets["read_bytes"] = 0
        self.assertFalse(gateway.open("fetch"))
        self.assertEqual(gateway.refusal, "budget")
        run_info.budgets["read_bytes"] = GB
        run_info.deadline = time.monotonic()
        self.assertFalse(gateway.open("fetch"))
        self.assertEqual(gateway.refusal, "deadline")
        run_info.deadline = time.monotonic() + 300
        self.assertTrue(gateway.open("fetch"))
        self.assertFalse(gateway.open("install"))
        self.assertEqual(gateway.refusal, "busy")
        gateway.close()
        gateway.revoke()
        self.assertFalse(gateway.open("fetch"))
        self.assertEqual(gateway.refusal, "revoked")

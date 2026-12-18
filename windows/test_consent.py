import tempfile
import unittest
from pathlib import Path

from consent import LIVE, TTL, read, transition, view, write


class ConsentTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b = transition(), transition()
        self.ask = transition("ask", self.b, self.a)
        self.yes = transition("yes", self.ask, self.b)

    def test_bidirectional(self):
        for first, second in [(self.a, self.b), (self.b, self.a)]:
            self.assertEqual(view(first, second), "off")
            req = transition("ask", second, first)
            self.assertEqual(view(req, second), "waiting")
            self.assertEqual(view(second, req), "incoming")
            ack = transition("yes", req, second)
            self.assertEqual(view(ack, req), "on")
            self.assertEqual(view(req, ack), "on")

    def test_stop_either_requires_fresh_request(self):
        for other in (self.yes, self.ask):
            off = transition()
            self.assertEqual(view(other, off), "off")
            self.assertEqual(view(off, other), "off")
            with self.assertRaises(ValueError):
                transition("yes", other, off)
            req = transition("ask", other, off)
            self.assertEqual(view(req, other), "waiting")
            self.assertEqual(view(req, transition("yes", req, other)), "on")

    def test_expiry(self):
        t = self.ask["at"] + TTL
        req = dict(self.ask, live=t)
        old = dict(self.b, live=t)
        self.assertEqual(view(old, req, t), "off")
        with self.assertRaises(ValueError):
            transition("yes", req, old, t)
        self.assertEqual(view(dict(self.yes, live=t), req, t), "on")

    def test_crossed_and_self_requests(self):
        simultaneous = transition("ask", self.a, self.b)
        self.assertEqual(view(simultaneous, self.ask), "off")
        for other in (self.ask, self.b, simultaneous):
            with self.assertRaises(ValueError):
                transition("yes", other, self.ask)

    def test_cancel_then_late_accept(self):
        cancelled = transition()
        self.assertEqual(view(cancelled, self.yes), "off")
        retry = transition("ask", self.b, cancelled)
        self.assertEqual(view(self.yes, retry), "off")
        self.assertEqual(view(transition(), self.ask), "off")

    def test_offline_invalid(self):
        for bad in (
            None,
            {},
            dict(self.yes, id="bad"),
            dict(self.yes, live=1),
            dict(self.yes, version=3),
        ):
            self.assertEqual(view(bad, self.ask), "offline")
        self.assertEqual(view(self.ask, self.yes, self.yes["live"] + LIVE), "offline")

    def test_disk(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "state"
            self.assertIsNone(read(p))
            write(p, self.ask)
            self.assertEqual(read(p), self.ask)
            p.write_bytes(b"{")
            self.assertIsNone(read(p))

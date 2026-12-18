import tempfile
import unittest
from pathlib import Path

from agent import Bridge
import pair_mailbox as mailbox


class FakeCodex:
    delivered = []

    def __init__(self, binary, cwd, home):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def exact_thread(self, thread, cwd):
        assert thread.startswith("synthetic")

    def inject(self, thread, cwd, text):
        self.delivered.append((thread, text))


class AgentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.mac = self.endpoint("mac", "project/mac", "project/pc")
        self.pc = self.endpoint("windows", "project/pc", "project/mac")
        self.links = (self.mac, self.pc)
        FakeCodex.delivered.clear()

    def endpoint(self, side, address, peer):
        home = self.home / side
        home.mkdir()
        bridge = Bridge(home, side)
        bridge.enable()
        bridge.link(address, peer, home, "synthetic-" + side, "mock", codex=FakeCodex)
        return bridge

    def copy(self, sender, receiver, message_id):
        filename = message_id + ".msg"
        data = mailbox.read(sender.spool / "out" / filename)
        mailbox.publish(receiver.spool / "in" / filename, data)

    def test_exact_delivery_and_reply(self):
        msg = self.pc.send("project/pc", "Synthetic question")
        self.copy(self.pc, self.mac, msg)
        self.assertEqual(len(self.mac.receive()), 1)
        self.assertEqual(FakeCodex.delivered, [])
        self.mac.deliver(msg, FakeCodex)
        self.assertEqual(FakeCodex.delivered, [("synthetic-mac", "Synthetic question")])
        with self.assertRaisesRegex(ValueError, "already attempted"):
            self.mac.deliver(msg, FakeCodex)
        reply = self.mac.send("", "Synthetic answer", msg)
        self.copy(self.mac, self.pc, reply)
        self.assertEqual(self.pc.receive()[0]["recipient"], "project/pc")

    def test_unknown_is_held_without_rebinding(self):
        record = self.pc.record("project/pc", "project/unknown", "Synthetic template")
        path = self.mac.spool / "in" / (record["id"] + ".msg")
        self.assertTrue(mailbox.publish(path, mailbox.encode(record)))
        self.assertFalse(mailbox.publish(path, b"different"))
        self.assertEqual(self.mac.receive(), [])
        with self.assertRaisesRegex(ValueError, "Unknown"):
            self.mac.deliver(record["id"], FakeCodex)
        self.assertEqual(FakeCodex.delivered, [])

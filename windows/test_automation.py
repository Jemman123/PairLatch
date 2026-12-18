import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

import automation
import pair_mailbox as mailbox
from agent import Bridge
from test_agent import FakeCodex


class RunningCodex(FakeCodex):
    turns = []

    def __init__(self, binary, cwd, home, automated=False):
        super().__init__(binary, cwd, home)

    def models(self):
        return [{"model": "mock-small"}, {"model": "mock-large", "isDefault": True}]

    def turn(self, thread, cwd, body, model, permitted):
        if not permitted():
            raise ValueError("permission revoked")
        self.turns.append((thread, body, model))
        return "Synthetic final answer"


class AutomationTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.home = Path(sandbox.name)
        self.session = ["1" * 32, "2" * 32]
        self.now = int(time.time())
        self.pc = self.endpoint("windows", "test/pc", "test/mac")
        self.mac = self.endpoint("mac", "test/mac", "test/pc")
        RunningCodex.turns.clear()

    def endpoint(self, side, address, peer):
        home = self.home / side
        home.mkdir()
        bridge = Bridge(home, side)
        bridge.enable()
        automation.set_key(bridge, "a" * 64)
        bridge.link(address, peer, home, "synthetic-" + side, "mock", str(home),
                    codex=RunningCodex)
        return bridge

    def transfer(self, sender, recipient, message_id, mutation=None):
        name = message_id + ".msg"
        data = mailbox.read(sender.spool / "out" / name)
        if mutation is not None:
            record = mailbox.decode(data)
            mutation(record)
            data = mailbox.encode(record)
        data = automation.stamp(self.pc, data, self.session, recipient is self.pc, self.now)
        mailbox.publish(recipient.spool / "in" / name, data)
        return mailbox.decode(data)

    def process(self, bridge, session=None):
        automation.process(bridge, RunningCodex, lambda: self.now,
                           lambda _: self.session if session is None else session)

    def test_wake_reply_and_replay(self):
        automation.policy(self.mac, "test/mac", True, True, "rule", "mock-small", "mock-large", 50)
        task = self.pc.send("test/pc", "Synthetic task", kind="task")
        self.transfer(self.pc, self.mac, task)
        self.process(self.mac)
        self.process(self.mac)
        self.assertEqual(RunningCodex.turns, [("synthetic-mac", "Synthetic task", "mock-small")])
        result, = self.mac.spool.joinpath("out").glob("*.msg")
        reply = self.transfer(self.mac, self.pc, result.stem)
        self.assertEqual((reply["kind"], reply["reply"], reply["recipient"]), ("result", task, "test/pc"))
        automation.policy(self.pc, "test/pc", True, True, "default")
        self.process(self.pc)
        self.assertEqual(len(RunningCodex.turns), 1)

    def test_idle_disabled_tampered_review_and_replaced_session(self):
        self.process(self.mac)
        task = self.pc.send("test/pc", "Sensitive review", kind="task", scope="review")
        self.assertNotIn("grant", self.transfer(self.pc, self.mac, task))
        task = self.pc.send("test/pc", "Tamper test", kind="task")
        self.assertNotIn("grant", self.transfer(self.pc, self.mac, task, lambda r: r.update(body="modified")))
        task = self.pc.send("test/pc", "Wake when enabled", kind="task")
        self.transfer(self.pc, self.mac, task)
        self.process(self.mac)
        self.assertEqual(RunningCodex.turns, [])
        automation.policy(self.mac, "test/mac", True, False, "inherit")
        self.process(self.mac, ["3" * 32, "4" * 32])
        self.assertEqual(RunningCodex.turns, [])
        self.process(self.mac)
        self.assertEqual(len(RunningCodex.turns), 1)
        self.assertEqual(list(self.mac.spool.joinpath("out").glob("*.msg")), [])

    def test_shared_budget_and_stable_duplicate_grants(self):
        with closing(self.pc.db()) as db:
            key = automation.load_key(self.pc)
            def grant(number, task, now=self.now):
                record = {"id": format(number, "032x"), "task": task, "scope": "text",
                          "auth": "b" * 64}
                return automation.allowance(db, key, record, self.session, now)
            first = grant(1, "root")
            self.assertEqual(first, grant(1, "root"))
            self.assertTrue(all(grant(i, "root") for i in range(2, 5)))
            self.assertIsNone(grant(5, "root"))
            self.assertTrue(all(grant(i, str(i)) for i in range(6, 12)))
            self.assertIsNone(grant(12, "new"))
            self.assertIsNone(grant(13, "root", self.now + 86400))
            self.assertTrue(grant(14, "new", self.now + 86400))

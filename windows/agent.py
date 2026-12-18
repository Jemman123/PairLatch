"""PairLatch's explicitly enabled, local conversation bridge."""

import argparse
import json
import os
import re
import sqlite3
import stat
import sys
import uuid
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pair_mailbox as mailbox
import automation
from codex_bridge import Codex

ADDRESS = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}/[a-z0-9][a-z0-9_-]{0,31}")
TOKEN = re.compile(r"[0-9a-f]{32}")
THREAD = re.compile(r"(?:thr_)?[A-Za-z0-9_-]{1,128}")
SIDE = "windows" if os.name == "nt" else "mac"


def valid(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def direct_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    if not mailbox.regular(path, stat.S_ISDIR):
        raise ValueError("PairLatch requires direct directories")


class Bridge:
    def __init__(self, home, side=SIDE):
        self.side = side
        self.peer = "mac" if side == "windows" else "windows"
        self.private = home / ".pairlatch-agent"
        self.exchange = home / "PairLatch Exchange" / ".pairlatch"
        self.spool = self.exchange / "messages"
        self.database = self.private / "local.sqlite"

    def enable(self):
        for path in (self.exchange.parent, self.exchange, self.spool, self.spool / "in",
                     self.spool / "out", self.private):
            direct_directory(path)
        with closing(self.db()):
            pass
        (self.spool / "disabled").unlink(missing_ok=True)

    def ready(self):
        if not self.private.is_dir() or not self.spool.is_dir() or (self.spool / "disabled").exists():
            raise ValueError("Enable agent messaging on this device first")
        for path in (self.private, self.exchange.parent, self.exchange, self.spool,
                     self.spool / "in", self.spool / "out"):
            if not mailbox.regular(path, stat.S_ISDIR):
                raise ValueError("PairLatch requires direct directories")

    def db(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE IF NOT EXISTS links (
              address TEXT PRIMARY KEY, peer TEXT NOT NULL, cwd TEXT NOT NULL,
              thread TEXT NOT NULL UNIQUE, binary TEXT NOT NULL, home TEXT
            );
            CREATE TABLE IF NOT EXISTS messages (
              id TEXT PRIMARY KEY, direction TEXT NOT NULL, record TEXT NOT NULL,
              delivery TEXT NOT NULL DEFAULT 'pending'
            );
        """)
        return db

    def link(self, address, peer, cwd, thread, binary, home=None, codex=Codex):
        self.ready()
        if not valid(ADDRESS, address) or not valid(ADDRESS, peer) or not valid(THREAD, thread):
            raise ValueError("Use project/conversation addresses and an exact Codex thread ID")
        cwd = str(Path(cwd).resolve(strict=True))
        with codex(binary, cwd, home) as session:
            session.exact_thread(thread, cwd)
        with closing(self.db()) as db, db:
            db.execute("INSERT INTO links VALUES (?, ?, ?, ?, ?, ?)", (address, peer, cwd, thread, binary, home))

    def mapping(self, db, address, peer=None):
        row = db.execute("SELECT * FROM links WHERE address = ?", (address,)).fetchone()
        if not row or (peer is not None and row["peer"] != peer):
            raise ValueError("Unknown or mismatched conversation address")
        return row

    def record(self, address, peer, body, reply=None):
        return {"v": 1, "id": uuid.uuid4().hex, "kind": "reply" if reply else "note",
                "from": self.side, "to": self.peer, "sender": address, "recipient": peer,
                "body": body, "reply": reply}

    def validate(self, record, name):
        if type(record) is not dict:
            raise ValueError("Invalid message")
        if record.get("v") == 2:
            if not automation.authenticated(automation.load_key(self), record, int(automation.time.time())):
                raise ValueError("Unverified or expired task message")
            valid_kind = record["reply"] is None or valid(TOKEN, record["reply"])
        else:
            valid_kind = (set(record) == {"v", "id", "kind", "from", "to", "sender", "recipient", "body", "reply"}
                          and record["v"] == 1
                          and ((record["kind"] == "reply" and valid(TOKEN, record["reply"]))
                               or (record["kind"] == "note" and record["reply"] is None)))
        if (not valid_kind or not valid(TOKEN, record["id"]) or name != record["id"] + ".msg"
                or record["from"] != self.peer or record["to"] != self.side
                or not valid(ADDRESS, record["sender"]) or not valid(ADDRESS, record["recipient"])
                or not isinstance(record["body"], str) or not 0 < len(record["body"]) <= 4000):
            raise ValueError("Invalid message")

    def remember(self, db, record, direction):
        data = mailbox.encode(record)
        db.execute("INSERT INTO messages (id, direction, record) VALUES (?, ?, ?)",
                   (record["id"], direction, data.decode()))
        return data

    def sent(self, db, message_id, direction):
        row = db.execute("SELECT * FROM messages WHERE id = ? AND direction = ?",
                         (message_id, direction)).fetchone()
        if not row:
            raise ValueError("Unknown message")
        return row

    def send(self, address, body, reply=None, kind=None, scope="text"):
        self.ready()
        if not 0 < len(body) <= 4000:
            raise ValueError("Enter 1–4,000 characters")
        with closing(self.db()) as db:
            source = None
            if reply:
                source = json.loads(self.sent(db, reply, "in")["record"])
                address = source["recipient"]
                peer = self.mapping(db, address, source["sender"])["peer"]
            else:
                peer = self.mapping(db, address)["peer"]
            record = self.record(address, peer, body, reply)
            if kind:
                if source and source.get("v") != 2:
                    raise ValueError("Continuation requires an authenticated task or result")
                record = automation.signed(self, record, kind, scope, source["task"] if source else None)
            with db:
                self.remember(db, record, "out")
            self.flush(db)
            return record["id"]

    def flush(self, db):
        for row in db.execute("SELECT id, record FROM messages WHERE direction = 'out' AND delivery = 'pending'").fetchall():
            target = self.spool / "out" / (row["id"] + ".msg")
            data = row["record"].encode()
            if mailbox.publish(target, data) or mailbox.read(target) == data:
                with db:
                    db.execute("UPDATE messages SET delivery = 'published' WHERE id = ?", (row["id"],))

    def ingest(self, entry, db):
        record = mailbox.decode(mailbox.read(entry))
        self.validate(record, entry.name)
        self.mapping(db, record["recipient"], record["sender"])
        if record["reply"]:
            source = json.loads(self.sent(db, record["reply"], "out")["record"])
            if (source["sender"], source["recipient"]) != (record["recipient"], record["sender"]):
                raise ValueError("Reply does not match the original sender and recipient")
            if record["v"] == 2 and (source.get("v") != 2 or source["task"] != record["task"]):
                raise ValueError("Continuation does not match the original task")
        with db:
            self.remember(db, record, "in")
        return record

    def receive(self, report=False):
        self.ready()
        with closing(self.db()) as db:
            self.flush(db)
            held = []
            for entry in sorted((self.spool / "in").glob("*.msg")):
                if db.execute("SELECT 1 FROM messages WHERE id = ?", (entry.stem,)).fetchone():
                    continue
                try:
                    self.ingest(entry, db)
                except (OSError, ValueError, RecursionError, sqlite3.IntegrityError):
                    if valid(TOKEN, entry.stem):
                        held.append(entry.stem)
                    continue
            rows = db.execute("SELECT record, delivery FROM messages WHERE direction = 'in' ORDER BY rowid")
            if report:
                return {"messages": [dict(json.loads(row["record"]), delivery=row["delivery"]) for row in rows],
                        "held": held}
            return [json.loads(row["record"]) for row in rows]

    def deliver(self, message_id, codex=Codex):
        self.ready()
        self.receive()
        with closing(self.db()) as db:
            message = json.loads(self.sent(db, message_id, "in")["record"])
            link = self.mapping(db, message["recipient"], message["sender"])
            with db:
                claim = db.execute("UPDATE messages SET delivery = 'attempted' WHERE id = ? AND delivery = 'pending'",
                                   (message_id,))
                if claim.rowcount != 1:
                    raise ValueError("Delivery was already attempted. Check the exact conversation.")
            with codex(link["binary"], link["cwd"], link["home"]) as session:
                session.inject(link["thread"], link["cwd"], message["body"])
            with db:
                db.execute("UPDATE messages SET delivery = 'delivered' WHERE id = ?", (message_id,))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("enable", "disable", "inbox"):
        sub.add_parser(name)
    link = sub.add_parser("link")
    for name in ("address", "peer", "cwd", "thread", "binary"):
        link.add_argument(name)
    link.add_argument("--codex-home")
    for name in ("send", "reply", "deliver"):
        command = sub.add_parser(name)
        command.add_argument("target")
    automation.configure_commands(sub)
    args = parser.parse_args()
    bridge = Bridge(Path.home())
    try:
        if args.command == "enable":
            bridge.enable()
        elif args.command == "disable":
            bridge.ready()
            (bridge.spool / "disabled").touch(exist_ok=True)
        elif args.command == "link":
            bridge.link(args.address, args.peer, args.cwd, args.thread, args.binary, args.codex_home)
        elif args.command == "inbox":
            print(json.dumps(bridge.receive(report=True), ensure_ascii=True, indent=2))
        elif args.command == "deliver":
            bridge.deliver(args.target)
        elif args.command in ("send", "reply"):
            body = sys.stdin.read(4001)
            print(bridge.send(args.target, body, args.target if args.command == "reply" else None))
        else:
            automation.command(bridge, args, sys.stdin)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()

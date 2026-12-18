"""Authenticated tasks, bounded automatic turns and event-driven delivery."""

import datetime
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import sqlite3
import stat
import sys
import time
from contextlib import closing
from pathlib import Path

import pair_mailbox as mailbox
from codex_bridge import Codex
from consent import read, view

TTL = 900
TASK_LIMIT = 4
DAY_LIMIT = 10
HEX = re.compile("[0-9a-f]{32}")
AUTH = re.compile("[0-9a-f]{64}")
FIELDS = {"v", "id", "kind", "from", "to", "sender", "recipient", "body", "reply",
          "task", "issued", "scope", "auth"}


def key_path(bridge):
    return bridge.private / "task.key"


def load_key(bridge):
    path = key_path(bridge)
    if not mailbox.regular(path) or path.stat().st_size != 64:
        raise ValueError("Invalid task authentication key")
    stored = path.read_text(encoding="ascii")
    if not AUTH.fullmatch(stored):
        raise ValueError("Invalid task authentication key")
    return bytes.fromhex(stored)


def set_key(bridge, secret):
    bridge.ready()
    if not AUTH.fullmatch(secret):
        raise ValueError("Enter the full 64-character task key")
    fd = os.open(key_path(bridge), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as stream:
        stream.write(secret)


def signature(key, purpose, record):
    return hmac.new(key, purpose + mailbox.encode(record), hashlib.sha256).hexdigest()


def signed(bridge, record, kind, scope="text", parent=None, now=None):
    record.update(v=2, kind=kind, task=parent or record["id"], scope=scope,
                  issued=int(time.time() if now is None else now))
    record["auth"] = signature(load_key(bridge), b"message\0", record)
    return record


def authenticated(key, record, now):
    if type(record) is not dict or set(record) - {"grant"} != FIELDS:
        return False
    mac = record["auth"]
    if (record["v"] != 2 or record["kind"] not in ("task", "result")
            or record["scope"] not in ("text", "review")
            or type(record["issued"]) is not int or not -30 <= now - record["issued"] <= TTL
            or not all(isinstance(record[field], str) and HEX.fullmatch(record[field]) for field in ("id", "task"))
            or not isinstance(mac, str) or not AUTH.fullmatch(mac)):
        return False
    if record["reply"] is None and (record["kind"] != "task" or record["task"] != record["id"]):
        return False
    plain = {k: v for k, v in record.items() if k not in {"auth", "grant"}}
    return hmac.compare_digest(mac, signature(key, b"message\0", plain))


def schema(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS policy (
          address TEXT PRIMARY KEY, wake INTEGER NOT NULL, reply INTEGER NOT NULL,
          model TEXT NOT NULL, short TEXT, long TEXT, cutoff INTEGER
        );
        CREATE TABLE IF NOT EXISTS grants (
          id TEXT PRIMARY KEY, task TEXT NOT NULL, day TEXT NOT NULL, grant TEXT
        );
    """)


def utc_day(now):
    return datetime.datetime.fromtimestamp(now, datetime.timezone.utc).date().isoformat()


def allowance(db, key, record, session, now):
    """Only the Windows relay mints grants, using one durable pair-wide ledger."""
    schema(db)
    day = utc_day(now)
    with db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT grant FROM grants WHERE id = ?", (record["id"],)).fetchone()
        if existing:
            return json.loads(existing[0]) if existing[0] else None
        grant = None
        counts = db.execute(
            "SELECT COUNT(CASE WHEN task = ? THEN 1 END), COUNT(CASE WHEN day = ? THEN 1 END) "
            "FROM grants WHERE grant IS NOT NULL", (record["task"], day)
        ).fetchone()
        if counts[0] < TASK_LIMIT and counts[1] < DAY_LIMIT and record["scope"] == "text":
            grant = {"message": record["id"], "auth": record["auth"], "day": day, "session": list(session)}
            grant["proof"] = signature(key, b"grant\0", grant)
        db.execute("INSERT INTO grants VALUES (?, ?, ?, ?)",
                   (record["id"], record["task"], day, json.dumps(grant) if grant else None))
        return grant


def stamp(bridge, data, session, inbound, now=None):
    now = int(time.time() if now is None else now)
    try:
        record = mailbox.decode(data)
        if not isinstance(record, dict) or record.get("v") != 2:
            return data
        if "grant" in record:
            record.pop("grant")
            data = mailbox.encode(record)
        key = load_key(bridge)
        if not authenticated(key, record, now):
            return data
        if bridge.side != "windows" or record["kind"] != "task":
            return data
        with closing(bridge.db()) as db:
            expected = (bridge.peer, bridge.side) if inbound else (bridge.side, bridge.peer)
            field, other = ("recipient", "sender") if inbound else ("sender", "recipient")
            if (record["from"], record["to"]) == expected:
                bridge.mapping(db, record[field], record[other])
                grant = allowance(db, key, record, session, now)
                if grant:
                    record["grant"] = grant
    except (OSError, ValueError, TypeError, RecursionError, sqlite3.Error):
        return data
    return mailbox.encode(record)


def active_session(bridge):
    if (bridge.exchange / "unpaired").exists() or (bridge.spool / "disabled").exists():
        return None
    windows = read(bridge.exchange / "windows.json")
    mac = read(bridge.exchange / "mac.json")
    if not windows or not mac or view(windows, mac) != "on":
        return None
    return [windows["id"], mac["id"]]


def granted(record, key, now, session):
    grant = record.get("grant")
    if not session or type(grant) is not dict or set(grant) != {"message", "auth", "day", "session", "proof"}:
        return False
    proof = grant["proof"]
    plain = {k: v for k, v in grant.items() if k != "proof"}
    return (record["kind"] == "task" and record["scope"] == "text"
            and grant["message"] == record["id"] and grant["auth"] == record["auth"]
            and grant["day"] == utc_day(now) and grant["session"] == session
            and isinstance(proof, str) and AUTH.fullmatch(proof)
            and hmac.compare_digest(proof, signature(key, b"grant\0", plain)))


def policy(bridge, address, wake, reply, model, short=None, long=None, cutoff=800):
    bridge.ready()
    if model in {"fixed", "rule"} and not short or model == "rule" and (not long or not 1 <= cutoff <= 4000):
        raise ValueError("Choose model IDs for this policy")
    with closing(bridge.db()) as db:
        schema(db)
        link = bridge.mapping(db, address)
        if wake and not link["home"]:
            raise ValueError("Wake needs a dedicated Codex home for this link")
        with db:
            db.execute("INSERT OR REPLACE INTO policy VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (address, wake, reply, model, short, long, cutoff))


def choose_model(session, selected, body):
    mode = selected["model"]
    if mode == "inherit":
        return None
    models = session.models()
    if mode == "default":
        choices = [item["model"] for item in models if item.get("isDefault")]
        if len(choices) == 1:
            return choices[0]
    else:
        model = selected["short"] if mode == "fixed" or len(body) <= selected["cutoff"] else selected["long"]
        if model in {item["model"] for item in models}:
            return model
    raise ValueError("The configured model is unavailable")


def process(bridge, codex=Codex, now=time.time, session_check=active_session):
    messages = bridge.receive()
    for message in messages:
        if message.get("kind") != "task":
            continue
        message_id = message["id"]
        with closing(bridge.db()) as db:
            schema(db)
            if bridge.sent(db, message_id, "in")["delivery"] != "pending":
                continue
            address = message["recipient"]
            try:
                key = load_key(bridge)
                link = bridge.mapping(db, address, message["sender"])
                def permission():
                    current = int(now())
                    selected = db.execute("SELECT * FROM policy WHERE address = ?", (address,)).fetchone()
                    if (selected and selected["wake"] and link["home"]
                            and authenticated(key, message, current)
                            and granted(message, key, current, session_check(bridge))):
                        return selected
                    return None
                selected = permission()
            except (OSError, ValueError):
                continue
            if not selected:
                continue
            with db:
                claimed = db.execute("UPDATE messages SET delivery = 'attempted' WHERE id = ? AND delivery = 'pending'",
                                     (message_id,))
                if claimed.rowcount != 1:
                    continue
            try:
                with codex(link["binary"], link["cwd"], link["home"], automated=True) as server:
                    model = choose_model(server, selected, message["body"])
                    answer = server.turn(link["thread"], link["cwd"], message["body"], model, permission)
                selected = permission()
                if selected and selected["reply"] and answer:
                    bridge.send(address, answer, reply=message_id, kind="result")
                with db:
                    db.execute("UPDATE messages SET delivery = 'delivered' WHERE id = ?", (message_id,))
            except (OSError, ValueError, sqlite3.Error):
                with db:
                    db.execute("UPDATE messages SET delivery = 'review' WHERE id = ?", (message_id,))


def watch(bridge):
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer
    from watchdog.observers.polling import PollingObserver

    bridge.ready()
    events = queue.Queue(maxsize=1)

    class Incoming(FileSystemEventHandler):
        def on_any_event(self, event):
            if event.event_type not in {"created", "moved", "modified"}:
                return
            changed = getattr(event, "dest_path", "") or event.src_path
            if Path(os.fsdecode(changed)).suffix == ".msg" and events.empty():
                try:
                    events.put_nowait(True)
                except queue.Full:
                    pass

    # macOS FSEvents can miss short-lived staging files renamed into the inbox
    # by the SFTP process. A directory snapshot detects the published names.
    observer = PollingObserver(timeout=1) if sys.platform == "darwin" else Observer()
    observer.schedule(Incoming(), str(bridge.spool / "in"), recursive=False)
    observer.start()
    try:
        process(bridge)
        while events.get():
            process(bridge)
    except KeyboardInterrupt:
        pass
    finally:
        observer.stop()
        observer.join()


def configure_commands(sub):
    key = sub.add_parser("task-key")
    key.add_argument("--import-key", action="store_true")
    for name in ("task", "continue"):
        cmd = sub.add_parser(name)
        cmd.add_argument("target")
        cmd.add_argument("--review", action="store_true")
    settings = sub.add_parser("policy")
    settings.add_argument("address")
    settings.add_argument("--wake", choices=("on", "off"), required=True)
    settings.add_argument("--reply", choices=("on", "off"), required=True)
    settings.add_argument("--model", choices=("inherit", "default", "fixed", "rule"), default="inherit")
    settings.add_argument("--short")
    settings.add_argument("--long")
    settings.add_argument("--cutoff", default=800, type=int)
    sub.add_parser("watch")


def command(bridge, args, stdin):
    if args.command == "task-key":
        secret = stdin.readline(66).strip() if args.import_key else secrets.token_hex(32)
        set_key(bridge, secret)
        if not args.import_key:
            print(secret)
    elif args.command == "policy":
        policy(bridge, args.address, args.wake == "on", args.reply == "on",
               args.model, args.short, args.long, args.cutoff)
    elif args.command == "watch":
        watch(bridge)
    else:
        continuing = args.command == "continue"
        print(bridge.send(args.target, stdin.read(4001), reply=args.target if continuing else None,
                          kind="task", scope="review" if args.review else "text"))

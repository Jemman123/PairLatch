"""Small bilateral consent protocol. Each participant owns exactly one record."""

import json
import os
import re
import secrets
import stat
import tempfile
import time
from pathlib import Path

TTL = 300
LIVE = 35
SKEW = 15


def transition(action="off", peer=None, previous=None, now=None):
    t = time.time() if now is None else now
    if action not in ("off", "ask", "yes"):
        raise ValueError("Invalid action")
    if action != "off":
        if not live(peer, t) or not valid(previous):
            raise ValueError("Connection unavailable")
        state = view(previous, peer, t)
        if (action == "ask" and state != "off") or (
            action == "yes" and state != "incoming"
        ):
            raise ValueError("Request changed or expired")
    return {
        "version": 1,
        "action": action,
        "id": secrets.token_hex(16),
        "target": peer["id"] if action != "off" else "",
        "prior": previous["id"] if action == "yes" else "",
        "at": int(t),
        "live": int(t),
    }


def valid(r):
    if type(r) is not dict or set(r) != {
        "version",
        "id",
        "action",
        "target",
        "prior",
        "at",
        "live",
    }:
        return False
    if (
        type(r["version"]) is not int
        or r["version"] != 1
        or r["action"] not in ("off", "ask", "yes")
    ):
        return False
    if any(type(r[k]) is not int or not 0 < r[k] < 10**11 for k in ("at", "live")):
        return False
    required = ["id"]
    if r["action"] != "off":
        required.append("target")
    if r["action"] == "yes":
        required.append("prior")
    for k in ("id", "target", "prior"):
        if k in required:
            if not isinstance(r[k], str) or not re.fullmatch("[0-9a-f]{32}", r[k]):
                return False
        elif r[k] != "":
            return False
    return True


def live(r, t):
    return valid(r) and -SKEW <= t - r["live"] < LIVE


def view(mine, other, t=None):
    t = time.time() if t is None else t
    if not live(mine, t) or not live(other, t):
        return "offline"
    for a, b, label in ((mine, other, "waiting"), (other, mine, "incoming")):
        if a["action"] != "ask":
            continue
        if (
            b["action"] == "yes"
            and b["target"] == a["id"]
            and b["prior"] == a["target"]
            and -SKEW <= b["at"] - a["at"] < TTL
        ):
            return "on"
        if a["target"] == b["id"] and -SKEW <= t - a["at"] < TTL:
            return label
    return "off"


def read(path):
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 1024 or info.st_nlink != 1:
            return None
        data = json.loads(path.read_bytes())
        return data if valid(data) else None
    except (ValueError, OSError, RecursionError):
        return None


def write(path, record):
    if not valid(record):
        raise ValueError("Invalid record")
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".update-")
    try:
        with os.fdopen(fd, "w", encoding="ascii") as file:
            json.dump(record, file, separators=(",", ":"))
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def prepare(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
        raise ValueError("Expected private directory")

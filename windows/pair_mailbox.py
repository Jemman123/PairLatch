"""Optional text mailbox, separate from file exchange folders."""

import json
import os
import re
import secrets
import stat
from pathlib import Path

LIMIT = 32768
NAME = re.compile(r"[0-9a-f]{32}\.msg")


def regular(path, kind=stat.S_ISREG):
    info = path.lstat()
    return kind(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400


def read(path):
    if not regular(path) or path.stat().st_nlink != 1 or path.stat().st_size > LIMIT:
        raise ValueError("Invalid mailbox record")
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("Mailbox record too large")
    return data


def publish(path, data):
    """Atomic publication with no replacement, including on macOS."""
    tmp = path.with_name("." + secrets.token_hex(16))
    try:
        with tmp.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            tmp.rename(path)
        else:
            os.link(tmp, path)
    except FileExistsError:
        return False
    finally:
        tmp.unlink(missing_ok=True)
    return True


def decode(data):
    return json.loads(data, parse_constant=lambda _: None)


def encode(record):
    data = json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()
    if len(data) > LIMIT:
        raise ValueError("Message is too large")
    return data


def remote_dir(sftp, path):
    return stat.S_ISDIR(sftp.lstat(path).st_mode) and sftp.normalize(path) == path


def remote_read(sftp, path):
    info = sftp.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT or sftp.normalize(path) != path:
        raise ValueError("Invalid remote mailbox record")
    with sftp.open(path, "rb") as stream:
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("Remote mailbox record too large")
    return data


def upload(sftp, path, data, check):
    try:
        return remote_read(sftp, path) == data
    except FileNotFoundError:
        pass
    tmp = path + "." + secrets.token_hex(16)
    with sftp.open(tmp, "wx") as stream:
        stream.write(data)
    try:
        sftp.chmod(tmp, 0o600)
        check(True)
        sftp.rename(tmp, path)
        return True
    finally:
        try:
            sftp.remove(tmp)
        except FileNotFoundError:
            pass


def relay(sftp, control, remote, check, authorize=lambda data, inbound: data):
    local = control / "messages"
    other = remote + "/messages"
    try:
        if not all(regular(path, stat.S_ISDIR) for path in (local, local / "out", local / "in")):
            return
        if not all(remote_dir(sftp, path) for path in (other, other + "/out", other + "/in")):
            return
    except FileNotFoundError:
        return
    if (local / "disabled").exists():
        return
    try:
        sftp.lstat(other + "/disabled")
        return
    except FileNotFoundError:
        pass
    for entry in list((local / "out").iterdir())[:100]:
        if not NAME.fullmatch(entry.name):
            continue
        try:
            data = read(entry)
            check(True)
            if upload(sftp, other + "/in/" + entry.name, authorize(data, False), check):
                entry.unlink()
        except (FileNotFoundError, FileExistsError, ValueError):
            continue
    for name in sftp.listdir(other + "/out")[:100]:
        if not NAME.fullmatch(name):
            continue
        try:
            path = other + "/out/" + name
            data = authorize(remote_read(sftp, path), True)
            target = local / "in" / name
            check(True)
            if publish(target, data) or read(target) == data:
                sftp.remove(path)
        except (FileNotFoundError, FileExistsError, ValueError):
            continue

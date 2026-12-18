"""Per-user, two-folder SFTP exchange. Uses no AI, file handlers or remote commands."""

import contextlib
import datetime
import hashlib
import json
import os
import secrets
import stat
import sys
import time
import unicodedata
from itertools import islice
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import client
import pair_mailbox
from automation import stamp
from agent import Bridge
import paramiko
from consent import prepare, read, valid, view, write
from pairing import diagnostic

BASE = client.LOCAL
CONTROL = BASE / ".pairlatch"

STATE = BASE / "Exchange status.json"
INTERVAL = 20
PROGRESS_NAME = "transfer-progress.json"
MAX_QUEUE_ROWS = 40
MAX_ARRIVAL_ROWS = 30
SKIP = (
    ".part",
    ".tmp",
    ".crdownload",
    ".download",
    ".partial",
    ".lnk",
    ".url",
    ".scf",
    ".library-ms",
    ".search-ms",
)


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def status(message, **details):
    tmp = BASE / (".state-" + secrets.token_hex(8))
    try:
        with tmp.open("x", encoding="utf-8") as f:
            json.dump(dict(status=message, checked=now(), **details), f, indent=2)
        os.replace(tmp, STATE)
    except OSError:
        tmp.unlink(missing_ok=True)


class TransferProgress:
    """Publish display-only snapshots locally and to the paired Mac during sync."""

    def __init__(self):
        self.queue = {}
        self.active = None
        self.arrivals = []
        self.last_report = 0
        self.remote = None
        self.session = None

    def attach(self, sftp, session):
        self.remote = sftp
        self.session = session

    @staticmethod
    def row(key, size, state, copied=0, arrived=None):
        folder, name = key
        return dict(direction=folder, name=name, size=size, state=state,
                    copied=copied, arrived=arrived)

    def report(self, force=False):
        timestamp = time.monotonic()
        if not force and timestamp - self.last_report < 0.4:
            return
        self.last_report = timestamp
        active_key = (self.active["direction"], self.active["name"]) if self.active else None
        queued = ((key, signature) for key, signature in self.queue.items() if key != active_key)
        rows = [self.active] if self.active is not None else []
        rows.extend(self.row(key, signature[0], "queued")
                    for key, signature in islice(queued, MAX_QUEUE_ROWS))
        rows.extend(self.arrivals)
        queued_count = len(self.queue) - (active_key in self.queue)
        payload = json.dumps(dict(version=1, updated=int(time.time()), queued=queued_count,
                                  rows=rows, session=self.session), ensure_ascii=False).encode("utf-8")
        target = CONTROL / PROGRESS_NAME
        temp = CONTROL / (".progress-" + secrets.token_hex(12))
        try:
            with temp.open("xb") as stream:
                stream.write(payload)
            os.replace(temp, target)
        except OSError:
            with contextlib.suppress(OSError):
                temp.unlink(missing_ok=True)
        if self.remote is not None:
            self.publish_remote(payload)

    def publish_remote(self, payload):
        root = client.REMOTE + "/.pairlatch/"
        temp = root + ".progress-" + secrets.token_hex(12)
        created = False
        try:
            with self.remote.open(temp, "wx") as stream:
                created = True
                stream.write(payload)
            self.remote.posix_rename(temp, root + PROGRESS_NAME)
        except (OSError, EOFError, paramiko.SSHException):
            if created:
                with contextlib.suppress(OSError, EOFError, paramiko.SSHException):
                    self.remote.remove(temp)
            # Older restricted helpers can still transfer files. Retry at the next connection.
            self.remote = None

    def copying(self, key, size, copied, *, force=False):
        self.active = self.row(key, size, "transferring", min(copied, size))
        self.report(force)

    def keepalive(self):
        if time.monotonic() - self.last_report >= 5:
            self.report(True)

    def finish(self, key, size, arrived):
        self.active = None
        if arrived:
            self.arrivals = [self.row(key, size, "arrived", size, now())] + [
                row for row in self.arrivals if (row["direction"], row["name"]) != key
            ][:MAX_ARRIVAL_ROWS - 1]
        self.report(True)

    def pause(self):
        self.remote = None
        self.session = None
        self.queue = {}
        self.active = None
        self.report(True)


def eligible(name):
    lower = name.casefold()
    return (
        client.safe_name(name)
        and not lower.startswith("~$")
        and not lower.endswith(SKIP)
        and lower not in ("desktop.ini", "thumbs.db", "autorun.inf")
    )


def canonical(name):
    return unicodedata.normalize("NFC", name).casefold()


def regular_local(path):
    return client.direct_local(path, stat.S_ISREG) and path.lstat().st_nlink == 1


def remote_file(sftp, path):
    info = sftp.lstat(path)
    if not stat.S_ISREG(info.st_mode) or sftp.normalize(path) != path:
        raise ValueError("Remote entry changed")
    return info.st_size, info.st_mtime


def local_file(path):
    if not regular_local(path):
        raise ValueError("Local entry changed")
    info = path.lstat()
    return info.st_size, info.st_mtime_ns


def transfer(sftp, folder, name, fingerprint, check, progress=None):
    check(True)
    local = BASE / folder / name
    remote = f"{client.REMOTE}/{folder}/{name}"
    transient = ".exchange-" + secrets.token_hex(16) + ".part"
    sha = hashlib.sha256()
    copied = 0

    def advance(count):
        nonlocal copied
        copied += count
        if progress is not None:
            progress.copying((folder, name), fingerprint[0], copied, force=copied >= fingerprint[0])

    def verify_check():
        check()
        if progress is not None:
            progress.keepalive()

    if folder == client.INCOMING:
        tmp = local.with_name(transient)
        if remote_file(sftp, remote) != fingerprint:
            return False
        with tmp.open("xb") as output:
            temporary = True
            try:
                with sftp.open(remote, "rb") as source:
                    while chunk := source.read(256 * 1024):
                        check()
                        sha.update(chunk)
                        output.write(chunk)
                        advance(len(chunk))
                output.flush()
                os.fsync(output.fileno())
                output.close()
                if (
                    remote_file(sftp, remote) != fingerprint
                    or tmp.stat().st_size != fingerprint[0]
                ):
                    return False
                check(True)
                if sha.hexdigest() != client.digest_local(tmp):
                    raise ValueError("Download verification failed")
                check(True)
                if os.name == "nt":
                    tmp.rename(local)
                else:
                    os.link(tmp, local)
                    tmp.unlink()
                temporary = False
            finally:
                output.close()
                if temporary:
                    tmp.unlink(missing_ok=True)
    else:
        tmp = f"{client.REMOTE}/{folder}/{transient}"
        if local_file(local) != fingerprint:
            return False
        output = sftp.open(tmp, "wx")
        published = False
        try:
            with output, local.open("rb") as source:
                while chunk := source.read(256 * 1024):
                    check()
                    sha.update(chunk)
                    output.write(chunk)
                    advance(len(chunk))
            sftp.chmod(tmp, 0o600)
            if (
                local_file(local) != fingerprint
                or remote_file(sftp, tmp)[0] != fingerprint[0]
            ):
                return False
            if remote_hash(sftp, tmp, verify_check) != sha.hexdigest():
                raise ValueError("Upload verification failed")
            # Standard SFTP rename refuses an existing destination.
            check(True)
            sftp.rename(tmp, remote)
            published = True
        finally:
            if not published:
                with contextlib.suppress(OSError, EOFError, paramiko.SSHException):
                    sftp.remove(tmp)
    return True


def scan(sftp, previous, totals, check, progress=None):
    current, issues = {}, []
    if BASE != client.LOCAL.resolve() or not client.direct_local(BASE, stat.S_ISDIR):
        raise ValueError("Local folder changed")
    for folder in (client.INCOMING, client.OUTGOING):
        local = BASE / folder
        remote = f"{client.REMOTE}/{folder}"
        if not client.direct_local(local, stat.S_ISDIR):
            raise ValueError("Local directory changed")
        if (
            not stat.S_ISDIR(sftp.lstat(remote).st_mode)
            or sftp.normalize(remote) != remote
        ):
            raise ValueError("Remote directory changed")
        entries = sftp.listdir_attr(remote)
        local_entries = list(local.iterdir())
        if folder == client.INCOMING:
            existing = {canonical(p.name) for p in local_entries}
            candidates = (
                (r.filename, (r.st_size, r.st_mtime))
                for r in entries
                if stat.S_ISREG(r.st_mode)
            )
        else:
            existing = {canonical(r.filename) for r in entries}
            candidates = ((p.name, None) for p in local_entries if regular_local(p))
        for name, signature in candidates:
            check()
            if not eligible(name) or canonical(name) in existing:
                continue
            key = (folder, name)
            try:
                if signature is None:
                    signature = local_file(local / name)
                current[key] = signature
            except (PermissionError, FileNotFoundError, ValueError) as exc:
                issues.append(type(exc).__name__)
    if progress is not None:
        progress.queue = current
        progress.report(True)
    published = set()
    for key, signature in list(current.items()):
        folder, name = key
        normalized = (folder, canonical(name))
        if normalized in published:
            del current[key]
            continue
        if previous.get(key) != signature:
            continue
        try:
            if progress is not None:
                progress.copying(key, signature[0], 0, force=True)
            arrived = transfer(sftp, folder, name, signature, check, progress)
            if arrived:
                published.add(normalized)
                del current[key]
                totals[folder] += 1
                totals["last_transfer"] = now()
            if progress is not None:
                progress.finish(key, signature[0], arrived)
        except (PermissionError, FileExistsError, FileNotFoundError, ValueError) as exc:
            issues.append(type(exc).__name__)
            if progress is not None:
                progress.finish(key, signature[0], False)
    if progress is not None:
        progress.report(True)
    status(
        "Waiting for stable files" if current else "Connected",
        pending=len(current),
        warnings=issues[:3],
        **totals,
    )
    return current


class Halt(Exception):
    pass


def remote_hash(sftp, path, check):
    digest = hashlib.sha256()
    with sftp.open(path, "rb") as reader:
        while chunk := reader.read(256 * 1024):
            check()
            digest.update(chunk)
    return digest.hexdigest()


class Gate:
    def __init__(self, sftp):
        self.sftp = sftp
        self.remote = client.REMOTE + "/.pairlatch"
        self.sent = self.received = None
        self.last = 0
        self.session = None

    def exchange(self):
        if (CONTROL / "unpaired").exists():
            raise Halt
        sftp = self.sftp
        if (
            not stat.S_ISDIR(sftp.lstat(self.remote).st_mode)
            or sftp.normalize(self.remote) != self.remote
        ):
            raise ValueError("Invalid control directory")
        mine = read(CONTROL / "windows.json")
        if not mine:
            raise Halt
        if mine != self.sent:
            tmp = self.remote + "/.put-" + secrets.token_hex(12)
            with sftp.open(tmp, "wx") as stream:
                stream.write(json.dumps(mine).encode("ascii"))
            sftp.chmod(tmp, 0o600)
            sftp.posix_rename(tmp, self.remote + "/windows.json")
            self.sent = mine
        path = self.remote + "/mac.json"
        if remote_file(sftp, path)[0] > 1024:
            raise Halt
        with sftp.open(path, "rb") as stream:
            other = json.loads(stream.read(1025))
        if not valid(other):
            raise Halt
        if other != self.received:
            write(CONTROL / "mac.json", other)
            self.received = other
        self.last = time.monotonic()
        state = view(mine, other)
        return state, (mine["id"], other["id"])

    def check(self, force=False):
        if not force and time.monotonic() - self.last < 0.5:
            return
        state, ids = self.exchange()
        if state != "on" or ids != self.session:
            raise Halt


def expired_panel():
    mine = read(CONTROL / "windows.json")
    return bool(mine and time.time() - mine["live"] > 65)


def worker():
    prepare(CONTROL)
    # A restarted panel must not leave a second transport running.
    import msvcrt

    lock = (CONTROL / "transport.lock").open("a+b")
    lock.seek(0)
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return
    delay = 2
    bridge = Bridge(BASE.parent, "windows")
    totals = {"To-Mac": 0, "To-Windows": 0}
    progress = TransferProgress()
    progress.pause()
    while True:
        if expired_panel():
            return
        try:
            with client.connect() as sftp:
                gate = Gate(sftp)
                previous, next_scan, last = {}, 0, None
                while True:
                    if expired_panel():
                        return
                    state, ids = gate.exchange()
                    delay = 2
                    if state != last:
                        status(state, **totals)
                        last = state
                    if state == "on":
                        if gate.session != ids:
                            previous, next_scan, gate.session = {}, 0, ids
                            progress.attach(sftp, ids)
                        pair_mailbox.relay(sftp, CONTROL, gate.remote, gate.check,
                                           lambda data, inbound: stamp(bridge, data, gate.session, inbound))
                        if time.monotonic() >= next_scan:
                            gate.check(True)
                            previous = scan(sftp, previous, totals, gate.check, progress)
                            next_scan = time.monotonic() + (3 if previous else INTERVAL)
                    elif gate.session is not None:
                        gate.session = None
                        progress.pause()
                    time.sleep(2)
        except Halt:
            progress.pause()
            status("Paused", **totals)
            time.sleep(1)
        except (
            OSError,
            EOFError,
            ValueError,
            RecursionError,
            paramiko.SSHException,
        ) as error:
            progress.pause()
            status(
                "Reconnecting",
                error=diagnostic(error),
                retry_seconds=delay,
                **totals,
            )
            time.sleep(delay)
            delay = min(delay * 2, 30)


if __name__ == "__main__":
    worker()

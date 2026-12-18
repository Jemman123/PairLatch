"""Local Windows settings and the SFTP connection for one trusted Mac."""

import hashlib
import json
import re
import stat
from contextlib import contextmanager
from pathlib import Path

import paramiko

LOCAL = Path.home() / "PairLatch Exchange"
INCOMING = "To-Windows"
OUTGOING = "To-Mac"
REMOTE = None  # Resolved once per connection by the single worker.


def safe_name(name):
    """Only accept a single portable filename, even on a case-sensitive host."""
    if (
        not isinstance(name, str)
        or not name
        or name.startswith(".")
        or name.endswith((" ", "."))
    ):
        return False
    if re.search(r'[\x00-\x1f\x7f<>:"/\\|?*\ud800-\udfff]', name):
        return False
    stem = name.split(".", 1)[0].rstrip().upper()
    reserved = {"CON", "NUL", "PRN", "AUX", "CONIN$", "CONOUT$"}
    if stem in reserved or re.fullmatch(r"(COM|LPT)[0-9¹²³]", stem):
        return False
    return len(name.encode("utf-8")) <= 255


def direct_local(path, kind):
    info = path.lstat()
    return kind(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & 0x400)


def digest_local(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


class Unpaired(ValueError):
    pass


def read_settings(path):
    if not direct_local(path, stat.S_ISREG) or path.stat().st_size > 2048:
        raise ValueError("Expected a small local settings file")
    record = json.loads(path.read_text(encoding="utf-8-sig"))
    return record


def endpoint(host, user):
    if not isinstance(host, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", host
    ):
        raise ValueError("Expected an IPv4 address or DNS name")
    if not isinstance(user, str) or not re.fullmatch(
        r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,63}", user
    ):
        raise ValueError("Expected a short account name")
    return host, user


def settings():
    record = read_settings(LOCAL / "connection.json")
    if type(record) is not dict or set(record) != {"host", "user"}:
        raise ValueError("Use just host and user")
    return endpoint(record["host"], record["user"])


def enabled(control=None):
    marker = (control if control is not None else LOCAL / ".pairlatch") / "unpaired"
    if marker.exists() or marker.is_symlink():
        raise Unpaired()


@contextmanager
def connect():
    global REMOTE
    enabled()
    root = LOCAL / ".pairlatch"
    guided = root / "connection.json"
    with paramiko.SSHClient() as ssh:
        if guided.exists() or guided.is_symlink():
            from pairing import public_key

            record = read_settings(guided)
            if type(record) is not dict or set(record) != {"host", "user", "key"}:
                raise ValueError("Invalid guided pairing")
            host, user = endpoint(record["host"], record["user"])
            ssh.get_host_keys().add(host, "ssh-ed25519", public_key(record["key"]))
            key = root / "windows-transfer.key"
        else:
            host, user = settings()
            known = LOCAL / "known_hosts"
            if not direct_local(known, stat.S_ISREG):
                raise ValueError("Expected regular host pin file")
            ssh.load_host_keys(str(known))
            key = Path.home() / ".ssh" / "pairlatch_ed25519"
        if not direct_local(key, stat.S_ISREG):
            raise ValueError("Expected a regular transfer key")
        ssh.set_missing_host_key_policy(paramiko.RejectPolicy())
        pins = ssh.get_host_keys().lookup(host)
        if not pins or set(pins.keys()) != {"ssh-ed25519"}:
            raise ValueError("Pin the Mac ED25519 host key first")
        ssh.connect(
            host,
            username=user,
            pkey=paramiko.Ed25519Key.from_private_key_file(str(key)),
            look_for_keys=False,
            allow_agent=False,
            timeout=10,
            banner_timeout=10,
            auth_timeout=10,
            channel_timeout=15,
        )
        with ssh.open_sftp() as sftp:
            sftp.get_channel().settimeout(15)
            root = sftp.normalize(".").rstrip("/") + "/PairLatch Exchange"
            if (
                not stat.S_ISDIR(sftp.lstat(root).st_mode)
                or sftp.normalize(root) != root
            ):
                raise ValueError("Check the Mac exchange directory")
            REMOTE = root
            try:
                yield sftp
            finally:
                REMOTE = None

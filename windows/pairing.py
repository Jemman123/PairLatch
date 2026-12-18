"""Guided pairing for an explicitly verified Mac host key."""

import base64
import hashlib
import json
import os
import socket
import stat
import sys
from pathlib import Path

import paramiko
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding, NoEncryption, PrivateFormat, PublicFormat,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import client


def public_key(line):
    parts = line.split()
    if len(parts) < 2 or parts[0] != "ssh-ed25519":
        raise ValueError("Expected an ED25519 public key")
    raw = base64.b64decode(parts[1], validate=True)
    key = paramiko.Ed25519Key(data=raw)
    if key.asbytes() != raw:
        raise ValueError("Invalid public key")
    return key


def fingerprint(key):
    return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")


def directory():
    root = client.LOCAL / ".pairlatch"
    if not all(client.direct_local(p, stat.S_ISDIR) for p in (client.LOCAL, root)):
        raise ValueError("Check the PairLatch directories")
    return root


def create_key(root):
    path = root / "windows-transfer.key"
    try:
        private = Ed25519PrivateKey.generate()
        with path.open("xb") as stream:
            stream.write(private.private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption()))
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        if not client.direct_local(path, stat.S_ISREG):
            raise ValueError("Invalid transfer key path")
    return paramiko.Ed25519Key.from_private_key_file(str(path))


def pair(record, verified):
    if type(record) is not dict or set(record) != {"host", "user", "key"}:
        raise ValueError("Paste the pairing details from your Mac")
    client.endpoint(record["host"], record["user"])
    key = public_key(record["key"])
    if fingerprint(key) != verified.strip():
        raise ValueError("Fingerprint mismatch. Compare with the fingerprint shown on the Mac.")
    root = directory()
    path = root / "connection.json"
    if path.exists():
        if not client.direct_local(path, stat.S_ISREG) or json.loads(path.read_text()) != record:
            raise ValueError("Unpair before changing the pinned Mac")
    else:
        with path.open("x", encoding="ascii") as stream:
            json.dump(record, stream, ensure_ascii=True)
    key = create_key(root)
    (root / "unpaired").unlink(missing_ok=True)
    return 'restrict,command="internal-sftp" ssh-ed25519 ' + key.get_base64() + " pairlatch"


def unpair():
    root = directory()
    (root / "unpaired").touch(exist_ok=True)
    for name in ("connection.json", "windows-transfer.key"):
        (root / name).unlink(missing_ok=True)
    return "Unpaired on this PC. Remove the corresponding authorized key on the Mac."


def diagnostic(error):
    if isinstance(error, client.Unpaired):
        return "Pairing is disabled on this PC."
    if isinstance(error, paramiko.BadHostKeyException):
        return "Mac host key changed. Verify the fingerprint on the Mac before pairing again."
    if isinstance(error, paramiko.AuthenticationException):
        return "Mac rejected the transfer key. Check Remote Login and the authorized key."
    if isinstance(error, socket.gaierror):
        return "Mac address could not be resolved. Check the address and local network."
    if isinstance(error, (TimeoutError, ConnectionError, paramiko.ssh_exception.NoValidConnectionsError)):
        return "Mac is unreachable on SSH port 22. Check Remote Login, sleep and the local network."
    if isinstance(error, FileNotFoundError):
        return "Pairing details or exchange folders are missing. Open Setup on both computers."
    return "Connection failed. Check pairing details and the Mac exchange folder."


def main():
    request = json.loads(sys.stdin.readline(8192))
    try:
        if request["action"] == "pair":
            return pair(json.loads(request["details"]), request["fingerprint"])
        if request["action"] == "unpair":
            return unpair()
        if request["action"] == "check":
            try:
                with client.connect():
                    return "Host verified, transfer key accepted and Mac exchange folder reachable."
            except (OSError, EOFError, ValueError, paramiko.SSHException) as error:
                return diagnostic(error)
        raise ValueError("Unknown setup action")
    except (ValueError, TypeError, AttributeError, paramiko.SSHException) as error:
        return "Setup could not finish. " + (str(error) if isinstance(error, ValueError) else "Check the pairing fields.")
    except OSError:
        return "Setup could not save. Check local folder access."


if __name__ == "__main__":
    print(main())

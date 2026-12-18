"""Test both sides using temporary directories and a small SFTP stand-in."""

import importlib.util
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import client
import pair_mailbox
import paramiko
from consent import read, transition, write


class Local:
    lstat = staticmethod(os.lstat)
    open = staticmethod(lambda p, m: open(p, "xb" if m == "wx" else m))  # noqa: SIM115
    normalize = staticmethod(lambda p: p)
    chmod = staticmethod(os.chmod)
    remove = staticmethod(os.remove)
    posix_rename = staticmethod(os.replace)
    listdir = staticmethod(os.listdir)

    def rename(self, a, b):
        if Path(b).exists():
            raise FileExistsError
        os.rename(a, b)

    def listdir_attr(self, root):
        return [
            types.SimpleNamespace(
                filename=p.name,
                st_mode=p.lstat().st_mode,
                st_mtime=p.lstat().st_mtime,
                st_size=p.lstat().st_size,
            )
            for p in Path(root).iterdir()
        ]


class Integration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.mac = Path(tmp.name).resolve() / "mac"
        self.win = self.mac.parent / "pc"
        for base in (self.mac, self.win):
            for n in (".pairlatch", "To-Mac", "To-Windows"):
                (base / n).mkdir(parents=True)
        self.local = self.win / ".pairlatch/windows.json"
        self.remote = self.mac / ".pairlatch/mac.json"
        c = types.SimpleNamespace(
            LOCAL=self.win,
            REMOTE=str(self.mac),
            INCOMING="To-Windows",
            OUTGOING="To-Mac",
            safe_name=client.safe_name,
            direct_local=client.direct_local,
            digest_local=client.digest_local,
        )
        spec = importlib.util.spec_from_file_location(
            "transport", Path(__file__).with_name("transport.py")
        )
        t = importlib.util.module_from_spec(spec)
        with (
            patch.dict(sys.modules, {"client": c}),
            patch.object(sys, "path", sys.path[:]),
        ):
            spec.loader.exec_module(t)
        self.t = t
        t.BASE = self.win
        t.CONTROL = self.local.parent
        t.STATE = self.win / "state"
        self.s = Local()
        self.g = t.Gate(self.s)
        self.totals = {"To-Windows": 0, "To-Mac": 0}
        write(self.local, transition())
        write(self.remote, transition())

    def start(self, a, b):
        write(a, transition("ask", read(b), read(a)))
        self.assertIn(self.g.exchange()[0], ("incoming", "waiting"))
        with self.assertRaises(self.t.Halt):
            self.g.check(True)
        write(b, transition("yes", read(a), read(b)))
        mode, self.g.session = self.g.exchange()
        self.assertEqual(mode, "on")

    def test_controls_and_copy(self):
        for first, second in ((self.local, self.remote), (self.remote, self.local)):
            self.start(first, second)
            for source, folder in ((self.win, "To-Mac"), (self.mac, "To-Windows")):
                (source / folder / "note.txt").write_text("v1")

            def scan(prev):
                return self.t.scan(self.s, prev, self.totals, self.g.check)

            first_pass = scan({})
            self.assertFalse(scan(first_pass))
            for root in (self.win, self.mac):
                for folder in ("To-Windows", "To-Mac"):
                    self.assertEqual((root / folder / "note.txt").read_text(), "v1")
            (self.win / "To-Mac/note.txt").write_text("v2")
            self.assertFalse(scan({}))
            self.assertEqual((self.mac / "To-Mac/note.txt").read_text(), "v1")
            write(second, transition())
            with self.assertRaises(self.t.Halt):
                self.g.check(True)

    def test_abort_during_transfer(self):
        for stopper in (self.remote, self.local):
            for sender, receiver, folder in (
                (self.mac, self.win, "To-Windows"),
                (self.win, self.mac, "To-Mac"),
            ):
                self.start(self.local, self.remote)
                p = sender / folder / "test.bin"
                p.write_bytes(os.urandom(700000))
                checks = []

                def check(force=False, checks=checks, stopper=stopper):
                    checks.append(1)
                    if len(checks) == 3:
                        write(stopper, transition())
                    self.g.check(True)

                signature = (
                    self.t.local_file(p)
                    if sender == self.win
                    else self.t.remote_file(self.s, f"{self.t.client.REMOTE}/{folder}/{p.name}")
                )
                with self.assertRaises(self.t.Halt):
                    self.t.transfer(self.s, folder, p.name, signature, check)
                self.assertFalse(list((receiver / folder).iterdir()))
                self.assertEqual(p.stat().st_size, 700000)

    def test_revoked_approval_never_reused(self):
        self.start(self.remote, self.local)
        write(self.local, transition())
        write(self.remote, transition("ask", read(self.local), read(self.remote)))
        write(self.local, transition("yes", read(self.remote), read(self.local)))
        with self.assertRaises(self.t.Halt):
            self.g.check(True)

    def test_skips_partial_files_and_links(self):
        self.start(self.remote, self.local)
        for folder in [self.mac / "To-Windows", self.win / "To-Mac"]:
            for name in ("draft.part", ".hidden", "shortcut.lnk", "desktop.ini"):
                (folder / name).write_text("unfinished")
            if os.name == "posix":
                (folder / "link.txt").symlink_to(folder / "draft.part")
        self.assertEqual(self.t.scan(self.s, {}, self.totals, self.g.check), {})

    def test_mailbox_relay_respects_two_sided_consent(self):
        local = self.win / ".pairlatch/messages"
        remote = self.mac / ".pairlatch/messages"
        for spool in (local, remote):
            for folder in ("in", "out"):
                (spool / folder).mkdir(parents=True)
        name = "a" * 32 + ".msg"
        other = "b" * 32 + ".msg"
        (local / "out" / name).write_bytes(b"synthetic windows message")
        (remote / "out" / other).write_bytes(b"synthetic mac message")
        (remote / "in" / name).write_bytes(b"existing")

        def relay():
            pair_mailbox.relay(self.s, self.t.CONTROL, self.g.remote, self.g.check)

        with self.assertRaises(self.t.Halt):
            relay()
        self.start(self.remote, self.local)
        (remote / "disabled").touch()
        relay()
        self.assertFalse((local / "in" / other).exists())
        (remote / "disabled").unlink()
        relay()
        self.assertEqual((remote / "in" / name).read_bytes(), b"existing")
        self.assertEqual((local / "in" / other).read_bytes(), b"synthetic mac message")
        self.assertTrue((local / "out" / name).exists())
        self.assertFalse((remote / "out" / other).exists())
        (remote / "in" / name).unlink()
        relay()
        self.assertEqual((remote / "in" / name).read_bytes(), b"synthetic windows message")
        self.assertFalse((local / "out" / name).exists())


class SubsystemPipe:
    def __init__(self, process):
        self.process = process

    def send(self, data):
        return self.process.stdin.write(data)

    def recv(self, size):
        return self.process.stdout.read(size)

    def get_name(self):
        return "local-openssh"

    def close(self):
        self.process.stdin.close()
        self.process.stdout.close()


SFTP_SERVER = (Path(os.environ.get("WINDIR", "C:/Windows")) / "System32/OpenSSH/sftp-server.exe"
               if os.name == "nt" else Path("/usr/libexec/sftp-server"))


@unittest.skipUnless(SFTP_SERVER.is_file(), "Local OpenSSH SFTP subsystem")
class OpenSSH(Integration):
    """Speak real SFTP over a private socket pair. No SSH login, port or user data."""

    def setUp(self):
        super().setUp()
        server = subprocess.Popen(
            [str(SFTP_SERVER), "-d", "."], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            cwd=self.mac, bufsize=0, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        def stop():
            try:
                server.wait(timeout=3)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()

        self.addCleanup(stop)
        self.s = paramiko.SFTPClient(SubsystemPipe(server))
        self.addCleanup(self.s.close)
        self.t.client.REMOTE = self.s.normalize(".")
        self.g = self.t.Gate(self.s)
        self.g = self.t.Gate(self.s)

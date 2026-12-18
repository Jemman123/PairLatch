"""Test both sides using temporary directories and a small SFTP stand-in."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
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
    mac_folder = "mac"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.mac = Path(tmp.name).resolve() / self.mac_folder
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

    def test_progress_reports_queue_bytes_and_published_arrivals(self):
        self.start(self.local, self.remote)
        paths = {
            "To-Mac": (self.win / "To-Mac/large.txt", self.mac / "To-Mac/large.txt"),
            "To-Windows": (self.mac / "To-Windows/empty.txt", self.win / "To-Windows/empty.txt"),
        }
        paths["To-Mac"][0].write_bytes(b"x" * 700000)
        paths["To-Windows"][0].touch()
        progress = self.t.TransferProgress()
        progress.attach(self.s, self.g.session)
        snapshots = []
        feed = self.t.CONTROL / self.t.PROGRESS_NAME
        original = progress.report

        def record(force=False):
            original(True)
            snapshot = json.loads(feed.read_bytes())
            for row in snapshot["rows"]:
                if row["state"] == "arrived":
                    self.assertTrue(paths[row["direction"]][1].is_file())
                    self.assertIsNotNone(row["arrived"])
            snapshots.append(snapshot)

        remote_hash = self.t.remote_hash
        refreshed_during_verification = []

        def slow_hash(sftp, file, check):
            # Simulate a verification that outlasts the native UI's freshness window.
            progress.last_report = time.monotonic() - 36
            before = len(snapshots)
            check()
            self.assertGreater(len(snapshots), before)
            active = snapshots[-1]["rows"][0]
            self.assertEqual(active["state"], "transferring")
            self.assertEqual(active["copied"], active["size"])
            refreshed_during_verification.append(active["direction"])
            return remote_hash(sftp, file, check)

        with (patch.object(progress, "report", record),
              patch.object(self.t, "remote_hash", slow_hash)):
            waiting = self.t.scan(self.s, {}, self.totals, self.g.check, progress)
            self.assertEqual(len(waiting), 2)
            self.assertEqual(snapshots[0]["queued"], 2)
            self.assertFalse(self.t.scan(self.s, waiting, self.totals, self.g.check, progress))

        self.assertTrue(any(0 < row["copied"] < row["size"]
                            for snap in snapshots for row in snap["rows"]
                            if row["state"] == "transferring"))
        self.assertEqual(refreshed_during_verification, ["To-Mac"])
        final = snapshots[-1]
        self.assertEqual(final["queued"], 0)
        self.assertEqual({row["direction"] for row in final["rows"]}, set(paths))
        self.assertTrue(all(row["state"] == "arrived" for row in final["rows"]))
        self.assertEqual((self.mac / ".pairlatch" / self.t.PROGRESS_NAME).read_bytes(), feed.read_bytes())
        progress.pause()
        after_pause = json.loads(feed.read_bytes())
        self.assertIsNone(after_pause["session"])
        self.assertEqual(after_pause["rows"], final["rows"])

    def test_files_transfer_with_older_progress_endpoint(self):
        self.start(self.local, self.remote)
        path = self.win / "To-Mac/note.txt"
        path.write_text("synthetic fixture")
        progress = self.t.TransferProgress()
        progress.attach(self.s, self.g.session)
        original = self.s.posix_rename

        def no_progress(source, target):
            if target.endswith(self.t.PROGRESS_NAME):
                raise PermissionError
            return original(source, target)

        with patch.object(self.s, "posix_rename", side_effect=no_progress):
            waiting = self.t.scan(self.s, {}, self.totals, self.g.check, progress)
            self.assertFalse(self.t.scan(self.s, waiting, self.totals, self.g.check, progress))
        self.assertEqual((self.mac / "To-Mac/note.txt").read_bytes(), path.read_bytes())
        self.assertTrue(progress.arrivals)
        self.assertIsNone(progress.remote)
        self.assertFalse(list((self.mac / ".pairlatch").glob(".progress-*")))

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


@unittest.skipUnless(sys.platform == "darwin", "macOS restricted SFTP command")
class RestrictedSFTP(Integration):
    mac_folder = "PairLatch Exchange"

    def setUp(self):
        super().setUp()
        server = Path(__file__).resolve().parents[1] / "mac" / "restricted_sftp.py"
        proc = subprocess.Popen(
            [sys.executable, "-I", str(server), str(self.mac)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
        )

        def stop():
            try:
                self.assertEqual(proc.wait(timeout=3), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()

        pipe = SubsystemPipe(proc)
        self.addCleanup(stop)
        self.addCleanup(pipe.close)
        self.s = paramiko.SFTPClient(pipe)
        self.assertEqual(self.s.listdir("/"), [self.mac_folder])
        self.t.client.REMOTE = self.s.normalize(".").rstrip("/") + "/" + self.mac_folder
        self.g = self.t.Gate(self.s)

    def test_direct_client_respects_file_boundary(self):
        outside = self.mac.parent / "private.txt"
        outside.write_text("private fixture")
        (self.mac / "private.txt").write_text("unrelated file in exchange root")
        (self.mac / "To-Windows/link.txt").symlink_to(outside)
        os.link(outside, self.mac / "To-Windows/hardlink.txt")
        root = self.t.client.REMOTE
        for path in ("/private.txt", str(outside), f"{root}/../private.txt",
                     f"{root}/To-Windows/../../private.txt", f"{root}/private.txt",
                     f"{root}/To-Windows/link.txt", f"{root}/To-Windows/hardlink.txt"):
            with self.subTest(path=path), self.assertRaises(OSError):
                self.s.open(path, "rb")
        self.assertEqual(self.s.listdir(f"{root}/To-Windows"), [])
        self.assertEqual(outside.read_text(), "private fixture")
        (self.mac / "To-Windows").rename(self.mac / "old-outbox")
        (self.mac / "To-Windows").symlink_to(self.mac.parent, target_is_directory=True)
        with self.assertRaises(OSError):
            self.s.open(f"{root}/To-Windows/private.txt", "rb")

    def test_progress_endpoint_is_separate_and_size_limited(self):
        control = self.t.client.REMOTE + "/.pairlatch"
        temp = control + "/.progress-" + "a" * 24
        target = control + "/transfer-progress.json"
        with self.s.open(temp, "wx") as stream:
            with self.assertRaises(OSError):
                stream.write(b"x" * 65537)
        for other in ("mac.json", "windows.json", "transport.lock"):
            with self.assertRaises(OSError):
                self.s.posix_rename(temp, control + "/" + other)
        with self.assertRaises(OSError):
            self.s.open(target, "wx")
        heartbeat = control + "/.put-" + "b" * 24
        with self.s.open(heartbeat, "wx") as stream:
            stream.write(b"fixture")
        with self.assertRaises(OSError):
            self.s.posix_rename(heartbeat, target)
        self.s.remove(temp)
        with self.s.open(temp, "wx") as stream:
            stream.write(b'{"version":1}')
        self.s.posix_rename(temp, target)
        self.assertEqual((self.mac / ".pairlatch/transfer-progress.json").read_bytes(), b'{"version":1}')

    def test_direct_client_cannot_change_mac_control_or_bypass_staging(self):
        root = self.t.client.REMOTE
        control = root + "/.pairlatch"
        temp = control + "/.put-" + "a" * 24
        file = root + "/To-Mac/synthetic.txt"
        with self.s.open(temp, "wx") as stream:
            stream.write(b"synthetic PC record")
        for request in (
            lambda: self.s.open(file, "wx"),
            lambda: self.s.open(control + "/mac.json", "wb"),
            lambda: self.s.posix_rename(temp, control + "/mac.json"),
            lambda: self.s.remove(control + "/mac.json"),
            lambda: self.s.remove(control + "/messages/disabled"),
            lambda: self.s.chmod(temp, 0o777),
            lambda: self.s.mkdir(root + "/To-Mac/folder"),
            lambda: self.s.symlink(control + "/mac.json", file),
        ):
            with self.assertRaises(OSError):
                request()
        self.s.posix_rename(temp, control + "/windows.json")
        self.assertEqual((self.mac / ".pairlatch/windows.json").read_bytes(), b"synthetic PC record")
        self.g = self.t.Gate(self.s)

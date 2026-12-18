import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import client


class ClientTests(unittest.TestCase):
    def test_names(self):
        for name in (
            "",
            ".",
            "..",
            ".hidden",
            "../x",
            "a/b",
            "a\\b",
            "CON.txt",
            "Lpt².zip",
            "con .txt",
            "archive:stream",
            "nul",
            "end.",
            "end ",
            "x\n",
            "a" * 256,
        ):
            with self.subTest(name=name):
                self.assertFalse(client.safe_name(name))
        self.assertTrue(client.safe_name("日本 – photo 1.jpg"))

    def test_local_config_only(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(client, "LOCAL", Path(tmp)),
        ):
            p = Path(tmp) / "connection.json"
            p.write_text('{"host":"mac.example","user":"alice"}')
            self.assertEqual(client.settings(), ("mac.example", "alice"))
            for bad in (
                "{}",
                '{"host":"other/path","user":"alice"}',
                '{"host":"mac.example","user":"a","password":"bad"}',
            ):
                p.write_text(bad)
                with self.assertRaises(ValueError):
                    client.settings()

    def test_no_connection_without_pin(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(client, "LOCAL", Path(tmp)),
            patch.object(client.Path, "home", return_value=Path(tmp)),
            patch.object(client.paramiko.SSHClient, "connect") as dial,
        ):
            (Path(tmp) / "connection.json").write_text(
                '{"host":"mac.example","user":"alice"}'
            )
            (Path(tmp) / "known_hosts").touch()
            (Path(tmp) / ".ssh").mkdir()
            (Path(tmp) / ".ssh" / "pairlatch_ed25519").touch()
            with self.assertRaises(ValueError), client.connect():
                self.fail("An unpinned connection was opened")
            dial.assert_not_called()

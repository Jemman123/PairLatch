import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import client
import pairing


class PairingTests(unittest.TestCase):
    def test_verified_pair_and_unpair(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(client, "LOCAL", Path(tmp)):
            root = Path(tmp) / ".pairlatch"
            root.mkdir()
            synthetic_mac = pairing.create_key(root)
            (root / "windows-transfer.key").unlink()
            record = dict(host="synthetic.local", user="example",
                          key="ssh-ed25519 " + synthetic_mac.get_base64())
            with self.assertRaisesRegex(ValueError, "Fingerprint mismatch"):
                pairing.pair(record, "SHA256:wrong")
            self.assertFalse((root / "connection.json").exists())
            pin = pairing.fingerprint(synthetic_mac)
            line = pairing.pair(record, pin)
            self.assertEqual(line.split()[0], "ssh-ed25519")
            self.assertEqual(line.split()[2:], ["pairlatch"])
            self.assertEqual(line, pairing.pair(record, pin))
            self.assertEqual(record, json.loads((root / "connection.json").read_text()))
            with self.assertRaisesRegex(ValueError, "Unpair"):
                pairing.pair(dict(record, host="different.local"), pin)
            legacy = Path(tmp) / "connection.json"
            legacy.write_text("legacy")
            pairing.unpair()
            self.assertEqual(legacy.read_text(), "legacy")
            self.assertFalse((root / "windows-transfer.key").exists())
            with self.assertRaises(client.Unpaired), client.connect():
                self.fail("An unpaired connection opened")

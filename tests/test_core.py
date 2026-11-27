"""Tests for Long-Horizon Checkpoint Ledger."""
import os
import tempfile
import unittest
from long_horizon_checkpoint_ledger.core import CheckpointLedger


class TestCheckpointLedger(unittest.TestCase):
    def test_append_resume_and_idempotency(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = CheckpointLedger(tmp, "run-42")
            e1 = ledger.commit_step("init", "k-init", {"cursor": 10})
            e1_dup = ledger.commit_step("init", "k-init", {"cursor": 999})
            self.assertEqual(e1.seq, e1_dup.seq)
            ledger.commit_step("build", "k-build", {"cursor": 20, "built": True})

            reopened = CheckpointLedger(tmp, "run-42")
            res = reopened.resume_state()
            self.assertEqual(res["last_seq"], 2)
            self.assertEqual(res["last_step"], "build")
            self.assertEqual(res["state"], {"cursor": 20, "built": True})

    def test_artifact_sha256_verification_detects_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            art = os.path.join(tmp, "patch.diff")
            with open(art, "w", encoding="utf-8") as f:
                f.write("clean artifact")
            ledger = CheckpointLedger(tmp, "run-art")
            ledger.commit_step("emit", "k-emit", {"done": True}, artifact_paths=[art])
            self.assertTrue(ledger.verify_artifacts().valid)

            with open(art, "w", encoding="utf-8") as f:
                f.write("corrupted artifact")
            rep = ledger.verify_artifacts()
            self.assertFalse(rep.valid)
            self.assertEqual(len(rep.corrupted_paths), 1)

    def test_ignores_truncated_trailing_crash_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = CheckpointLedger(tmp, "run-crash")
            ledger.commit_step("step1", "k1", {"ok": True})
            with open(ledger.journal_path, "a", encoding="utf-8") as f:
                f.write('{"seq": 2, "run_id": "run-crash", "broken')
            recovered = CheckpointLedger(tmp, "run-crash")
            self.assertEqual(len(recovered.entries()), 1)
            self.assertEqual(recovered.resume_state()["last_seq"], 1)

    def test_error_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                CheckpointLedger(tmp, "")
            ledger = CheckpointLedger(tmp, "run-err")
            with self.assertRaises(FileNotFoundError):
                ledger.commit_step("s1", "k1", {}, artifact_paths=[os.path.join(tmp, "missing.txt")])

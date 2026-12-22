"""Offline contract tests. No Docker calls or network requests are made."""
from pathlib import Path
import contextlib
import io
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark as b

IDENT = "a"*64


def row(r, pos, q):
    # 28 of each 30 always pass. Trial 29 hits equality. Trial 30 misses.
    elapsed = b.BUDGET_NS + (r-29)*1000
    return dict(round=r, position=pos, quota_mcpu=q, cpu_max=f"{q*100} 100000",
                probe_cpu_ns=30, health_retries=0, start_ns=100, health_ns=elapsed-200,
                probe_ns=100, total_ns=elapsed, stop_verify_ns=50, cpu_stat=None, stopped=True)


def mock_docker(cmd, *args):
    if cmd in ("start", "create", "stop", "rm"):
        return IDENT
    if cmd == "image":
        return "unused"
    raise AssertionError(cmd)


class Contracts(unittest.TestCase):
    def setUp(self):
        self.rows = [row(*item) for item in b.plan()]

    def test_randomized_complete_blocks_and_pin(self):
        self.assertEqual(b.provenance()["image"], b.IMAGE)
        self.assertEqual(len(self.rows), 120)
        for i in range(0, 120, 4):
            self.assertEqual(set(x["quota_mcpu"] for x in self.rows[i:i+4]), set(b.QUOTAS))
        self.assertGreater(len({tuple(x["quota_mcpu"] for x in self.rows[i:i+4])
                                for i in range(0, 120, 4)}), 1)

    def test_nearest_rank_and_missing_counters(self):
        for item in b.summarize(self.rows).values():
            self.assertEqual(item["within_750ms"], 29)
            self.assertEqual(item["timings_ns"]["total_ns"]["p95"], b.BUDGET_NS)
            self.assertTrue(item["p95_pass"])
            self.assertIsNone(item["starts_throttled"])
        self.rows[-5]["total_ns"] += 1
        self.rows[-5]["health_ns"] += 1
        self.assertFalse(b.summarize(self.rows)[str(self.rows[-5]["quota_mcpu"])]["p95_pass"])

    def test_reject_incomplete_reordered_and_dirty_values(self):
        for bad in (self.rows[:-1], list(reversed(self.rows))):
            with self.assertRaises(ValueError):
                b.summarize(bad)
        for change in (dict(total_ns=100), dict(cpu_max="max 100000"), dict(stopped=False),
                       dict(cpu_stat={"nr_periods": 1}), dict(hostname="invalid")):
            with self.assertRaises(ValueError):
                b.summarize([dict(self.rows[0], **change)] + self.rows[1:])

    def test_cgroup_whitelist(self):
        values = b.parse_stats("usage_usec 100\nnr_periods 3\nnr_throttled 2\n"
                               "throttled_usec 1234\nuser_usec 70\n")
        self.rows[0]["cpu_stat"] = values
        group = b.summarize(self.rows)[str(self.rows[0]["quota_mcpu"])]
        self.assertEqual(group["starts_throttled"], 1)
        self.assertEqual(group["cgroup_observed"], 1)
        self.assertNotIn("user_usec", group["counter_sums"])

    def test_success_and_cleanup_on_bad_probe(self):
        for correct in (True, False):
            reply = dict(episode="cold", slot=300, units=64, cpu_ns=100, serial=1, block=b.BLOCK)
            initial = dict(quota="10000 100000", block=b.BLOCK, completed=0 if correct else 2)
            states = [["created", "false", "0", "0"], ["running", "true", "1", "0"],
                      ["exited", "false", "0", "0"]]
            with patch.object(b, "docker", side_effect=mock_docker) as docker, \
                 patch.object(b, "inspect", side_effect=states), \
                 patch.object(b, "request", side_effect=[initial, reply]), \
                 patch.object(b, "CLOCK", side_effect=[0, 200, 300, 800, 1000, 1500]), \
                 patch.object(b, "read_stats", return_value=None):
                if correct:
                    measured = b.trial(1, 1, 100)
                    self.assertEqual([measured[k] for k in b.STAGES], [200, 100, 500, 800, 500])
                else:
                    with self.assertRaisesRegex(ValueError, "quota"):
                        b.trial(1, 1, 100)
                docker.assert_called_with("rm", "-f", IDENT)

    def test_full_mock_disk_roundtrip_and_rejection(self):
        with tempfile.TemporaryDirectory() as d, patch.object(b, "docker", side_effect=mock_docker), \
             patch.object(b, "trial", side_effect=row), patch.object(b, "cgroup_v2", return_value=True), \
             contextlib.redirect_stdout(io.StringIO()):
            out = Path(d)/"synthetic"
            b.collect(out)
            b.verify(out)
            with self.assertRaises(FileExistsError):
                b.collect(out)
            (out/"summary.json").write_text("{}\n")
            with self.assertRaisesRegex(ValueError, "manifest"):
                b.verify(out)


if __name__ == "__main__":
    unittest.main()

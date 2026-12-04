"""Step 8 verification: prospective empirical prediction ledger (kept separate from method fidelity)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import prospective_ledger as pl  # noqa: E402

COMMON = dict(
    chart_id="C1",
    query_id="Q0001",
    finding_id="F1",
    permitted_precision="year",
    confidence="moderate",
    calculation_version=4,
    source_policy="v2",
    method_sha256="ab" * 32,
    recorded_at="2026-11-30T00:00:00Z",
)


class TestStep8ProspectiveLedger(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="myastro-step8-")
        self.led = Path(self._tmp.name) / "prospective.jsonl"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_valid_prediction_and_hit_resolution(self) -> None:
        e = pl.record_prediction(
            self.led,
            event_definition="Marriage registered with civil authorities or ceremony held",
            window_start="2027-01-01", window_end="2027-12-31", **COMMON)
        self.assertTrue(e["prediction_id"].startswith("PRED-"))
        r = pl.resolve_prediction(self.led, prediction_id=e["prediction_id"],
                                  outcome="hit", observed_date="2027-05-10",
                                  resolved_at="2027-05-11T00:00:00Z")
        self.assertEqual(r["outcome"], "hit")
        s = pl.summarize_ledger(self.led, as_of="2028-01-01")
        self.assertEqual(s["total_predictions_logged"], 1)
        self.assertEqual(s["outcome_counts"]["hit"], 1)

    def test_retroactive_and_vague_predictions_rejected(self) -> None:
        with self.assertRaises(ValueError):  # recorded after window opened
            pl.record_prediction(
                self.led,
                event_definition="Job change to a new employer confirmed in writing",
                window_start="2026-01-01", window_end="2026-12-31", **COMMON)
        with self.assertRaises(ValueError):  # no observable criterion (< 15 chars)
            pl.record_prediction(
                self.led,
                event_definition="good things",
                window_start="2027-01-01", window_end="2027-12-31", **COMMON)
        with self.assertRaises(ValueError):  # bad precision / confidence enums
            pl.record_prediction(
                self.led,
                event_definition="Promotion to a people-management role effective",
                window_start="2027-01-01", window_end="2027-12-31",
                **{**COMMON, "permitted_precision": "vibe"})
            pl.record_prediction(
                self.led,
                event_definition="Promotion to a people-management role effective",
                window_start="2027-01-01", window_end="2027-12-31",
                **{**COMMON, "confidence": "insufficient"})

    def test_resolution_guards_misses_and_out_of_window_hits(self) -> None:
        e = pl.record_prediction(
            self.led,
            event_definition="Marriage registered with civil authorities or ceremony held",
            window_start="2027-01-01", window_end="2027-12-31", **COMMON)
        with self.assertRaises(ValueError):  # miss before window closes
            pl.resolve_prediction(self.led, prediction_id=e["prediction_id"],
                                  outcome="miss", resolved_at="2027-06-01T00:00:00Z")
        with self.assertRaises(ValueError):  # observed date outside window
            pl.resolve_prediction(self.led, prediction_id=e["prediction_id"],
                                  outcome="hit", observed_date="2026-12-15",
                                  resolved_at="2027-01-05T00:00:00Z")
        with self.assertRaises(ValueError):  # hit needs observed_date
            pl.resolve_prediction(self.led, prediction_id=e["prediction_id"],
                                  outcome="hit", resolved_at="2027-06-01T00:00:00Z")
        with self.assertRaises(KeyError):  # unknown id
            pl.resolve_prediction(self.led, prediction_id="PRED-doesnotexist",
                                  outcome="hit", observed_date="2027-05-01")

    def test_misses_retained_and_overdue_tracked(self) -> None:
        e = pl.record_prediction(
            self.led,
            event_definition="Marriage registered with civil authorities or ceremony held",
            window_start="2027-01-01", window_end="2027-12-31", **COMMON)
        pl.record_prediction(
            self.led,
            event_definition="Promotion to a people-management role officially effective",
            window_start="2027-01-01", window_end="2027-06-30",
            **{**COMMON, "query_id": "Q0002", "finding_id": "F9",
               "permitted_precision": "quarter", "confidence": "qualified"})
        # First: complete-window miss; second: never resolved -> overdue
        pl.resolve_prediction(self.led, prediction_id=e["prediction_id"],
                              outcome="miss", resolved_at="2028-01-02T00:00:00Z",
                              notes="No marriage occurred")
        s = pl.summarize_ledger(self.led, as_of="2028-02-01")
        self.assertEqual(s["outcome_counts"]["miss"], 1)
        self.assertEqual(s["outcome_counts"]["overdue_unresolved"], 1)
        self.assertEqual(s["misses_retained_count"], 1)
        self.assertEqual(s["all_misses"][0]["query_id"], "Q0001")
        self.assertEqual(s["by_confidence"]["moderate"]["miss"], 1)
        self.assertEqual(s["by_confidence"]["qualified"]["unresolved"], 1)
        self.assertIn("separate", s["measurement_scope"])


if __name__ == "__main__":
    unittest.main()

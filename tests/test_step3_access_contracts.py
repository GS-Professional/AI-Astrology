"""Public access regressions using only synthetic data and the committed chart fixture."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import astro
from tools import chart_query, rule_eval


class TestPublicAccessContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ws = Path(self.temp.name)
        self.chart_id = "synthetic"
        self.directory = self.ws / "charts" / self.chart_id
        self.directory.mkdir(parents=True)
        self.chart = json.loads((ROOT / "tests/fixtures/mangaluru_1990_fixture.json").read_text())["chart_excerpt"]
        self.chart["__meta__"].update(chart_id=self.chart_id, chart_generation="g1")
        self.profile = {"chart_id": self.chart_id, "generation": "g1",
                        "schema_version": 1, "calculation_version": self.chart["__meta__"]["calculation_version"],
                        "chart_sha256": astro.sha(self.chart, 64)}
        astro.atomic_json(self.directory / "chart.json", self.chart)
        astro.atomic_json(self.directory / "profile.json", self.profile)

    def cli(self, command, *args):
        return subprocess.run([sys.executable, str(ROOT / "astro.py"), command,
                               "--chart", self.chart_id, *args], cwd=ROOT,
                              env={**os.environ, "JYOTISH_WORKSPACE": str(self.ws)},
                              capture_output=True, text=True)

    def prepare(self):
        query = self.directory / "queries" / "Q0001"
        query.mkdir(parents=True)
        context = {"__meta__": {"chart_id": self.chart_id, "chart_generation": "g1"},
                   "dasha": self.chart["dasha"]}
        evidence = {"__query__": {"id": "Q0001", "chart_id": self.chart_id, "chart_generation": "g1",
                                 "reading_method": {"context_sha256": astro.sha(context, 64)}},
                    "dasha": self.chart["dasha"]}
        astro.write_evidence(query / "context.json", context)
        astro.write_evidence(query / "evidence.json", evidence)
        return query, evidence, context

    def test_authoritative_cli_rejects_tampered_natal(self):
        good = self.cli("extract", "dasha")
        self.assertEqual(good.returncode, 0, good.stderr)
        identity = json.loads(good.stdout)["source_snapshot"]
        self.assertEqual(identity["sha256"], self.profile["chart_sha256"])
        self.assertTrue(identity["integrity_status"], "digest_verified")
        self.assertFalse(identity["authoritative"])  # fixture predates runtime attestation
        self.assertFalse(identity["runtime_verified"])
        self.chart["dasha"]["vimsottari_timeline"][0]["mahadasha"] = "Ketu"
        astro.atomic_json(self.directory / "chart.json", self.chart)
        for command, factor in (("extract", "dasha"), ("chart-query", "vimshottari")):
            result = self.cli(command, factor)
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("cached birth chart changed", result.stderr)

    def test_no_fallback_missing_and_stale_queries(self):
        missing = self.cli("chart-query", "--query", "Q9999", "--dated", "vimshottari")
        self.assertEqual(missing.returncode, 2)
        self.assertIn("missing_query", missing.stderr)
        (self.directory / "queries" / "Q0002").mkdir(parents=True)
        self.assertIn("not_prepared", self.cli("extract", "--query", "Q0002", "dasha").stderr)
        query, evidence, context = self.prepare()
        good = self.cli("extract", "--query", "Q0001", "--dated", "dasha")
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(json.loads(good.stdout)["source_snapshot"]["artifact_kind"], "context")
        (query / "context.json").unlink()
        self.assertIn("missing_context", self.cli("chart-query", "--query", "Q0001", "--dated", "vimshottari").stderr)
        astro.write_evidence(query / "context.json", context)
        self.profile["generation"] = "g2"
        astro.atomic_json(self.directory / "profile.json", self.profile)
        for flag in ((), ("--dated",)):
            self.assertIn("stale_query", self.cli("extract", "--query", "Q0001", *flag, "dasha").stderr)

    def test_evidence_checksum_owner_and_context_binding(self):
        query, evidence, context = self.prepare()
        bad = deepcopy(evidence)
        bad["__query__"]["chart_id"] = "other"
        astro.write_evidence(query / "evidence.json", bad)
        self.assertIn("owner_mismatch", self.cli("extract", "--query", "Q0001", "dasha").stderr)
        astro.write_evidence(query / "evidence.json", evidence)
        stored = astro.load_json(query / "evidence.json")
        stored["__query__"]["id"] = "Q9999"
        astro.atomic_json(query / "evidence.json", stored)
        self.assertIn("integrity check failed", self.cli("chart-query", "--query", "Q0001", "vimshottari").stderr)
        astro.write_evidence(query / "evidence.json", evidence)
        context["dasha"]["running_depth"] = 99
        astro.write_evidence(query / "context.json", context)
        self.assertIn("context_mismatch", self.cli("extract", "--query", "Q0001", "--dated", "dasha").stderr)

    def test_exact_transit_snapshot_and_partial_shadbala(self):
        doc = deepcopy(self.chart)
        doc["__query__"] = {"timing_window": {"start": "2027-02-01", "end": "2027-02-28"}}
        doc["transit_search"] = {"queries": [{"spec": "Mars in Aries", "from": "2027-02-01 00:00",
                                                "to": "2027-03-01 00:00",
                                                "windows": [{"start": "2027-02-14 00:00", "end": "2027-02-15 00:00"}]}]}
        self.assertNotEqual(chart_query.query_chart(doc, factor="transit:Mars", date="2027-02-14")["availability"], "available")
        search = chart_query.query_chart(doc, factor="transit_window:Mars in Aries", date="2027-02-14")
        self.assertEqual(search["availability"], "available")
        self.assertEqual(search["value"]["windows"]["rows"][0]["evidence_path"], "transit_search.queries[0].windows[0]")
        self.assertNotEqual(chart_query.query_chart(doc, factor="transit_window:Venus in Aries", date="2027-02-14")["availability"], "available")
        partial = {"strengths": {"shad_bala_summary": {"strength_ratio_by_planet": {"Sun": 0.0},
                                                          "meets_required_minimum": {"Sun": False}}}}
        self.assertEqual(chart_query.query_chart(partial, factor="shadbala:Mercury")["availability"], "missing_section")
        sun = chart_query.query_chart(partial, factor="shadbala:Sun")
        self.assertEqual(sun["availability"], "partial")
        self.assertEqual(sun["value"]["strength_ratio"], 0.0)
        self.assertIs(sun["value"]["meets_required_minimum"], False)
        result = rule_eval.evaluate_predicate({"op": "shadbala_ratio_min", "planet": "Sun", "min": 1}, partial, astro.resolve_path)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["paths"], ["strengths.shad_bala_summary.strength_ratio_by_planet.Sun"])

    def test_snapshot_cursor_and_budget(self):
        # Valid, non-overlapping synthetic timeline with >8 rows.
        self.chart["dasha"]["vimsottari_timeline"] = [
            {"mahadasha": "Sun", "antardasha": "Moon", "start": f"2027-01-{i:02d} 00:00",
             "end": f"2027-01-{i+1:02d} 00:00"} for i in range(1, 15)]
        astro.atomic_json(self.directory / "chart.json", self.chart)
        self.profile["chart_sha256"] = astro.sha(self.chart, 64)
        astro.atomic_json(self.directory / "profile.json", self.profile)
        args = ("--start", "2027-01-01", "--end", "2027-01-14", "vimshottari")
        p1 = self.cli("chart-query", *args)
        self.assertEqual(p1.returncode, 0, p1.stderr)
        cursor = json.loads(p1.stdout)["continuation"]["cursor"]
        p2 = self.cli("chart-query", "--cursor", cursor, *args)
        self.assertEqual(p2.returncode, 0, p2.stderr)
        self.assertEqual(json.loads(p2.stdout)["value"]["overlapping_antardashas"]["returned_rows"], 6)
        self.assertIn("stale_cursor", self.cli("chart-query", "--cursor", cursor, "--date", "2027-01-02", "vimshottari").stderr)
        self.assertIn("unbound_page", self.cli("chart-query", "--page", "2", *args).stderr)
        self.assertIn("response_budget_exceeded", self.cli("extract", "--max-bytes", "1024", "core").stderr)
        self.chart["dasha"]["vimsottari_timeline"][0]["antardasha"] = "Mars"
        astro.atomic_json(self.directory / "chart.json", self.chart)
        self.profile["chart_sha256"] = astro.sha(self.chart, 64)
        astro.atomic_json(self.directory / "profile.json", self.profile)
        self.assertIn("stale_cursor", self.cli("chart-query", "--cursor", cursor, *args).stderr)


if __name__ == "__main__":
    unittest.main()

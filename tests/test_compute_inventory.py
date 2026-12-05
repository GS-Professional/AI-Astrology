"""Compute-only inventory and snapshot access; no ephemeris or corpus dependencies."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import astro
from engine.compute_chart import computation_catalog, SECTIONS
from engine.compute_inventory import inventory


class InventoryTests(unittest.TestCase):
    def test_catalog_is_dispatcher_complete(self):
        catalog = computation_catalog()
        self.assertTrue(set(SECTIONS) <= catalog.keys())
        self.assertEqual(catalog["fine_dasha"]["route"], "flag")
        self.assertEqual(catalog["varga_transits"]["required_flags"], ["--transit"])

    def test_distinct_availability_states(self):
        doc = {"__computation__": {"requested_outputs": ["core","dasha","narayana","strengths","vargas"]},
               "core": {"false": False, "zero": 0, "unknown": None},
               "dasha": {"x": {"__error__": "failed"}},
               "narayana": {"__error__": "failed"},
               "strengths": {},
               "transits": {"__note__": "requires a date"}}
        result = inventory(doc, computation_catalog())
        rows = {r["section"]: r for r in result["sections"]}
        self.assertEqual(rows["core"]["state"], "stored")
        self.assertEqual(rows["core"]["null_values"], 1)
        self.assertEqual(rows["dasha"]["state"], "partial_or_error")
        self.assertEqual(rows["narayana"]["state"], "computation_error")
        self.assertEqual(rows["strengths"]["state"], "empty")
        self.assertEqual(rows["vargas"]["state"], "requested_but_missing")
        self.assertEqual(rows["transits"]["state"], "note_only")
        self.assertEqual(rows["fine_dasha"]["state"], "not_requested")
        self.assertEqual(rows["core"]["numerical_validation"], "not_certified_by_catalog")
        self.assertEqual(rows["core"]["snapshot_provenance"], "unverified")
        self.assertEqual(inventory({}, computation_catalog())["counts"]["not_in_snapshot"], len(computation_catalog()))


class ComputeSnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ws = Path(tmp.name)
        charts = ws / "charts"
        self.addCleanup(patch.stopall)
        patch.object(astro, "WORKSPACE", ws).start()
        patch.object(astro, "CHARTS", charts).start()
        self.directory = charts / "synthetic"
        self.directory.mkdir(parents=True)
        fixture = Path(__file__).parent / "fixtures" / "mangaluru_1990_fixture.json"
        self.chart = json.loads(fixture.read_text())["chart_excerpt"]
        self.chart["__meta__"].update(chart_id="synthetic", chart_generation="g1")
        birth = self.chart["__meta__"]["birth"]
        self.profile = {"chart_id": "synthetic", "generation": "g1", "schema_version": 1,
                        "chart_sha256": astro.sha(self.chart,64),
                        "settings":{"ayanamsa":"LAHIRI","nodes":"True"},
                        "birth": {**birth, "latitude":birth["lat"],"longitude":birth["lon"],
                                  "utc_offset_hours":birth["tz"],"timezone_source":"explicit_offset_at_birth"}}
        astro.atomic_json(self.directory / "chart.json", self.chart)
        astro.atomic_json(self.directory / "profile.json", self.profile)

    def call(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = astro.main(list(args))
        self.assertEqual(status, 0)
        return json.loads(output.getvalue())

    def test_data_only_computation_and_retrieval(self):
        def fake_engine(args):
            self.assertIn("--sections", args)
            target = Path(args[args.index("--out")+1])
            astro.atomic_json(target, {"__meta__": {"runtime_verified":True, "core_ephemeris_verified":True,
                                                     "source_revision":"fixture"},
                                       "dasha":{"running_depth":3}, "strengths":{"example":0}})
        with patch.object(astro,"run_engine",side_effect=fake_engine), patch.object(
                astro.reference_search,"source_manifest",side_effect=AssertionError("corpus accessed")):
            result = self.call("compute-data","--chart","synthetic","--sections","dasha,strengths","--now","2027-02-14")
        cid = result["source_snapshot"]["computation_id"]
        self.assertEqual(result["requested_states"]["strengths"],"stored")
        self.assertEqual(result["requested_states"]["verdicts"],"requested_but_missing")
        self.assertEqual(astro.load_json(self.directory/"chart.json"), self.chart)
        for command, extra in (("data",["--pointer","/strengths/example","--mode","value"]),
                               ("extract",["strengths.example"]),("inventory",[])):
            data = self.call(command,"--chart","synthetic","--computation",cid,*extra)
            self.assertEqual(data["source_snapshot"]["sha256"],result["source_snapshot"]["sha256"])
        self.assertEqual(self.call("data","--chart","synthetic","--computation",cid,
                                   "--pointer","/strengths/example","--mode","value")["value"],0)
        with self.assertRaisesRegex(ValueError,"either"):
            astro.load_access_snapshot("synthetic","Q0001",False,cid)
        self.profile["generation"]="g2"
        self.chart["__meta__"]["chart_generation"]="g2"
        self.profile["chart_sha256"]=astro.sha(self.chart,64)
        astro.atomic_json(self.directory/"chart.json",self.chart)
        astro.atomic_json(self.directory/"profile.json",self.profile)
        with self.assertRaisesRegex(ValueError,"stale_computation"):
            astro.load_access_snapshot("synthetic",None,False,cid)

    def test_unverified_runtime_not_published(self):
        def fake_engine(args):
            astro.atomic_json(Path(args[args.index("--out")+1]), {"__meta__":{"runtime_verified":False}})
        with patch.object(astro,"run_engine",side_effect=fake_engine), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(astro.main(["compute-data","--chart","synthetic","--sections","dasha","--now","2027-02-14"]),2)
        self.assertFalse((self.directory/"computations").exists())


if __name__ == "__main__":
    unittest.main()

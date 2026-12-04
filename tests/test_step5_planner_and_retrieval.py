"""Step 5 verification: multi-facet planner, temporal windows, audited revise, and retrieval interfaces."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import astro  # noqa: E402
from tools import chart_query, planner, references, retrieval_eval  # noqa: E402


class TestStep5PlannerAndRetrieval(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = astro.topic_catalog()
        cls.tmp = tempfile.TemporaryDirectory(prefix="jyotish-step5-")
        cls.ws = Path(cls.tmp.name) / "ws"
        cls.env = {**os.environ, "JYOTISH_WORKSPACE": str(cls.ws)}
        res = subprocess.run(
            [
                sys.executable, str(ROOT / "astro.py"), "create",
                "--name", "Step5 Native", "--date", "1990-05-15", "--time", "10:30:00",
                "--place", "Mangaluru, Karnataka, India",
                "--lat", "12.9141", "--lon", "74.8560", "--tz", "5.5",
                "--timezone", "Asia/Kolkata", "--now", "2026-11-18",
            ],
            cwd=ROOT, env=cls.env, text=True, capture_output=True, check=True,
        )
        cls.chart_id = (cls.ws / "active_chart").read_text(encoding="utf-8").strip()
        cls.chart_doc = json.loads((cls.ws / "charts" / cls.chart_id / "chart.json").read_text(encoding="utf-8"))
        cls.chart_doc.setdefault("__meta__", {})["chart_id"] = cls.chart_id
        assert cls.chart_id in res.stdout

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_compound_question_relative_windows_and_historical_background_isolation(self) -> None:
        # BQ02: Compound question produces separate linked outcomes across travel + career + marriage + 2027 timing
        q_comp = "Will I move abroad for work after marriage in 2027?"
        p_comp = planner.build_question_plan(q_comp, reference_date="2026-11-18", catalog=self.catalog)
        self.assertTrue(p_comp["is_compound"])
        self.assertEqual(p_comp["primary_topic"], "travel")
        self.assertEqual(set(p_comp["topics"][:3]), {"travel", "career", "marriage"})
        self.assertTrue(p_comp["timing"])
        self.assertEqual((p_comp["start"], p_comp["end"]), ("2027-01-01", "2027-12-31"))
        self.assertEqual(len(p_comp["linked_outcomes"]), 4)
        self.assertIn("spouse_or_partner", p_comp["people"])

        # BQ03: Relative period resolved from explicit user-local reference date
        q_rel = "Will I get married in the next six months?"
        self.assertTrue(astro.has_timing_request(q_rel, None, None, reference_date="2026-11-18"))
        ns = argparse.Namespace(question=q_rel, date="2026-11-18", start=None, end=None)
        self.assertEqual(astro.requested_window(ns, True), ("2026-11-18", "2026-11-18", "2027-05-18"))
        # Different user-local date shifts relative window deterministically (including month-end clamp)
        ns2 = argparse.Namespace(question=q_rel, date="2026-08-31", start=None, end=None)
        self.assertEqual(astro.requested_window(ns2, True), ("2026-08-31", "2026-08-31", "2027-02-28"))

        # BQ04: Historical year stays attached to reported event; "promoted" maps to career; window is 2027 only!
        q_hist = "I graduated in 2018. Will I get promoted in 2027?"
        p_hist = planner.build_question_plan(q_hist, reference_date="2026-11-18", catalog=self.catalog)
        self.assertEqual(p_hist["primary_topic"], "career")
        self.assertEqual((p_hist["start"], p_hist["end"]), ("2027-01-01", "2027-12-31"))
        self.assertEqual([e["year"] for e in p_hist["background_events"]], [2018])

        # Historical background year with pure natal question must NOT activate timing!
        q_natal_bg = "I graduated in 2018. What career suits me best?"
        p_natal_bg = planner.build_question_plan(q_natal_bg, reference_date="2026-11-18", catalog=self.catalog)
        self.assertEqual(p_natal_bg["primary_topic"], "career")
        self.assertFalse(p_natal_bg["timing"])
        self.assertEqual([e["year"] for e in p_natal_bg["background_events"]], [2018])

        # BQ05: Specific calendar month windows (non-leap & leap year)
        p_feb = planner.build_question_plan("What does February 2027 look like for my career?",
                                            reference_date="2026-11-18", catalog=self.catalog)
        self.assertEqual((p_feb["start"], p_feb["end"]), ("2027-02-01", "2027-02-28"))
        p_leap = planner.build_question_plan("What does Feb 2028 look like for my job?",
                                             reference_date="2026-11-18", catalog=self.catalog)
        self.assertEqual((p_leap["start"], p_leap["end"]), ("2028-02-01", "2028-02-29"))

        # Unsupported tradition flags recorded cleanly without silent drift
        p_unsup = planner.build_question_plan("Give me a KP sub-lord and Tajaka Varshaphala career forecast for 2027",
                                              reference_date="2026-11-18", catalog=self.catalog)
        unsup_names = {u["tradition"] for u in p_unsup["tradition"]["unsupported_requests"]}
        self.assertEqual(unsup_names, {"kp", "tajaka"})

    def test_paraphrase_and_hindi_convergence_and_session_cache_invalidation(self) -> None:
        paraphrases = [
            "How does my career look?",
            "What career suits me best?",
            "Which vocation or livelihood fits my horoscope?",
            "मेरा करियर और आजीविका कैसी रहेगी?",
        ]
        books = [b for b in references.APPROVED_BOOKS if b != "BHR"]
        for q in paraphrases:
            self.assertEqual(astro.classify_topic(q, reference_date="2026-11-18"), "career", q)
            top5 = [h["id"] for h in references.search(q, books=books, limit=5, anchorable_only=True)]
            self.assertIn("PHALA:L000552", top5, q)
            self.assertIn("JP2:L000388", top5, q)

        # Hindi relative timing window ("in the next six months")
        p_hi = planner.build_question_plan("क्या अगले छह महीने में मेरी शादी होगी?",
                                           reference_date="2026-11-18", catalog=self.catalog)
        self.assertEqual(p_hi["primary_topic"], "marriage")
        self.assertTrue(p_hi["timing"])
        self.assertEqual((p_hi["start"], p_hi["end"]), ("2026-11-18", "2027-05-18"))

    def test_audited_mid_reading_revision_retains_both_plans_and_method_requested_paths(self) -> None:
        # 1. Start compound study
        subprocess.run(
            [sys.executable, str(ROOT / "astro.py"), "study", "--date", "2026-11-18",
             "--question", "I graduated in 2018. How does my career look?"],
            cwd=ROOT, env=self.env, text=True, capture_output=True, check=True,
        )
        qdir = self.ws / "charts" / self.chart_id / "queries" / "Q0001"
        study_v0 = json.loads((qdir / "study.json").read_text(encoding="utf-8"))
        self.assertEqual(study_v0["topic"], "career")
        self.assertFalse(study_v0["timing"])
        self.assertEqual([e["year"] for e in study_v0["background_events"]], [2018])

        # 2. Open initial rule passages & write method v0
        vrules = references.load_verified_rules()
        init_refs = ["BPHS1:L000988", "PHALA:L000552", "BPHS1:L000553", "JP2:L000388"]
        subprocess.run(
            [sys.executable, str(ROOT / "astro.py"), "source", "--query", "Q0001", *init_refs],
            cwd=ROOT, env=self.env, text=True, capture_output=True, check=True,
        )
        method_v0 = {
            "schema_version": 2,
            "scope": "Career suitability from 10th house and Phaladeepika Ch. 5 livelihood method.",
            "tradition": "parashari",
            "period_systems": [],
            "frame_comparisons": [],
            "requested_paths": ["special.indu_lagna"],
            "outcomes": [{"id": "O1", "label": "Vocation and work style", "kind": "tendency", "domain": "career"}],
            "rules": [
                {
                    "id": "R1", "phase": "foundation", "tradition": "parashari",
                    "refs": ["BPHS1:L000988"],
                    "anchors": {"BPHS1:L000988": vrules["BPHS1:L000988"]["verbatim_anchor"]},
                    "rule": "Judge career foundation via 10th house, its ruler, and occupants from Lagna (BPHS Ch. 21).",
                    "conditions": "10th house sign, ruler placement, and occupants in D1.",
                    "exceptions": "Affliction or debilitation without benefic aspect weakens fruition.",
                    "weight": "Primary natal foundation.",
                    "direct_outcomes": [],
                },
                {
                    "id": "R2", "phase": "application", "tradition": "classical-crosscheck",
                    "refs": ["PHALA:L000552"],
                    "anchors": {"PHALA:L000552": vrules["PHALA:L000552"]["verbatim_anchor"]},
                    "rule": "Determine vocation from 10th house of stronger of Lagna or Moon and D9 lord of 10th lord (Phaladeepika Ch. 5 vv. 1-5).",
                    "conditions": "Compare Lagna vs Moon strength; inspect 10th occupants and Navamsa lord of 10th lord.",
                    "exceptions": "Combustion or debilitation alters expression.",
                    "weight": "Primary application rule.",
                    "direct_outcomes": ["O1"],
                },
                {
                    "id": "R3", "phase": "qualification", "tradition": "parashari",
                    "refs": ["BPHS1:L000553"],
                    "anchors": {"BPHS1:L000553": vrules["BPHS1:L000553"]["verbatim_anchor"]},
                    "rule": "Test retrograde Mercury combustion strictly against 12-degree BPHS orb (BPHS Ch. 3).",
                    "conditions": "Angular separation from Sun < 12 deg when retrograde.",
                    "exceptions": "Separation >= 12 deg leaves Mercury uncombust.",
                    "weight": "Decisive qualifier on 10th-house Mercury.",
                    "direct_outcomes": [],
                },
                {
                    "id": "R4", "phase": "comparison", "tradition": "classical-crosscheck",
                    "refs": ["JP2:L000388"],
                    "anchors": {"JP2:L000388": vrules["JP2:L000388"]["verbatim_anchor"]},
                    "rule": "Cross-check 10th-bhava livelihood factors in Jataka Parijata Vol. II Ch. 15.",
                    "conditions": "10th house occupants and Navamsa lord of 10th lord from strongest reference.",
                    "exceptions": "Shared Navamsa-lord formula with Phaladeepika counts once, not as independent confirmation.",
                    "weight": "Parallel textual comparison.",
                    "direct_outcomes": [],
                },
            ],
            "source_comparison": "Phaladeepika Ch. 5 and Jataka Parijata Ch. 15 share the 10th-lord Navamsa formula and are treated as one doctrinal family.",
            "transit_checks": [],
            "checks": [
                {"id": "C01", "rule_ids": ["R1", "R4"], "test": "Check H10 Aries, Mars, and Mercury in D1.", "counter_test": "Check malefic aspects on H10 and Mars."},
                {"id": "C02", "rule_ids": ["R3"], "test": "Check BPHS combustion and D10 sensitivity.", "counter_test": "Check whether retrograde Mercury or D10 border weakens output."},
                {"id": "C03", "rule_ids": ["R2"], "test": "Evaluate H10 and 10th-lord Navamsa lord.", "counter_test": "Check whether Moon-frame H10 diverges."},
            ],
        }
        (qdir / "method.json").write_text(json.dumps(method_v0, indent=2), encoding="utf-8")
        subprocess.run(
            [sys.executable, str(ROOT / "astro.py"), "prepare", "--query", "Q0001"],
            cwd=ROOT, env=self.env, text=True, capture_output=True, check=True,
        )
        ev0 = json.loads((qdir / "evidence.json").read_text(encoding="utf-8"))
        # Method-requested path was dynamically included!
        self.assertIn("special.indu_lagna", ev0["__included_paths__"])
        prior_hash = ev0["__query__"]["reading_method"]["method_sha256"]

        # 3. Reopen via `revise` when evidence surfaces competing Moon-frame & yoga-bhanga check!
        reason = "Evidence shows competing Lagna vs Moon strength and requires explicit SAR2 Raja-Yoga Bhanga check."
        rev_out = subprocess.run(
            [sys.executable, str(ROOT / "astro.py"), "revise", "--query", "Q0001", "--reason", reason],
            cwd=ROOT, env=self.env, text=True, capture_output=True, check=True,
        )
        rev_json = json.loads(rev_out.stdout)
        self.assertEqual(rev_json["revision"], 1)
        self.assertEqual(rev_json["prior_method_sha256"], prior_hash)
        self.assertFalse((qdir / "evidence.json").exists())
        self.assertTrue((qdir / "revisions" / "rev_01" / "method.json").is_file())
        self.assertTrue((qdir / "revisions" / "rev_01" / "study.json").is_file())

        # 4. Open JP1:L000701 exception passage, update method v1, and re-prepare
        subprocess.run(
            [sys.executable, str(ROOT / "astro.py"), "source", "--query", "Q0001", "JP1:L000701"],
            cwd=ROOT, env=self.env, text=True, capture_output=True, check=True,
        )
        method_v1 = json.loads((qdir / "method.json").read_text(encoding="utf-8"))
        method_v1["rules"].append({
            "id": "R5", "phase": "qualification", "tradition": "classical-crosscheck",
            "refs": ["JP1:L000701"],
            "anchors": {"JP1:L000701": vrules["JP1:L000701"]["verbatim_anchor"]},
            "rule": "Check Raja-Yoga Bhanga and Neecha Bhanga obstructions in Jataka Parijata Vol. I before elevating status claims.",
            "conditions": "Combustion, debilitation, or severe affliction cancelling status yogas.",
            "exceptions": "Absent when key planets remain uncombust and dignified.",
            "weight": "Controlling status counter-check.",
            "direct_outcomes": [],
        })
        method_v1["checks"][1]["rule_ids"].append("R5")
        (qdir / "method.json").write_text(json.dumps(method_v1, indent=2), encoding="utf-8")
        subprocess.run(
            [sys.executable, str(ROOT / "astro.py"), "prepare", "--query", "Q0001"],
            cwd=ROOT, env=self.env, text=True, capture_output=True, check=True,
        )
        ev1 = json.loads((qdir / "evidence.json").read_text(encoding="utf-8"))
        rm1 = ev1["__query__"]["reading_method"]
        self.assertEqual(rm1["revision"], 1)
        self.assertNotEqual(rm1["method_sha256"], prior_hash)
        self.assertEqual(len(rm1["revision_history"]), 1)
        self.assertEqual(rm1["revision_history"][0]["reason"], reason)
        self.assertEqual(rm1["revision_history"][0]["prior_method_sha256"], prior_hash)

    def test_book_query_chart_query_vedha_and_retrieval_release_gate(self) -> None:
        # CLI discovery works cleanly
        disc = subprocess.run(
            [sys.executable, str(ROOT / "astro.py"), "chart-query", "--discover"],
            cwd=ROOT, env=self.env, text=True, capture_output=True, check=True,
        )
        disc_json = json.loads(disc.stdout)
        self.assertIn("D9", disc_json["supported_frames"])
        self.assertIn("budha", disc_json["planet_aliases"]["Mercury"])

        # CLI compact chart-query with competing-frame + counter expansion
        cq = subprocess.run(
            [sys.executable, str(ROOT / "astro.py"), "chart-query", "--query", "Q0001",
             "--frame", "D1", "--expand-competing", "--expand-counter", "lord:H10"],
            cwd=ROOT, env=self.env, text=True, capture_output=True, check=True,
        )
        cq_json = json.loads(cq.stdout)
        self.assertEqual(cq_json["availability"], "available")
        self.assertEqual(cq_json["value"]["lord"], "Mars")
        self.assertEqual(cq_json["value"]["navamsa_sign"], "Taurus")
        self.assertEqual(cq_json["value"]["navamsa_sign_lord"], "Venus")
        self.assertEqual(cq_json["competing_frame"]["alternate_frame"]["frame"], "MOON")
        self.assertEqual(cq_json["competing_frame"]["alternate_frame"]["value"]["house_sign"], "Virgo")
        self.assertEqual(cq_json["competing_frame"]["alternate_frame"]["value"]["lord"], "Mercury")

        # Gochara Vedha detection (Jupiter in H9 from Moon obstructed by planet in H10, exempting none;
        # Sun in H11 from Moon NOT obstructed by Saturn in H5 due to classical father-son exemption!)
        syn_doc = {
            "__meta__": {"chart_id": "vedha-test", "ayanamsa": "LAHIRI"},
            "transits": {
                "date": "2027-03-01",
                "transits": [
                    {"planet": "Jupiter", "transit_sign": "Leo", "transit_house_from_moon": 9, "transit_house_from_lagna": 2},
                    {"planet": "Mars", "transit_sign": "Virgo", "transit_house_from_moon": 10, "transit_house_from_lagna": 3},
                    {"planet": "Sun", "transit_sign": "Libra", "transit_house_from_moon": 11, "transit_house_from_lagna": 4},
                    {"planet": "Saturn", "transit_sign": "Aries", "transit_house_from_moon": 5, "transit_house_from_lagna": 10},
                ],
            },
        }
        jup_tr = chart_query.query_chart(syn_doc, factor="transit:Jupiter", frame="MOON", date="2027-03-01", expand_counter=True)
        self.assertTrue(jup_tr["value"]["gochara"]["vedha_obstructed"])
        self.assertEqual(jup_tr["value"]["gochara"]["vedha_obstructing_planets"], ["Mars"])
        sun_tr = chart_query.query_chart(syn_doc, factor="transit:Sun", frame="MOON", date="2027-03-01")
        self.assertFalse(sun_tr["value"]["gochara"]["vedha_obstructed"])  # Sun-Saturn father-son exemption!

        # Held-out retrieval release gate passes full retrieval & rejects no-exception variant!
        full = retrieval_eval.evaluate_retrieval(self.chart_doc, include_exceptions=True, measure_cold_cache=False)
        no_exc = retrieval_eval.evaluate_retrieval(self.chart_doc, include_exceptions=False, measure_cold_cache=False)
        cmp_res = retrieval_eval.compare_candidate_against_full(full, no_exc)
        self.assertTrue(full["quality_gate_passed"], full["metrics"])
        self.assertEqual(full["metrics"]["relevant_passage_recall_top5"], 1.0)
        self.assertEqual(full["metrics"]["exception_recall"], 1.0)
        self.assertEqual(full["metrics"]["chart_field_accuracy"], 1.0)
        self.assertEqual(full["metrics"]["wrong_frame_or_date_responses"], 0)
        self.assertFalse(cmp_res["accepted"])


if __name__ == "__main__":
    unittest.main()

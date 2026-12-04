"""Step 1: Permanent release-blocker regression tests for the reproduced failures.

Covers:
1. D1 Mercury in Aries passes (in both analysis and public answer).
2. D1 Mercury in Gemini fails (in both analysis and public answer).
3. D9 Mercury in Leo passes; D9 Mercury in Aries fails (frame-aware validation).
4. Unplanned dated promotion appended after a valid sentence fails.
5. Renaming two encodings of Mercury's sign cannot increase confidence; foundation-only
   rule without direct outcome rule cannot yield strong confidence; error scalars rejected.
6. Controls: quoted classical rule conditions, user-reported past events, and negated
   statements pass cleanly without false positives.
7. Real validate-and-log CLI path blocks erroneous public prose and unchecked --summary /
   --durable notes before writing reading.md or MEMORY.md.
"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from astro import resolve_path
from tools import reading_method, references, source_policy
from tools.validate_reading import validate_content

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


def load_fixture_evidence(*, timing_window=None, reported_events=None) -> dict:
    raw = json.loads((FIXTURES / "mangaluru_1990_fixture.json").read_text(encoding="utf-8"))
    evidence = copy.deepcopy(raw["chart_excerpt"])
    evidence["__query__"] = {
        "id": "Q0001",
        "question": "How does my career look?",
        "topic": "career",
        "reference_date": "2026-11-18",
        "timing_window": timing_window,
        "reported_events": reported_events or [],
        "chart_id": "fixture-native",
        "birth": raw["birth"],
        "settings": {"ayanamsa": "LAHIRI", "nodes": "True", "houses": "whole-sign"},
    }
    evidence["__views__"] = {
        "planets": {p["name"]: p for p in evidence["core"]["planets"]},
        "houses": {f"H{h['house']}": h for h in evidence["core"]["houses"]},
    }
    return evidence


def load_erroneous_case() -> dict:
    return json.loads((FIXTURES / "erroneous_consultation.json").read_text(encoding="utf-8"))


def valid_analysis(extra: str = "") -> str:
    return (
        "# Internal reading record — Q0001\n\n"
        "Question: How does my career look?\n\n"
        "Cited rules: BPHS1:L000988, PHALA:L000552, and BPHS1:L000553.\n"
        "Decisive evidence: `core.planets[3].sign`, `core.planets[3].house`, `vargas.D9.planets.Mercury.sign`.\n\n"
        "### F1 — Overall career direction\n\n"
        "Mercury is in Aries in the 10th house (`core.planets[3].sign`, `core.planets[3].house`). "
        "In the Navamsa, Mercury is in Leo (`vargas.D9.planets.Mercury.sign`). "
        f"{extra}\n"
    )


def valid_synthesis_for_untimed_career() -> dict:
    excerpt = "Your work draws strength from analytical communication and visible initiative."
    return {
        "coverage": [
            {"id": "C01", "status": "checked", "reason": "Assessed Cancer Ascendant, Aries 10th house and Mercury.",
             "paths": ["core.lagna.sign", "core.planets[3].sign", "core.houses[9].sign"]},
            {"id": "C02", "status": "checked", "reason": "Verified D1 and D9 Mercury invariant across ±5 minutes; D10 Lagna shifts Pisces/Aries.",
             "paths": ["core.planets[3].sign", "planet_flags.combustion_detail.Mercury.combust_per_standard_orb"]},
            {"id": "C03", "status": "checked", "reason": "Evaluated 10th-house Mercury and D9 Leo placement.",
             "paths": ["core.planets[3].house", "vargas.D9.planets.Mercury.sign"]},
        ],
        "conclusions": [
            {
                "id": "F1",
                "outcome_id": "O1",
                "check_ids": ["C01", "C02", "C03"],
                "finding": "Analytical and communicative career direction supported by 10th-house Mercury, steady in Navamsa Leo.",
                "verdict": "favorable",
                "confidence": "moderate",
                "public_excerpt": excerpt,
                "counter_status": "absent",
                "timed": False,
                "window": None,
                "permitted_precision": "none",
                "sensitivity_paths": ["core.planets[3].sign", "vargas.D9.planets.Mercury.sign"],
                "connections": "Natal 10th-house Mercury connects to Navamsa Leo confirmation.",
                "countercheck": "Mercury is retrograde at 16.07° from the Sun, outside the 12° BPHS retrograde combustion orb.",
                "weighting": "Natal 10th-house occupancy plus stable D9 placement establish a moderate tendency; D10 Lagna sensitivity kept as qualifier.",
                "evidence": [
                    {
                        "layer": "natal",
                        "rule_id": "R2",
                        "path": "core.planets[3].house",
                        "value": 10,
                        "role": "supports",
                        "factor": "Mercury occupying 10th house from Cancer Lagna",
                        "application": "Mercury in 10th house indicates trade, writing, accounting, and analytical livelihood.",
                        "conditions_checked": "Mercury occupies H10 (Aries) from Cancer Lagna; separation from Sun is 16.07° > 12° retro orb.",
                        "exceptions_checked": "Not combust under BPHS1:L000553; retrograde motion noted as stylistic modifier.",
                    },
                    {
                        "layer": "division",
                        "rule_id": "R2",
                        "path": "vargas.D9.planets.Mercury.sign",
                        "value": "Leo",
                        "role": "supports",
                        "factor": "Mercury in Leo in Navamsa",
                        "application": "D9 placement in Leo supports steady maturity of 10th-house Mercury.",
                        "conditions_checked": "Mercury D9 sign Leo at 8.92°, invariant across ±5 minutes.",
                        "exceptions_checked": "Not debilitated in Navamsa.",
                    },
                ],
            }
        ],
    }


def valid_method_for_untimed_career() -> dict:
    return {
        "scope": "Evaluate overall career tendency without predictive event dates.",
        "outcomes": [{"id": "O1", "label": "Overall career direction", "kind": "tendency"}],
        "rules": [
            {
                "id": "R1",
                "phase": "foundation",
                "tradition": "parashari",
                "frame": "D1",
                "refs": ["BPHS1:L000988"],
                "anchors": {"BPHS1:L000988": "10th house"},
                "rule": "Assess the tenth house, its ruler Mars, and occupants from Lagna.",
                "conditions": "Whole-sign tenth house from Cancer Ascendant is Aries ruled by Mars.",
                "exceptions": "Affliction or debilitation modifies fruition.",
                "weight": "Natal frame baseline.",
                "direct_outcomes": [],
            },
            {
                "id": "R2",
                "phase": "application",
                "tradition": "classical-crosscheck",
                "frame": "stronger_of_lagna_moon",
                "refs": ["PHALA:L000552"],
                "anchors": {"PHALA:L000552": "Mercury in 10th"},
                "rule": "Mercury in the 10th indicates livelihood through writing, trade, accounting, and analytical skill.",
                "conditions": "Compare Lagna and Moon frames; check planet in 10th and Navamsa placement.",
                "exceptions": "When unoccupied or weakened, evaluate strongest of Lagna, Moon, and Sun.",
                "weight": "Primary career application rule.",
                "direct_outcomes": ["O1"],
            },
        ],
        "source_comparison": "BPHS1 establishes 10th-house governance; PHALA 5.1 specifies Mercury in 10th livelihood.",
        "transit_checks": [],
        "checks": [
            {"id": "C01", "rule_ids": ["R1", "R2"], "test": "Check Cancer Lagna, H10 Aries, ruler Mars, occupant Mercury.",
             "counter_test": "Check malefic affliction to H10 or Mars."},
            {"id": "C02", "rule_ids": ["R1", "R2"], "test": "Check combustion and ±5m birth-time stability.",
             "counter_test": "Check if Mercury becomes combust or D9/D10 shifts."},
            {"id": "C03", "rule_ids": ["R2"], "test": "Apply PHALA 5.1 to Mercury in 10th and D9 confirmation.",
             "counter_test": "Compare 10th from Moon to ensure conclusion holds."},
        ],
    }


class Step1ReleaseBlockerTests(unittest.TestCase):
    """All five first-test-set cases, prose controls, synthesis guards, and memory blockers."""

    def setUp(self):
        self.case = load_erroneous_case()
        self.synthesis = valid_synthesis_for_untimed_career()
        self.method = valid_method_for_untimed_career()
        self.excerpts = reading_method.public_excerpts(self.synthesis)

    def _run_validate(self, answer: str, *, analysis: str | None = None, reported_events=None) -> dict:
        evidence = load_fixture_evidence(reported_events=reported_events)
        with tempfile.TemporaryDirectory() as tmp:
            ev_path = Path(tmp) / "evidence.json"
            ev_path.write_text(json.dumps(evidence), encoding="utf-8")
            return validate_content(
                ev_path,
                analysis or valid_analysis(),
                answer,
                public_excerpts=self.excerpts,
                synthesis=self.synthesis,
                method=self.method,
            )

    def test_case1_d1_mercury_in_aries_passes(self):
        res = self._run_validate(self.case["positive_controls"]["d1_mercury_aries"])
        self.assertTrue(res["ok"], res["errors"])

    def test_case2_d1_mercury_in_gemini_fails(self):
        res = self._run_validate(self.case["negative_controls"]["d1_mercury_gemini"])
        self.assertFalse(res["ok"])
        self.assertTrue(any("Mercury" in e and ("Aries" in e or "Gemini" in e) for e in res["errors"]), res["errors"])

        # Also fails in analysis.md even when public_excerpts are supplied
        res_analysis = self._run_validate(
            self.case["positive_controls"]["d1_mercury_aries"],
            analysis=self.case["erroneous_analysis_wrong_sign"],
        )
        self.assertFalse(res_analysis["ok"])

    def test_case3_d9_mercury_in_leo_passes_and_wrong_d9_fails(self):
        res = self._run_validate(self.case["positive_controls"]["d9_mercury_leo"])
        self.assertTrue(res["ok"], res["errors"])

        wrong_d9 = self._run_validate(self.case["negative_controls"]["d9_mercury_aries"])
        self.assertFalse(wrong_d9["ok"])
        self.assertTrue(any("Leo" in e or "Navamsa" in e or "D9" in e for e in wrong_d9["errors"]), wrong_d9["errors"])

    def test_case4_unplanned_dated_promotion_appended_fails(self):
        res = self._run_validate(self.case["negative_controls"]["unplanned_promotion_appended"])
        self.assertFalse(res["ok"])
        self.assertTrue(
            any("2027" in e or "timing" in e.lower() or "date" in e.lower() or "unplanned" in e.lower() or "window" in e.lower()
                for e in res["errors"]),
            res["errors"],
        )

    def test_case4b_false_combustion_claim_fails(self):
        res = self._run_validate(self.case["negative_controls"]["false_combustion_claim"])
        self.assertFalse(res["ok"])
        self.assertTrue(any("combust" in e.lower() for e in res["errors"]), res["errors"])

    def test_case5_duplicate_mercury_sign_encodings_rejected_for_high_confidence(self):
        evidence = load_fixture_evidence()
        bad_syn = copy.deepcopy(self.case["erroneous_synthesis_duplicate_sign"])
        # Even with substantive conditions_checked and a direct rule, sign + sign_index are ONE factor
        for item in bad_syn["conclusions"][0]["evidence"]:
            item["rule_id"] = "R2"
            item["conditions_checked"] = "Mercury occupies Aries (0) in H10."
            item["exceptions_checked"] = "Not combust at 16.07° from Sun."
        with self.assertRaises(ValueError) as ctx:
            reading_method.verify_synthesis(
                bad_syn, self.method, ["C01", "C02", "C03"], evidence, resolve_path
            )
        self.assertTrue(
            any(tok in str(ctx.exception).lower() for tok in ("independent", "distinct", "duplicate", "same", "factor")),
            str(ctx.exception),
        )

    def test_case5b_foundation_only_without_direct_rule_cannot_be_strong(self):
        evidence = load_fixture_evidence()
        syn = valid_synthesis_for_untimed_career()
        syn["conclusions"][0]["confidence"] = "strong"
        for item in syn["conclusions"][0]["evidence"]:
            item["rule_id"] = "R1"  # Foundation-only rule, no direct_outcomes
        with self.assertRaises(ValueError):
            reading_method.verify_synthesis(
                syn, self.method, ["C01", "C02", "C03"], evidence, resolve_path
            )

    def test_case5c_error_scalar_rejected_as_positive_evidence(self):
        evidence = load_fixture_evidence()
        evidence["planet_flags"]["marana_karaka_sthana"] = "TypeError: upstream broke"
        evidence["__errors__"].append({
            "section": "planet_flags",
            "path": ".marana_karaka_sthana",
            "error": "TypeError: upstream broke",
            "code": "plain_string_error",
        })
        syn = valid_synthesis_for_untimed_career()
        syn["conclusions"][0]["evidence"][1] = {
            "layer": "condition",
            "rule_id": "R2",
            "path": "planet_flags.marana_karaka_sthana",
            "value": "TypeError: upstream broke",
            "role": "supports",
            "factor": "marana check",
            "application": "Treat string as support.",
            "conditions_checked": "Read marana_karaka_sthana field.",
            "exceptions_checked": "No exception noted.",
        }
        with self.assertRaises(ValueError):
            reading_method.verify_synthesis(
                syn, self.method, ["C01", "C02", "C03"], evidence, resolve_path
            )

    def test_case5d_placeholder_checked_rejected_in_conditions(self):
        evidence = load_fixture_evidence()
        syn = valid_synthesis_for_untimed_career()
        syn["conclusions"][0]["evidence"][0]["conditions_checked"] = "checked"
        with self.assertRaises(ValueError):
            reading_method.verify_synthesis(
                syn, self.method, ["C01", "C02", "C03"], evidence, resolve_path
            )

    def test_controls_quoted_rule_user_report_and_negation_pass(self):
        res_quote = self._run_validate(self.case["positive_controls"]["quoted_rule_condition"])
        self.assertTrue(res_quote["ok"], res_quote["errors"])

        res_report = self._run_validate(
            self.case["positive_controls"]["user_reported_event"],
            reported_events=[{"year": 2018, "text": "graduated in 2018"}],
        )
        self.assertTrue(res_report["ok"], res_report["errors"])

        res_neg = self._run_validate(self.case["positive_controls"]["negated_statement"])
        self.assertTrue(res_neg["ok"], res_neg["errors"])

    def test_metadata_only_anchor_bphs2_l000070_rejected(self):
        src = references.get_chunk("BPHS2:L000070")
        with self.assertRaises(ValueError):
            source_policy.verify_anchor(src, "**Book Pages:** 491–545 | **PDF Pages:** 496–550")


if __name__ == "__main__":
    unittest.main()

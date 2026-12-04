"""Step 6 verification: rule predicates, cancellations, PHALA:L000552 dual-frame, specificity & weighting."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import astro  # noqa: E402
from tools import chart_query, reading_method, references, rule_eval  # noqa: E402


def _make_base_method_and_synthesis(vrules: dict, evidence: dict) -> tuple[dict, dict, dict]:
    checks = {"C01": "whole chart", "C02": "conditions & exceptions", "C03": "decisive vocation test"}
    refs = ["BPHS1:L000988", "PHALA:L000552", "JP2:L000388", "BPHS1:L000553", "BPHS1:L000693", "PHALA:L001630", "BPHS2:L000073"]
    opened = {r: reading_method.digest(references.get_chunk(r)["chunks"]) for r in refs}

    cmp_res = chart_query.compare_lagna_and_moon_strength(evidence)
    winner_map = {"D1": "lagna", "MOON": "moon", "both_branches_required": "both_close", "unresolved": "both_close"}
    sel_frame = winner_map[cmp_res["winner"]]

    method = {
        "schema_version": 2,
        "scope": "Career suitability evaluation for Mangaluru 1990 chart.",
        "tradition": "parashari",
        "period_systems": [],
        "frame_comparisons": [
            {
                "id": "FC1",
                "rule_ids": ["R2"],
                "candidates": ["lagna", "moon"],
                "method": "Parashari rasi occupancy, benefic association/Graha Drishti, and ruler Shadbala ratio",
            }
        ],
        "outcomes": [
            {"id": "O1", "label": "Specific vocation and career direction", "kind": "tendency",
             "domain": "career", "specificity": "specific"}
        ],
        "rules": [
            {
                "id": "R1", "phase": "foundation", "tradition": "parashari",
                "refs": ["BPHS1:L000988"],
                "anchors": {"BPHS1:L000988": vrules["BPHS1:L000988"]["verbatim_anchor"]},
                "rule": "Assess 10th house sign, ruler, and occupants from Lagna (BPHS Ch. 21).",
                "conditions": "10th house sign Aries, ruler Mars, occupant Mercury.",
                "exceptions": "Severe affliction without benefic relief weakens career rise.",
                "weight": "Natal career foundation.",
                "direct_outcomes": [],
            },
            {
                "id": "R2", "phase": "application", "tradition": "classical-crosscheck",
                "frame": "stronger_of_lagna_or_moon",
                "refs": ["PHALA:L000552"],
                "anchors": {"PHALA:L000552": vrules["PHALA:L000552"]["verbatim_anchor"]},
                "rule": "Judge livelihood from 10th house of stronger of Lagna or Moon and D9 ruler of 10th lord (Phaladeepika Ch. 5 vv. 1-5).",
                "conditions": "Compare Lagna vs Moon strength; check 10th occupant or D9 ruler of 10th lord.",
                "exceptions": "Combustion or unmitigated debilitation alters career fruition.",
                "weight": "Primary vocation rule.",
                "direct_outcomes": ["O1"],
                "predicates": [
                    {
                        "op": "any_of",
                        "predicates": [
                            {"op": "planet_in_house", "planet": "Mercury", "houses": [10], "frame": "D1"},
                            {"op": "house_lord_navamsa_lord", "house": 10, "lords": ["Venus"], "frame": "D1"},
                        ],
                    }
                ],
                "exception_predicates": [
                    {
                        "label": "Mercury BPHS combustion in 10th house",
                        "effect": "cancels_positive",
                        "predicate": {"op": "planet_combust", "planet": "Mercury", "equals": True},
                    }
                ],
            },
            {
                "id": "R3", "phase": "qualification", "tradition": "parashari",
                "refs": ["BPHS1:L000553"],
                "anchors": {"BPHS1:L000553": vrules["BPHS1:L000553"]["verbatim_anchor"]},
                "rule": "Retrograde Mercury is combust only within 12 degrees of Sun (BPHS Ch. 3).",
                "conditions": "Angular distance from Sun >= 12 degrees leaves retrograde Mercury uncombust.",
                "exceptions": "Within 12 degrees reduces outward planetary potency.",
                "weight": "Decisive combustion clearance on 10th-house Mercury.",
                "direct_outcomes": [],
                "predicates": [{"op": "planet_combust", "planet": "Mercury", "equals": False}],
            },
            {
                "id": "R4", "phase": "comparison", "tradition": "classical-crosscheck",
                "refs": ["JP2:L000388"],
                "anchors": {"JP2:L000388": vrules["JP2:L000388"]["verbatim_anchor"]},
                "rule": "Jataka Parijata Vol. II Ch. 15 transmits the parallel 10th-lord Navamsa livelihood rule.",
                "conditions": "Strongest reference 10th house and D9 ruler of 10th lord.",
                "exceptions": "Shared formula with Phaladeepika Ch. 5 counts once, not as independent confirmation.",
                "weight": "Textual parallel.",
                "direct_outcomes": [],
            },
        ],
        "source_comparison": "PHALA:L000552 and JP2:L000388 share the 10th-lord Navamsa livelihood formula and count once.",
        "transit_checks": [],
        "checks": [
            {"id": "C01", "rule_ids": ["R1", "R4"], "test": "Whole-chart Lagna, Moon, Sun, and H10.", "counter_test": "Malefic aspects on Lagna/H10."},
            {"id": "C02", "rule_ids": ["R3"], "test": "BPHS combustion check on retrograde Mercury and D9/D10 stability.", "counter_test": "Combustion or debilitation."},
            {"id": "C03", "rule_ids": ["R2"], "test": "Lagna vs Moon H10 and 10th-lord Navamsa ruler.", "counter_test": "Divergence between Lagna and Moon H10 branches."},
        ],
    }

    mars_d9_sign = evidence["vargas"]["D9"]["planets"]["Mars"]["sign"]
    merc_d1_sign = evidence["core"]["planets"][3]["sign"]
    synthesis = {
        "schema_version": 2,
        "frame_resolutions": [
            {
                "id": "FC1",
                "selected_frame": sel_frame,
                "paths": ["core.lagna.sign", "core.planets[1].sign", "strengths.shad_bala_summary.strength_ratio_by_planet.Moon"],
                "basis": cmp_res["reason"],
                "secondary_branch_summary": (
                    "Lagna branch gives H10 Aries (Mercury occupant; lord Mars in D9 Taurus ruled by Venus); "
                    "Moon branch gives H10 Virgo ruled by Mercury — analytical/advisory Mercury work survives both branches."
                ),
            }
        ],
        "coverage": [
            {"id": "C01", "status": "checked", "reason": "Checked Cancer Lagna, Moon in Sagittarius, and H10 Aries.",
             "paths": ["core.lagna.sign", "core.planets[1].sign", "core.houses[9].sign"]},
            {"id": "C02", "status": "checked", "reason": "Verified Mercury sep 16.0702 deg > 12 deg BPHS orb (not combust).",
             "paths": ["core.planets[3].is_combust", "core.planets[3].angular_distance_from_sun"]},
            {"id": "C03", "status": "checked", "reason": "Evaluated PHALA:L000552 across Lagna and Moon frames plus D9 Mars.",
             "paths": ["core.planets[3].sign", "vargas.D9.planets.Mars.sign"]},
        ],
        "conclusions": [
            {
                "id": "F1",
                "outcome_id": "O1",
                "check_ids": ["C01", "C02", "C03"],
                "finding": "Analytical, commercial, and advisory work led by uncombust 10th-house Mercury and Venus-ruled D9 of 10th lord Mars.",
                "verdict": "favorable",
                "confidence": "moderate",
                "public_excerpt": "Your chart favors analytical, communication, and advisory roles supported by Mercury in the tenth house and Venus guiding the tenth ruler's divisional placement.",
                "counter_status": "absent",
                "counter_evaluation": {
                    "factor": "BPHS combustion of retrograde Mercury in H10",
                    "result": "absent",
                    "impact": "Mercury sits 16.0702 degrees from the Sun (outside the 12-degree retrograde BPHS orb), leaving 10th-house expression uncombust.",
                    "paths": ["core.planets[3].is_combust", "core.planets[3].angular_distance_from_sun"],
                },
                "survives_both_branches": True,
                "timed": False,
                "window": None,
                "connections": "Mercury occupies H10 from Lagna and rules H10 (Virgo) from Moon; 10th lord Mars occupies Taurus Navamsa ruled by exalted Venus.",
                "countercheck": "Mercury is uncombust (16.0702 deg > 12 deg BPHS retrograde orb); neither Mercury nor Mars is debilitated.",
                "weighting": "Two distinct physical factors across natal and division layers backed by edition-verified PHALA:L000552.",
                "evidence": [
                    {
                        "layer": "natal", "rule_id": "R2", "path": "core.planets[3].sign", "value": merc_d1_sign,
                        "role": "supports", "eval_mode": "computed", "factor": "mercury_in_h10",
                        "application": "Mercury placed in Aries (10th house from Cancer Lagna) indicates analytical/intellectual livelihood.",
                        "conditions_checked": "Compared Lagna vs Moon strength; Mercury also rules 10th (Virgo) from Moon.",
                        "exceptions_checked": "Mercury not combust (16.0702 deg > 12 deg retrograde orb) and not debilitated.",
                    },
                    {
                        "layer": "division", "rule_id": "R2", "path": "vargas.D9.planets.Mars.sign", "value": mars_d9_sign,
                        "role": "supports", "eval_mode": "computed", "factor": "h10_lord_mars_d9_taurus",
                        "application": "10th lord Mars sits in Taurus Navamsa ruled by exalted Venus, adding design/advisory/value refinement.",
                        "conditions_checked": "Navamsa sign Taurus computed directly from sidereal longitude.",
                        "exceptions_checked": "Venus is exalted in Pisces and free of combustion.",
                    },
                    {
                        "layer": "condition", "rule_id": "R3", "path": "core.planets[3].is_combust", "value": False,
                        "role": "supports", "eval_mode": "computed", "factor": "mercury_uncombust_bphs",
                        "application": "Mercury is not combust under BPHS Ch. 3 retrograde 12-degree orb.",
                        "conditions_checked": "Separation 16.0702 deg exceeds 12.0 deg threshold.",
                        "exceptions_checked": "Library mismatch audited and excluded from support.",
                    },
                ],
            }
        ],
    }
    return method, synthesis, opened


class TestStep6RuleEvalAndWeighting(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        references.build_index(quiet=True)
        cls.vrules = references.load_verified_rules()
        cls.tmp = tempfile.TemporaryDirectory(prefix="jyotish-step6-")
        out = Path(cls.tmp.name) / "chart.json"
        subprocess.run(
            [
                sys.executable, str(ROOT / "engine" / "compute_chart.py"),
                "--name", "Step6 Native", "--date", "1990-05-15", "--time", "10:30:00",
                "--lat", "12.9141", "--lon", "74.8560", "--tz", "5.5",
                "--iana-timezone", "Asia/Kolkata", "--now", "2026-11-18",
                "--transit", "2026-11-18", "--transit-no-events",
                "--sections", "core,planet_flags,vargas,strengths,ashtakavarga,arudhas,karakas,doshas,dasha,narayana",
                "--out", str(out),
            ],
            cwd=ROOT, check=True, capture_output=True, text=True,
        )
        cls.evidence = json.loads(out.read_text(encoding="utf-8"))
        cls.evidence["__query__"] = {
            "id": "Q0001", "chart_id": "step6-fixture", "reference_date": "2026-11-18",
            "timing_window": None, "settings": {"ayanamsa": "LAHIRI", "nodes": "True", "houses": "whole-sign"},
        }
        cls.evidence["__views__"] = {
            "planets": {r["name"]: r for r in cls.evidence["core"]["planets"]},
            "houses": {f"H{r['house']}": r for r in cls.evidence["core"]["houses"]},
        }

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_valid_multi_factor_strengthens_while_duplicates_and_repeated_passages_collapse(self) -> None:
        method, synth, opened = _make_base_method_and_synthesis(self.vrules, self.evidence)
        _, checks = reading_method.verify_method(method, {"C01": "a", "C02": "b", "C03": "c"}, opened)

        # Proper 2nd independent factor (D1 Mercury + D9 Mars + BPHS uncombust) passes moderate AND strong!
        self.assertEqual(reading_method.verify_synthesis(synth, method, checks, self.evidence, astro.resolve_path), ["F1"])
        strong_synth = copy.deepcopy(synth)
        strong_synth["conclusions"][0]["confidence"] = "strong"
        self.assertEqual(reading_method.verify_synthesis(strong_synth, method, checks, self.evidence, astro.resolve_path), ["F1"])

        # Now replace independent factors with 3 copies of Mercury's D1 placement + repeated JP2 passage:
        # MUST fail 'moderate' and 'strong', and succeed ONLY when downgraded to 'qualified'!
        dup_method = copy.deepcopy(method)
        dup_method["rules"][3]["phase"] = "application"
        dup_method["rules"][3]["direct_outcomes"] = ["O1"]
        dup_synth = copy.deepcopy(synth)
        dup_synth["conclusions"][0]["evidence"] = [
            {
                "layer": "natal", "rule_id": "R2", "path": "core.planets[3].sign", "value": "Aries",
                "role": "supports", "factor": "mercury_sign",
                "application": "Mercury in Aries H10.", "conditions_checked": "D1 sign Aries.", "exceptions_checked": "Not combust.",
            },
            {
                "layer": "condition", "rule_id": "R4", "path": "core.planets[3].sign_index", "value": 0,
                "role": "supports", "factor": "mercury_index",
                "application": "Same Mercury Aries placement via sign_index and repeated JP2 passage.",
                "conditions_checked": "D1 sign index 0.", "exceptions_checked": "Not combust.",
            },
            {
                "layer": "natal", "rule_id": "R4", "path": "core.planets[3].house", "value": 10,
                "role": "supports", "factor": "mercury_house",
                "application": "Third copy of same D1 Mercury placement.",
                "conditions_checked": "House 10.", "exceptions_checked": "Not combust.",
            },
        ]
        ws = reading_method.evidence_weight_summary(dup_synth["conclusions"][0], dup_method, self.evidence)
        self.assertEqual(ws["distinct_physical_factors"], 1)
        self.assertEqual(ws["distinct_doctrine_families"], 1)  # PHALA:L000552 + JP2:L000388 collapse!
        self.assertEqual(ws["recommended_max_confidence"], "qualified")

        with self.assertRaisesRegex(ValueError, "physically distinct supporting factors"):
            reading_method.verify_synthesis(dup_synth, dup_method, checks, self.evidence, astro.resolve_path)
        dup_synth["conclusions"][0]["confidence"] = "qualified"
        self.assertEqual(reading_method.verify_synthesis(dup_synth, dup_method, checks, self.evidence, astro.resolve_path), ["F1"])

    def test_failed_prerequisite_unknown_error_scalar_and_activated_cancellation(self) -> None:
        method, synth, opened = _make_base_method_and_synthesis(self.vrules, self.evidence)
        _, checks = reading_method.verify_method(method, {"C01": "a", "C02": "b", "C03": "c"}, opened)

        # 1. Failed prerequisite (claiming Jupiter sits in H10 when Jupiter sits in Gemini H12!) rejected
        m_fail = copy.deepcopy(method)
        m_fail["rules"][1]["predicates"] = [{"op": "planet_in_house", "planet": "Jupiter", "houses": [10], "frame": "D1"}]
        with self.assertRaisesRegex(ValueError, "prerequisite FAILED.*Jupiter in D1 H12"):
            reading_method.verify_synthesis(synth, m_fail, checks, self.evidence, astro.resolve_path)

        # 2. Unknown prerequisite from error scalar / missing path rejected as positive support (never 'met'!)
        ev_err = copy.deepcopy(self.evidence)
        ev_err["strengths"]["broken_metric"] = "ZeroDivisionError: float division by zero"
        m_unk = copy.deepcopy(method)
        m_unk["rules"][1]["predicates"] = [{"op": "path_equals", "path": "strengths.broken_metric", "value": 1}]
        with self.assertRaisesRegex(ValueError, "UNKNOWN/unavailable"):
            reading_method.verify_synthesis(synth, m_unk, checks, ev_err, astro.resolve_path)

        # Citing error scalar directly as evidence also rejected!
        s_err = copy.deepcopy(synth)
        s_err["conclusions"][0]["evidence"].append({
            "layer": "condition", "rule_id": "R3", "path": "strengths.broken_metric",
            "value": "ZeroDivisionError: float division by zero", "role": "supports",
            "factor": "broken_scalar", "application": "Invalid support.",
            "conditions_checked": "Checked scalar.", "exceptions_checked": "Checked error.",
        })
        with self.assertRaisesRegex(ValueError, "cannot use strengths.broken_metric as supports"):
            reading_method.verify_synthesis(s_err, method, checks, ev_err, astro.resolve_path)

        # 3. Activated cancellation (retrograde condition set as cancels_positive) blocks 'favorable' & 'strong',
        #    and succeeds when verdict downgraded to 'mixed' + counter-evidence cited!
        m_canc = copy.deepcopy(method)
        m_canc["rules"][1]["exception_predicates"] = [
            {
                "label": "Retrograde delay/revision exception on Mercury",
                "effect": "cancels_positive",
                "predicate": {"op": "planet_retrograde", "planet": "Mercury", "equals": True},
            }
        ]
        with self.assertRaisesRegex(ValueError, "cannot keep verdict='favorable'.*cancellation/exception is active"):
            reading_method.verify_synthesis(synth, m_canc, checks, self.evidence, astro.resolve_path)

        s_mixed = copy.deepcopy(synth)
        s_mixed["conclusions"][0]["verdict"] = "mixed"
        s_mixed["conclusions"][0]["confidence"] = "strong"
        s_mixed["conclusions"][0]["counter_status"] = "present"
        s_mixed["conclusions"][0]["counter_evaluation"]["result"] = "present"
        s_mixed["conclusions"][0]["evidence"].append({
            "layer": "condition", "rule_id": "R3", "path": "core.planets[3].is_retrograde", "value": True,
            "role": "counters", "factor": "mercury_retrograde",
            "application": "Retrograde Mercury introduces non-linear career shifts.",
            "conditions_checked": "Mercury retrograde in Aries.", "exceptions_checked": "Uncombust.",
        })
        with self.assertRaisesRegex(ValueError, "cannot claim 'strong' confidence"):
            reading_method.verify_synthesis(s_mixed, m_canc, checks, self.evidence, astro.resolve_path)
        s_mixed["conclusions"][0]["confidence"] = "moderate"
        self.assertEqual(reading_method.verify_synthesis(s_mixed, m_canc, checks, self.evidence, astro.resolve_path), ["F1"])

    def test_neecha_bhanga_mitigates_adverse_without_fabricating_favorable_event(self) -> None:
        # Synthetic chart: Cancer Lagna, Mars debilitated in Cancer (H1), dispositor Moon in Libra (H4 kendra!)
        nb_doc = {
            "__meta__": {"chart_id": "nb-test", "ayanamsa": "LAHIRI"},
            "core": {
                "lagna": {"sign": "Cancer", "sign_index": 3, "sign_lord": "Moon", "degree": 12.0},
                "planets": [
                    {"name": "Moon", "sign": "Libra", "sign_index": 6, "house": 4, "degree": 10.0},
                    {"name": "Mars", "sign": "Cancer", "sign_index": 3, "house": 1, "degree": 20.0, "dignity": "Debilitated"},
                    {"name": "Jupiter", "sign": "Sagittarius", "sign_index": 8, "house": 6, "degree": 5.0},
                ],
            },
            "vargas": {"D9": {"lagna_sign": "Libra", "planets": {"Mars": {"sign": "Capricorn", "degree": 15.0, "house": 4}}}},
        }
        res = rule_eval.evaluate_neecha_bhanga(nb_doc, "Mars")
        self.assertEqual(res["status"], "met")
        self.assertIn("dispositor_Moon_in_kendra_H4_from_Lagna", res["clauses_met"])
        self.assertIn("exalted_in_D9_Capricorn", res["clauses_met"])

        # Non-debilitated planet returns 'failed' with is_debilitated=False
        res_jup = rule_eval.evaluate_neecha_bhanga(nb_doc, "Jupiter")
        self.assertEqual(res_jup["status"], "failed")
        self.assertFalse(res_jup["is_debilitated"])

    def test_phala_l000552_dual_frame_placeholder_rejection_specificity_and_interpretive_boundary(self) -> None:
        method, synth, opened = _make_base_method_and_synthesis(self.vrules, self.evidence)
        _, checks = reading_method.verify_method(method, {"C01": "a", "C02": "b", "C03": "c"}, opened)

        # 1. Bare placeholder "checked" rejected in conditions_checked!
        s_ph = copy.deepcopy(synth)
        s_ph["conclusions"][0]["evidence"][0]["conditions_checked"] = "checked"
        with self.assertRaisesRegex(ValueError, "placeholder"):
            reading_method.verify_synthesis(s_ph, method, checks, self.evidence, astro.resolve_path)

        # 2. Omitting frame_comparisons / frame_resolutions on PHALA:L000552 specific outcome rejected!
        m_nofc = copy.deepcopy(method)
        m_nofc["frame_comparisons"] = []
        s_nofc = copy.deepcopy(synth)
        s_nofc["frame_resolutions"] = []
        with self.assertRaisesRegex(ValueError, "Lagna-vs-Moon comparison"):
            reading_method.verify_synthesis(s_nofc, m_nofc, checks, self.evidence, astro.resolve_path)

        # 3. Falsely reversing the computed stronger frame is rejected!
        cmp_res = chart_query.compare_lagna_and_moon_strength(self.evidence)
        if cmp_res["winner"] in ("D1", "MOON"):
            wrong_frame = "moon" if cmp_res["winner"] == "D1" else "lagna"
            s_wrong = copy.deepcopy(synth)
            s_wrong["frame_resolutions"][0]["selected_frame"] = wrong_frame
            with self.assertRaisesRegex(ValueError, "contradicting computed inputs"):
                reading_method.verify_synthesis(s_wrong, method, checks, self.evidence, astro.resolve_path)
        else:
            s_one = copy.deepcopy(synth)
            s_one["frame_resolutions"][0]["selected_frame"] = "lagna"
            s_one["frame_resolutions"][0]["secondary_branch_summary"] = ""
            with self.assertRaisesRegex(ValueError, "evaluating both branches"):
                reading_method.verify_synthesis(s_one, method, checks, self.evidence, astro.resolve_path)

        # 4. Broad house significator (BPHS1:L000693) cannot establish specific vocation!
        m_broad = copy.deepcopy(method)
        m_broad["rules"][1] = {
            "id": "R2", "phase": "application", "tradition": "parashari",
            "refs": ["BPHS1:L000693"],
            "anchors": {"BPHS1:L000693": self.vrules["BPHS1:L000693"]["verbatim_anchor"]},
            "rule": "BPHS Ch. 11 general significations of the twelve houses.",
            "conditions": "General 10th house significations.", "exceptions": "General affliction.",
            "weight": "Broad overview only.", "direct_outcomes": ["O1"],
        }
        with self.assertRaisesRegex(ValueError, "broad house significator cannot establish"):
            reading_method.verify_synthesis(synth, m_broad, checks, self.evidence, astro.resolve_path)

        # 5. Missing direct_outcomes on narrow untimed finding rejected!
        m_nodir = copy.deepcopy(method)
        m_nodir["rules"][1]["direct_outcomes"] = []
        with self.assertRaisesRegex(ValueError, "direct_outcomes"):
            reading_method.verify_synthesis(synth, m_nodir, checks, self.evidence, astro.resolve_path)

        # 6. Named spouse identity outcome rejected unless verdict='insufficient'!
        m_id = copy.deepcopy(method)
        m_id["outcomes"][0]["label"] = "Named spouse identity and initials"
        with self.assertRaisesRegex(ValueError, "named spouse|identity"):
            reading_method.verify_synthesis(synth, m_id, checks, self.evidence, astro.resolve_path)

        # 7. Explicit boundary between computed predicate and practitioner interpretive review!
        m_int = copy.deepcopy(method)
        m_int["rules"][1]["predicates"].append({
            "op": "interpretive",
            "id": "IC_modern_analog",
            "description": "Translating classical Mercury/Venus craft motifs into modern software/design consulting.",
        })
        with self.assertRaisesRegex(ValueError, "interpretive_reviews"):
            reading_method.verify_synthesis(synth, m_int, checks, self.evidence, astro.resolve_path)

        s_bad_kind = copy.deepcopy(synth)
        s_bad_kind["interpretive_reviews"] = [{
            "id": "IC_modern_analog", "kind": "computed", "judgment": "supports",
            "reasoning": "Claiming modern career analog was deterministically computed.",
        }]
        with self.assertRaisesRegex(ValueError, "never label an interpretive judgment as computed"):
            reading_method.verify_synthesis(s_bad_kind, m_int, checks, self.evidence, astro.resolve_path)

        s_good_int = copy.deepcopy(synth)
        s_good_int["interpretive_reviews"] = [{
            "id": "IC_modern_analog", "kind": "interpretive", "judgment": "supports",
            "reasoning": "Practitioner synthesis mapping classical Mercury analytics + Venus Taurus refinement to modern advisory/product roles.",
        }]
        self.assertEqual(reading_method.verify_synthesis(s_good_int, m_int, checks, self.evidence, astro.resolve_path), ["F1"])

    def test_unverified_exception_cannot_independently_cancel(self) -> None:
        """An exception backed only by an unverified source cannot cancel a conclusion.

        Owner decision (2026-12-03): Saravali I/II are UNVERIFIED. An exception whose
        exception_refs are all unverified may qualify a reading but must not
        independently cancel a positive conclusion; verified corroboration is required.
        """
        evidence = {"core": {"lagna": {"sign": "Aries"}, "planets": [{"is_combust": True}]}}
        exc_pred = {"effect": "cancels_positive", "label": "Rajayoga Bhanga",
                    "predicate": {"op": "path_equals", "path": "core.planets[0].is_combust", "value": True}}

        # Rule backed ONLY by an unverified Saravali exception source.
        rule_unv = {
            "id": "R_UNV",
            "predicates": [{"op": "path_equals", "path": "core.lagna.sign", "value": "Aries"}],
            "exception_predicates": [exc_pred],
            "exception_refs": ["SAR2:L002591"],
        }
        res_unv = rule_eval.evaluate_rule_application(rule_unv, evidence, astro.resolve_path)
        self.assertEqual(res_unv["overall"], "met")
        self.assertEqual(res_unv["cancels_positive"], [],
                         "unverified-only exception must not independently cancel")
        self.assertEqual(len(res_unv["unverified_cancellations"]), 1,
                         "the met cancellation is recorded as unverified, not decisive")

        # Same exception with verified corroboration (PHALA) cancels normally.
        rule_ver = dict(rule_unv)
        rule_ver["id"] = "R_VER"
        rule_ver["exception_refs"] = ["SAR2:L002591", "PHALA:L000915"]
        res_ver = rule_eval.evaluate_rule_application(rule_ver, evidence, astro.resolve_path)
        self.assertEqual(len(res_ver["cancels_positive"]), 1,
                         "verified corroboration lets the exception cancel independently")
        self.assertEqual(res_ver["unverified_cancellations"], [])


if __name__ == "__main__":
    unittest.main()

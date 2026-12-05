"""Step 3 verification: timing hierarchy, Narayana adapter, birth intervals, unknown time & boundaries."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from copy import deepcopy
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import astro  # noqa: E402
from tools import birth as birth_tools, reading_method, sensitivity  # noqa: E402


def _make_cov(checks=("C01", "C02", "C03")) -> list[dict]:
    return [
        {"id": "C01", "status": "checked", "reason": "Whole chart Ascendant, planets, and houses checked.",
         "paths": ["core.lagna", "core.planets", "core.houses"]},
        {"id": "C02", "status": "checked", "reason": "Exceptions and multi-point birth sensitivity checked.",
         "paths": ["core.planets"]},
        *[{"id": c, "status": "checked", "reason": "Topic-specific factors and period rows evaluated.",
           "paths": ["core.planets"]} for c in checks if c not in ("C01", "C02")],
    ]


def _ev_row(layer: str, rule_id: str, path: str, val, *, role: str = "supports", factor: str = "") -> dict:
    return {
        "layer": layer,
        "rule_id": rule_id,
        "path": path,
        "value": val,
        "role": role,
        "factor": factor or f"{layer}:{path}",
        "application": f"Applies {rule_id} via {path} with non-afflicted state verified.",
        "conditions_checked": "Sign dignity, house lordship, and frame alignment verified.",
        "exceptions_checked": "Combustion, retrograde motion, and opposing aspects evaluated.",
    }


class TestStep3TimingAndSensitivity(unittest.TestCase):
    def _mangaluru_feb_2027_evidence(self) -> dict:
        base = {
            "core": {
                "lagna": {"sign": "Cancer", "sign_index": 3, "longitude": 91.8797},
                "planets": [
                    {"name": "Sun", "sign": "Taurus", "degree": 0.3947, "longitude": 30.3947, "house": 11, "is_combust": False, "is_retrograde": False},
                    {"name": "Moon", "sign": "Capricorn", "degree": 15.1, "longitude": 285.1, "house": 7, "is_combust": False, "is_retrograde": False},
                    {"name": "Mars", "sign": "Pisces", "degree": 5.2, "longitude": 335.2, "house": 9, "is_combust": False, "is_retrograde": False},
                    {"name": "Mercury", "sign": "Aries", "degree": 14.3245, "longitude": 14.3245, "house": 10, "is_combust": False, "is_retrograde": True},
                ],
                "houses": [{"house": i, "sign_index": (2 + i) % 12, "sign": astro.topic_catalog and "Cancer",
                            "sign_lord": "Mars", "planets_in_house": []} for i in range(1, 13)],
            },
            "vargas": {
                "D9": {"lagna": {"sign": "Cancer", "degree": 16.92}, "planets": {"Mercury": {"sign": "Leo", "degree": 8.92, "house": 2}}},
                "D10": {"lagna": {"sign": "Pisces", "degree": 18.80}, "planets": {"Mercury": {"sign": "Leo", "degree": 23.24, "house": 6}}},
            },
            "strengths": {"shad_bala_summary": {"Sun": {"ratio": 1.35}, "Mars": {"ratio": 1.03}}},
            "fine_dasha": {
                "calendar": [
                    {"level": 1, "lords": ["Rahu"], "start": "2027-02-01 00:00", "end": "2027-03-01 00:00",
                     "period_start": "2011-12-12 13:03", "period_end": "2029-12-12 03:41"},
                    {"level": 2, "lords": ["Rahu", "Sun"], "start": "2027-02-01 00:00", "end": "2027-03-01 00:00",
                     "period_start": "2026-06-30 02:29", "period_end": "2027-05-23 17:19"},
                ]
            },
            "narayana": {
                "running": [
                    {"level": 1, "signs": ["Taurus(Venus)"], "start": "2022-05-15 14:17", "end": "2033-05-15 09:35"},
                ]
            },
            "transit_search": {"queries": []},
        }
        # 4 interior+endpoint samples across -5..+5 minutes; D10 Lagna shifts to Aries on +2.5 and +5
        cases = []
        for off, lag_lon, d10_sign in ((-5.0, 90.65, "Pisces"), (-2.5, 91.26, "Pisces"), (2.5, 92.49, "Aries"), (5.0, 93.11, "Aries")):
            c = deepcopy(base)
            c["offset_minutes"] = off
            c["status"] = "ok"
            c["core"]["lagna"]["longitude"] = lag_lon
            c["vargas"]["D10"]["lagna"]["sign"] = d10_sign
            cases.append(c)
        plan = {
            "mode": "symmetric_interval", "time_accuracy": "stated", "ascendant_established": True,
            "margin_minutes": 5, "low_offset_minutes": -5.0, "high_offset_minutes": 5.0,
            "sample_offsets_minutes": [-5.0, -2.5, 2.5, 5.0],
        }
        inv = sensitivity.summarize_interval_invariance(base, cases, plan)
        return {
            **base,
            "__query__": {"timing_window": {"start": "2027-02-01", "end": "2027-02-28"}},
            "birth_sensitivity": {**plan, **inv, "cases": cases},
        }

    def test_february_active_period_passes_withholds_event_and_gates_d10_materiality(self) -> None:
        ev = self._mangaluru_feb_2027_evidence()
        method = {
            "period_systems": ["vimshottari"],
            "outcomes": [
                {"id": "O1", "label": "Natal career authority potential", "kind": "tendency"},
                {"id": "O2", "label": "Active career period in February 2027", "kind": "active_period"},
                {"id": "O3", "label": "Concrete promotion event in February 2027", "kind": "event"},
            ],
            "rules": [
                {"id": "R1", "phase": "foundation"},
                {"id": "R2", "phase": "application", "direct_outcomes": ["O1"]},
                {"id": "R3", "phase": "timing", "period_system": "vimshottari", "direct_outcomes": ["O2", "O3"]},
            ],
            "checks": [{"id": c, "rule_ids": ["R1", "R2", "R3"]} for c in ("C01", "C02", "C03")],
            "transit_checks": [],
        }
        syn = {
            "coverage": _make_cov(),
            "conclusions": [
                {
                    "id": "F1", "outcome_id": "O1", "check_ids": ["C01", "C03"],
                    "finding": "Mercury occupies the tenth house in Aries with uncombust retrograde clarity.",
                    "verdict": "favorable", "confidence": "qualified",
                    "public_excerpt": "Your natal chart supports visible professional responsibility.",
                    "counter_status": "absent", "timed": False, "window": None, "sensitivity_paths": [],
                    "connections": "10th occupant Mercury connects speech/analysis to career.",
                    "countercheck": "Mercury is uncombust per BPHS; D10 Lagna shifts within five minutes.",
                    "weighting": "Natal 10th house placement holds across all birth-time samples.",
                    "evidence": [
                        _ev_row("natal", "R2", "core.planets[3].house", 10),
                        _ev_row("division", "R2", "vargas.D10.lagna.sign", "Pisces", role="qualifies"),
                    ],
                },
                {
                    "id": "F2", "outcome_id": "O2", "check_ids": ["C02", "C03"],
                    "finding": "Rahu-Sun sub-period remains active across all of February 2027.",
                    "verdict": "favorable", "confidence": "moderate",
                    "public_excerpt": "February 2027 sits inside an active Rahu-Sun career sub-period.",
                    "counter_status": "absent", "timed": True, "permitted_precision": "month",
                    "window": {"start": "2027-02-01", "end": "2027-02-28"},
                    "sensitivity_paths": ["core.planets[0].house"],
                    "connections": "Sun in the 11th house activates gains and recognition during Rahu-Sun.",
                    "countercheck": "Rahu-Sun boundaries span June 2026 to May 2027 across all offsets.",
                    "weighting": "Report as a month-level active period without inventing a promotion day.",
                    "evidence": [
                        _ev_row("natal", "R2", "core.planets[0].house", 11),
                        _ev_row("period", "R3", "fine_dasha.calendar[1].lords[1]", "Sun"),
                    ],
                },
                {
                    "id": "F3", "outcome_id": "O3", "check_ids": ["C02", "C03"],
                    "finding": "No independent event trigger establishes a promotion in February 2027.",
                    "verdict": "insufficient", "confidence": "insufficient",
                    "public_excerpt": "The chart does not establish a specific promotion date in February 2027.",
                    "counter_status": "absent", "timed": False, "window": None, "sensitivity_paths": [],
                    "connections": "Active period alone does not prove a concrete promotion event.",
                    "countercheck": "No classical transit trigger narrows February to a promotion date.",
                    "weighting": "Withheld per three-tier timing contract.",
                    "evidence": [],
                },
            ],
        }
        findings = reading_method.verify_synthesis(syn, method, ["C01", "C02", "C03"], ev, astro.resolve_path)
        self.assertEqual(findings, ["F1", "F2", "F3"])

        # Materiality check: F1 cited D10 Lagna (disclose=True), F2 did NOT rely on D10 (disclose=False)!
        mat = reading_method.material_sensitivity_report(ev, syn, astro.resolve_path)
        self.assertTrue(mat["F1"]["disclose_to_reader"])
        self.assertFalse(mat["F2"]["disclose_to_reader"])
        self.assertIn("vargas.D10.lagna.sign", mat["F2"]["non_material_changed_paths"])

        # Reject if O3 (event) tries to claim favorable without an independent trigger!
        bad_event = deepcopy(syn)
        bad_event["conclusions"][2].update({
            "verdict": "favorable", "confidence": "qualified", "timed": True,
            "window": {"start": "2027-02-01", "end": "2027-02-28"},
            "sensitivity_paths": ["core.planets[0].house"],
            "evidence": deepcopy(syn["conclusions"][1]["evidence"]),
        })
        with self.assertRaisesRegex(ValueError, "distinct natal, period and trigger"):
            reading_method.verify_synthesis(bad_event, method, ["C01", "C02", "C03"], ev, astro.resolve_path)

        # Reject if O2 (active_period) tries to over-narrow to a single exact day!
        bad_day = deepcopy(syn)
        bad_day["conclusions"][1]["window"] = {"start": "2027-02-14", "end": "2027-02-14"}
        bad_day["conclusions"][1]["permitted_precision"] = "day"
        with self.assertRaisesRegex(ValueError, "active_period outcome and may only report"):
            reading_method.verify_synthesis(bad_day, method, ["C01", "C02", "C03"], ev, astro.resolve_path)

        # Reject if F1 promotes volatile D10 Lagna from qualifier to positive support!
        bad_d10 = deepcopy(syn)
        bad_d10["conclusions"][0]["evidence"][1]["role"] = "supports"
        with self.assertRaisesRegex(ValueError, "vargas.D10.lagna.sign"):
            reading_method.verify_synthesis(bad_d10, method, ["C01", "C02", "C03"], ev, astro.resolve_path)

    def test_narayana_sign_period_validated_only_when_planned_and_stable(self) -> None:
        ev = self._mangaluru_feb_2027_evidence()
        method_unplanned = {
            "period_systems": ["vimshottari"],
            "outcomes": [{"id": "O1", "label": "Gains period in February 2027", "kind": "active_period"}],
            "rules": [
                {"id": "R1", "phase": "foundation"},
                {"id": "R2", "phase": "timing", "direct_outcomes": ["O1"]},
            ],
            "checks": [{"id": c, "rule_ids": ["R1", "R2"]} for c in ("C01", "C02", "C03")],
        }
        syn = {
            "coverage": _make_cov(),
            "conclusions": [{
                "id": "F1", "outcome_id": "O1", "check_ids": ["C01", "C03"],
                "finding": "Narayana Taurus mahadasha activates the 11th sign across February 2027.",
                "verdict": "favorable", "confidence": "moderate",
                "public_excerpt": "Taurus sign period keeps eleventh-house themes active in February 2027.",
                "counter_status": "absent", "timed": True, "permitted_precision": "month",
                "window": {"start": "2027-02-01", "end": "2027-02-28"},
                "sensitivity_paths": ["core.lagna.sign"],
                "connections": "Taurus is the 11th sign from Cancer Lagna.",
                "countercheck": "Taurus Narayana MD spans 2022–2033 across all birth offsets.",
                "weighting": "Validated BPHS sign-dasha active period.",
                "evidence": [
                    _ev_row("natal", "R1", "core.lagna.sign", "Cancer"),
                    _ev_row("period", "R2", "narayana.running[0].signs[0]", "Taurus(Venus)"),
                ],
            }],
        }
        # Rejected when Narayana wasn't explicitly planned on the timing rule!
        with self.assertRaisesRegex(ValueError, "Narayana"):
            reading_method.verify_synthesis(syn, method_unplanned, ["C01", "C02", "C03"], ev, astro.resolve_path)

        # Passes when explicitly planned and rule-backed!
        method_planned = deepcopy(method_unplanned)
        method_planned["period_systems"] = ["narayana"]
        method_planned["rules"][1]["period_system"] = "narayana"
        self.assertEqual(
            reading_method.verify_synthesis(syn, method_planned, ["C01", "C02", "C03"], ev, astro.resolve_path),
            ["F1"],
        )

        # Fails when a sensitivity sample shifts the Narayana sign period!
        ev_shifted = deepcopy(ev)
        ev_shifted["birth_sensitivity"]["cases"][2]["narayana"]["running"][0]["signs"] = ["Gemini(Mercury)"]
        with self.assertRaisesRegex(ValueError, "loses period support \\(narayana\\)"):
            reading_method.verify_synthesis(syn, method_planned, ["C01", "C02", "C03"], ev_shifted, astro.resolve_path)

    def test_interior_sample_excursion_and_strength_threshold_crossing_caught(self) -> None:
        ev = self._mangaluru_feb_2027_evidence()
        # Endpoints -5 and +5 both agree on Mars Shadbala >= 1.0, while interior +2.5 dips to 0.97!
        ev["birth_sensitivity"]["cases"][2]["strengths"]["shad_bala_summary"]["Mars"]["ratio"] = 0.97
        ok, reason = sensitivity.check_value_stability(
            ev, "strengths.shad_bala_summary.Mars.ratio", 1.03, astro.resolve_path,
        )
        self.assertFalse(ok)
        self.assertIn("shadbala_minimum_ratio_1.0", reason or "")

        # Continuous D10 boundary sweep caught EVEN when categorical endpoints are forced identical!
        ev["birth_sensitivity"]["cases"][3]["vargas"]["D10"]["lagna"]["sign"] = "Pisces"
        ev["birth_sensitivity"]["cases"][2]["vargas"]["D10"]["lagna"]["sign"] = "Pisces"
        ok_wrap, reason_wrap = sensitivity.check_value_stability(
            ev, "vargas.D10.lagna.sign", "Pisces", astro.resolve_path,
        )
        self.assertFalse(ok_wrap)
        self.assertIn("D10 Lagna boundary", reason_wrap or "")

        # Interior-only categorical flip where endpoints -5 and +5 agree, while interior -2.5 differs!
        ev["core"]["planets"][3]["is_combust"] = False
        ev["birth_sensitivity"]["cases"][1]["core"]["planets"][3]["is_combust"] = True
        ok2, reason2 = sensitivity.check_value_stability(
            ev, "core.planets[3].is_combust", False, astro.resolve_path,
        )
        self.assertFalse(ok2)
        self.assertIn("-2.5", reason2 or "")

        # Asymmetric user range & midnight-crossing range parsing
        asym = sensitivity.parse_time_range("1990-05-15", "10:30:00", "10:12,10:54")
        self.assertEqual((asym["low_offset_minutes"], asym["high_offset_minutes"]), (-18.0, 24.0))
        mid = sensitivity.parse_time_range("2000-01-01", "00:05:00", "23:50,00:20")
        self.assertEqual((mid["low_offset_minutes"], mid["high_offset_minutes"]), (-15.0, 15.0))

    def test_unknown_birth_time_invariance_blocks_ascendant_allows_invariant_planets(self) -> None:
        rec = birth_tools.resolve_birth(
            name="Unknown Time Native", date="1990-05-15", time=None,
            latitude=12.9141, longitude=74.856, utc_offset="+05:30", timezone="Asia/Kolkata",
            time_accuracy="unknown",
        )
        self.assertFalse(rec["ascendant_established"])
        self.assertEqual(rec["time_range"], "00:00:00,23:59:00")
        plan = sensitivity.build_sampling_plan(rec)
        self.assertEqual(plan["mode"], "unknown_interval")
        self.assertFalse(plan["ascendant_established"])
        self.assertGreaterEqual(len(plan["sample_offsets_minutes"]), 7)

        # Build unknown-time evidence where Lagna sweeps, while Sun stays in Taurus across whole day
        ev = self._mangaluru_feb_2027_evidence()
        ev["birth_sensitivity"]["mode"] = "unknown_interval"
        ev["birth_sensitivity"]["ascendant_established"] = False
        ok_lag, msg_lag = sensitivity.check_value_stability(ev, "core.lagna.sign", "Cancer", astro.resolve_path)
        ok_house, _ = sensitivity.check_value_stability(ev, "core.planets[0].house", 11, astro.resolve_path)
        ok_sun, _ = sensitivity.check_value_stability(ev, "core.planets[0].sign", "Taurus", astro.resolve_path)
        self.assertFalse(ok_lag)
        self.assertIn("Ascendant", msg_lag or "")
        self.assertFalse(ok_house)
        self.assertTrue(ok_sun)

    def test_rectification_provenance_guard_and_exact_boundary_and_moon_scan(self) -> None:
        # Bare 'rectified' label is marked unverified and falls back to stated uncertainty
        unverified = birth_tools.resolve_birth(
            name="Unverified Rect", date="1990-05-15", time="10:30:00",
            latitude=12.9141, longitude=74.856, utc_offset="+05:30",
            time_accuracy="rectified",
        )
        self.assertFalse(unverified["rectification"]["verified"])
        plan_u = sensitivity.build_sampling_plan(unverified)
        self.assertEqual(plan_u["margin_minutes"], 5)

        # Valid rectification record with disjoint holdout event succeeds
        valid_rec = {
            "candidate_times": ["10:22:00", "10:30:00", "10:38:00"],
            "chosen_time": "10:30:00",
            "rejected_alternatives": [
                {"time": "10:22:00", "reason": "Places D10 Lagna in Aquarius, contradicting career entry."},
                {"time": "10:38:00", "reason": "Shifts fine dasha boundary past documented relocation."},
            ],
            "anchoring_events": [
                {"id": "E1", "date": "2012-06-10", "description": "First full-time engineering role"},
                {"id": "E2", "date": "2018-11-24", "description": "Marriage ceremony"},
            ],
            "holdout_events": [
                {"id": "H1", "date": "2021-08-03", "description": "Birth of first child"},
            ],
            "residual_uncertainty_minutes": 2,
        }
        verified = birth_tools.resolve_birth(
            name="Verified Rect", date="1990-05-15", time="10:30:00",
            latitude=12.9141, longitude=74.856, utc_offset="+05:30",
            time_accuracy="rectified", rectification_record=valid_rec,
        )
        self.assertTrue(verified["rectification"]["verified"])
        self.assertEqual(sensitivity.build_sampling_plan(verified)["margin_minutes"], 2)

        # Overlapping holdout event is rejected!
        leaked = deepcopy(valid_rec)
        leaked["holdout_events"] = [deepcopy(valid_rec["anchoring_events"][0])]
        with self.assertRaisesRegex(birth_tools.BirthInputError, "strictly disjoint"):
            birth_tools.resolve_birth(
                name="Leaked Rect", date="1990-05-15", time="10:30:00",
                latitude=12.9141, longitude=74.856, utc_offset="+05:30",
                time_accuracy="rectified", rectification_record=leaked,
            )

        # Coarse daily Moon scan is refused as timed trigger; sub-day Moon scan passes!
        day = (date(2027, 2, 15), date(2027, 2, 15))
        coarse_ev = {"transit_search": {"queries": [{
            "spec": "Moon in Rohini", "step_days": 1.0,
            "windows": [{"start": "2027-02-15 00:00", "end": "2027-02-16 00:00"}],
        }]}}
        fine_ev = {"transit_search": {"queries": [{
            "spec": "Moon in Rohini", "step_days": round(2.0 / 24.0, 6),
            "windows": [{"start": "2027-02-15 00:00", "end": "2027-02-16 00:00"}],
        }]}}
        self.assertIsNone(reading_method.dated_support(
            coarse_ev, "transit_search.queries[0].windows[0].start", day, astro.resolve_path,
        ))
        self.assertEqual(
            reading_method.dated_support(fine_ev, "transit_search.queries[0].windows[0].start", day, astro.resolve_path),
            ("trigger", ("transit_search", "Moon in Rohini")),
        )

    def _reviewer_vimshottari_doc(self) -> dict:
        """Synthetic doc with 14 matching rows + a running period dated 2026."""
        rows = [
            {"mahadasha": "M", "antardasha": f"A{i}", "start": f"2026-01-{1 + i:02d}", "end": f"2026-01-{2 + i:02d}"}
            for i in range(14)
        ]
        fine = [
            {"chain": ["S", "A"], "start": f"2026-01-{1 + i:02d}", "end": f"2026-01-{2 + i:02d}"}
            for i in range(14)
        ]
        return {
            "__meta__": {"chart_id": "synthetic-rev", "reference_date": "2026-01-01"},
            "__query__": {"reference_date": "2026-01-01",
                          "timing_window": {"start": "2026-01-01", "end": "2026-01-31"}},
            "dasha": {
                "vimsottari_timeline": rows,
                "running_vimsottari": [{"level": 1, "lords": ["Mars", "Venus"],
                                        "start": "2026-01-01", "end": "2026-12-31"}],
                "dasha_year_duration_effective": "TRUE_SIDEREAL_YEAR (365.25493d)",
            },
            "fine_dasha": {"pratyantardasha": fine},
        }

    def test_reviewer_interval_truncation_reports_total_and_continuation(self) -> None:
        """A query matching 14 rows must never silently report 8 as the whole result."""
        from tools.chart_query import query_chart
        doc = self._reviewer_vimshottari_doc()
        res = query_chart(doc, factor="vimshottari", date="2026-01-15",
                          start="2026-01-01", end="2026-01-31")
        self.assertEqual(res["availability"], "available")
        ad = res["value"]["overlapping_antardashas"]
        self.assertEqual(ad["total_rows"], 14)
        self.assertEqual(ad["returned_rows"], 8)
        self.assertFalse(ad["complete"], "page must be flagged incomplete when rows remain")
        self.assertEqual(ad["next_cursor"], 2)
        self.assertIsNotNone(ad["page_digest"])
        # fine rows also paged with total, not silently sliced
        pd = res["value"]["pratyantardashas"]
        self.assertEqual(pd["total_rows"], 14)
        self.assertFalse(pd["complete"])

    def test_reviewer_stale_running_period_is_not_served_as_available(self) -> None:
        """A running period dated 2026 must not be returned as available for a 2036 request.

        Reproduces the reviewer's exact scenario: a document whose timing data is a
        running period only (no overlapping timeline rows for the requested year).
        """
        from tools.chart_query import query_chart
        doc = self._reviewer_vimshottari_doc()
        doc["dasha"] = {
            "running_vimsottari": [{"level": 1, "lords": ["Mars", "Venus"],
                                    "start": "2026-01-01", "end": "2026-12-31"}],
            "dasha_year_duration_effective": "TRUE_SIDEREAL_YEAR (365.25493d)",
        }
        res = query_chart(doc, factor="vimshottari", date="2036-06-15",
                          start="2036-01-01", end="2036-12-31")
        self.assertNotEqual(res["availability"], "available",
                            "stale running period for an out-of-window date must not be 'available'")
        self.assertEqual(res["availability"], "wrong_date_scope")
        self.assertIn("does not overlap", res.get("note", ""))

    def test_reviewer_narayana_stale_running_is_not_served_as_available(self) -> None:
        """Narayana running period must likewise be gated on the requested interval."""
        from tools.chart_query import query_chart
        doc = {
            "__meta__": {"chart_id": "syn-nar", "reference_date": "2026-01-01"},
            "__query__": {"reference_date": "2026-01-01",
                          "timing_window": {"start": "2026-01-01", "end": "2026-01-31"}},
            "narayana": {"running": [{"level": 1, "signs": ["Aries"],
                                      "start": "2026-01-01", "end": "2026-12-31"}]},
            "birth_sensitivity": {"ascendant_established": True},
            "core": {"lagna": "Aries"},
        }
        res = query_chart(doc, factor="narayana", date="2036-06-15",
                          start="2036-01-01", end="2036-12-31")
        self.assertNotEqual(res["availability"], "available")
        self.assertEqual(res["availability"], "wrong_date_scope")

    def test_reviewer_running_period_in_window_still_available(self) -> None:
        """A running period that actually covers the requested scope stays available."""
        from tools.chart_query import query_chart
        doc = self._reviewer_vimshottari_doc()
        res = query_chart(doc, factor="vimshottari", date="2026-06-15",
                          start="2026-01-01", end="2026-12-31")
        self.assertEqual(res["availability"], "available")

    def test_reviewer_pagination_cursor_retrieves_page_two_and_rule_eval(self) -> None:
        """Mars placed only on page two is retrieved via the cursor and read as active.

        End-to-end: the agent pages forward through the public query interface, then
        the rule evaluator correctly concludes Mars is active from the page-two rows.
        """
        from tools.chart_query import query_chart
        from tools.rule_eval import evaluate_predicate
        from astro import resolve_path
        rows = [
            {"mahadasha": f"M{i}", "antardasha": f"A{i}",
             "start": f"2026-01-{1 + i:02d} 00:00", "end": f"2026-01-{2 + i:02d} 00:00"}
            for i in range(14)
        ]
        rows[9] = {"mahadasha": "Mars", "antardasha": "Jupiter",
                   "start": "2026-01-10 00:00", "end": "2026-01-11 00:00"}
        doc = {
            "__meta__": {"chart_id": "syn-page", "reference_date": "2026-01-01"},
            "__query__": {"reference_date": "2026-01-01",
                          "timing_window": {"start": "2026-01-01", "end": "2026-01-31"}},
            "dasha": {"vimsottari_timeline": rows, "dasha_year_duration_effective": "TRUE_SIDEREAL_YEAR"},
        }
        # Page one does NOT contain Mars and reports a continuation cursor.
        p1 = query_chart(doc, factor="vimshottari", date="2026-01-15",
                         start="2026-01-01", end="2026-01-31", page=1)
        a1 = p1["value"]["overlapping_antardashas"]
        self.assertFalse(a1["complete"])
        self.assertEqual(a1["next_cursor"], 2)
        self.assertFalse(any(r.get("mahadasha") == "Mars" for r in a1["rows"]))
        # Page two, requested through the same interface, retrieves Mars.
        p2 = query_chart(doc, factor="vimshottari", date="2026-01-15",
                         start="2026-01-01", end="2026-01-31", page=2)
        a2 = p2["value"]["overlapping_antardashas"]
        self.assertTrue(a2["complete"])
        self.assertTrue(any(r.get("mahadasha") == "Mars" for r in a2["rows"]))
        # The rule evaluator reads the paged rows and concludes Mars is active.
        pred = {"op": "dasha_lord_active", "system": "vimshottari",
                "lords": ["Mars"], "start": "2026-01-01", "end": "2026-01-31"}
        res = evaluate_predicate(pred, doc, resolve_path)
        self.assertEqual(res["status"], "met")

    def test_reviewer_fine_page_lord_beyond_antardasha_completion_still_read(self) -> None:
        """A lord only in the 13th finer period must be found even when the
        antardasha section completes on page one.

        One matching antardasha (1 row, complete within page 1) with 13
        pratyantardasha rows (page size 12): the coarse section reports
        complete while the fine section continues — the evaluator must keep
        paging until NO section has a next cursor, and must read the lord
        chain the fine rows actually carry.
        """
        from tools.chart_query import query_chart
        from tools.rule_eval import evaluate_predicate
        from astro import resolve_path
        rows = [
            {"mahadasha": "Mars", "antardasha": "Venus",
             "start": "2026-01-01", "end": "2026-01-31"},
        ]
        fine = [
            {"level": 3, "lords": ["Mars", "Venus", "Saturn" if i == 12 else f"L{i}"],
             "chidra": False, "start": f"2026-01-{1 + i:02d} 00:00",
             "end": f"2026-01-{2 + i:02d} 00:00",
             "period_start": f"2026-01-{1 + i:02d}", "period_end": f"2026-01-{2 + i:02d}"}
            for i in range(13)
        ]
        doc = {
            "__meta__": {"chart_id": "syn-fine-page", "reference_date": "2026-01-01"},
            "__query__": {"reference_date": "2026-01-01",
                          "timing_window": {"start": "2026-01-01", "end": "2026-01-31"}},
            "dasha": {"vimsottari_timeline": rows,
                      "dasha_year_duration_effective": "TRUE_SIDEREAL_YEAR"},
            "fine_dasha": {"depth": 3, "from": "2026-01-01", "to": "2026-01-31",
                           "calendar": fine},
        }
        # Page one: the coarse antardasha section is already complete, but the
        # fine section continues and does NOT contain the target lord yet.
        p1 = query_chart(doc, factor="vimshottari", date="2026-01-15",
                         start="2026-01-01", end="2026-01-31", page=1)
        a1 = p1["value"]["overlapping_antardashas"]
        f1 = p1["value"]["pratyantardashas"]
        self.assertTrue(a1["complete"])
        self.assertFalse(f1["complete"])
        self.assertEqual(f1["next_cursor"], 2)
        self.assertFalse(any("Saturn" in (r.get("chain") or []) for r in f1["rows"]))
        # Page two carries the thirteenth fine row with Saturn.
        p2 = query_chart(doc, factor="vimshottari", date="2026-01-15",
                         start="2026-01-01", end="2026-01-31", page=2)
        f2 = p2["value"]["pratyantardashas"]
        self.assertTrue(f2["complete"])
        self.assertTrue(any("Saturn" in (r.get("chain") or []) for r in f2["rows"]))
        # The evaluator must keep paging past the completed antardasha section.
        pred = {"op": "dasha_lord_active", "system": "vimshottari",
                "lords": ["Saturn"], "start": "2026-01-01", "end": "2026-01-31"}
        res = evaluate_predicate(pred, doc, resolve_path)
        self.assertEqual(res["status"], "met")
        self.assertIn("fine_dasha.calendar[12]", res["paths"])
        self.assertEqual(f2["rows"][0]["evidence_path"], "fine_dasha.calendar[12]")
        # The fine rows only cover the first two weeks: a negative over
        # the whole month is unknown, but a fully covered negative fails.
        absent = {"op": "dasha_lord_active", "system": "vimshottari",
                  "lords": ["Ketu"], "start": "2026-01-01", "end": "2026-01-31"}
        self.assertEqual(evaluate_predicate(absent, doc, resolve_path)["status"], "unknown")
        self.assertEqual(evaluate_predicate({**absent, "end": "2026-01-13"},
                                            doc, resolve_path)["status"], "failed")

    def test_reviewer_dasha_lord_active_running_hierarchy_list_read(self) -> None:
        """dasha_lord_active must read a running-hierarchy list value directly.

        Documents without overlapping timeline rows serve `running_vimsottari`
        as a flat list of active levels; the evaluator must collect lords from
        those levels instead of treating the list as a paged dict.
        """
        from tools.rule_eval import evaluate_predicate
        from astro import resolve_path
        doc = {
            "__meta__": {"chart_id": "syn-run", "reference_date": "2026-01-01"},
            "__query__": {"reference_date": "2026-01-01",
                          "timing_window": {"start": "2026-01-01", "end": "2026-12-31"}},
            "dasha": {
                "running_vimsottari": [
                    {"level": 1, "lords": ["Saturn"], "start": "2020-01-01", "end": "2040-12-31"},
                    {"level": 2, "lords": ["Saturn", "Mars"], "start": "2020-01-01", "end": "2026-12-31"},
                ],
                "dasha_year_duration_effective": "TRUE_SIDEREAL_YEAR",
            },
        }
        pred = {"op": "dasha_lord_active", "system": "vimshottari",
                "lords": ["Mars"], "start": "2026-01-01", "end": "2026-12-31"}
        res = evaluate_predicate(pred, doc, resolve_path)
        self.assertEqual(res["status"], "met")
        absent = {"op": "dasha_lord_active", "system": "vimshottari",
                  "lords": ["Venus"], "start": "2026-01-01", "end": "2026-12-31"}
        self.assertEqual(evaluate_predicate(absent, doc, resolve_path)["status"], "failed")

    def test_reviewer_dasha_lord_active_single_row_does_not_crash(self) -> None:
        """dasha_lord_active must consume the paged interval object, not crash on it."""
        from tools.rule_eval import evaluate_predicate
        from astro import resolve_path
        doc = {
            "__meta__": {"chart_id": "syn1", "reference_date": "2026-01-01"},
            "__query__": {"reference_date": "2026-01-01",
                          "timing_window": {"start": "2026-01-01", "end": "2026-12-31"}},
            "dasha": {
                "vimsottari_timeline": [
                    {"mahadasha": "Mars", "antardasha": "Venus",
                     "start": "2026-01-01", "end": "2026-12-31"}],
            },
        }
        pred = {"op": "dasha_lord_active", "system": "vimshottari",
                "lords": ["Mars"], "start": "2026-01-01", "end": "2026-12-31"}
        res = evaluate_predicate(pred, doc, resolve_path)
        self.assertEqual(res["status"], "met")

    def test_reviewer_stale_subperiod_excluded_from_running_hierarchy(self) -> None:
        """A sub-period that expired before the requested date is excluded per-level.

        Main period spans 2020–2040, a sub-period ends in 2026. A 2036 query must
        serve only the still-active main period, not the expired sub-period.
        """
        from tools.chart_query import query_chart
        doc = {
            "__meta__": {"chart_id": "syn-stale", "reference_date": "2020-01-01"},
            "__query__": {"reference_date": "2020-01-01",
                          "timing_window": {"start": "2020-01-01", "end": "2040-12-31"}},
            "dasha": {
                "running_vimsottari": [
                    {"level": 1, "lords": ["Saturn"], "start": "2020-01-01", "end": "2040-12-31"},
                    {"level": 2, "lords": ["Saturn", "Mars"], "start": "2020-01-01", "end": "2026-12-31"},
                ],
                "dasha_year_duration_effective": "TRUE_SIDEREAL_YEAR",
            },
        }
        res = query_chart(doc, factor="vimshottari", date="2036-06-15",
                          start="2036-01-01", end="2036-12-31")
        self.assertEqual(res["availability"], "available")
        served_levels = [l.get("level") for l in res["value"]]
        self.assertIn(1, served_levels)
        self.assertNotIn(2, served_levels, "expired sub-period (level 2) must be excluded")
        self.assertTrue(any("Excluded" in (res.get("note") or "") for _ in [0]))

    def _actual_timing_fixture(self) -> dict:
        path = ROOT / "tests" / "fixtures" / "mangaluru_1990_fixture.json"
        return json.loads(path.read_text(encoding="utf-8"))["chart_excerpt"]

    def test_fixture_vimshottari_calendar_mercury_level_three(self) -> None:
        from tools.chart_query import query_chart
        from tools.rule_eval import evaluate_predicate
        doc = self._actual_timing_fixture()
        day = "2027-02-14"
        query = query_chart(doc, factor="vimshottari", date=day)
        self.assertEqual(query["availability"], "available")
        row = next(r for r in query["value"]["pratyantardashas"]["rows"] if r["level"] == 3)
        self.assertEqual(row["lords"], ["Rahu", "Sun", "Mercury"])
        self.assertEqual(row["evidence_path"], "fine_dasha.calendar[1]")
        pred = {"op": "dasha_lord_active", "lords": ["Mercury"], "date": day}
        result = evaluate_predicate(pred, doc, astro.resolve_path)
        self.assertEqual(result["status"], "met")
        self.assertIn(row["evidence_path"], result["paths"])
        del doc["fine_dasha"]
        self.assertEqual(evaluate_predicate(pred, doc, astro.resolve_path)["status"], "unknown")

    def test_fixture_narayana_timeline_and_running_lords(self) -> None:
        from tools.chart_query import query_chart
        from tools.rule_eval import evaluate_predicate
        doc = self._actual_timing_fixture()
        day = "2026-12-14"
        pred = {"op": "dasha_lord_active", "system": "narayana", "lords": ["Venus"], "date": day}
        query = query_chart(doc, factor="narayana", date=day)
        self.assertEqual(query["availability"], "available")
        row = query["value"]["overlapping_periods"]["rows"][0]
        self.assertEqual((row["maha_sign"], row["maha_lord"]), ("Taurus", "Venus"))
        self.assertEqual((row["antar_sign"], row["antar_lord"]), ("Libra", "Venus"))
        result = evaluate_predicate(pred, doc, astro.resolve_path)
        self.assertEqual(result["status"], "met")
        self.assertIn("narayana.antardasha_timeline[0]", result["paths"])
        # A sign is never mistaken for a lord. Since the incoming
        # level-three evidence is missing, a negative is now unknown.
        sign_result = evaluate_predicate({**pred, "lords": ["Taurus"]}, doc, astro.resolve_path)
        self.assertEqual(sign_result["status"], "unknown")
        self.assertNotIn("Taurus", sign_result["detail"].split(" vs required")[0])
        for key in ("maha_lord", "antar_lord"):
            del doc["narayana"]["antardasha_timeline"][0][key]
        self.assertEqual(evaluate_predicate(pred, doc, astro.resolve_path)["status"], "met")
        running = doc["narayana"].pop("running")
        self.assertEqual(evaluate_predicate(pred, doc, astro.resolve_path)["status"], "unknown")
        doc["narayana"]["running"] = running
        del doc["narayana"]["antardasha_timeline"]
        query = query_chart(doc, factor="narayana", date=day)
        self.assertEqual(query["value"][0]["sign_chain"], ["Taurus"])
        self.assertEqual(query["value"][0]["lord_chain"], ["Venus"])
        self.assertEqual(query["value"][0]["signs"], ["Taurus(Venus)"])
        result = evaluate_predicate(pred, doc, astro.resolve_path)
        self.assertEqual(result["status"], "met")
        self.assertIn("narayana.running[0]", result["paths"])
        for row in doc["narayana"]["running"]:
            row["signs"] = [s.split("(")[0] for s in row["signs"]]
        self.assertEqual(evaluate_predicate(pred, doc, astro.resolve_path)["status"], "unknown")

    def test_fixture_narayana_handover_combines_timeline_and_running(self) -> None:
        from tools.chart_query import query_chart
        from tools.rule_eval import evaluate_predicate
        doc = self._actual_timing_fixture()
        pred = {"op": "dasha_lord_active", "system": "narayana", "lords": ["Mars"]}
        for day in ("2026-12-13", "2026-12-14"):
            with self.subTest(day=day):
                result = evaluate_predicate({**pred, "date": day}, doc, astro.resolve_path)
                self.assertEqual(result["status"], "met")
                self.assertIn("narayana.running[1]", result["paths"])
                self.assertIn("narayana.running[2]", result["paths"])
        day = "2026-12-14"
        query = query_chart(doc, factor="narayana", date=day)
        outgoing = query["value"]["running_periods"]["rows"][1]
        incoming = query["value"]["overlapping_periods"]["rows"][0]
        self.assertEqual(outgoing["end"], "2026-12-14 16:19")
        self.assertEqual(incoming["start"], outgoing["end"])
        self.assertEqual(incoming["antar_lord"], "Venus")
        self.assertTrue(query["date_scope"]["periods_incomplete"])
        self.assertEqual(evaluate_predicate({**pred, "date": day, "lords": ["Jupiter"]},
                                            doc, astro.resolve_path)["status"], "unknown")
        self.assertEqual(evaluate_predicate({**pred, "date": "2026-12-13", "lords": ["Jupiter"]},
                                            doc, astro.resolve_path)["status"], "failed")
        self.assertNotEqual(evaluate_predicate({**pred, "date": "2026-12-15"},
                                               doc, astro.resolve_path)["status"], "met")

    def test_fixture_vimshottari_midnight_calendar_cutoff(self) -> None:
        from tools.chart_query import query_chart
        from tools.rule_eval import evaluate_predicate
        doc = self._actual_timing_fixture()
        pred = {"op": "dasha_lord_active", "system": "vimshottari", "lords": ["Venus"]}
        query = query_chart(doc, factor="vimshottari", date="2027-03-01")
        self.assertTrue(query["date_scope"]["periods_incomplete"])
        self.assertFalse(query["value"].get("pratyantardashas"))
        self.assertEqual(evaluate_predicate({**pred, "date": "2027-03-01"},
                                            doc, astro.resolve_path)["status"], "unknown")
        self.assertEqual(evaluate_predicate({**pred, "date": "2027-02-28"},
                                            doc, astro.resolve_path)["status"], "failed")
        # An enclosing lord is still positively established beyond the cutoff.
        self.assertEqual(evaluate_predicate({**pred, "date": "2027-03-01", "lords": ["Rahu"]},
                                            doc, astro.resolve_path)["status"], "met")

    def test_fixture_vimshottari_missing_declared_depth_and_interior_gap(self) -> None:
        from tools.chart_query import query_chart
        from tools.rule_eval import evaluate_predicate
        doc = self._actual_timing_fixture()
        pred = {"op": "dasha_lord_active", "lords": ["Venus"], "date": "2027-02-04"}
        self.assertEqual(evaluate_predicate(pred, doc, astro.resolve_path)["status"], "met")
        self.assertEqual(doc["fine_dasha"]["depth"], 4)
        full = deepcopy(doc["fine_dasha"]["calendar"])
        doc["fine_dasha"]["calendar"] = [row for row in full if row["level"] != 4]
        query = query_chart(doc, factor="vimshottari", date=pred["date"])
        self.assertEqual(query["date_scope"]["required_period_depth"], 4)
        self.assertTrue(query["value"]["fine_periods_incomplete"])
        self.assertEqual(evaluate_predicate(pred, doc, astro.resolve_path)["status"], "unknown")
        # Retain other deepest rows, but remove one that covers Feb 4.
        doc["fine_dasha"]["calendar"] = full[1:]
        self.assertEqual(evaluate_predicate(pred, doc, astro.resolve_path)["status"], "unknown")
        # The same damaged calendar can still prove a different day.
        self.assertEqual(evaluate_predicate({**pred, "date": "2027-02-14"},
                                            doc, astro.resolve_path)["status"], "failed")

    def test_inferred_narayana_midnight_is_exclusive(self):
        from tools.rule_eval import evaluate_predicate
        for suffix in ("", " 00:00"):
            doc = {"narayana": {"antardasha_timeline": [
                {"maha_sign": "Aries", "maha_lord": "Mars", "antar_sign": "Aries", "antar_lord": "Mars", "start": "2026-01-01" + suffix},
                {"maha_sign": "Taurus", "maha_lord": "Venus", "antar_sign": "Libra", "antar_lord": "Venus", "start": "2026-01-02" + suffix},
                {"maha_sign": "Taurus", "maha_lord": "Venus", "antar_sign": "Gemini", "antar_lord": "Mercury", "start": "2026-01-03" + suffix},
            ]}}
            pred = {"op": "dasha_lord_active", "system": "narayana", "lords": ["Mars"]}
            prior = evaluate_predicate({**pred, "date": "2026-01-01"}, doc, astro.resolve_path)
            self.assertEqual(prior["status"], "met")
            self.assertIn("narayana.antardasha_timeline[1].start", prior["paths"])
            self.assertEqual(evaluate_predicate({**pred, "date": "2026-01-02"}, doc, astro.resolve_path)["status"], "failed")
            self.assertEqual(evaluate_predicate({**pred, "date": "2026-01-03"}, doc, astro.resolve_path)["status"], "unknown")
            last = evaluate_predicate({**pred, "date": "2026-01-03", "lords": ["Mercury"]}, doc, astro.resolve_path)
            self.assertEqual(last["status"], "met")
            self.assertTrue(last["matches"][0]["start_only"])
            self.assertEqual(evaluate_predicate({**pred, "date": "2026-01-03", "lords": ["Mercury"], "quantifier": "whole"}, doc, astro.resolve_path)["status"], "unknown")

    def test_running_depth_declarations_and_shallow_selector(self):
        from tools.rule_eval import evaluate_predicate
        for system, section, key, chain in (
            ("vimshottari", "dasha", "running_vimsottari", {"lords": ["Sun"]}),
            ("narayana", "narayana", "running", {"signs": ["Leo(Sun)"]}),
        ):
            doc = {section: {"running_depth": 4, key: [
                {"level": 1, **chain, "start": "2026-01-01", "end": "2026-01-01"}
            ]}}
            pred = {"op": "dasha_lord_active", "system": system, "lords": ["Jupiter"], "date": "2026-01-01"}
            res = evaluate_predicate(pred, doc, astro.resolve_path)
            self.assertEqual((res["status"], res["requested_depth"], res["proven_depth"]), ("unknown", 4, 1))
            self.assertEqual(evaluate_predicate({**pred, "level": 1}, doc, astro.resolve_path)["status"], "failed")
            self.assertEqual(evaluate_predicate({**pred, "lords": ["Sun"]}, doc, astro.resolve_path)["status"], "met")
        doc["narayana"]["depth"] = 2
        self.assertEqual(evaluate_predicate(pred, doc, astro.resolve_path)["requested_depth"], 4)

    def test_timing_conflicts_gaps_quantifiers_and_ordered_chain(self):
        from tools.rule_eval import evaluate_predicate
        for system, section, key in (("vimshottari", "dasha", "running_vimsottari"), ("narayana", "narayana", "running")):
            def row(lord, start, end):
                chain = {"lords": ["Sun", lord]} if system == "vimshottari" else {"signs": ["Leo(Sun)", ("Cancer(Moon)" if lord == "Moon" else "Aries(Mars)")]}
                return {"level": 2, **chain, "start": start, "end": end}
            a = row("Moon", "2026-01-01 00:00", "2026-01-01 12:00")
            b = row("Mars", "2026-01-01 12:00", "2026-01-02 00:00")
            doc = {section: {"running_depth": 2, key: [a, b]}}
            pred = {"op": "dasha_lord_active", "system": system, "lords": ["Mars"], "date": "2026-01-01"}
            run = lambda **kw: evaluate_predicate({**pred, **kw}, doc, astro.resolve_path)
            self.assertEqual(run()["status"], "met")
            self.assertEqual(run(quantifier="whole")["status"], "failed")
            self.assertEqual(run(level=1)["status"], "failed")
            self.assertEqual(run(lords=["Sun"], quantifier="whole")["status"], "met")
            ordered = {k: v for k, v in pred.items() if k != "lords"}
            self.assertEqual(evaluate_predicate({**ordered, "chain": ["Sun", "Mars"]}, doc, astro.resolve_path)["status"], "met")
            self.assertEqual(evaluate_predicate({**ordered, "chain": ["Mars", "Sun"]}, doc, astro.resolve_path)["status"], "failed")
            b["start"] = "2026-01-01 12:01"
            self.assertEqual(run(lords=["Jupiter"])["status"], "unknown")
            b["start"] = "2026-01-01 11:59"
            self.assertEqual(run()["status"], "unknown")
            self.assertTrue(run()["conflicts"])
            self.assertEqual(run(lords=["Sun"], level=1)["status"], "met")
            doc[section][key] = [a, deepcopy(a), row("Moon", "2026-01-01 12:00", "2026-01-02 00:00")]
            self.assertEqual(run(lords=["Moon"], quantifier="whole")["status"], "met")
            self.assertEqual(run(lords=["Jupiter"])["status"], "failed")

    def test_predicate_paths_replay_through_dated_verifier(self):
        from tools.rule_eval import evaluate_predicate
        doc = self._actual_timing_fixture()
        pred = {"op": "dasha_lord_active", "lords": ["Mercury"], "date": "2027-02-14", "level": 3, "quantifier": "whole"}
        result = evaluate_predicate(pred, doc, astro.resolve_path)
        self.assertEqual(result["status"], "met")
        self.assertIn("fine_dasha.calendar[1].lords[2]", result["paths"])
        window = (date(2027, 2, 14), date(2027, 2, 14))
        self.assertEqual(reading_method.dated_support(doc, "fine_dasha.calendar[1]", window, astro.resolve_path),
                         ("period", ("vimshottari", ["Rahu", "Sun", "Mercury"])))
        self.assertTrue(any(reading_method.dated_support(doc, path, window, astro.resolve_path)
                            for path in result["paths"]))
        self.assertEqual(evaluate_predicate({**pred, "lords": ["Venus"], "date": "2027-02-04", "level": 2},
                                            doc, astro.resolve_path)["status"], "failed")


if __name__ == "__main__":
    unittest.main()

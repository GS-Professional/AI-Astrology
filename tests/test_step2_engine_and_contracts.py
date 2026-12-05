"""Step 2 verification: calculation provenance, patches, derived facts, adapters & schemas."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import compat_adapters, config, derived_facts, transit_scanner, verify_reading  # noqa: E402
from tools import evidence_types, schema_check  # noqa: E402
from tools.birth import BirthInputError, parse_utc_offset, resolve_birth  # noqa: E402


class TestStep2EngineAndContracts(unittest.TestCase):
    chart_mangaluru: dict
    chart_polar: dict
    chart_midnight: dict
    chart_leap: dict

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="myastro-step2-")
        tmp = Path(cls._tmp.name)

        def compute(name: str, extra: list[str]) -> dict:
            out = tmp / f"{name}.json"
            proc = subprocess.run(
                [sys.executable, str(ROOT / "engine" / "compute_chart.py"), *extra, "--out", str(out)],
                cwd=ROOT, text=True, capture_output=True, check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"{name} failed:\n{proc.stderr}\n{proc.stdout}")
            return json.loads(out.read_text(encoding="utf-8"))

        cls.chart_mangaluru = compute("mangaluru", [
            "--name", "Fixture Native", "--date", "1990-05-15", "--time", "10:30:00",
            "--lat", "12.9141", "--lon", "74.856", "--tz", "5.5",
            "--iana-timezone", "Asia/Kolkata",
            "--now", "2026-11-18", "--transit", "2026-11-18",
            "--sections", "core,panchanga,planet_flags,vargas,vargas_all,dasha,narayana,tajaka,tajaka_deep,strengths",
            "--fine-dasha", "2027-02-01,2027-02-28",
            "--transit-search", "Moon in Rohini",
            "--transit-search-from", "2027-02-01", "--transit-search-to", "2027-02-28",
        ])
        cls.chart_polar = compute("polar", [
            "--name", "Fixture Polar", "--date", "1995-12-21", "--time", "12:00:00",
            "--lat", "69.6492", "--lon", "18.9553", "--tz", "1.0",
            "--iana-timezone", "Europe/Oslo",
            "--now", "2026-11-18", "--sections", "core,panchanga,vargas,dasha",
        ])
        cls.chart_midnight = compute("midnight", [
            "--name", "Fixture Midnight", "--date", "2000-01-01", "--time", "00:00:30",
            "--lat", "28.6139", "--lon", "77.209", "--tz", "5.5",
            "--now", "2026-11-18", "--sections", "core,panchanga,dasha",
        ])
        cls.chart_leap = compute("leap", [
            "--name", "Fixture Leap", "--date", "2000-02-29", "--time", "23:55:00",
            "--lat", "51.5074", "--lon", "-0.1278", "--tz", "0.0",
            "--iana-timezone", "Europe/London",
            "--now", "2026-11-18", "--sections", "core,vargas,dasha",
            "--transit-search", "Sun in Cancer",
            "--transit-search-from", "2027-07-10", "--transit-search-to", "2027-07-25",
        ])

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_live_provenance_ephemeris_sha256_and_patch_ledger(self) -> None:
        meta = self.chart_mangaluru["__meta__"]
        self.assertEqual(meta["schema_version"], 2)
        self.assertEqual(meta["calculation_version"], config.CALCULATION_VERSION)
        self.assertEqual(meta["source_revision"], config.PYJHORA_COMMIT)
        self.assertTrue(meta["source_revision_matches_pin"])
        self.assertTrue(meta["runtime_verified"])
        self.assertTrue(meta["installation_attestation"]["verified"])
        self.assertTrue(meta["runtime_version"])
        self.assertEqual(meta["distribution_version"], "5.0")
        self.assertEqual(meta["swiss_ephemeris_version"], config.SWISSEPH_PACKAGE)
        self.assertEqual(meta["combustion_rule"], "bphs_ch7_v28_30")
        self.assertEqual(meta["tithi_end_method"], config.DEFAULT_TITHI_END_METHOD)
        # All 4 ephemeris files pass size AND SHA-256 verification
        digests = meta["ephemeris_digests"]
        self.assertEqual(set(digests), set(config.EPHEMERIS_SHA256))
        for name, row in digests.items():
            self.assertTrue(row["verified"], name)
            self.assertEqual(row["sha256"], config.EPHEMERIS_SHA256[name])
        # Swiss flags confirm real SWIEPH (never Moshier fallback) and sidereal active
        flags = meta["effective_swiss_flags"]
        self.assertTrue(flags["swieph_ephemeris_active"])
        self.assertFalse(flags["moshier_fallback"])
        self.assertTrue(flags["sidereal_active"])
        # Patch ledger installed cleanly before teardown with zero failures
        patches = meta["compatibility_patches"]
        self.assertGreaterEqual(patches["installed_count"], 20)
        self.assertEqual(patches["failed_count"], 0)
        self.assertEqual(patches["degraded_sections"], [])

    def test_explicit_dasha_year_convention_resists_502_tropical_default_flip(self) -> None:
        dyd = self.chart_mangaluru["__meta__"]["dasha_year_duration"]
        self.assertEqual(dyd["enum_name"], "TRUE_SIDEREAL_YEAR")
        self.assertTrue(dyd["passed_explicitly"])
        self.assertAlmostEqual(dyd["days"], 365.25493, places=4)

        # Simulate PyJHora 5.0.2 where const.DHASA_YEAR_DURATION is an Enum and default is tropical
        import enum

        class MockDYD(enum.IntEnum):
            SAVANA_YEAR = 0
            TRUE_SIDEREAL_YEAR = 2
            TRUE_TROPICAL_YEAR = 4

        class MockConst:
            DHASA_YEAR_DURATION = MockDYD
            dhasa_year_duration_default = MockDYD.TRUE_TROPICAL_YEAR
            sidereal_year = 365.25636
            tropical_year = 365.24219

        class MockDrik:
            @staticmethod
            def dhasa_year_duration(dhasa_duration_type, jd, place):
                return 365.25493 if int(dhasa_duration_type) == 2 else 365.239007

        enum_val, prov = derived_facts.resolve_effective_dasha_year(
            MockConst, MockDrik, 2448027.0, "PL", None,
        )
        self.assertEqual(int(enum_val), 2)
        self.assertEqual(prov["enum_value"], 2)
        self.assertEqual(prov["enum_name"], "TRUE_SIDEREAL_YEAR")
        self.assertTrue(prov["passed_explicitly"])
        self.assertAlmostEqual(prov["days"], 365.25493, places=4)
        self.assertEqual(prov["library_ambient_default"], "TRUE_TROPICAL_YEAR")

    def test_navamsa_sign_and_degree_parity_across_all_surfaces(self) -> None:
        core = self.chart_mangaluru["core"]
        d9 = self.chart_mangaluru["vargas"]["D9"]
        merc = core["planets"][3]
        self.assertEqual(merc["name"], "Mercury")
        self.assertEqual(merc["navamsa_sign"], "Leo")
        self.assertAlmostEqual(merc["navamsa_degree"], 8.92, places=2)
        self.assertAlmostEqual(merc["navamsa"]["degree"], 8.92, places=2)
        self.assertAlmostEqual(merc["library_navamsa"]["degree"], 8.92, places=2)
        self.assertAlmostEqual(d9["planets"]["Mercury"]["degree"], 8.92, places=2)
        self.assertNotIn("degree_in_navamsa", merc["library_navamsa"])
        # Verify Lagna + all 9 planets agree on BOTH D9 sign and D9 degree
        self.assertEqual(core["lagna"]["navamsa_sign"], d9["lagna"]["sign"])
        self.assertAlmostEqual(core["lagna"]["navamsa_degree"], d9["lagna"]["degree"], places=2)
        for p in core["planets"]:
            vp = d9["planets"][p["name"]]
            self.assertEqual(p["navamsa_sign"], vp["sign"], p["name"])
            self.assertAlmostEqual(p["navamsa_degree"], vp["degree"], places=2, msg=p["name"])

    def test_authoritative_bphs_combustion_and_all_planet_orbs(self) -> None:
        merc = self.chart_mangaluru["core"]["planets"][3]
        self.assertTrue(merc["is_retrograde"])
        self.assertFalse(merc["is_combust"])
        self.assertTrue(merc["library_is_combust"])
        self.assertTrue(merc["combustion_library_mismatch"])
        self.assertEqual(self.chart_mangaluru["planet_flags"]["combust"], [])
        self.assertEqual(self.chart_mangaluru["planet_flags"]["library_combust"], ["Mercury"])
        detail = self.chart_mangaluru["planet_flags"]["combustion_detail"]["Mercury"]
        self.assertFalse(detail["is_combust"])
        self.assertEqual(detail["threshold_deg"], 12.0)
        self.assertEqual(detail["rule_refs"], ["BPHS1:L000553", "PHALA:L000230"])
        self.assertIn("non-Parashari", detail["cazimi_tradition_note"])

        # Direct/retrograde boundary checks for all 6 combust-eligible grahas + Sun/Rahu/Ketu
        cases = [
            ("Moon", 11.99, False, True), ("Moon", 12.01, False, False),
            ("Mars", 16.99, False, True), ("Mars", 17.01, False, False),
            ("Mercury", 13.99, False, True), ("Mercury", 14.01, False, False),
            ("Mercury", 11.99, True, True), ("Mercury", 13.50, True, False),
            ("Jupiter", 10.99, False, True), ("Jupiter", 11.01, False, False),
            ("Venus", 9.99, False, True), ("Venus", 10.01, False, False),
            ("Venus", 7.99, True, True), ("Venus", 9.50, True, False),
            ("Saturn", 14.99, False, True), ("Saturn", 15.01, False, False),
            ("Sun", 0.0, False, False), ("Rahu", 1.0, True, False), ("Ketu", 1.0, True, False),
        ]
        for planet, sep, retro, expected in cases:
            res = derived_facts.evaluate_combustion(planet, sep, 0.0, is_retrograde=retro)
            self.assertEqual(res["is_combust"], expected, (planet, sep, retro))

    def test_boundary_charts_midnight_leap_dst_negative_offset_polar_and_d60(self) -> None:
        # Midnight and leap-day charts succeed with valid schema and 0 core errors
        for ch in (self.chart_mangaluru, self.chart_midnight, self.chart_leap, self.chart_polar):
            self.assertEqual(schema_check.validate_document("chart", ch, allow_legacy=False), [])
            self.assertEqual(len(ch["core"]["planets"]), 9)
            self.assertEqual(len(ch["core"]["houses"]), 12)
        # Polar winter chart degrades gracefully without crashing core/vargas/dasha
        self.assertIn("sign", self.chart_polar["core"]["lagna"])
        self.assertTrue(self.chart_polar["dasha"]["vimsottari_timeline"])
        # DST-observing zone (Europe/London in July = BST UTC+1 vs winter birth UTC+0)
        leap_win = self.chart_leap["transit_search"]["queries"][0]["windows"][0]
        self.assertTrue(leap_win["civil_offset_differs_from_birth"])
        self.assertIn("BST", leap_win["start_civil"])
        self.assertTrue(leap_win["start_utc"].endswith("Z"))
        # Sub-day Moon nakshatra transit captured cleanly
        moon_q = self.chart_mangaluru["transit_search"]["queries"][0]
        self.assertEqual(moon_q["step_policy"], "sub_day_lunar_grid")
        self.assertLessEqual(moon_q["step_days"], 2.0 / 24.0 + 1e-6)
        self.assertGreaterEqual(len(moon_q["windows"]), 1)
        # Negative and fractional UTC offset parsing + repeated/nonexistent DST checks
        self.assertAlmostEqual(parse_utc_offset("-03:30"), -3.5)
        self.assertAlmostEqual(parse_utc_offset("+05:45"), 5.75)
        with self.assertRaises(BirthInputError):
            resolve_birth(name="T", date="2020-03-08", time="02:30:00", latitude=40.7128, longitude=-74.006)
        # D60 0-based vs 1-based normalization agrees on exact deity
        for sign_idx, deg in ((0, 0.1), (0, 14.3245), (0, 29.99), (3, 1.8797), (6, 15.4)):
            idx0 = derived_facts.compute_d60_index_zero_based(deg, sign_idx)
            self.assertEqual(derived_facts.normalize_upstream_d60_index(idx0, index_base="zero_based"), idx0)
            self.assertEqual(derived_facts.normalize_upstream_d60_index(idx0 + 1, index_base="one_based"), idx0)
            self.assertIn(idx0, range(60))

    def test_compat_adapters_handle_50_and_502_signatures_and_patch_failure(self) -> None:
        # PatchLedger failure records degraded section cleanly
        ledger = compat_adapters.PatchLedger(upstream_revision="testrev", engine_mode="wrapper")
        ledger.record_failed("jhora.horoscope.chart.tajaka", "muntha_house", "RuntimeError: boom",
                             affected_sections=["tajaka"])
        rep = ledger.snapshot()
        self.assertEqual(rep["failed_count"], 1)
        self.assertEqual(rep["degraded_sections"], ["tajaka"])

        # Mock 5.0.2 full_moon(jd, place) vs 5.0 full_moon(jd)
        class Drik502:
            @staticmethod
            def full_moon(jd, place):
                return (jd + 10.0, [2026, 11, 28], [12, 0, 0])

            @staticmethod
            def next_tithi(jd, place, target_tithi):
                return [jd + 5.0, [10, 30, 0]]

        self.assertEqual(compat_adapters.lunar_syzygy_compat(Drik502, "full_moon", 100.0, "PL")[0], 110.0)
        self.assertEqual(compat_adapters.next_tithi_compat(Drik502, 100.0, "PL", 15)[0], 105.0)

    def test_evidence_types_deduplication_and_invalid_support_rejection(self) -> None:
        ev = {
            **self.chart_mangaluru,
            "__views__": {"planets": {"Mercury": {"sign": "Aries", "house": 10}}, "houses": {"H10": {"sign": "Aries"}}},
            "prediction": {"bundled_texts": {"career": "Library prose string"}},
            "broken": {"value": "TypeError: cannot unpack non-iterable float object", "missing": None},
            "verdicts": {"by_name": {"test_unknown": {"status": "unknown", "present": None},
                                     "test_absent": {"status": "absent", "present": False}}},
        }
        # All encodings of Mercury's D1 placement share ONE canonical_factor_id
        d1_paths = [
            "core.planets[3].sign",
            "core.planets[3].sign_index",
            "core.planets[3].degree",
            "core.planets[3].longitude",
            "core.planets[3].house",
            "__views__.planets.Mercury.sign",
            "core.houses[9].planets_in_house[0]",
        ]
        ids = {evidence_types.describe_evidence_fact(ev, p)["canonical_factor_id"] for p in d1_paths}
        self.assertEqual(ids, {"D1:planet:Mercury:placement"})

        # All encodings of Mercury's D9 placement share ONE canonical_factor_id
        d9_ids = {
            evidence_types.describe_evidence_fact(ev, p)["canonical_factor_id"]
            for p in ("core.planets[3].navamsa_sign", "core.planets[3].navamsa_degree", "vargas.D9.planets.Mercury.sign")
        }
        self.assertEqual(d9_ids, {"D9:planet:Mercury:placement"})

        # Error strings, nulls, notes, audit-only library flags, library prose, KP, Yogini, unknown verdicts -> ineligible!
        for bad_path in (
            "broken.value",
            "broken.missing",
            "core.planet_inline_flags_note",
            "core.planets[3].library_is_combust",
            "planet_flags.library_combust[0]",
            "prediction.bundled_texts.career",
            "core.planets[3].kp.sub_lord",
            "dasha.yogini.current.mahadasha",
            "verdicts.by_name.test_unknown.status",
            "tajaka.lord_of_the_year.name",
        ):
            desc = evidence_types.describe_evidence_fact(ev, bad_path)
            self.assertFalse(desc["eligible_for_support"], f"{bad_path} should be rejected: {desc}")

        # Authoritative Mercury combustion IS eligible, negative polarity, and carries disagreement note
        comb = evidence_types.describe_evidence_fact(ev, "core.planets[3].is_combust")
        self.assertTrue(comb["eligible_for_support"])
        self.assertEqual(comb["polarity"], "negative")
        self.assertIsNotNone(comb["implementation_disagreement"])

    def test_yogini_proportional_antardasha_bphs_rule(self) -> None:
        # Raw library view stays audit-only; the proportional view is eligible support.
        yp = self.chart_mangaluru["dasha"]["yogini_proportional"]
        self.assertNotIn("__error__", yp)
        self.assertEqual(yp["method"], "bphs_proportional_antardasha")
        raw = evidence_types.describe_evidence_fact(self.chart_mangaluru, "dasha.yogini.current")
        self.assertFalse(raw["eligible_for_support"])
        prop = evidence_types.describe_evidence_fact(
            self.chart_mangaluru, "dasha.yogini_proportional.current.antardasha_lord")
        self.assertTrue(prop["eligible_for_support"])
        self.assertEqual(prop["origin"], "classical_timing")
        tl = yp["timeline"]
        self.assertEqual(len(tl), 192)  # 3 cycles x 8 mahadashas x 8 antardashas
        YEARS = {"Moon": 1, "Sun": 2, "Jupiter": 3, "Mars": 4,
                 "Mercury": 5, "Saturn": 6, "Venus": 7, "Rahu": 8}
        # Contiguity across the whole calendar
        for a, b in zip(tl, tl[1:]):
            self.assertEqual(a["end"], b["start"])
        # Per-mahadasha: own yogini first, proportional durations, exact tiling
        for md_start in range(0, len(tl), 8):
            rows = tl[md_start:md_start + 8]
            md_years = YEARS[rows[0]["lord"]]
            self.assertEqual(rows[0]["antardasha"], rows[0]["yogini"])
            self.assertAlmostEqual(sum(r["duration_years"] for r in rows), md_years, places=6)
            for r in rows:
                self.assertAlmostEqual(
                    r["duration_years"], md_years * YEARS[r["antardasha_lord"]] / 36.0, places=6)
        # Exactly one row brackets the birth instant, and the reference-date row exists
        birth_rows = [r for r in tl if r["contains_birth"]]
        self.assertEqual(len(birth_rows), 1)
        self.assertLessEqual(birth_rows[0]["start"], "1990-05-15 23:59")
        self.assertGreaterEqual(birth_rows[0]["end"], "1990-05-15 00:00")
        self.assertIn("current", yp)
        self.assertLessEqual(yp["current"]["start"], "2026-11-18 23:59")
        self.assertGreaterEqual(yp["current"]["end"], "2026-11-18 00:00")
        # Boundaries agree with the library's own mahadasha walk (same seed/frame)
        lib = self.chart_mangaluru["dasha"]["yogini_decoded"]["timeline"]
        lib_md = []
        prev = None
        for r in lib:
            if r["levels"][0]["yogini"] != prev:
                lib_md.append(r["start"])
                prev = r["levels"][0]["yogini"]
        from datetime import datetime as _dt
        for i, lm in enumerate(lib_md):
            delta = abs((_dt.fromisoformat(tl[i * 8]["start"]) - _dt.fromisoformat(lm)).total_seconds())
            self.assertLessEqual(delta, 3600.0,
                                 f"MD {i} start diverges from library walk by {delta}s")

    def test_yogini_proportional_adapter_and_verifier(self) -> None:
        # Adapter rejects a degenerate adhipathi table instead of emitting wrong dates
        class FakeYogini:
            dhasa_adhipathi_list = {1: 1, 0: 2}
            _dhasa_start = None
            _next_adhipati = None
        with self.assertRaises(RuntimeError):
            compat_adapters.yogini_proportional_periods(FakeYogini, None, None, 2448027.0, None)
        # Eligibility registry now points readers at the proportional view
        reg = compat_adapters.TIMING_SYSTEM_ELIGIBILITY["yogini"]
        self.assertTrue(reg["eligible_for_reading"])
        self.assertEqual(reg["proportional_variant_path"], "dasha.yogini_proportional")
        # verify_reading resolves yogini period pairs against the proportional timeline
        chart = {
            "dasha": {
                "yogini_proportional": {
                    "timeline": [
                        {"yogini": "Sankata", "lord": "Rahu", "antardasha": "Sankata",
                         "antardasha_lord": "Rahu",
                         "start": "1988-06-19 09:08", "end": "1990-03-29 07:03"},
                        {"yogini": "Sankata", "lord": "Rahu", "antardasha": "Mangala",
                         "antardasha_lord": "Moon",
                         "start": "1990-03-29 07:03", "end": "1990-06-19 21:31"},
                    ]
                },
                "vimsottari": [],
            },
        }
        rows = verify_reading.yogini_rows(chart)
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[0]["md"], rows[0]["ad"]), ("Rahu", "Rahu"))
        claims = [{"kind": "period_pair", "md": "Rahu", "ad": "Moon",
                   "level_word": "antardasha", "context": "the Rahu-Moon antardasha of Yogini dasha"}]
        verdicts = verify_reading.verify_claims(claims, chart)
        self.assertEqual(verdicts[0][0], "PASS")
        self.assertIn("yogini", verdicts[0][2])
        bad = [{"kind": "period_pair", "md": "Sun", "ad": "Mars",
                "level_word": "antardasha", "context": "the Sun-Mars antardasha"}]
        self.assertEqual(verify_reading.verify_claims(bad, chart)[0][0], "FAIL")

    def test_polar_chart_structured_unavailability_not_bug_noise(self) -> None:
        # Polar-night chart: fields that depend on sunrise/sunset must be STRUCTURED
        # __error__ entries naming the real cause — never int(dict) TypeErrors or
        # bare 'index' KeyErrors from downstream decoders.
        p = self.chart_polar["panchanga"]
        for path, node in (("dagdha_rasis", p.get("dagdha_rasis")),
                           ("vara_lord", p.get("vara_lord"))):
            self.assertIsInstance(node, dict, path)
            err = str(node.get("__error__"))
            self.assertNotIn("int() argument", err, path)
            self.assertNotEqual(err.strip("'"), "index", path)
            self.assertTrue(err, f"{path} must carry a real reason")
        self.assertIn("polar", str(p.get("vara_lord", {}).get("__error__", "")).lower())
        self.assertIn("tithi", str(p.get("dagdha_rasis", {}).get("__error__", "")).lower())
        # next_same_tithi is absent (None) rather than an 'index' KeyError payload
        self.assertNotIsInstance(p.get("next_same_tithi"), dict)
        # Whole-sign lagna survives the polar house-system failure
        self.assertIn("sign", self.chart_polar["core"]["lagna"])

    def test_boundary_date_running_vimsottari_never_returns_stale_period(self) -> None:
        # Finite computed calendars cannot establish a running period outside
        # their coverage. Any returned row must actually contain the reference.
        import subprocess
        import tempfile
        from pathlib import Path
        for name, date, lat, lon, tz in (
            ("boundary_1789", "1789-07-14", 48.8566, 2.3522, 0.09),
            ("boundary_2200", "2200-01-01", 35.6762, 139.6503, 9.0),
        ):
            with tempfile.TemporaryDirectory(prefix="myastro-bnd-") as tmp:
                out = Path(tmp) / f"{name}.json"
                proc = subprocess.run(
                    [sys.executable, str(ROOT / "engine" / "compute_chart.py"),
                     "--name", name, "--date", date, "--time", "14:00:00",
                     "--lat", str(lat), "--lon", str(lon), "--tz", str(tz),
                     "--now", "2026-11-30", "--sections", "dasha", "--out", str(out)],
                    cwd=ROOT, text=True, capture_output=True, check=True)
                doc = json.loads(out.read_text(encoding="utf-8"))
                rv = doc["dasha"]["running_vimsottari"]
                self.assertIsInstance(rv, list, f"{name}: {rv}")
                self.assertEqual(doc["dasha"]["running_available_depth"], len(rv))
                self.assertIn(doc["dasha"]["running_status"]["status"], ("partial", "unavailable", "complete"))
                for row in rv:
                    self.assertEqual(row["level"], len(row["lords"]))
                    self.assertLessEqual(row["start"], "2026-11-30 12:00")
                    self.assertGreater(row["end"], "2026-11-30 12:00")

    def test_ascendant_speed_polar_fallback_patch(self) -> None:
        # The polar patch registry must include the ascendant_speed fallback so
        # conjunction/pravesha searches work above the polar circle.
        led = self.chart_polar.get("__meta__", {}).get("compatibility_patches", {})
        attrs = [i.get("attribute") for i in led.get("installed", [])]
        self.assertIn("ascendant_speed", attrs)
        # and the solar-year boundary (which uses that speed) resolves on this chart
        self.assertNotIn("__error__", self.chart_polar["panchanga"].get("next_solar_year") or {})


if __name__ == "__main__":
    unittest.main()

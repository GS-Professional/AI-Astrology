"""Step 7: Whole-answer validation, frame-aware checks, typed claim ledger, and memory/supersession hardening."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
PYTHON = sys.executable

from tools import reading_method
from tools.validate_reading import validate_content, validate_memory_text


def _load_evidence(*, timing_window=None, reported_events=None, ascendant_established: bool = True, partner_venus_sign: str | None = None) -> dict:
    raw = json.loads((FIXTURES / "mangaluru_1990_fixture.json").read_text(encoding="utf-8"))
    ev = copy.deepcopy(raw["chart_excerpt"])
    # Ensure D10 Mercury is present for D10 frame checks (Mangaluru 1990-05-15 10:30 -> Leo)
    ev.setdefault("vargas", {}).setdefault("D10", {
        "lagna_sign": "Pisces",
        "planets": {"Mercury": {"name": "Mercury", "sign": "Leo", "house": 6, "degree": 23.245}},
    })
    # Ensure core Mercury carries canonical Step 2 combustion + retrograde flags
    for p in ev["core"]["planets"]:
        if p.get("name") == "Mercury":
            p["is_combust"] = False
            p["angular_distance_from_sun"] = 16.0702
            p["combustion_threshold_deg"] = 12.0
            p["is_retrograde"] = True
    ev["birth_sensitivity"] = {"ascendant_established": ascendant_established}
    if partner_venus_sign:
        ev["partner_chart"] = {
            "meta": {"birth": {"name": "Partner Sample"}},
            "core": {
                "lagna": {"sign": "Libra"},
                "planets": [{"name": "Venus", "sign": partner_venus_sign, "house": 7, "degree": 11.0, "is_combust": False, "is_retrograde": False}],
                "houses": [{"house": i + 1, "sign": s} for i, s in enumerate([
                    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
                    "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
                ])],
            },
            "birth_sensitivity": {"ascendant_established": True},
        }
    ev["__query__"] = {
        "id": "Q0001",
        "question": "How does my career look?",
        "topic": "career",
        "topics": ["career"],
        "reference_date": "2026-11-18",
        "timing_window": timing_window,
        "reported_events": reported_events or [],
        "chart_id": "fixture-native",
        "birth": {**raw["birth"], "birthtime_accuracy": "exact" if ascendant_established else "unknown"},
        "settings": {"ayanamsa": "LAHIRI", "nodes": "True", "houses": "whole-sign"},
    }
    return ev


def _base_analysis() -> str:
    return (
        "# Internal reading record — Q0001\n\n"
        "Question: How does my career look?\n\n"
        "Cited rules: BPHS1:L000988, PHALA:L000552, BPHS1:L000553.\n\n"
        "### F1 — Career direction\n\n"
        "Mercury is in Aries in the 10th house (`core.planets[3].sign`, `core.planets[3].house`) and is not combust. "
        "In the Navamsa, Mercury is in Leo (`vargas.D9.planets.Mercury.sign`). "
        "From the Moon, the 10th house lord is Mercury.\n"
    )


def _base_method() -> dict:
    return {
        "scope": "Evaluate overall career direction from the tenth house and Navamsa confirmation.",
        "outcomes": [{"id": "O1", "label": "Overall career direction", "kind": "tendency"}],
        "rules": [
            {
                "id": "R1", "phase": "foundation", "tradition": "parashari", "frame": "D1",
                "refs": ["BPHS1:L000988"], "anchors": {"BPHS1:L000988": "10th house"},
                "rule": "Assess tenth house ruler and occupants.", "conditions": "Tenth house Aries from Cancer Ascendant.",
                "exceptions": "Check combustion and affliction.", "weight": "Baseline.", "direct_outcomes": [],
            },
            {
                "id": "R2", "phase": "application", "tradition": "classical-crosscheck", "frame": "stronger_of_lagna_moon",
                "refs": ["PHALA:L000552"], "anchors": {"PHALA:L000552": "Mercury"},
                "rule": "Mercury in 10th supports writing, analysis, and commerce.",
                "conditions": "Check 10th from Lagna and Moon plus Navamsa.",
                "exceptions": "Affliction or combustion moderates results.", "weight": "Primary.", "direct_outcomes": ["O1"],
            },
        ],
        "source_comparison": "BPHS1 + PHALA agree on 10th-house Mercury vocation.",
        "transit_checks": [],
        "checks": [
            {"id": "C01", "rule_ids": ["R1", "R2"], "test": "Check H10 and Mercury.", "counter_test": "Check malefics."},
            {"id": "C02", "rule_ids": ["R1", "R2"], "test": "Check combustion and sensitivity.", "counter_test": "Check ±5m shifts."},
            {"id": "C03", "rule_ids": ["R2"], "test": "Check D9 confirmation and Moon frame.", "counter_test": "Check contrary signals."},
        ],
    }


def _base_synthesis(*, verdict="favorable", confidence="moderate", counter_status="absent", timed=False, window=None, permitted_precision="none", claims=None) -> dict:
    syn = {
        "coverage": [
            {"id": "C01", "status": "checked", "reason": "Checked Cancer Ascendant and H10 Mercury.", "paths": ["core.lagna.sign", "core.planets[3].house"]},
            {"id": "C02", "status": "checked", "reason": "Checked BPHS combustion and ±5m stability.", "paths": ["core.planets[3].sign"]},
            {"id": "C03", "status": "checked", "reason": "Checked Navamsa Leo placement.", "paths": ["vargas.D9.planets.Mercury.sign"]},
        ],
        "conclusions": [
            {
                "id": "F1",
                "outcome_id": "O1",
                "check_ids": ["C01", "C02", "C03"],
                "finding": "Analytical communication and structured initiative anchor long-term career direction.",
                "verdict": verdict,
                "confidence": confidence,
                "public_excerpt": "Your work draws strength from analytical communication and visible initiative.",
                "counter_status": counter_status,
                "timed": timed,
                "window": window,
                "permitted_precision": permitted_precision,
                "sensitivity_paths": ["core.planets[3].sign", "vargas.D9.planets.Mercury.sign"],
                "connections": "Natal 10th-house Mercury links with Navamsa Leo maturity.",
                "countercheck": "Mercury is retrograde at 16.07° from Sun, not combust under BPHS 12° retrograde orb.",
                "weighting": "Consistent D1, Moon-frame, and D9 indicators.",
                "evidence": [
                    {
                        "layer": "natal", "rule_id": "R2", "path": "core.planets[3].house", "value": 10,
                        "role": "supports", "factor": "Mercury in 10th house Aries",
                        "application": "Supports writing, analysis, trade, and structured leadership.",
                        "conditions_checked": "Mercury occupies Aries in H10 from Cancer Lagna; separation 16.07° > 12°.",
                        "exceptions_checked": "Free of combustion; retrograde gives deliberate revision style.",
                    },
                    {
                        "layer": "division", "rule_id": "R2", "path": "vargas.D9.planets.Mercury.sign", "value": "Leo",
                        "role": "supports", "factor": "Mercury in Leo in Navamsa",
                        "application": "Steadies judgment and authority as skills mature.",
                        "conditions_checked": "Mercury sits at 8.92° Leo in D9, invariant across ±5 minutes.",
                        "exceptions_checked": "Not debilitated in D9.",
                    },
                ],
            }
        ],
    }
    if claims is not None:
        syn["claims"] = claims
    return syn


def _run_astro(ws_env: dict, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PYTHON, str(ROOT / "astro.py"), *args],
        cwd=ROOT, env=ws_env, text=True, capture_output=True,
    )


class Step7AnswerAndMemoryTests(unittest.TestCase):
    def _validate(self, answer: str, *, evidence=None, analysis=None, synthesis=None, method=None, material_sensitivity=None) -> dict:
        ev = evidence if evidence is not None else _load_evidence()
        syn = synthesis if synthesis is not None else _base_synthesis()
        meth = method if method is not None else _base_method()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "evidence.json"
            p.write_text(json.dumps(ev), encoding="utf-8")
            return validate_content(
                p,
                analysis or _base_analysis(),
                answer,
                public_excerpts=reading_method.public_excerpts(syn),
                synthesis=syn,
                method=meth,
                material_sensitivity=material_sensitivity,
            )

    def test_frame_owner_lagna_retrograde_and_glossed_jargon_checks(self):
        ex = "Your work draws strength from analytical communication and visible initiative."
        # Valid multi-frame answer: D1 Aries H10 retrograde non-combust, D9 Leo, D10 Leo, Moon H10 lord Mercury, glossed term
        good = (
            f"{ex} In your birth chart, Cancer is your rising sign and Mercury is in Aries in the tenth house, "
            "where Mercury is retrograde and is not combust. In the Navamsa, Mercury is in Leo, and in the Dasamsa, "
            "Mercury is in Leo as well. From the Moon, the tenth house lord is Mercury, reinforcing analytical skill. "
            "During your Vimshottari (your main planetary period cycle), steady craftsmanship serves your career best."
        )
        res = self._validate(good)
        self.assertTrue(res["ok"], res["errors"])
        self.assertGreaterEqual(len(res["claim_ledger"]), 4)

        # Wrong D10 sign fails
        bad_d10 = self._validate(f"{ex} In the Dasamsa, Mercury is in Aries.")
        self.assertFalse(bad_d10["ok"])
        self.assertTrue(any("Dasamsa" in e and "Leo" in e for e in bad_d10["errors"]), bad_d10["errors"])

        # Wrong Moon-frame 10th lord fails (Moon is Sagittarius -> 10th is Virgo -> lord Mercury, NOT Mars)
        bad_moon = self._validate(f"{ex} From the Moon, the tenth house lord is Mars.")
        self.assertFalse(bad_moon["ok"])
        self.assertTrue(any("Chandra Lagna" in e and "Mercury" in e for e in bad_moon["errors"]), bad_moon["errors"])

        # Wrong D1 lord and wrong retrograde claim fail
        bad_lord = self._validate(f"{ex} Jupiter rules your tenth house and Mercury is direct.")
        self.assertFalse(bad_lord["ok"])
        self.assertGreaterEqual(len(bad_lord["errors"]), 2, bad_lord["errors"])

        # Raw unglossed jargon fails while glossed form above passed
        bad_jargon = self._validate(f"{ex} Your ashtakavarga rises strongly in work.")
        self.assertFalse(bad_jargon["ok"])
        self.assertTrue(any("jargon" in e.lower() for e in bad_jargon["errors"]), bad_jargon["errors"])

        # Partner owner routing: partner Venus in Aries passes while native Venus remains in Pisces
        ev_pair = _load_evidence(partner_venus_sign="Aries")
        good_pair = self._validate(
            f"{ex} In your own chart, Venus is in Pisces, while your partner's Venus is in Aries, shaping shared work pace.",
            evidence=ev_pair,
        )
        self.assertTrue(good_pair["ok"], good_pair["errors"])
        bad_pair = self._validate(
            f"{ex} Your partner's Venus is in Scorpio, shaping shared work pace.",
            evidence=ev_pair,
        )
        self.assertFalse(bad_pair["ok"])
        self.assertTrue(any("partner" in e and "Aries" in e for e in bad_pair["errors"]), bad_pair["errors"])

        # Unestablished Ascendant blocks Lagna/house assertions while allowing sign + Moon-frame house
        ev_unk = _load_evidence(ascendant_established=False)
        unk_analysis = (
            "# Internal reading record — Q0001\n\nCited rules: BPHS1:L000988, PHALA:L000552.\n\n"
            "### F1 — Career\n\nMercury is in Aries and in the fifth house from the Moon.\n"
        )
        bad_unk = self._validate(
            f"{ex} With a Cancer Ascendant, Mercury sits in your tenth house.",
            evidence=ev_unk, analysis=unk_analysis,
        )
        self.assertFalse(bad_unk["ok"])
        self.assertTrue(any("Ascendant is not established" in e for e in bad_unk["errors"]), bad_unk["errors"])

        good_unk = self._validate(
            f"{ex} Without an exact birth time, Mercury is in Aries and occupies the fifth house from the Moon, supporting analytical work.",
            evidence=ev_unk, analysis=unk_analysis,
        )
        self.assertTrue(good_unk["ok"], good_unk["errors"])

    def test_whole_answer_paraphrase_precision_withheld_event_verdict_and_sensitivity(self):
        ex = "Your work draws strength from analytical communication and visible initiative."
        # Faithful plain-language paraphrase passes and links cleanly to F1
        paraphrase = (
            f"{ex} Thoughtful writing, clear judgment, and taking practical responsibility give your professional path "
            "steady momentum as your expertise matures."
        )
        ok_para = self._validate(paraphrase)
        self.assertTrue(ok_para["ok"], ok_para["errors"])
        modes = {row["binding_mode"] for row in ok_para["claim_ledger"]}
        self.assertIn("exact_excerpt", modes)
        self.assertIn("semantic_paraphrase", modes)
        for row in ok_para["claim_ledger"]:
            self.assertEqual(row["finding_id"], "F1")
            self.assertEqual(row["chart_id"], "fixture-native")
            self.assertEqual(row["permitted_precision"], "none")

        # Timed finding with month precision: March 2027 passes, 14 March 2027 (day) fails, October 2027 (outside) fails,
        # AND "A promotion arrives in March 2027" fails when event outcome O2 is withheld as insufficient!
        timed_method = _base_method()
        timed_method["outcomes"] = [
            {"id": "O1", "label": "Active career period", "kind": "active_period"},
            {"id": "O2", "label": "Specific promotion event", "kind": "event"},
        ]
        timed_syn = _base_synthesis(
            verdict="mixed", confidence="qualified", counter_status="present",
            timed=True, window={"start": "2027-01-01", "end": "2027-05-23"}, permitted_precision="month",
        )
        timed_syn["conclusions"].append({
            "id": "F2", "outcome_id": "O2", "check_ids": ["C01"],
            "finding": "Specific promotion date is withheld for lack of multi-layer trigger convergence.",
            "verdict": "insufficient", "confidence": "insufficient",
            "public_excerpt": "The chart does not establish a dated promotion event inside this phase.",
            "counter_status": "unresolved", "timed": False, "window": None, "permitted_precision": "none",
            "sensitivity_paths": [], "connections": "No convergent transit trigger.", "countercheck": "Mars in H8 adds friction.",
            "weighting": "Withheld.", "evidence": [],
        })
        ex2 = timed_syn["conclusions"][1]["public_excerpt"]
        timed_ev = _load_evidence(timing_window={"start": "2027-01-01", "end": "2027-05-23"})

        good_timed = self._validate(
            f"{ex} March 2027 falls within an active career phase requiring balanced effort alongside headwinds. {ex2}",
            evidence=timed_ev, synthesis=timed_syn, method=timed_method,
        )
        self.assertTrue(good_timed["ok"], good_timed["errors"])

        bad_day = self._validate(
            f"{ex} Career momentum peaks on 14 March 2027 during this work phase. {ex2}",
            evidence=timed_ev, synthesis=timed_syn, method=timed_method,
        )
        self.assertFalse(bad_day["ok"])
        self.assertTrue(any("day" in e and "month" in e for e in bad_day["errors"]), bad_day["errors"])

        bad_out = self._validate(
            f"{ex} Another active career wave builds in October 2027. {ex2}",
            evidence=timed_ev, synthesis=timed_syn, method=timed_method,
        )
        self.assertFalse(bad_out["ok"])
        self.assertTrue(any("October 2027" in e and "outside" in e for e in bad_out["errors"]), bad_out["errors"])

        bad_withheld_ev = self._validate(
            f"{ex} A promotion arrives in March 2027. {ex2}",
            evidence=timed_ev, synthesis=timed_syn, method=timed_method,
        )
        self.assertFalse(bad_withheld_ev["ok"])
        self.assertTrue(any("promotion" in e and "O2" in e for e in bad_withheld_ev["errors"]), bad_withheld_ev["errors"])

        # Even if explicitly linked via synthesis.claims to F1, strength inflation & counter-erasure still fail!
        inflated_sentence = "Your career direction is wholly favorable without any obstacle and holds with high confidence."
        syn_bad_claim = copy.deepcopy(timed_syn)
        syn_bad_claim["claims"] = [{
            "id": "CL01", "finding_id": "F1", "outcome_id": "O1",
            "type": "interpretation", "owner": "native", "frame": "D1",
            "text": inflated_sentence, "in_public_answer": True,
        }]
        bad_linked = self._validate(
            f"{ex} {inflated_sentence} {ex2}",
            evidence=timed_ev, synthesis=syn_bad_claim, method=timed_method,
        )
        self.assertFalse(bad_linked["ok"])
        self.assertTrue(any("confidence" in e or "counter-evidence" in e for e in bad_linked["errors"]), bad_linked["errors"])

        # Named identity, off-scope injection, unapproved tradition, and totally ungrounded sentence all fail
        for rogue in (
            f"{ex} You will marry Arjun abroad.",
            f"{ex} Wear an emerald ring on your little finger for career growth.",
            f"{ex} Pluto transforms your career focus intensely.",
            f"{ex} Dolphins migrate northward past snowy islands.",
        ):
            r = self._validate(rogue)
            self.assertFalse(r["ok"], f"Expected failure for: {rogue}")

        # Material sensitivity: required when has_material_shift=True; alarmism rejected when False on exact birth
        mat_true = {"has_material_shift": True, "impacted_conclusions": [{"finding_id": "F1", "path": "vargas.D10.lagna_sign"}]}
        miss_sens = self._validate(f"{ex} Steady communication supports your professional role.", material_sensitivity=mat_true)
        self.assertFalse(miss_sens["ok"])
        self.assertTrue(any("sensitivity" in e.lower() for e in miss_sens["errors"]), miss_sens["errors"])

        with_sens = self._validate(
            f"{ex} One finer career indicator shifts if your recorded birth time moves by a few minutes, so the core focus rests on stable placements.",
            material_sensitivity=mat_true,
        )
        self.assertTrue(with_sens["ok"], with_sens["errors"])

        mat_false = {"has_material_shift": False, "impacted_conclusions": []}
        false_alarm = self._validate(
            f"{ex} Because your birth time is unknown, your entire chart changes completely.",
            material_sensitivity=mat_false,
        )
        self.assertFalse(false_alarm["ok"])

    def test_memory_validator_blocks_unchecked_recaps_and_personal_fact_smuggling(self):
        ev = _load_evidence()
        syn = _base_synthesis()
        meth = _base_method()
        err_case = json.loads((FIXTURES / "erroneous_consultation.json").read_text(encoding="utf-8"))

        bad_sum = validate_memory_text(err_case["erroneous_summary"], evidence=ev, synthesis=syn, method=meth, kind="summary")
        self.assertFalse(bad_sum["ok"])
        bad_dur = validate_memory_text(err_case["erroneous_durable_note"], evidence=ev, synthesis=syn, method=meth, kind="durable_note")
        self.assertFalse(bad_dur["ok"])
        bad_fact = validate_memory_text("Mercury is in Aries and a promotion arrives soon.", evidence=ev, kind="note", category="fact")
        self.assertFalse(bad_fact["ok"])
        good_fact = validate_memory_text("Works as a product analyst in Bengaluru since 2021.", evidence=ev, kind="note", category="fact")
        self.assertTrue(good_fact["ok"], good_fact["errors"])

    def test_end_to_end_cli_blocks_poisoning_anchors_study_and_preserves_superseded_versions(self):
        err_case = json.loads((FIXTURES / "erroneous_consultation.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="step7-cli-") as tmp:
            ws = Path(tmp) / "workspace"
            env = {**os.environ, "JYOTISH_WORKSPACE": str(ws)}

            # 1. Create primary chart
            c1 = _run_astro(
                env, "create", "--name", "Step7 Native", "--date", "1990-05-15", "--time", "10:30:00",
                "--place", "Mangaluru, India", "--lat", "12.9141", "--lon", "74.8560",
                "--timezone", "Asia/Kolkata", "--now", "2026-11-18",
            )
            self.assertEqual(c1.returncode, 0, c1.stderr + c1.stdout)
            chart_id = next(l.split("Chart ID:", 1)[1].strip() for l in c1.stdout.splitlines() if l.startswith("Chart ID:"))
            cdir = ws / "charts" / chart_id
            events_path = cdir / "memory" / "events.jsonl"
            initial_reading = (cdir / "reading.md").read_text(encoding="utf-8")
            initial_memory = (cdir / "MEMORY.md").read_text(encoding="utf-8")

            def prepare_career_query(qid: str, question: str, excerpt: str) -> Path:
                s = _run_astro(env, "study", "--chart", chart_id, "--question", question, "--date", "2026-11-18")
                self.assertEqual(s.returncode, 0, s.stderr + s.stdout)
                qdir = cdir / "queries" / qid
                study_obj = json.loads((qdir / "study.json").read_text(encoding="utf-8"))
                src = _run_astro(env, "source", "--chart", chart_id, "--query", qid, "BPHS1:L000988", "PHALA:L000552", "BPHS1:L000553")
                self.assertEqual(src.returncode, 0, src.stderr + src.stdout)
                check_ids = list(study_obj["checks"]) if isinstance(study_obj["checks"], dict) else [row["id"] for row in study_obj["checks"]]
                method = {
                    "scope": "Evaluate overall career direction without predictive event dates.",
                    "outcomes": [{"id": "O1", "label": "Overall career direction", "kind": "tendency"}],
                    "rules": [
                        {
                            "id": "R1", "phase": "foundation", "tradition": "parashari", "frame": "D1",
                            "refs": ["BPHS1:L000988"],
                            "anchors": {"BPHS1:L000988": "10th Lord Exalted, in Own Sign, Kendra, or Trikona"},
                            "rule": "Evaluate tenth house, its ruler Mars, and occupants from Cancer Ascendant.",
                            "conditions": "Whole-sign tenth house from Cancer Ascendant is Aries ruled by Mars.",
                            "exceptions": "Combustion or affliction modifies results.", "weight": "Baseline.", "direct_outcomes": [],
                        },
                        {
                            "id": "R2", "phase": "application", "tradition": "classical-crosscheck", "frame": "stronger_of_lagna_moon",
                            "refs": ["PHALA:L000552"],
                            "anchors": {"PHALA:L000552": "Mercury in 10th**: Through a friend (and mercurial significations: trade, writing, accounting"},
                            "rule": "Mercury in 10th supports analytical, communicative, and commercial work.",
                            "conditions": "Verify 10th from Lagna and 10th from Moon plus Navamsa sign.",
                            "exceptions": "Check BPHS combustion and debilitation.", "weight": "Primary.", "direct_outcomes": ["O1"],
                        },
                        {
                            "id": "R3", "phase": "qualification", "tradition": "parashari", "frame": "D1",
                            "refs": ["BPHS1:L000553"],
                            "anchors": {"BPHS1:L000553": "Combust (bereft of rays)** and loses its auspicious power"},
                            "rule": "Retrograde Mercury is combust only within 12 degrees of the Sun.",
                            "conditions": "Check angular separation of retrograde Mercury from the Sun.",
                            "exceptions": "Outside 12 degrees retrograde Mercury is not combust.", "weight": "Qualifier.", "direct_outcomes": [],
                        },
                    ],
                    "source_comparison": "BPHS1 frames 10th-house and combustion criteria while PHALA details 10th-house Mercury vocation.",
                    "transit_checks": [],
                    "checks": [
                        {"id": cid, "rule_ids": ["R1", "R2", "R3"], "test": f"Verify {cid} against chart.", "counter_test": f"Check contrary indicators for {cid}."}
                        for cid in check_ids
                    ],
                }
                (qdir / "method.json").write_text(json.dumps(method, indent=2), encoding="utf-8")
                prep = _run_astro(env, "prepare", "--chart", chart_id, "--query", qid)
                self.assertEqual(prep.returncode, 0, prep.stderr + prep.stdout)
                synthesis = {
                    "frame_resolutions": [{
                        "rule_id": "R2", "frame": "stronger_of_lagna_moon", "chosen_frame": "lagna",
                        "lagna_path": "core.planets[3].house", "moon_path": "core.houses[2].sign_lord",
                        "agreement": "convergent",
                        "reason": "Lagna H10 holds Mercury in Aries and Moon H10 Virgo is also ruled by Mercury.",
                    }],
                    "coverage": [
                        {"id": cid, "status": "checked", "reason": "Verified D1, Moon frame, D9, and BPHS combustion.",
                         "paths": ["core.lagna.sign", "core.planets[3].sign", "core.planets[3].house", "vargas.D9.planets.Mercury.sign"]}
                        for cid in check_ids
                    ],
                    "conclusions": [{
                        "id": "F1", "outcome_id": "O1", "check_ids": check_ids,
                        "finding": "Analytical communication and initiative anchor career direction, reinforced by Navamsa Leo.",
                        "verdict": "favorable", "confidence": "moderate",
                        "public_excerpt": excerpt,
                        "counter_status": "absent", "timed": False, "window": None, "permitted_precision": "none",
                        "sensitivity_paths": ["core.planets[3].sign", "vargas.D9.planets.Mercury.sign"],
                        "connections": "Lagna H10 Mercury, Moon H10 ruler Mercury, and D9 Leo converge.",
                        "countercheck": "Mercury at 16.07° from Sun is outside 12° retrograde combustion orb.",
                        "weighting": "Convergent natal and Navamsa support establishes a moderate tendency.",
                        "evidence": [
                            {
                                "layer": "natal", "rule_id": "R2", "path": "core.planets[3].house", "value": 10,
                                "role": "supports", "factor": "Mercury occupying H10 Aries",
                                "application": "Directs career toward analysis, writing, and visible problem-solving.",
                                "conditions_checked": "Cancer Lagna places Aries in H10 with Mercury present; Moon H10 Virgo also ruled by Mercury.",
                                "exceptions_checked": "Angular distance 16.07° > 12° retro orb so Mercury is not combust.",
                            },
                            {
                                "layer": "division", "rule_id": "R2", "path": "vargas.D9.planets.Mercury.sign", "value": "Leo",
                                "role": "supports", "factor": "Navamsa Mercury in Leo",
                                "application": "Confirms durable vocational judgment across maturity.",
                                "conditions_checked": "Mercury occupies Leo in Navamsa and stays in Leo across ±5 minutes.",
                                "exceptions_checked": "Not debilitated or afflicted in D9.",
                            },
                        ],
                    }],
                }
                (qdir / "synthesis.json").write_text(json.dumps(synthesis, indent=2), encoding="utf-8")
                (qdir / "analysis.md").write_text(_base_analysis(), encoding="utf-8")
                return qdir

            excerpt1 = "Your work draws strength from analytical communication and visible initiative."
            q1 = prepare_career_query("Q0001", "How does my career look?", excerpt1)

            # 2. Erroneous answer blocked BEFORE reading.md or MEMORY.md changes
            (q1 / "public_answer.md").write_text(err_case["erroneous_public_answer_wrong_sign_and_promotion"], encoding="utf-8")
            v_bad = _run_astro(env, "validate", "--chart", chart_id, "--query", "Q0001")
            self.assertNotEqual(v_bad.returncode, 0)
            log_bad = _run_astro(env, "log", "--chart", chart_id, "--query", "Q0001")
            self.assertNotEqual(log_bad.returncode, 0)
            self.assertFalse(events_path.exists())
            self.assertEqual((cdir / "reading.md").read_text(encoding="utf-8"), initial_reading)
            self.assertEqual((cdir / "MEMORY.md").read_text(encoding="utf-8"), initial_memory)

            # 3. Repair answer with accurate D9 Leo + plain-language paraphrase; erroneous --summary and --durable STILL blocked!
            good_answer = (
                f"{excerpt1} In your birth chart, Mercury is in Aries in the tenth house and is not combust. "
                "In the Navamsa, Mercury is in Leo, steadying how your professional judgment matures over time."
            )
            (q1 / "public_answer.md").write_text(good_answer, encoding="utf-8")
            v_ok = _run_astro(env, "validate", "--chart", chart_id, "--query", "Q0001")
            self.assertEqual(v_ok.returncode, 0, v_ok.stderr + v_ok.stdout)

            bad_s = _run_astro(env, "log", "--chart", chart_id, "--query", "Q0001", "--summary", err_case["erroneous_summary"])
            self.assertNotEqual(bad_s.returncode, 0)
            bad_d = _run_astro(env, "log", "--chart", chart_id, "--query", "Q0001", "--durable", err_case["erroneous_durable_note"])
            self.assertNotEqual(bad_d.returncode, 0)
            self.assertFalse(events_path.exists())

            # 4. Tampering with question.txt to drift from frozen study.json is blocked!
            (q1 / "question.txt").write_text("When will I get promoted in 2027?\n", encoding="utf-8")
            bad_q = _run_astro(env, "log", "--chart", chart_id, "--query", "Q0001")
            self.assertNotEqual(bad_q.returncode, 0)
            self.assertIn("frozen", (bad_q.stderr + bad_q.stdout).lower())
            (q1 / "question.txt").write_text("How does my career look?\n", encoding="utf-8")

            # 5. Clean log succeeds, auto-generates memory from findings, and stamps immutable versions!
            ok_log = _run_astro(env, "log", "--chart", chart_id, "--query", "Q0001")
            self.assertEqual(ok_log.returncode, 0, ok_log.stderr + ok_log.stdout)
            ev_lines = [json.loads(l) for l in events_path.read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertEqual(len(ev_lines), 1)
            self.assertEqual(ev_lines[0]["memory_origin"], "auto_from_findings")
            self.assertEqual(ev_lines[0]["provenance"]["frozen_question"], "How does my career look?")
            self.assertIsNotNone(ev_lines[0]["provenance"]["calculation_version"])
            self.assertIsNotNone(ev_lines[0]["provenance"]["method_sha256"])

            # 6. Erroneous `remember` turn and smuggled personal-fact note are blocked!
            bad_rem = _run_astro(
                env, "remember", "--chart", chart_id,
                "--question", "Quick recap?",
                "--response", "Mercury is in Gemini and your promotion arrives in March 2027.",
            )
            self.assertNotEqual(bad_rem.returncode, 0)
            self.assertFalse((ws / "turns.jsonl").exists())

            ok_rem = _run_astro(
                env, "remember", "--chart", chart_id,
                "--question", "Can we explore relocation later?",
                "--response", "Certainly — would you like me to start a dedicated study on relocation?",
            )
            self.assertEqual(ok_rem.returncode, 0, ok_rem.stderr + ok_rem.stdout)

            # 7. Supersede Q0001 with Q0002 + supersede birth record with a corrected-time chart: Q0001 remains preserved with versions!
            excerpt2 = "Your career direction thrives on structured writing, clear analysis, and steady ownership."
            q2 = prepare_career_query("Q0002", "How does my overall professional direction look?", excerpt2)
            (q2 / "public_answer.md").write_text(
                f"{excerpt2} In the Navamsa, Mercury is in Leo, reinforcing mature communication in your work.",
                encoding="utf-8",
            )
            ok_q2 = _run_astro(env, "log", "--chart", chart_id, "--query", "Q0002", "--supersedes", "Q0001")
            self.assertEqual(ok_q2.returncode, 0, ok_q2.stderr + ok_q2.stdout)

            c2 = _run_astro(
                env, "create", "--name", "Step7 Native", "--date", "1990-05-15", "--time", "10:42:00",
                "--place", "Mangaluru, India", "--lat", "12.9141", "--lon", "74.8560",
                "--timezone", "Asia/Kolkata", "--now", "2026-11-18", "--supersedes-chart", chart_id,
            )
            self.assertEqual(c2.returncode, 0, c2.stderr + c2.stdout)
            new_chart_id = next(l.split("Chart ID:", 1)[1].strip() for l in c2.stdout.splitlines() if l.startswith("Chart ID:"))

            old_events = [json.loads(l) for l in events_path.read_text(encoding="utf-8").splitlines() if l.strip()]
            q1_ev = next(e for e in old_events if e["query_id"] == "Q0001")
            self.assertEqual(q1_ev["answer"], good_answer)
            self.assertEqual(q1_ev["provenance"]["method_sha256"], ev_lines[0]["provenance"]["method_sha256"])
            old_mem = (cdir / "MEMORY.md").read_text(encoding="utf-8")
            self.assertIn("Superseded by Q0002", old_mem)
            self.assertIn(new_chart_id, old_mem)
            self.assertIn("calc=v", old_mem)

            new_mem = (ws / "charts" / new_chart_id / "MEMORY.md").read_text(encoding="utf-8")
            self.assertIn(chart_id, new_mem)


if __name__ == "__main__":
    unittest.main()

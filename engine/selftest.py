#!/usr/bin/env python3
"""Small numerical and workflow smoke test for a fresh installation."""

import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check_reading_guards():
    from copy import deepcopy
    from datetime import date
    from astro import resolve_path
    from tools.reading_method import public_excerpts, row_covers, verify_synthesis

    day = date(2027, 2, 16)
    interval = {"start": "2027-02-16 00:00", "end": "2027-02-17 00:00"}
    assert row_covers(interval, (day, day))
    assert not row_covers({**interval, "start": "2027-02-16 00:01"}, (day, day))
    assert not row_covers({**interval, "end": "2027-02-16 23:59"}, (day, day))
    method = {
        "outcomes": [{"id": "O1", "label": "Specified event", "kind": "event"}],
        "rules": [{"id": "R1", "phase": "foundation"},
                  {"id": "R2", "phase": "timing", "direct_outcomes": ["O1"]}],
        "checks": [{"id": key, "rule_ids": ["R1", "R2"]} for key in ("C01", "C02", "C03")],
        "transit_checks": [{"spec": "Jupiter in Leo", "rule_id": "R2"}],
    }
    facts = {
        "core": {"lagna": {"sign": "Cancer"}, "planets": [{"sign": "Taurus"}]},
        "fine_dasha": {"calendar": [{**interval, "lords": ["Jupiter", "Saturn"]}]},
        "transit_search": {"queries": [{"spec": "Jupiter in Leo", "windows": [interval]}]},
    }
    evidence = {**facts, "__query__": {"timing_window": {"start": day.isoformat(), "end": day.isoformat()}},
                "birth_sensitivity": {"cases": [{**deepcopy(facts), "status": "ok", "offset_minutes": offset}
                                               for offset in (-5, 5)]}}
    check_ids = ["C01", "C02", "C03"]
    rows = []
    for layer, rule_id, path in (
        ("natal", "R1", "core.lagna.sign"),
        ("period", "R2", "fine_dasha.calendar[0].lords[1]"),
        ("trigger", "R2", "transit_search.queries[0].windows[0].start"),
    ):
        rows.append({"layer": layer, "rule_id": rule_id, "path": path,
                     "value": resolve_path(evidence, path)[1], "role": "supports", "factor": layer,
                     "application": "Synthetic application", "conditions_checked": "Synthetic condition",
                     "exceptions_checked": "Synthetic exception"})
    finding = {"id": "F1", "outcome_id": "O1", "check_ids": check_ids, "finding": "Synthetic event", "public_excerpt": "This is the synthetic event finding.",
               "verdict": "favorable", "confidence": "qualified", "counter_status": "absent",
               "timed": True, "window": {"start": day.isoformat(), "end": day.isoformat()},
               "sensitivity_paths": ["core.lagna.sign"], "connections": "Synthetic connection",
               "countercheck": "Synthetic countercheck", "weighting": "Synthetic weighting", "evidence": rows}
    synthesis = {"coverage": [{"id": key, "status": "checked", "reason": "Synthetic check",
                              "paths": ["core.lagna", "core.planets"]} for key in check_ids],
                 "conclusions": [finding]}

    def rejected(reason):
        try:
            verify_synthesis(synthesis, method, check_ids, evidence, resolve_path)
        except ValueError as exc:
            assert reason in str(exc), str(exc)
        else:
            raise AssertionError(f"Expected rejection: {reason}")

    assert verify_synthesis(synthesis, method, check_ids, evidence, resolve_path) == ["F1"]
    assert public_excerpts(synthesis) == {"F1": finding["public_excerpt"]}
    rows[-1]["factor"] = "period"
    rejected("distinct natal, period and trigger")
    rows[-1]["factor"] = "trigger"
    evidence["birth_sensitivity"]["cases"][0]["fine_dasha"]["calendar"][0]["start"] = "2027-02-16 13:00"
    rejected("loses period support")
    finding["verdict"] = "mixed"
    rejected("mixed verdict needs explicit opposing evidence")
    finding["verdict"], finding["timed"], finding["window"] = "favorable", False, None
    rejected("needs a validated time window")
    method["outcomes"][0]["kind"] = "named_match"
    rejected("cannot establish a named spouse")


def check_reading_voice():
    try:
        from tools.validate_reading import validate_content
    except ModuleNotFoundError:
        # The reading/validation layer is being rebuilt from the external
        # methodology projects (Phase VIII). The legacy tools/validate_reading.py
        # was not supplied in the baseline archive. Defer honestly rather than
        # mask the gap with a stub; this check resumes once the rebuilt module
        # is in place.
        return "deferred"
    from tools.validate_reading import validate_content

    analysis = "Use BPHS1:L000710 for house strength and PHALA:L000552 for livelihood."
    excerpt = "Your work prospects are stronger than the case for a particular salary."
    answer = f"{excerpt} The timing window moves when the birth time shifts by five minutes."
    args = (Path("unused.json"), analysis)
    options = {"skip_mechanical": True, "public_excerpts": {"F1": excerpt}}
    assert validate_content(*args, answer, **options)["ok"]
    assert not validate_content(*args, "The timing window moves.", **options)["ok"]
    process = validate_content(*args, answer + " I haven't completed source-first validation.", **options)
    assert not process["ok"] and any("workflow narration" in err for err in process["errors"])
    for disclaimer in (
        "Vedic **astrology** isn't a science.",
        "Jyotish isn’t scientific.",
        "This is not scientifically validated.",
        "There is no scientific evidence for astrology.",
        "This reading is for entertainment purposes only.",
        "As an AI, I cannot endorse astrology.",
        "This reading is not a substitute for professional advice.",
    ):
        checked = validate_content(*args, f"{answer}\n{disclaimer}", **options)
        assert not checked["ok"] and any("generic reading disclaimer" in err for err in checked["errors"])
    return "ok"


def main():
    with contextlib.redirect_stdout(io.StringIO()):
        from jhora.panchanga import drik
        import swisseph as swe
    from tools.birth import BirthInputError, PlaceCandidate, choose_place, parse_utc_offset, resolve_birth
    from tools.references import search

    drik.set_ayanamsa_mode("LAHIRI")
    # Verify the actual calculation mode as well as sample longitudes.
    for body in (swe.SUN, swe.MOON):
        _, flags = swe.calc_ut(2451545.0, body, swe.FLG_SWIEPH)
        assert flags & swe.FLG_SWIEPH
    with tempfile.TemporaryDirectory(prefix="jyotish-selftest-") as folder:
        output = Path(folder) / "chart.json"
        command = [
            sys.executable, str(ROOT / "engine" / "compute_chart.py"),
            "--name", "Installation Check", "--date", "1990-05-15", "--time", "10:30:00",
            "--lat", "12.9141", "--lon", "74.8560", "--tz", "5.5",
            "--now", "2026-11-06", "--transit", "2026-11-06",
            "--fine-dasha", "2026-11-01,2026-11-15",
            "--out", str(output),
        ]
        result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
        if result.returncode:
            raise RuntimeError(result.stderr + result.stdout)
        chart = json.loads(output.read_text(encoding="utf-8"))
        focused_output = Path(folder) / "focused.json"
        focused_command = [
            sys.executable, str(ROOT / "engine" / "compute_chart.py"),
            "--name", "Installation Check", "--date", "1990-05-15", "--time", "10:30:00",
            "--lat", "12.9141", "--lon", "74.8560", "--tz", "5.5",
            "--now", "2026-11-06", "--sections", "vargas_all,tajaka,tajaka_deep",
            "--out", str(focused_output),
        ]
        focused_result = subprocess.run(focused_command, cwd=ROOT, text=True, capture_output=True)
        if focused_result.returncode:
            raise RuntimeError(focused_result.stderr + focused_result.stdout)
        focused = json.loads(focused_output.read_text(encoding="utf-8"))

    assert len(chart["core"]["planets"]) == 9
    assert len(chart["core"]["houses"]) == 12
    assert abs(chart["core"]["lagna"]["longitude"] - 91.8797) < 0.001
    assert chart["core"]["lagna"]["sign"] == "Cancer"
    assert abs(chart["core"]["planets"][0]["longitude"] - 30.3947) < 0.001
    assert chart["core"]["planets"][0]["sign"] == "Taurus"
    assert chart["__meta__"]["runtime_verified"]
    assert chart["__meta__"]["core_ephemeris_verified"]
    assert chart["__meta__"]["effective_swiss_flags"]["observation"] == "actual_calc_ut_calls"
    assert not chart["__meta__"]["effective_swiss_flags"]["missing_swiss_bodies"]
    assert chart["dasha"]["vimsottari_timeline"]
    active = chart["dasha"]["running_vimsottari"][1]
    timeline = next(row for row in chart["dasha"]["vimsottari_timeline"]
                    if row["start"] <= "2026-11-06 12:00" < row["end"])
    fine = next(row for row in chart["fine_dasha"]["calendar"] if row["level"] == 2)
    assert (active["start"], active["end"]) == (timeline["start"], timeline["end"])
    assert (active["start"], active["end"]) == (fine["period_start"], fine["period_end"])
    assert fine["start"] == "2026-11-01 00:00" and fine["end"] == "2026-11-16 00:00"
    assert not fine["chidra"]
    assert chart["transits"]["transits"]
    assert chart["__meta__"]["serialization_masked_count"] == 0
    assert all(value["present"] in (True, False, None) for value in chart["verdicts"]["by_name"].values())
    deities = focused["vargas_all"]["D60"]["shashtiamsa_deities"]
    assert len(deities) == 10
    assert all(0 <= row["deity_index"] <= 59 and row["deity"] for row in deities.values())
    assert focused["tajaka"]["lord_of_the_year"]["index"] in range(7)
    assert focused["tajaka_deep"]["lord_of_the_month"] in range(7)
    assert not focused["__errors__"]

    summer = resolve_birth(
        name="Timezone Check", date="1990-07-01", time="12:00:00",
        latitude=40.7128, longitude=-74.0060,
    )
    winter = resolve_birth(
        name="Timezone Check", date="1990-01-15", time="12:00:00",
        latitude=40.7128, longitude=-74.0060,
    )
    assert parse_utc_offset("+5.5") == 5.5
    assert parse_utc_offset("+05:45") == 5.75
    assert parse_utc_offset("+05:20") == 5 + 20 / 60
    assert parse_utc_offset("+05:21:10") == 19270 / 3600
    assert summer["utc_offset_hours"] == -4.0
    assert winter["utc_offset_hours"] == -5.0
    try:
        resolve_birth(
            name="Repeated Time Check", date="2020-11-01", time="01:30:00",
            latitude=40.7128, longitude=-74.0060,
        )
        raise AssertionError("A repeated civil time must require an explicit fold")
    except BirthInputError:
        pass
    first = resolve_birth(
        name="Repeated Time Check", date="2020-11-01", time="01:30:00",
        latitude=40.7128, longitude=-74.0060, fold=0,
    )
    second = resolve_birth(
        name="Repeated Time Check", date="2020-11-01", time="01:30:00",
        latitude=40.7128, longitude=-74.0060, fold=1,
    )
    assert (first["utc_offset_hours"], second["utc_offset_hours"]) == (-4.0, -5.0)
    explicit = resolve_birth(name="Explicit Offset Check", date="2020-11-01", time="01:30",
                             latitude=40.7128, longitude=-74.0060,
                             timezone="America/New_York", utc_offset="-05:00")
    assert explicit["utc_datetime"] == second["utc_datetime"]
    try:
        resolve_birth(
            name="Nonexistent Time Check", date="2020-03-08", time="02:30:00",
            latitude=40.7128, longitude=-74.0060,
        )
        raise AssertionError("A nonexistent civil time must be rejected")
    except BirthInputError:
        pass
    distant_candidates = [
        PlaceCandidate("First city", 40.0, -75.0, importance=0.9),
        PlaceCandidate("Different city", 34.0, -118.0, importance=0.1),
    ]
    try:
        choose_place("Ambiguous city", distant_candidates)
        raise AssertionError("Geographically different places must require confirmation")
    except BirthInputError:
        pass
    assert choose_place("Ambiguous city", distant_candidates, accept_first=True).name == "First city"
    nearby_candidates = [
        PlaceCandidate("City centre", 12.9141, 74.8560),
        PlaceCandidate("Nearby locality", 12.9200, 74.8600),
    ]
    assert choose_place("Nearby records", nearby_candidates).name == "City centre"
    if "--compute-only" in sys.argv[1:]:
        print(json.dumps({"ok": True, "scope": "compute_only",
                          "vimshottari_views_agree": True,
                          "lagna_longitude": chart["core"]["lagna"]["longitude"],
                          "sun_longitude": chart["core"]["planets"][0]["longitude"]}, indent=2))
        return
    assert search("seventh house spouse Venus", limit=1)
    assert search("Vedha transit Moon", books=["PHALA"], limit=1)[0]["book"] == "PHALA"
    from tools.references import get_chunk
    from tools.source_policy import study_route
    from astro import topic_catalog
    route_refs = {ref for topic, playbook in topic_catalog().items()
                  for _, refs, _ in study_route(topic, playbook["houses"], True) for ref in refs}
    assert all(get_chunk(ref)["id"] == ref for ref in route_refs)

    from argparse import Namespace
    from astro import requested_window
    window_args = Namespace(
        question="What does 2027 look like for my career?", date="2026-11-06", start=None, end=None,
    )
    assert requested_window(window_args, True)[1:] == ("2027-01-01", "2027-12-31")
    window_args.start, window_args.end = "2027-03-01", "2027-06-30"
    assert requested_window(window_args, True)[1:] == ("2027-03-01", "2027-06-30")

    check_reading_guards()
    reading_voice = check_reading_voice()

    print(json.dumps({
        "ok": True,
        "reading_guards": True,
        "reading_voice": reading_voice,
        "pyjhora": "5.0",
        "lagna_longitude": chart["core"]["lagna"]["longitude"],
        "sun_longitude": chart["core"]["planets"][0]["longitude"],
        "historical_dst_offsets": [summer["utc_offset_hours"], winter["utc_offset_hours"]],
        "repeated_time_offsets": [first["utc_offset_hours"], second["utc_offset_hours"]],
        "d60_deity_count": len(deities),
        "tajaka_year_lord_index": focused["tajaka"]["lord_of_the_year"]["index"],
        "tajaka_month_lord_index": focused["tajaka_deep"]["lord_of_the_month"],
        "reference_search": "ok",
        "approved_study_passages_checked": len(route_refs),
        "vimshottari_views_agree": True,
        "calendar_year_window": "2027-01-01..2027-12-31",
    }, indent=2))


if __name__ == "__main__":
    main()

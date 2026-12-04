"""Birth-time uncertainty intervals, interior sampling, unknown-time invariance, and rectification guards."""

from __future__ import annotations

import datetime as dt
import math
import re
from typing import Any

# Approximate sidereal Ascendant rotation is ~360 deg / 1436.07 min ~= 0.2507 deg/min
# (varies with latitude; we bound conservatively at 0.5 deg/min at mid-latitudes and check actual samples).
VARGA_SPAN_DEG = {
    "D1": 30.0,
    "D2": 15.0,
    "D3": 10.0,
    "D4": 7.5,
    "D7": 30.0 / 7.0,
    "D9": 30.0 / 9.0,
    "D10": 3.0,
    "D12": 2.5,
    "D16": 30.0 / 16.0,
    "D20": 1.5,
    "D24": 1.25,
    "D27": 30.0 / 27.0,
    "D30": 1.0,
    "D40": 0.75,
    "D45": 30.0 / 45.0,
    "D60": 0.5,
}

NUMERIC_THRESHOLDS: list[tuple[re.Pattern[str], float, str]] = [
    (re.compile(r"shad_bala.*\.ratio$"), 1.0, "shadbala_minimum_ratio_1.0"),
    (re.compile(r"shad_bala.*\.rupas$"), 5.0, "shadbala_5_rupas"),
    (re.compile(r"sarvashtakavarga"), 28.0, "sav_average_28_bindus"),
    (re.compile(r"bhinnashtakavarga"), 4.0, "bav_average_4_bindus"),
]


def _parse_clock(text: str) -> dt.time:
    cleaned = text.strip()
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return dt.datetime.strptime(cleaned, fmt).time()
        except ValueError:
            continue
    raise ValueError(f"Time must use HH:MM or HH:MM:SS, got {text!r}.")


def parse_time_range(date_text: str, center_time_text: str, range_text: str) -> dict[str, Any]:
    """Parse 'HH:MM,HH:MM' (including midnight-crossing ranges) relative to birth local datetime."""
    if not isinstance(range_text, str) or "," not in range_text:
        raise ValueError("Birth time range must use 'START,END' in HH:MM or HH:MM:SS (e.g. '10:15,10:45').")
    raw_start, raw_end = [part.strip() for part in range_text.split(",", 1)]
    t_start = _parse_clock(raw_start)
    t_end = _parse_clock(raw_end)
    base_date = dt.date.fromisoformat(date_text)
    center = dt.datetime.combine(base_date, _parse_clock(center_time_text))
    dt_start = dt.datetime.combine(base_date, t_start)
    dt_end = dt.datetime.combine(base_date, t_end)
    if dt_end < dt_start:
        # Crosses midnight: anchor around center time.
        if center >= dt_start:
            dt_end += dt.timedelta(days=1)
        else:
            dt_start -= dt.timedelta(days=1)
    if not (dt_start <= center <= dt_end):
        # Allow center to be auto-placed at midpoint only when caller asks; otherwise reject mismatch.
        raise ValueError(
            f"Stated birth time {center.time().isoformat()} lies outside --time-range "
            f"{t_start.isoformat()}..{t_end.isoformat()}."
        )
    low_min = round((dt_start - center).total_seconds() / 60.0, 3)
    high_min = round((dt_end - center).total_seconds() / 60.0, 3)
    span_min = round((dt_end - dt_start).total_seconds() / 60.0, 3)
    if span_min <= 0 or span_min > 1440:
        raise ValueError("Birth time range must span between 1 minute and 24 hours.")
    return {
        "start_time": t_start.isoformat(),
        "end_time": t_end.isoformat(),
        "start_local_datetime": dt_start.isoformat(sep=" "),
        "end_local_datetime": dt_end.isoformat(sep=" "),
        "low_offset_minutes": low_min,
        "high_offset_minutes": high_min,
        "span_minutes": span_min,
    }


def midpoint_for_range(date_text: str, range_text: str) -> tuple[str, str]:
    """Return `(date_iso, time_iso)` midpoint for a range when only a range/unknown day is given."""
    raw_start, raw_end = [part.strip() for part in range_text.split(",", 1)]
    base_date = dt.date.fromisoformat(date_text)
    dt_start = dt.datetime.combine(base_date, _parse_clock(raw_start))
    dt_end = dt.datetime.combine(base_date, _parse_clock(raw_end))
    if dt_end <= dt_start:
        dt_end += dt.timedelta(days=1)
    mid = dt_start + (dt_end - dt_start) / 2
    mid = mid.replace(microsecond=0)
    return mid.date().isoformat(), mid.time().isoformat()


def verify_rectification_record(record: Any, *, chosen_time: str | None = None) -> dict[str, Any]:
    """Validate structured rectification provenance so 'rectified' is never an empty label.

    Requires:
    - `candidate_times`: >= 2 distinct clock times
    - `chosen_time`: one of `candidate_times` (and matching birth time if given)
    - `rejected_alternatives`: >= 1 entry with `time` and `reason`
    - `anchoring_events`: >= 2 independently dated life events (`id`, `date`, `description`)
    - `holdout_events`: >= 1 reserved verification event (`id`, `date`, `description`) strictly
      disjoint from `anchoring_events` in both `id` and `(date, description)`
    - `residual_uncertainty_minutes`: positive number <= 15 (default 3)
    """
    if not isinstance(record, dict):
        raise ValueError("Rectification record must be a JSON object.")
    candidates = record.get("candidate_times")
    if not isinstance(candidates, list) or len(candidates) < 2:
        raise ValueError("Rectification requires at least 2 candidate_times.")
    norm_candidates = [_parse_clock(str(c)).isoformat() for c in candidates]
    if len(set(norm_candidates)) < 2:
        raise ValueError("Rectification candidate_times must be distinct.")

    raw_chosen = record.get("chosen_time")
    if not raw_chosen:
        raise ValueError("Rectification record must state chosen_time.")
    norm_chosen = _parse_clock(str(raw_chosen)).isoformat()
    if norm_chosen not in norm_candidates:
        raise ValueError("Rectification chosen_time must be one of candidate_times.")
    if chosen_time is not None and _parse_clock(chosen_time).isoformat() != norm_chosen:
        raise ValueError("Rectification chosen_time does not match the birth time being registered.")

    rejected = record.get("rejected_alternatives")
    if not isinstance(rejected, list) or len(rejected) < 1:
        raise ValueError("Rectification requires at least 1 rejected_alternatives entry with time and reason.")
    norm_rejected = []
    for item in rejected:
        if not isinstance(item, dict) or not item.get("time") or not str(item.get("reason") or "").strip():
            raise ValueError("Each rejected_alternatives entry requires 'time' and 'reason'.")
        rt = _parse_clock(str(item["time"])).isoformat()
        if rt == norm_chosen:
            raise ValueError("rejected_alternatives cannot list chosen_time as rejected.")
        norm_rejected.append({"time": rt, "reason": str(item["reason"]).strip()})

    def _check_events(rows: Any, label: str, minimum: int) -> list[dict[str, str]]:
        if not isinstance(rows, list) or len(rows) < minimum:
            raise ValueError(f"Rectification requires at least {minimum} {label}.")
        out = []
        for idx, ev in enumerate(rows, 1):
            if not isinstance(ev, dict):
                raise ValueError(f"{label}[{idx}] must be an object.")
            eid = str(ev.get("id") or f"{label}_{idx}").strip()
            edate = str(ev.get("date") or "").strip()
            desc = str(ev.get("description") or "").strip()
            if not edate or not desc:
                raise ValueError(f"{label}[{idx}] requires an ISO date and description.")
            parsed = dt.date.fromisoformat(edate)
            if parsed.isoformat() != edate:
                raise ValueError(f"{label}[{idx}] date must use YYYY-MM-DD.")
            out.append({"id": eid, "date": edate, "description": desc})
        return out

    anchors = _check_events(record.get("anchoring_events"), "anchoring_events", 2)
    holdouts = _check_events(record.get("holdout_events"), "holdout_events", 1)

    anchor_ids = {e["id"] for e in anchors}
    anchor_keys = {(e["date"], e["description"].casefold()) for e in anchors}
    for h in holdouts:
        if h["id"] in anchor_ids or (h["date"], h["description"].casefold()) in anchor_keys:
            raise ValueError(
                "Rectification holdout_events must be reserved out-of-sample events strictly disjoint "
                "from anchoring_events."
            )

    residual = record.get("residual_uncertainty_minutes", 3)
    if not isinstance(residual, (int, float)) or isinstance(residual, bool) or not (0 < residual <= 15):
        raise ValueError("residual_uncertainty_minutes must be between 1 and 15.")

    return {
        "verified": True,
        "chosen_time": norm_chosen,
        "candidate_times": norm_candidates,
        "rejected_alternatives": norm_rejected,
        "anchoring_event_count": len(anchors),
        "holdout_event_count": len(holdouts),
        "anchoring_events": anchors,
        "holdout_events": holdouts,
        "residual_uncertainty_minutes": float(residual),
        "method_note": str(record.get("method_note") or "").strip() or None,
    }


def build_sampling_plan(
    birth: dict[str, Any],
    *,
    override_margin: int | None = None,
    override_range: str | None = None,
) -> dict[str, Any]:
    """Compute exact uncertainty interval and interior+endpoint sample offsets in minutes.

    Interior offsets catch changes inside an interval even when both endpoints happen to match.
    """
    accuracy = str(birth.get("time_accuracy") or "stated")
    date_text = birth["date"]
    time_text = birth["time"]
    rect_info = birth.get("rectification")
    rect_verified = bool(isinstance(rect_info, dict) and rect_info.get("verified") is True)

    range_spec = override_range or birth.get("time_range")
    if accuracy == "unknown" and not range_spec and override_margin is None:
        range_spec = "00:00:00,23:59:00"

    if range_spec:
        if isinstance(range_spec, dict):
            rng = range_spec
        else:
            rng = parse_time_range(date_text, time_text, str(range_spec))
        low = float(rng["low_offset_minutes"])
        high = float(rng["high_offset_minutes"])
        span = high - low
        mode = "unknown_interval" if accuracy == "unknown" else "explicit_range"
        n_samples = 9 if span >= 360 else (6 if span >= 60 else 4)
        raw_offsets = [round(low + span * i / (n_samples - 1), 2) for i in range(n_samples)]
        # Exclude exact 0 (base chart itself is already evaluated at 0) while preserving endpoints & interior
        offsets = []
        for off in raw_offsets:
            if abs(off) < 0.05:
                continue
            if off not in offsets:
                offsets.append(off)
        if len(offsets) < 4 and span >= 4:
            for extra in (round(low / 2, 2), round(high / 2, 2)):
                if abs(extra) >= 0.25 and extra not in offsets:
                    offsets.append(extra)
            offsets.sort()
        margin = int(math.ceil(max(abs(low), abs(high))))
        return {
            "mode": mode,
            "time_accuracy": accuracy,
            "ascendant_established": accuracy != "unknown" and span <= 120,
            "rectification_verified": rect_verified if accuracy == "rectified" else None,
            "margin_minutes": margin,
            "low_offset_minutes": low,
            "high_offset_minutes": high,
            "span_minutes": round(span, 2),
            "time_range": {"start_time": rng["start_time"], "end_time": rng["end_time"]},
            "sample_offsets_minutes": offsets,
        }

    # Symmetric margin resolution
    if override_margin is not None:
        margin = int(override_margin)
        source = "query_override"
    elif birth.get("uncertainty_minutes") is not None:
        margin = int(math.ceil(float(birth["uncertainty_minutes"])))
        source = "birth_recorded_uncertainty"
    elif accuracy == "approximate":
        margin = 15
        source = "approximate_default"
    elif accuracy == "rectified" and rect_verified:
        margin = max(1, int(math.ceil(float(rect_info.get("residual_uncertainty_minutes", 3)))))
        source = "verified_rectification_residual"
    elif accuracy == "rectified":
        # Unverified 'rectified' label never gets tighter trust than stated time!
        margin = 5
        source = "unverified_rectification_fallback_to_stated"
    elif accuracy == "exact":
        margin = 2
        source = "exact_recorded_default"
    else:
        margin = 5
        source = "stated_default"

    if margin < 1:
        raise ValueError("Birth uncertainty margin must be at least 1 minute.")

    # Interior + endpoint offsets so interior transitions cannot hide between symmetric endpoints
    if margin == 1:
        offsets = [-1.0, -0.5, 0.5, 1.0]
    elif margin <= 6:
        half = round(margin / 2.0, 2)
        offsets = [-float(margin), -half, half, float(margin)]
    elif margin <= 30:
        third = round(margin / 3.0, 2)
        two_third = round(2.0 * margin / 3.0, 2)
        offsets = [-float(margin), -two_third, -third, third, two_third, float(margin)]
    else:
        n = 8 if margin >= 180 else 6
        offsets = [
            round(-margin + (2.0 * margin) * i / (n - 1), 2)
            for i in range(n)
            if abs(-margin + (2.0 * margin) * i / (n - 1)) >= 0.1
        ]

    return {
        "mode": "symmetric_interval",
        "margin_source": source,
        "time_accuracy": accuracy,
        "ascendant_established": accuracy != "unknown" and (2 * margin) <= 120,
        "rectification_verified": rect_verified if accuracy == "rectified" else None,
        "margin_minutes": margin,
        "low_offset_minutes": -float(margin),
        "high_offset_minutes": float(margin),
        "span_minutes": float(2 * margin),
        "time_range": None,
        "sample_offsets_minutes": offsets,
    }


def _unwrapped_span_deg(longitudes: list[float]) -> float:
    """Compute forward angular sweep across ordered time samples (detects full-circle wrap)."""
    if len(longitudes) < 2:
        return 0.0
    total = 0.0
    prev = longitudes[0]
    for cur in longitudes[1:]:
        delta = (cur - prev) % 360.0
        if delta > 240.0:
            # Small backward motion (retrograde planet), not +359 forward sweep
            delta = 360.0 - delta
        total += delta
        prev = cur
    return round(total, 4)


def _lagna_varga_crossed_boundary(ordered_docs: list[dict[str, Any]], varga: str) -> bool:
    """Detect whether Lagna crossed a varga sign boundary anywhere inside the interval,
    even if two samples landed on the same sign name after wrapping or sub-step drift."""
    span_unit = VARGA_SPAN_DEG.get(varga)
    if not span_unit:
        return False
    lons: list[float] = []
    for doc in ordered_docs:
        lon = ((doc.get("core") or {}).get("lagna") or {}).get("longitude")
        if isinstance(lon, (int, float)):
            lons.append(float(lon))
    if len(lons) < 2:
        return False
    sweep = _unwrapped_span_deg(lons)
    if sweep >= span_unit:
        return True
    # Also check exact boundary index int(lon // span_unit) across start..end
    first_bucket = int((lons[0] % 360.0) // span_unit)
    for lon in lons[1:]:
        if int((lon % 360.0) // span_unit) != first_bucket:
            return True
    return False


def summarize_interval_invariance(
    base_doc: dict[str, Any],
    cases: list[dict[str, Any]],
    plan: dict[str, Any],
) -> dict[str, Any]:
    """Summarize which chart factors stay invariant vs move across the entire birth interval."""
    ok_cases = [c for c in cases if c.get("status") == "ok"]
    # Build chronologically ordered snapshots including offset 0 (base_doc)
    tagged = [(float(c["offset_minutes"]), c) for c in ok_cases]
    if base_doc.get("core", {}).get("lagna"):
        tagged.append((0.0, base_doc))
    tagged.sort(key=lambda pair: pair[0])
    ordered_docs = [doc for _, doc in tagged]

    changed: dict[str, dict[str, Any]] = {}
    invariants: dict[str, Any] = {
        "ascendant_established": bool(plan.get("ascendant_established", True)),
        "lagna_sign": None,
        "lagna_nakshatra": None,
        "d9_lagna_sign": None,
        "d10_lagna_sign": None,
        "moon_sign": None,
        "moon_nakshatra": None,
        "invariant_planet_signs": {},
        "invariant_planet_houses": {},
        "invariant_planet_d9_signs": {},
        "invariant_combust_flags": {},
        "invariant_retrograde_flags": {},
        "vimshottari_running_md": None,
        "vimshottari_running_ad": None,
        "narayana_running_md": None,
    }

    if not ordered_docs or not base_doc.get("core"):
        return {"invariants": invariants, "changed_paths": changed}

    def _record_probe(path: str, getter, *, varga_wrap: str | None = None):
        base_val = getter(base_doc)
        observed = []
        moved_at = []
        for off, doc in tagged:
            val = getter(doc)
            if val is not None and val not in observed:
                observed.append(val)
            if off != 0.0 and val != base_val:
                moved_at.append(off)
        wrapped = bool(varga_wrap and _lagna_varga_crossed_boundary(ordered_docs, varga_wrap))
        if moved_at or wrapped:
            changed[path] = {
                "base": base_val,
                "observed": observed,
                "offsets_changed": moved_at,
                "boundary_crossed_in_interval": True,
            }
            return False, None
        return True, base_val

    ok_lag, val_lag = _record_probe("core.lagna.sign", lambda d: ((d.get("core") or {}).get("lagna") or {}).get("sign"), varga_wrap="D1")
    if ok_lag and plan.get("ascendant_established", True):
        invariants["lagna_sign"] = val_lag
    elif not plan.get("ascendant_established", True):
        invariants["ascendant_established"] = False
        changed.setdefault("core.lagna.sign", {
            "base": val_lag, "observed": [val_lag] if val_lag else [],
            "offsets_changed": [], "boundary_crossed_in_interval": True,
            "reason": "Birth time is unknown or range exceeds 2 hours; Ascendant is not established.",
        })
    else:
        invariants["ascendant_established"] = False

    ok_lnak, val_lnak = _record_probe("core.lagna.nakshatra", lambda d: ((d.get("core") or {}).get("lagna") or {}).get("nakshatra"))
    if ok_lnak and invariants["ascendant_established"]:
        invariants["lagna_nakshatra"] = val_lnak

    ok_d9l, val_d9l = _record_probe("vargas.D9.lagna.sign", lambda d: (((d.get("vargas") or {}).get("D9") or {}).get("lagna") or {}).get("sign"), varga_wrap="D9")
    if ok_d9l and invariants["ascendant_established"]:
        invariants["d9_lagna_sign"] = val_d9l

    ok_d10l, val_d10l = _record_probe("vargas.D10.lagna.sign", lambda d: (((d.get("vargas") or {}).get("D10") or {}).get("lagna") or {}).get("sign"), varga_wrap="D10")
    if ok_d10l and invariants["ascendant_established"]:
        invariants["d10_lagna_sign"] = val_d10l

    # Check all 9 planets
    base_planets = (base_doc.get("core") or {}).get("planets") or []
    for idx, bp in enumerate(base_planets):
        pname = bp.get("name")
        if not pname:
            continue
        ok_s, val_s = _record_probe(
            f"core.planets[{idx}].sign",
            lambda d, i=idx: (((d.get("core") or {}).get("planets") or [None] * 9)[i] or {}).get("sign"),
        )
        if ok_s:
            invariants["invariant_planet_signs"][pname] = val_s
            if pname == "Moon":
                invariants["moon_sign"] = val_s

        ok_h, val_h = _record_probe(
            f"core.planets[{idx}].house",
            lambda d, i=idx: (((d.get("core") or {}).get("planets") or [None] * 9)[i] or {}).get("house"),
            varga_wrap="D1",
        )
        if ok_h and invariants["ascendant_established"]:
            invariants["invariant_planet_houses"][pname] = val_h

        if pname == "Moon":
            ok_mn, val_mn = _record_probe(
                f"core.planets[{idx}].nakshatra",
                lambda d, i=idx: (((d.get("core") or {}).get("planets") or [None] * 9)[i] or {}).get("nakshatra"),
            )
            if ok_mn:
                invariants["moon_nakshatra"] = val_mn

        ok_d9p, val_d9p = _record_probe(
            f"vargas.D9.planets.{pname}.sign",
            lambda d, n=pname: ((((d.get("vargas") or {}).get("D9") or {}).get("planets") or {}).get(n) or {}).get("sign"),
        )
        if ok_d9p:
            invariants["invariant_planet_d9_signs"][pname] = val_d9p
        # Also probe D9 and D10 planet houses (depend on D9/D10 Lagna!)
        _record_probe(
            f"vargas.D9.planets.{pname}.house",
            lambda d, n=pname: ((((d.get("vargas") or {}).get("D9") or {}).get("planets") or {}).get(n) or {}).get("house"),
            varga_wrap="D9",
        )
        _record_probe(
            f"vargas.D10.planets.{pname}.sign",
            lambda d, n=pname: ((((d.get("vargas") or {}).get("D10") or {}).get("planets") or {}).get(n) or {}).get("sign"),
        )
        _record_probe(
            f"vargas.D10.planets.{pname}.house",
            lambda d, n=pname: ((((d.get("vargas") or {}).get("D10") or {}).get("planets") or {}).get(n) or {}).get("house"),
            varga_wrap="D10",
        )

        ok_c, val_c = _record_probe(
            f"core.planets[{idx}].is_combust",
            lambda d, i=idx: (((d.get("core") or {}).get("planets") or [None] * 9)[i] or {}).get("is_combust"),
        )
        if ok_c:
            invariants["invariant_combust_flags"][pname] = val_c

        ok_r, val_r = _record_probe(
            f"core.planets[{idx}].is_retrograde",
            lambda d, i=idx: (((d.get("core") or {}).get("planets") or [None] * 9)[i] or {}).get("is_retrograde"),
        )
        if ok_r:
            invariants["invariant_retrograde_flags"][pname] = val_r

    # Probe running Vimshottari and Narayana periods when available in samples
    if any("dasha" in c for c in ok_cases):
        ok_vmd, val_vmd = _record_probe(
            "dasha.running_vimsottari[0].lords",
            lambda d: (((d.get("dasha") or {}).get("running_vimsottari") or [{}])[0] or {}).get("lords"),
        )
        if ok_vmd and val_vmd:
            invariants["vimshottari_running_md"] = val_vmd[0]
        ok_vad, val_vad = _record_probe(
            "dasha.running_vimsottari[1].lords",
            lambda d: ((((d.get("dasha") or {}).get("running_vimsottari") or [None, {}]) + [None, {}])[1] or {}).get("lords"),
        )
        if ok_vad and val_vad:
            invariants["vimshottari_running_ad"] = val_vad

    if any("narayana" in c for c in ok_cases):
        ok_nmd, val_nmd = _record_probe(
            "narayana.running[0].signs",
            lambda d: (((d.get("narayana") or {}).get("running") or [{}])[0] or {}).get("signs"),
        )
        if ok_nmd and val_nmd and invariants["ascendant_established"]:
            invariants["narayana_running_md"] = val_nmd[0]

    # Probe Shadbala minimum-ratio threshold crossings when strengths are present
    base_sb = ((base_doc.get("strengths") or {}).get("shad_bala_summary") or {})
    if isinstance(base_sb, dict) and any("strengths" in c for c in ok_cases):
        for pname, row in base_sb.items():
            if not isinstance(row, dict) or not isinstance(row.get("ratio"), (int, float)):
                continue
            base_pass = float(row["ratio"]) >= 1.0
            crossed = []
            for off, doc in tagged:
                if off == 0.0:
                    continue
                srow = (((doc.get("strengths") or {}).get("shad_bala_summary") or {}).get(pname) or {})
                if isinstance(srow.get("ratio"), (int, float)) and (float(srow["ratio"]) >= 1.0) != base_pass:
                    crossed.append(off)
            if crossed:
                changed[f"strengths.shad_bala_summary.{pname}.ratio"] = {
                    "base": row["ratio"],
                    "threshold": 1.0,
                    "offsets_changed": crossed,
                    "boundary_crossed_in_interval": True,
                }

    return {"invariants": invariants, "changed_paths": changed}


def is_lagna_dependent_path(path: str) -> bool:
    """Return True when a path depends on the natal Ascendant or whole-sign house frame."""
    if path.startswith(("core.lagna.", "core.houses", "__views__.houses.", "house_vars.", "arudhas.", "narayana.")):
        return True
    if re.match(r"^(?:core\.planets\[\d+\]|__views__\.planets\.[A-Za-z]+)\.house$", path):
        return True
    if re.match(r"^(?:vargas|vargas_all)\.D\d+\.(?:lagna\b|(?:planets|nodes)\.[A-Za-z]+\.house$)", path):
        return True
    return False


def check_value_stability(
    evidence: dict[str, Any],
    path: str,
    base_value: Any,
    resolve,
) -> tuple[bool, str | None]:
    """Verify whether `path` remains stable across ALL birth-sensitivity samples + wrap guards.

    Returns `(is_stable, failure_reason)`.
    Supports:
    - Exact stability for categorical (`str`, `bool`, `int`) values in `core`, `vargas`,
      `vargas_all`, `planet_flags`, `house_vars`, `karakas`, `doshas`, `yogas`, `raja_yogas`
    - Unknown-time / wide-interval guard rejecting Ascendant-dependent facts when
      `ascendant_established is False`
    - Continuous varga boundary-wrap guard so identical endpoints never hide an interior flip
    - Numeric threshold crossing checks for derived strengths (`shad_bala.ratio >= 1.0`, etc.)
    """
    sens = evidence.get("birth_sensitivity") or {}
    cases = sens.get("cases") or []
    if len(cases) < 2 or any(c.get("status") != "ok" for c in cases):
        return False, f"birth-time sensitivity runs are incomplete or failed for {path}"

    # 1. Unknown-time guard: never allow Ascendant or Lagna-house facts when Ascendant is unestablished!
    if sens.get("ascendant_established") is False and is_lagna_dependent_path(path):
        return False, (
            f"{path} depends on the Ascendant/house frame, which is not established across "
            f"the recorded birth-time interval ({sens.get('mode', 'unknown')})"
        )

    # 2. Continuous varga wrap guard for Lagna and varga-house paths
    ordered = sorted(
        [(float(c.get("offset_minutes", 0)), c) for c in cases] + [(0.0, evidence)],
        key=lambda pair: pair[0],
    )
    ordered_docs = [d for _, d in ordered]
    vm = re.match(r"^(?:vargas|vargas_all)\.(D\d+)\.(?:lagna\b|(?:planets|nodes)\.[A-Za-z]+\.house$)", path)
    if vm and _lagna_varga_crossed_boundary(ordered_docs, vm.group(1)):
        return False, f"{path} crosses a {vm.group(1)} Lagna boundary within the birth-time interval"
    if path.startswith(("core.lagna.sign", "core.lagna.sign_index", "core.houses")) or path.endswith(".house") and path.startswith("core.planets"):
        if _lagna_varga_crossed_boundary(ordered_docs, "D1"):
            return False, f"{path} crosses a D1 Ascendant sign boundary within the birth-time interval"
    if path.startswith("core.lagna.navamsa"):
        if _lagna_varga_crossed_boundary(ordered_docs, "D9"):
            return False, f"{path} crosses a D9 Lagna boundary within the birth-time interval"

    top = path.split(".", 1)[0]
    sampled_sections = {sec for c in cases for sec in c.keys() if sec not in ("offset_minutes", "status", "errors", "error")}
    if top not in sampled_sections:
        # Check recorded changed_paths summary if present
        if path in (sens.get("changed_paths") or {}):
            return False, f"{path} changes within the birth-time uncertainty interval"
        return True, None

    # 3. Categorical exact stability across EVERY sample (interior + endpoints)
    if type(base_value) in (str, bool, int):
        for c in cases:
            found, cval = resolve(c, path)
            if not found or cval != base_value:
                off = c.get("offset_minutes")
                return False, f"{path} changes from {base_value!r} to {cval!r} at {off:+g} minutes"
        return True, None

    # 4. Numeric threshold crossing check for strengths & combustion orb
    if isinstance(base_value, float):
        for pat, threshold, label in NUMERIC_THRESHOLDS:
            if pat.search(path):
                base_side = base_value >= threshold
                for c in cases:
                    found, cval = resolve(c, path)
                    if found and isinstance(cval, (int, float)) and ((float(cval) >= threshold) != base_side):
                        return False, (
                            f"{path} crosses {label} ({threshold}) between stated time ({base_value}) "
                            f"and {c.get('offset_minutes'):+g} minutes ({cval})"
                        )
    return True, None


def compute_material_sensitivity(
    evidence: dict[str, Any],
    finding: dict[str, Any],
    resolve,
) -> dict[str, Any]:
    """Identify which birth-time-sensitive paths actually affect `finding` vs unrelated background."""
    sens = evidence.get("birth_sensitivity") or {}
    all_changed = dict(sens.get("changed_paths") or {})
    material: list[dict[str, Any]] = []
    checked_paths: list[str] = []

    for item in finding.get("evidence") or ():
        if not isinstance(item, dict):
            continue
        path = item.get("path")
        role = item.get("role")
        if not isinstance(path, str) or role == "unavailable":
            continue
        checked_paths.append(path)
        stable, reason = check_value_stability(evidence, path, item.get("value"), resolve)
        if not stable:
            material.append({"path": path, "role": role, "reason": reason})

    for path in finding.get("sensitivity_paths") or ():
        if isinstance(path, str) and path not in checked_paths:
            found, val = resolve(evidence, path)
            if found:
                stable, reason = check_value_stability(evidence, path, val, resolve)
                if not stable:
                    material.append({"path": path, "role": "declared_dependency", "reason": reason})

    material_set = {m["path"] for m in material}
    non_material = sorted(p for p in all_changed if p not in material_set)
    return {
        "disclose_to_reader": bool(material),
        "material_changes": material,
        "non_material_changed_paths": non_material,
    }

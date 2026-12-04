"""Precision-adaptive, timezone-labelled transit-window helpers for MyAstro.

Prevents missed short transits (e.g. Moon nakshatra ~24h or brief Mercury/Venus
retrograde/ingress grazing between 24-hour samples) and explicitly labels every
boundary's timezone frame with UTC and civil-timezone conversions.
"""

from __future__ import annotations

import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo

FAST_MOON = {"Moon"}
INNER_BODIES = {"Mercury", "Venus", "Sun", "Mars"}


def recommended_step_days(conditions: list[dict[str, Any]], span_days: float, requested_step: float = 1.0) -> tuple[float, str]:
    """Select a safe scan step so fast-changing conditions cannot slip between samples."""
    bodies = {c.get("planet") for c in conditions if c.get("planet")}
    kinds = {c.get("kind") for c in conditions if c.get("kind")}
    if bodies & FAST_MOON or "moon_nak" in kinds:
        # Moon crosses a nakshatra in ~22–26h; a 2h grid samples each passage >=11 times.
        step = min(requested_step, 1.0 / 12.0 if span_days <= 400 else 1.0 / 6.0)
        return step, "sub_day_lunar_grid"
    if bodies & INNER_BODIES or kinds & {"combust", "retrograde"}:
        step = min(requested_step, 0.25 if span_days <= 750 else 0.5)
        return step, "quarter_day_inner_planet_grid"
    if span_days <= 370:
        return min(requested_step, 0.5), "half_day_outer_planet_grid"
    return float(requested_step), "daily_outer_planet_grid"


def recommended_bisection_steps(step_days: float) -> int:
    """Return bisection iterations needed to locate boundaries to <= ~0.5 minute."""
    # step_days * 1440 / 2^n <= 0.5  =>  2^n >= step_days * 2880
    minutes = max(1.0, float(step_days) * 1440.0)
    steps = 7
    while minutes / (2 ** steps) > 0.5 and steps < 14:
        steps += 1
    return steps


def format_offset(hours: float) -> str:
    total_seconds = int(round(float(hours) * 3600))
    sign = "+" if total_seconds >= 0 else "-"
    rem = abs(total_seconds)
    hh, rem = divmod(rem, 3600)
    mm, ss = divmod(rem, 60)
    return f"UTC{sign}{hh:02d}:{mm:02d}" + (f":{ss:02d}" if ss else "")


def annotate_window_timezone(
    window: dict[str, Any],
    birth_offset_hours: float,
    iana_timezone: str | None = None,
) -> dict[str, Any]:
    """Attach UTC and optional civil-timezone timestamps to a fixed-offset window."""
    offset_td = dt.timedelta(seconds=int(round(float(birth_offset_hours) * 3600)))
    fixed_tz = dt.timezone(offset_td)
    zone = None
    if iana_timezone:
        try:
            from tools.birth import load_timezone
            zone = load_timezone(iana_timezone)
        except Exception:
            try:
                zone = ZoneInfo(iana_timezone)
            except Exception:
                zone = None

    window["time_frame"] = "fixed_birth_offset"
    window["utc_offset"] = format_offset(birth_offset_hours)
    differs = False
    for field in ("start", "end"):
        raw = window.get(field)
        if not isinstance(raw, str):
            continue
        parsed = None
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
            try:
                parsed = dt.datetime.strptime(raw, fmt)
                break
            except ValueError:
                continue
        if parsed is None:
            continue
        aware_fixed = parsed.replace(tzinfo=fixed_tz)
        aware_utc = aware_fixed.astimezone(dt.timezone.utc)
        window[f"{field}_utc"] = aware_utc.strftime("%Y-%m-%dT%H:%MZ")
        if zone is not None:
            civil = aware_utc.astimezone(zone)
            window[f"{field}_civil"] = civil.strftime("%Y-%m-%d %H:%M %Z")
            civil_off = civil.utcoffset()
            if civil_off is not None and abs(civil_off.total_seconds() - offset_td.total_seconds()) > 1:
                differs = True
    if zone is not None:
        window["civil_timezone"] = iana_timezone
        window["civil_offset_differs_from_birth"] = differs
    return window


def build_time_frame_descriptor(birth_offset_hours: float, iana_timezone: str | None = None) -> dict[str, Any]:
    return {
        "basis": "fixed_birth_offset",
        "utc_offset_hours": float(birth_offset_hours),
        "utc_offset_label": format_offset(birth_offset_hours),
        "civil_timezone": iana_timezone,
        "note": (
            "start/end strings are expressed in the natal fixed UTC offset so complete-day "
            "comparisons stay continuous across DST transitions; start_utc/end_utc give exact UTC "
            "and start_civil/end_civil convert into the recorded IANA civil timezone when present."
        ),
    }

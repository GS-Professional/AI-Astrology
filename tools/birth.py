#!/usr/bin/env python3
"""Birth-data validation, place resolution, and historical UTC-offset handling."""

from __future__ import annotations

import datetime as dt
from functools import lru_cache
from importlib.resources import files
import math
import re
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class BirthInputError(ValueError):
    """An input is missing, ambiguous, or outside the supported ephemeris range."""


@dataclass(frozen=True)
class PlaceCandidate:
    name: str
    latitude: float
    longitude: float
    category: str = ""
    importance: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "latitude": round(self.latitude, 6),
            "longitude": round(self.longitude, 6),
            "category": self.category,
            "importance": self.importance,
        }


def parse_local_datetime(date_text: str, time_text: str) -> dt.datetime:
    if not date_text or not time_text:
        raise BirthInputError("Both birth date and birth time are required; neither is guessed.")
    try:
        parsed_date = dt.date.fromisoformat(date_text)
    except ValueError as exc:
        raise BirthInputError("Birth date must use YYYY-MM-DD.") from exc
    if parsed_date.isoformat() != date_text:
        raise BirthInputError("Birth date must use YYYY-MM-DD.")
    if not 1800 <= parsed_date.year <= 2399:
        raise BirthInputError(
            "The bundled ephemeris setup supports birth years 1800–2399. "
            "Do not silently extrapolate outside that range."
        )
    formats = ("%H:%M:%S", "%H:%M")
    for fmt in formats:
        try:
            parsed_time = dt.datetime.strptime(time_text, fmt).time()
            return dt.datetime.combine(parsed_date, parsed_time)
        except ValueError:
            pass
    raise BirthInputError("Birth time must use HH:MM or HH:MM:SS in local clock time.")


def parse_utc_offset(value: str | float | int) -> float:
    """Parse 5.5, -4, +05:30, or -04:00 into decimal hours."""
    if isinstance(value, (int, float)):
        result = float(value)
    else:
        text = str(value).strip()
        match = re.fullmatch(r"([+-]?)(\d{1,2})(?::(\d{2})(?::(\d{2}))?)?", text)
        if not match:
            if not re.fullmatch(r"[+-]?\d{1,2}\.\d+", text):
                raise BirthInputError("UTC offset must look like 5.5, -4, +05:30, or -04:00.")
            return parse_utc_offset(float(text))
        sign = -1 if match.group(1) == "-" else 1
        hours = int(match.group(2))
        minutes = int(match.group(3) or 0)
        seconds = int(match.group(4) or 0)
        if minutes > 59 or seconds > 59:
            raise BirthInputError("UTC-offset minutes and seconds must be between 00 and 59.")
        result = sign * (hours + minutes / 60.0 + seconds / 3600.0)
    if not math.isfinite(result) or not -14.0 <= result <= 14.0:
        raise BirthInputError("UTC offset must be between -14 and +14 hours.")
    if abs(result * 3600 - round(result * 3600)) > 1e-6:
        raise BirthInputError("UTC offset must resolve to a whole number of seconds.")
    return round(result * 3600) / 3600


def geocode_place(place: str, limit: int = 6) -> list[PlaceCandidate]:
    """Resolve a place with Nominatim and return deduplicated candidates."""
    if not place or not place.strip():
        raise BirthInputError("Place name is empty.")
    try:
        from geopy.geocoders import Nominatim
    except ImportError as exc:
        raise BirthInputError("Place resolution needs the installed geopy dependency.") from exc
    try:
        geocoder = Nominatim(user_agent="personal-jyotish-chart-setup/1.0", timeout=20)
        rows = geocoder.geocode(place.strip(), exactly_one=False, limit=limit, addressdetails=True)
    except Exception as exc:
        raise BirthInputError(
            f"Online place resolution failed for {place!r}: {exc}. "
            "Supply --lat/--lon and --timezone or --tz instead."
        ) from exc
    candidates: list[PlaceCandidate] = []
    seen: set[tuple[int, int]] = set()
    for row in rows or []:
        lat, lon = float(row.latitude), float(row.longitude)
        key = (round(lat * 1000), round(lon * 1000))
        if key in seen:
            continue
        seen.add(key)
        raw = getattr(row, "raw", {}) or {}
        candidates.append(
            PlaceCandidate(
                name=str(getattr(row, "address", None) or raw.get("display_name") or place),
                latitude=lat,
                longitude=lon,
                category=str(raw.get("type") or raw.get("class") or ""),
                importance=float(raw.get("importance") or 0.0),
            )
        )
    if not candidates:
        raise BirthInputError(f"No place matched {place!r}. Use a more specific place or coordinates.")
    return candidates


def choose_place(place: str, candidates: list[PlaceCandidate], accept_first: bool = False) -> PlaceCandidate:
    """Choose safely; genuinely different candidate locations require confirmation."""
    if accept_first or len(candidates) == 1:
        return candidates[0]
    first = candidates[0]
    # Multiple records for the same city/airport/neighbourhood are not ambiguous when
    # their coordinates are effectively the same for chart calculation (~25 km).
    def close(a: PlaceCandidate, b: PlaceCandidate) -> bool:
        lat_scale = 111.0
        dx = (a.longitude - b.longitude) * lat_scale * math.cos(math.radians((a.latitude + b.latitude) / 2))
        dy = (a.latitude - b.latitude) * lat_scale
        return math.hypot(dx, dy) <= 25.0

    if all(close(first, other) for other in candidates[1:]):
        return first
    # Importance is a search ranking, not proof of the user's intended birthplace.
    # Geographically distinct candidates always require a more specific place,
    # coordinates, or an explicit --accept-place decision.
    rendered = "\n".join(
        f"  {i + 1}. {c.name} ({c.latitude:.5f}, {c.longitude:.5f})"
        for i, c in enumerate(candidates)
    )
    raise BirthInputError(
        f"The place {place!r} is ambiguous. Use a more specific place, provide coordinates, "
        "or inspect these candidates and rerun with --accept-place only if the first is correct:\n"
        + rendered
    )


def timezone_name(latitude: float, longitude: float) -> str:
    if not (-90 < latitude < 90 and -180 <= longitude <= 180):
        raise BirthInputError("Latitude must be strictly between -90 and 90; longitude must be -180..180.")
    try:
        from timezonefinder import TimezoneFinder
    except ImportError as exc:
        raise BirthInputError("Automatic timezone resolution needs timezonefinder.") from exc
    finder = TimezoneFinder()
    name = finder.timezone_at(lat=latitude, lng=longitude)
    if not name and hasattr(finder, "closest_timezone_at"):
        name = finder.closest_timezone_at(lat=latitude, lng=longitude)
    if not name:
        raise BirthInputError(
            "No IANA timezone could be resolved for these coordinates. "
            "Supply --timezone Region/City or an explicit --tz offset at birth."
        )
    return str(name)


@lru_cache(maxsize=64)
def load_timezone(zone_name: str) -> ZoneInfo:
    # Prefer the installed, pinned timezone data for repeatable historical offsets.
    zone = ZoneInfo(zone_name)  # Validate the IANA key before accessing a resource.
    try:
        resource = files("tzdata.zoneinfo").joinpath(*zone_name.split("/"))
        with resource.open("rb") as handle:
            return ZoneInfo.from_file(handle, key=zone_name)
    except (ModuleNotFoundError, FileNotFoundError, IsADirectoryError):
        return zone


def offset_for_local_time(local: dt.datetime, zone_name: str, fold: int | None = None, explicit_offset: float | None = None) -> tuple[float, str]:
    """Return offset and a quality note; reject ambiguous/nonexistent civil times."""
    try:
        zone = load_timezone(zone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise BirthInputError(f"Unknown IANA timezone {zone_name!r}. Example: Asia/Kolkata.") from exc
    aware = [local.replace(tzinfo=zone, fold=f) for f in (0, 1)]
    offsets = [a.utcoffset() for a in aware]
    if offsets[0] == offsets[1]:
        return offsets[0].total_seconds() / 3600.0, "iana_historical_offset"
    round_trips = []
    for item in aware:
        back = item.astimezone(dt.timezone.utc).astimezone(zone)
        round_trips.append(back.replace(tzinfo=None) == local)
    if any(round_trips):
        if fold is None and explicit_offset is not None:
            matching = [i for i, valid in enumerate(round_trips)
                        if valid and offsets[i].total_seconds() == round(explicit_offset * 3600)]
            if len(matching) == 1:
                fold = matching[0]
        if fold not in (0, 1) or not round_trips[fold]:
            raise BirthInputError(
                f"{local.isoformat(sep=' ')} occurs twice in {zone_name} because clocks move backward. "
                "Confirm which occurrence was recorded and rerun with --fold 0 (first) or --fold 1 (second)."
            )
        chosen = aware[fold]
        return chosen.utcoffset().total_seconds() / 3600.0, f"iana_ambiguous_local_time_fold_{fold}"
    raise BirthInputError(
        f"{local.isoformat(sep=' ')} does not exist in {zone_name} because of a clock change. "
        "Confirm the recorded time or provide its explicit --tz offset."
    )


def resolve_birth(
    *,
    name: str,
    date: str,
    time: str | None = None,
    place: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    utc_offset: str | float | None = None,
    timezone: str | None = None,
    gender: str = "unspecified",
    time_accuracy: str = "stated",
    uncertainty_minutes: float | None = None,
    time_range: str | None = None,
    rectification_record: dict[str, Any] | None = None,
    accept_place: bool = False,
    fold: int | None = None,
) -> dict[str, Any]:
    """Validate and fully resolve one birth record without inventing missing values."""
    from tools.sensitivity import midpoint_for_range, parse_time_range, verify_rectification_record

    if time_accuracy not in {"exact", "stated", "approximate", "unknown", "rectified"}:
        raise BirthInputError(f"Unsupported time_accuracy: {time_accuracy!r}.")

    effective_range_text = time_range
    if time_accuracy == "unknown":
        if not effective_range_text:
            effective_range_text = "00:00:00,23:59:00"
        if not time:
            # Midpoint is a purely computational reference for sweeping the full interval;
            # ascendant_established is recorded False so no Ascendant/house claim can pass.
            date, time = midpoint_for_range(date, effective_range_text)
    elif not time and effective_range_text:
        date, time = midpoint_for_range(date, effective_range_text)

    local = parse_local_datetime(date, time or "")
    parsed_range = None
    if effective_range_text:
        try:
            parsed_range = parse_time_range(local.date().isoformat(), local.time().isoformat(), effective_range_text)
        except ValueError as exc:
            raise BirthInputError(str(exc)) from exc

    if uncertainty_minutes is not None:
        if not isinstance(uncertainty_minutes, (int, float)) or isinstance(uncertainty_minutes, bool) or not (0 < uncertainty_minutes <= 720):
            raise BirthInputError("uncertainty_minutes must be a positive number up to 720.")
        uncertainty_minutes = round(float(uncertainty_minutes), 2)

    rectification = None
    if rectification_record is not None:
        try:
            rectification = verify_rectification_record(rectification_record, chosen_time=local.time().isoformat())
        except ValueError as exc:
            raise BirthInputError(str(exc)) from exc
    elif time_accuracy == "rectified":
        rectification = {
            "verified": False,
            "note": (
                "Input was labelled 'rectified' without candidate_times, independently dated "
                "anchoring_events, rejected_alternatives, and reserved holdout_events; treated "
                "with standard unverified uncertainty until a rectification record is supplied."
            ),
        }

    ascendant_established = bool(
        time_accuracy != "unknown"
        and (parsed_range is None or parsed_range["span_minutes"] <= 120)
        and (uncertainty_minutes is None or (2 * uncertainty_minutes) <= 120)
    )
    if (latitude is None) != (longitude is None):
        raise BirthInputError("Latitude and longitude must be supplied together.")
    candidates: list[PlaceCandidate] = []
    selected: PlaceCandidate | None = None
    if latitude is None:
        if not place:
            raise BirthInputError("Supply a birth place or both --lat and --lon.")
        candidates = geocode_place(place)
        selected = choose_place(place, candidates, accept_first=accept_place)
        latitude, longitude = selected.latitude, selected.longitude
    latitude, longitude = float(latitude), float(longitude)
    if not (-90 < latitude < 90 and -180 <= longitude <= 180):
        raise BirthInputError("Latitude must be strictly between -90 and 90; longitude must be -180..180.")

    zone_name = timezone
    if utc_offset is not None:
        offset = parse_utc_offset(utc_offset)
        offset_source = "explicit_offset_at_birth"
        if zone_name:
            zone_offset, _ = offset_for_local_time(local, zone_name, fold, explicit_offset=offset)
            if abs(zone_offset - offset) > 1e-9:
                raise BirthInputError("The explicit UTC offset conflicts with the historical timezone offset.")
    else:
        if not zone_name:
            zone_name = timezone_name(latitude, longitude)
        offset, offset_source = offset_for_local_time(local, zone_name, fold=fold)

    utc_datetime = (local - dt.timedelta(hours=offset)).replace(tzinfo=dt.timezone.utc)
    if not 1800 <= utc_datetime.year <= 2399:
        raise BirthInputError("The resolved UTC birth instant must fall in 1800–2399.")
    resolved_place = (selected.name if selected else place) or "Explicit coordinates"
    return {
        "name": (name or "Native").strip() or "Native",
        "date": local.date().isoformat(),
        "time": local.time().isoformat(),
        "local_datetime": local.isoformat(sep=" "),
        "utc_datetime": utc_datetime.isoformat(),
        "input_place": place,
        "place": resolved_place,
        "latitude": round(latitude, 7),
        "longitude": round(longitude, 7),
        "utc_offset_hours": offset,
        "utc_offset": f"{offset:+.6f}h",
        "iana_timezone": zone_name,
        "timezone_source": offset_source,
        "gender": gender,
        "time_accuracy": time_accuracy,
        "uncertainty_minutes": uncertainty_minutes,
        "time_range": f"{parsed_range['start_time']},{parsed_range['end_time']}" if parsed_range else None,
        "time_range_detail": parsed_range,
        "ascendant_established": ascendant_established,
        "rectification": rectification,
        "place_candidates": [c.as_dict() for c in candidates],
        "ephemeris_range_note": "Swiss Ephemeris files installed for 1800–2399",
    }

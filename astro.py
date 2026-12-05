#!/usr/bin/env python3
"""Personal Jyotish workspace: immutable natal cache, focused research, and memory."""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unicodedata
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT / "engine" / "compute_chart.py"
WORKSPACE = Path(os.environ.get("JYOTISH_WORKSPACE", ROOT / "workspace")).resolve()
CHARTS = WORKSPACE / "charts"
SCHEMA_VERSION = 2
DYNAMIC_SECTIONS = (
    "dasha", "narayana", "rasi_dasha", "running_dashas", "tajaka",
    "tajaka_deep", "varga_transits", "remedies",
)
DATED_SECTIONS = {*DYNAMIC_SECTIONS, "transits", "fine_dasha", "transit_search",
                  "asta_udaya", "timing_snapshots", "prashna", "progressions"}

sys.path.insert(0, str(ROOT))
from engine.config import (  # noqa: E402
    CALCULATION_VERSION,
    DEFAULT_COMBUSTION_RULE,
    DEFAULT_TITHI_END_METHOD,
    EPHEMERIS_FILES,
    EPHEMERIS_SHA256,
    LEGACY_CALCULATION_VERSIONS,
    PYJHORA_COMMIT,
    PYJHORA_VERSION,
    SWISSEPH_PACKAGE,
)
from tools.birth import resolve_birth  # noqa: E402
from tools import references as reference_search  # noqa: E402
from tools.storage import atomic_text, workspace_lock  # noqa: E402
from tools import (  # noqa: E402
    chart_query,
    planner,
    reading_method,
    schema_check,
    sensitivity as sensitivity_tools,
    source_policy,
)


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def today() -> str:
    return dt.date.today().isoformat()


def load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def atomic_json(path: Path, value: Any) -> None:
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def write_evidence(path: Path, evidence: dict) -> None:
    payload = {key: value for key, value in evidence.items() if key != "__integrity_sha256"}
    atomic_json(path, {**payload, "__integrity_sha256": sha(payload, 64)})


def load_evidence(path: Path, *, allow_legacy: bool = False) -> dict:
    evidence = load_json(path)
    expected = evidence.pop("__integrity_sha256", None)
    if expected is None and allow_legacy:
        return evidence
    if expected != sha(evidence, 64):
        raise ValueError(f"Evidence integrity check failed at {path.name}. Use include for additional evidence or start a new study.")
    return evidence


def write_events(path: Path, events: list[dict[str, Any]]) -> None:
    # Publish the complete journal atomically so an interrupted write leaves no torn row.
    atomic_text(path, "".join(
        json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
        for event in events
    ))


def valid_query_id(query_id: str) -> str:
    if not re.fullmatch(r"Q[0-9]{4,}", query_id):
        raise ValueError(f"Invalid query ID: {query_id!r}")
    return query_id


def sha(value: Any, length: int = 12) -> str:
    if isinstance(value, str):
        raw = value.encode()
    else:
        raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()[:length]


def slug(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    return value[:40]


def valid_chart_id(chart_id: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,79}", chart_id or ""):
        raise ValueError(f"Invalid chart ID: {chart_id!r}")
    return chart_id


def chart_dir(chart_id: str) -> Path:
    return CHARTS / valid_chart_id(chart_id)


def load_profile(chart_id: str) -> dict[str, Any]:
    path = chart_dir(chart_id) / "profile.json"
    if not path.is_file():
        raise FileNotFoundError(f"Unknown chart {chart_id!r}. Run './astro charts' to list cached charts.")
    profile = load_json(path)
    if not isinstance(profile, dict) or profile.get("chart_id") != chart_id:
        raise ValueError("Profile owner does not match its chart directory.")
    return profile


def load_canonical(profile: dict) -> dict:
    chart = load_json(chart_dir(profile["chart_id"]) / "chart.json")
    expected = profile.get("chart_sha256")
    if expected is not None and expected != sha(chart, 64):
        raise ValueError("The cached birth chart changed or is incomplete. Recreate with --force.")
    if expected is None and (profile.get("schema_version") == SCHEMA_VERSION
                             or (chart.get("__meta__") or {}).get("schema_version") == SCHEMA_VERSION):
        raise ValueError("Current chart lacks its required integrity digest. Recreate with --force.")
    meta = chart.get("__meta__") or {}
    for key, wanted in (("chart_id", profile["chart_id"]), ("chart_generation", profile.get("generation"))):
        if key in meta and meta[key] != wanted:
            raise ValueError(f"Canonical chart {key} does not match its profile.")
    schema_check.enforce_schema("chart", chart, allow_legacy=True)
    return chart


def load_access_snapshot(chart_id: str, query_id: str | None, dated: bool, computation_id: str | None = None):
    """One authoritative read boundary for chart-query and extract.

    Missing queries never resolve to the natal chart. A dated context must be
    bound to the signed prepared evidence and the current chart generation.
    Unsigned historical natal charts may be inspected, but are audit-only.
    """
    profile = load_profile(chart_id)
    directory = chart_dir(chart_id)
    if computation_id is not None:
        if query_id or dated:
            raise ValueError("Select either a compute snapshot or a prepared consultation, not both.")
        return load_compute_snapshot(profile, computation_id)
    if dated and not query_id:
        raise ValueError("missing_query: --dated requires --query.")
    if not query_id:
        source = directory / "chart.json"
        doc = load_canonical(profile)
        integrity = "digest_verified" if profile.get("chart_sha256") else "legacy_unsigned"
        kind = "chart"
    else:
        query_id = valid_query_id(query_id)
        query = directory / "queries" / query_id
        if not query.is_dir():
            raise ValueError(f"missing_query: {query_id} for {chart_id}.")
        evidence_path = query / "evidence.json"
        if not evidence_path.is_file():
            raise ValueError(f"not_prepared: {query_id} has no published evidence.")
        evidence = load_evidence(evidence_path)
        scope = evidence.get("__query__") or {}
        if scope.get("id") != query_id or scope.get("chart_id") != chart_id:
            raise ValueError("owner_mismatch: evidence belongs to a different consultation.")
        if "chart_generation" not in scope or scope["chart_generation"] != profile.get("generation"):
            raise ValueError("stale_query: chart generation changed or cannot be established.")
        # Verify the current chart before serving authoritative query data.
        load_canonical(profile)
        if not profile.get("chart_sha256"):
            raise ValueError("unverified_legacy: prepare from a digest-verified canonical chart.")
        if dated:
            source = query / "context.json"
            if not source.is_file():
                raise ValueError(f"missing_context: {query_id} has no dated context.")
            doc = load_evidence(source)
            expected = (scope.get("reading_method") or {}).get("context_sha256")
            if not expected or expected != sha(doc, 64):
                raise ValueError("context_mismatch: dated context is not bound to this prepared evidence.")
            meta = doc.get("__meta__") or {}
            for key, wanted in (("chart_id", chart_id), ("chart_generation", profile.get("generation"))):
                if key in meta and meta[key] != wanted:
                    raise ValueError(f"owner_mismatch: context {key} differs from the profile.")
            kind = "context"
        else:
            source, doc, kind = evidence_path, evidence, "evidence"
        integrity = "digest_verified"
    # A valid content hash proves immutability, not numerical provenance.
    canonical = doc if kind == "chart" else load_canonical(profile)
    def computed_provenance_verified(snapshot):
        meta = snapshot.get("__meta__") or {}
        return (meta.get("runtime_verified") is True and meta.get("core_ephemeris_verified") is True
                and meta.get("diagnostic_only") is not True)
    runtime_verified = computed_provenance_verified(canonical)
    if kind == "context":
        runtime_verified = runtime_verified and computed_provenance_verified(doc)
    elif kind == "evidence":
        runtime_verified = runtime_verified and (scope.get("computation_provenance_verified") is True)
    identity = {"artifact_kind": kind, "chart_id": chart_id, "query_id": query_id,
                "chart_generation": profile.get("generation"), "sha256": sha(doc, 64),
                "integrity_status": integrity, "runtime_verified": runtime_verified,
                "authoritative": integrity == "digest_verified" and runtime_verified,
                "source": str(source.relative_to(directory))}
    return doc, identity


def load_compute_snapshot(profile, computation_id):
    if not re.fullmatch(r"C[0-9a-f]{32}", computation_id):
        raise ValueError("Invalid computation ID.")
    directory = chart_dir(profile["chart_id"])
    source = directory / "computations" / (computation_id + ".json")
    if not source.is_file():
        raise ValueError("missing_computation: requested snapshot does not exist.")
    canonical = load_canonical(profile)
    doc = load_evidence(source)
    binding = doc.get("__compute_snapshot__") or {}
    if binding.get("id") != computation_id or binding.get("chart_id") != profile["chart_id"]:
        raise ValueError("owner_mismatch: compute snapshot owner differs.")
    if (binding.get("chart_generation") != profile.get("generation")
            or binding.get("canonical_sha256") != sha(canonical, 64)):
        raise ValueError("stale_computation: chart generation or canonical digest changed.")
    meta = doc.get("__meta__") or {}
    if meta.get("chart_id") != profile["chart_id"] or meta.get("chart_generation") != profile.get("generation"):
        raise ValueError("owner_mismatch: compute metadata differs.")
    verified = (meta.get("runtime_verified") is True and meta.get("core_ephemeris_verified") is True
                and meta.get("diagnostic_only") is not True)
    if not verified:
        raise ValueError("unverified_computation: source did not pass runtime and core provenance checks.")
    return doc, {"artifact_kind": "computation", "chart_id": profile["chart_id"],
                 "computation_id": computation_id, "query_id": None,
                 "chart_generation": profile.get("generation"), "sha256": sha(doc, 64),
                 "integrity_status": "digest_verified", "runtime_verified": True,
                 "authoritative": True, "source": str(source.relative_to(directory))}


def active_chart_id() -> str | None:
    path = WORKSPACE / "active_chart"
    if not path.is_file():
        return None
    value = path.read_text(encoding="utf-8").strip()
    return value if value and (chart_dir(value) / "profile.json").is_file() else None


def require_chart(value: str | None) -> str:
    chart_id = value or active_chart_id()
    if not chart_id:
        raise ValueError("No active chart. Create one or pass --chart CHART_ID.")
    load_profile(chart_id)
    return chart_id


def topic_catalog() -> dict[str, Any]:
    return load_json(ROOT / "instructions" / "topics.json")


def classify_topic(question: str, override: str | None = None, *, reference_date: str | None = None) -> str:
    plan = planner.build_question_plan(
        question,
        reference_date=supported_date(reference_date or today()),
        catalog=topic_catalog(),
        override_topic=override,
    )
    return plan["primary_topic"]


def classify_topics(question: str, override: str | None = None, *, reference_date: str | None = None) -> list[str]:
    plan = planner.build_question_plan(
        question,
        reference_date=supported_date(reference_date or today()),
        catalog=topic_catalog(),
        override_topic=override,
    )
    return list(plan["topics"])


def has_timing_request(
    question: str,
    start: str | None = None,
    end: str | None = None,
    *,
    reference_date: str | None = None,
) -> bool:
    if start or end:
        return True
    res = planner.resolve_temporal_expression(
        question,
        reference_date=supported_date(reference_date or today()),
        explicit_start=start,
        explicit_end=end,
    )
    return bool(res["timing"])


def run_engine(arguments: list[str]) -> None:
    command = [sys.executable, str(ENGINE), *arguments]
    try:
        result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, timeout=600)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("PyJHora exceeded the 10-minute computation limit.") from exc
    if result.returncode:
        details = (result.stderr + "\n" + result.stdout).strip()
        raise RuntimeError(f"Chart computation failed (exit {result.returncode}):\n{details[-6000:]}")


def engine_birth_args(profile: dict[str, Any]) -> list[str]:
    birth = profile["birth"]
    settings = profile["settings"]
    args = [
        "--name", birth["name"], "--date", birth["date"], "--time", birth["time"],
        "--lat", str(birth["latitude"]), "--lon", str(birth["longitude"]),
        "--tz", str(birth["utc_offset_hours"]),
        "--ayanamsa", settings["ayanamsa"], "--gender", birth.get("gender", "unspecified"),
    ]
    if birth.get("iana_timezone"):
        args.extend(["--iana-timezone", str(birth["iana_timezone"])])
    if settings.get("nodes", "True").lower() == "mean":
        args.append("--mean-nodes")
    return args




def clean_chart_metadata(raw: dict[str, Any], profile: dict[str, Any], reference_date: str) -> dict[str, Any]:
    """Retain full live computation provenance, conventions, digests, and patch ledger."""
    old = raw.get("__meta__", {})
    if old.get("runtime_verified") is not True or old.get("core_ephemeris_verified") is not True:
        raise ValueError("Unverified runtime or natal ephemeris cannot be published as a canonical chart or context.")
    birth = profile["birth"]
    patches = old.get("compatibility_patches")
    if not isinstance(patches, dict):
        patches = {
            "engine_mode": "unknown",
            "upstream_revision": old.get("source_revision") or PYJHORA_COMMIT,
            "installed_count": len(patches) if isinstance(patches, list) else 0,
            "failed_count": 0,
            "inapplicable_count": 0,
            "degraded_sections": [],
            "installed": patches if isinstance(patches, list) else [],
            "failed": [],
            "inapplicable": [],
        }
    raw["__meta__"] = {
        "schema_version": SCHEMA_VERSION,
        "chart_id": profile["chart_id"],
        "chart_generation": profile.get("generation"),
        "engine": "PyJHora",
        "engine_version": old.get("version", "unknown"),
        "runtime_version": old.get("runtime_version"),
        "distribution_version": old.get("distribution_version"),
        "swiss_ephemeris_version": old.get("swiss_ephemeris_version"),
        "calculation_version": CALCULATION_VERSION,
        "pyjhora_commit": PYJHORA_COMMIT,
        "pyjhora_commit_installed": old.get("source_revision"),
        "runtime_verified": old.get("runtime_verified") is True,
        "core_ephemeris_verified": old.get("core_ephemeris_verified") is True,
        "runtime_failures": old.get("runtime_failures", []),
        "installation_attestation": old.get("installation_attestation"),
        "diagnostic_only": old.get("runtime_verified") is not True,
        "pyjhora_commit_verified": bool(old.get("source_revision_matches_pin", old.get("pyjhora_commit_verified", False))),
        "method": "Drik sidereal",
        "ayanamsa": profile["settings"]["ayanamsa"],
        "nodes": profile["settings"]["nodes"],
        "houses": "whole-sign from Ascendant",
        "combustion_rule": old.get("combustion_rule") or DEFAULT_COMBUSTION_RULE,
        "tithi_end_method": old.get("tithi_end_method") or DEFAULT_TITHI_END_METHOD,
        "query_profile": old.get("query_profile"),
        "birth": {
            "name": birth["name"], "date": birth["date"], "time": birth["time"],
            "lat": birth["latitude"], "lon": birth["longitude"], "tz": birth["utc_offset_hours"],
            "place": birth["place"], "iana_timezone": birth.get("iana_timezone"),
            "utc_datetime": birth["utc_datetime"],
        },
        "place_resolved": {
            "name": birth["place"], "lat": birth["latitude"], "lon": birth["longitude"],
            "tz": birth["utc_offset_hours"], "source": birth["timezone_source"],
        },
        "native_gender": birth.get("gender", "unspecified"),
        "birth_time_accuracy": birth.get("time_accuracy", "stated"),
        "birth_uncertainty_minutes": birth.get("uncertainty_minutes"),
        "birth_time_range": birth.get("time_range"),
        "now_reference_date": reference_date,
        "dasha_year_duration": old.get("dasha_year_duration"),
        "effective_swiss_flags": old.get("effective_swiss_flags"),
        "ephemeris_digests": old.get("ephemeris_digests"),
        "compatibility_patches": patches,
        "serialization_masked_count": old.get("serialization_masked_count", 0),
        "sections_computed": sorted(k for k in raw if not k.startswith("__")),
    }
    raw.pop("__available__", None)
    raw["__legend__"] = {
        "sign_index": "0=Aries through 11=Pisces.",
        "planet_list": "core.planets is zero-based: Sun[0], Moon[1], Mars[2], Mercury[3], Jupiter[4], Venus[5], Saturn[6], Rahu[7], Ketu[8].",
        "house_list": "core.houses is zero-based: house 1 is [0], house 7 is [6], house 10 is [9]. Prefer summary.json houses.Hn to avoid indexing mistakes.",
        "house_numbers": "Whole-sign houses counted from the Ascendant sign.",
        "dignity": "The dignity field covers exaltation/debilitation/own-sign only; it is not a complete strength judgement.",
        "verdicts": "present=true/false means evaluated present/absent; null means unknown or unavailable. Missing names were not evaluated.",
        "errors": "Every __error__ and __errors__ entry is unavailable data; never replace it with a guess.",
        "prediction_texts": "prediction.bundled_texts are library prose, not computed facts and not a substitute for the supplied classical references.",
        "progressions": "Secondary progressions are Western-origin and are excluded from default readings.",
        "aayu": "Longevity tables are never to be used for death predictions.",
    }
    raw["__notes__"] = {
        "source_of_truth": "Natal statements use chart.json. Current periods and transits use the query's context.json with the same reference date.",
        "unavailable_values": "Skip unavailable values and disclose their effect on the answer.",
    }
    return raw


def section_errors(chart: dict[str, Any], section: str) -> int:
    return sum(1 for row in chart.get("__errors__", []) if row.get("section") == section)


def build_chart_index(chart: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    sections = []
    for key, value in chart.items():
        if key.startswith("__"):
            continue
        row = {
            "section": key,
            "bytes": len(json.dumps(value, ensure_ascii=False)),
            "kind": "object" if isinstance(value, dict) else "array" if isinstance(value, list) else "value",
            "keys": list(value)[:80] if isinstance(value, dict) else [],
            "rows": len(value) if isinstance(value, list) else None,
            "errors": section_errors(chart, key),
        }
        sections.append(row)
    sections.sort(key=lambda row: row["section"])
    return {
        "schema_version": SCHEMA_VERSION,
        "chart_id": profile["chart_id"],
        "total_section_bytes": sum(row["bytes"] for row in sections),
        "sections": sections,
        "usage": "Read summary.json first; use './astro extract --chart ID PATH' for exact subtrees.",
    }


def current_transit_rows(context: dict[str, Any]) -> list[dict[str, Any]]:
    rows = context.get("transits", {}).get("transits", [])
    return rows if isinstance(rows, list) else []


def build_summary(chart: dict[str, Any], profile: dict[str, Any], context: dict[str, Any] | None = None) -> dict[str, Any]:
    core = chart.get("core", {})
    planets = {row["name"]: row for row in core.get("planets", []) if isinstance(row, dict) and row.get("name")}
    houses = {f"H{row['house']}": row for row in core.get("houses", []) if isinstance(row, dict) and row.get("house")}
    panchanga = chart.get("panchanga", {})
    panchanga_keys = [
        "tithi", "yoga", "karana", "weekday", "moon_nakshatra", "vara_lord",
        "janma_hora_lord", "ayana", "sunrise", "sunset", "is_night_birth",
    ]
    verdicts = chart.get("verdicts", {})
    doshas = chart.get("doshas", {})
    summary = {
        "schema_version": SCHEMA_VERSION,
        "chart_id": profile["chart_id"],
        "birth": profile["birth"],
        "settings": profile["settings"],
        "lagna": core.get("lagna"),
        "planets": planets,
        "houses": houses,
        "panchanga": {key: panchanga[key] for key in panchanga_keys if key in panchanga},
        "chara_karakas": chart.get("karakas", {}).get("chara_karaka_roles"),
        "functional_factors": chart.get("house_vars", {}),
        "present_combinations": verdicts.get("present", []),
        "absent_combinations": verdicts.get("absent", []),
        "unknown_combinations": verdicts.get("unknown", []),
        "combination_details": {
            key: value for key, value in verdicts.get("by_name", {}).items()
            if isinstance(value, dict) and value.get("present") is True
        },
        "dosha_status": {
            key: value for key, value in doshas.items()
            if key in ("manglik", "manglik_multi_reference", "kala_sarpa", "pitru_dosha", "shrapit", "kalathra", "ganda_moola")
        },
        "source_paths": {
            "lagna": "core.lagna", "planets": "core.planets[0..8]", "houses": "core.houses[0..11]",
            "birth_star": "panchanga.moon_nakshatra", "periods": "dasha.vimsottari_timeline",
            "current_period": "dasha.running_vimsottari", "transits": "transits.transits",
            "combinations": "verdicts.by_name", "errors": "__errors__",
        },
        "computation_errors": chart.get("__errors__", []),
    }
    if context:
        summary["reference_date"] = context.get("__meta__", {}).get("now_reference_date")
        summary["running_periods"] = context.get("dasha", {}).get("running_vimsottari")
        summary["transits"] = current_transit_rows(context)
    return summary


def summary_markdown(summary: dict[str, Any]) -> str:
    birth = summary["birth"]
    acc_line = f"- Time accuracy: {birth.get('time_accuracy', 'stated')}"
    if birth.get("time_range"):
        acc_line += f" (range {birth['time_range']})"
    elif birth.get("uncertainty_minutes") is not None:
        acc_line += f" (±{birth['uncertainty_minutes']:g} min)"
    if isinstance(birth.get("rectification"), dict):
        acc_line += " [verified record]" if birth["rectification"].get("verified") else " [unverified label]"
    asc_ok = birth.get("ascendant_established", True) is not False
    lines = [
        f"# Computed chart summary — {birth['name']}", "",
        f"- Birth: {birth['local_datetime']} at {birth['place']}"
        + (" (interval reference midpoint; exact birth time unknown)" if not asc_ok else ""),
        f"- Coordinates: {birth['latitude']}, {birth['longitude']}",
        f"- UTC offset at birth: {birth['utc_offset_hours']} hours ({birth['timezone_source']})",
        f"- UTC instant: {birth['utc_datetime']}",
        acc_line,
        f"- Ascendant established: {'yes' if asc_ok else 'NO — restrict reading to interval-invariant factors'}",
        f"- Settings: {summary['settings']['ayanamsa']}, {summary['settings']['nodes']} nodes, whole-sign houses",
        "", "This is computed data, not an interpretation. Use the query evidence pack for current periods.", "",
        "## Ascendant and planets", "", "| Point | Sign | Degree | House | Birth star | State | Source |",
        "|---|---|---:|---:|---|---|---|",
    ]
    lagna = summary.get("lagna") or {}
    if asc_ok:
        lines.append(
            f"| Ascendant | {lagna.get('sign')} | {lagna.get('degree', round((lagna.get('longitude') or 0) % 30, 4))} | 1 | "
            f"{lagna.get('nakshatra')} pada {lagna.get('nakshatra_pada')} | — | core.lagna |"
        )
    else:
        lines.append("| Ascendant | not established | — | — | — | unknown/wide birth-time interval | birth_sensitivity.invariants |")
    order = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]
    for name in order:
        row = summary.get("planets", {}).get(name)
        if not row:
            continue
        states = []
        if row.get("is_retrograde"):
            states.append("retrograde")
        if row.get("is_combust"):
            states.append("combust")
        elif row.get("combustion_library_mismatch"):
            states.append("uncombust per BPHS orb (library flag differs)")
        if row.get("dignity") not in (None, "In_other_sign"):
            states.append(str(row.get("dignity")).replace("_", " "))
        h_cell = row.get("house") if asc_ok else "—"
        lines.append(
            f"| {name} | {row.get('sign')} | {row.get('degree')} | {h_cell} | "
            f"{row.get('nakshatra')} pada {row.get('nakshatra_pada')} | {', '.join(states) or '—'} | core.planets[{order.index(name)}] |"
        )
    lines += ["", "## Houses", "", "| House | Sign | Ruler | Occupants | Source |", "|---:|---|---|---|---|"]
    for number in range(1, 13):
        row = summary.get("houses", {}).get(f"H{number}")
        if row:
            lines.append(
                f"| {number} | {row.get('sign')} | {row.get('sign_lord')} | "
                f"{', '.join(row.get('planets_in_house', [])) or '—'} | core.houses[{number - 1}] |"
            )
    present = summary.get("present_combinations", [])
    if present:
        lines += ["", "## Evaluated combinations marked present", ""]
        lines.extend(f"- {name}" for name in present)
    if summary.get("running_periods"):
        lines += ["", f"## Running planetary period at {summary.get('reference_date')}", "", "```json",
                  json.dumps(summary["running_periods"], ensure_ascii=False, indent=2), "```"]
    if summary.get("computation_errors"):
        lines += ["", "## Unavailable computed values", "", "```json",
                  json.dumps(summary["computation_errors"], ensure_ascii=False, indent=2), "```"]
    return "\n".join(lines) + "\n"


def initial_memory(profile: dict[str, Any]) -> str:
    birth = profile["birth"]
    return f"""# Consultation memory — {birth['name']}

Read this file before every message concerning this chart. The append-only `memory/events.jsonl` and the `queries/` folders contain the complete records; this file is the curated, efficient entry point.

## Identity and source files
- Chart ID: `{profile['chart_id']}`
- Birth data: {birth['local_datetime']}, {birth['place']}
- Resolved coordinates: {birth['latitude']}, {birth['longitude']}; UTC offset {birth['utc_offset_hours']} at birth
- Birth-time accuracy: {birth.get('time_accuracy', 'stated')}
- Canonical computed chart: `chart.json`; quick facts: `summary.json` and `summary.md`
- Cumulative user reading: `reading.md`

## User preferences and confirmed personal facts
- No preferences or personal events have been confirmed yet.
- Never convert a previous astrological interpretation into a confirmed biographical fact.

## Durable astrological synthesis
- The initial deep reading has not yet been recorded.
- Preserve confidence levels, counter-evidence and birth-time sensitivity when consolidating findings.

## Corrections
- None.

## Open questions and pending follow-ups
- Complete the initial reference-driven reading and log it.

## Recent consultations
- None yet. Full history: `memory/events.jsonl`.

<!-- LAST_EVENT_START -->
No consultation has been logged.
<!-- LAST_EVENT_END -->
"""


def initial_reading(profile: dict[str, Any]) -> str:
    return f"""# Personal Vedic astrology reading — {profile['birth']['name']}

## Consultation history
"""


def birth_input(args: argparse.Namespace) -> dict[str, Any]:
    rect_record = None
    if getattr(args, "rectification_record", None):
        rect_record = load_json(Path(args.rectification_record).expanduser())
    return resolve_birth(
        name=args.name, date=args.date, time=args.time, place=args.place,
        latitude=args.lat, longitude=args.lon, utc_offset=args.tz,
        timezone=args.timezone, gender=args.gender, time_accuracy=args.time_accuracy,
        uncertainty_minutes=getattr(args, "uncertainty_minutes", None),
        time_range=getattr(args, "time_range", None),
        rectification_record=rect_record,
        accept_place=args.accept_place, fold=args.fold,
    )


def preview_birth(args: argparse.Namespace) -> int:
    print(json.dumps(birth_input(args), ensure_ascii=False, indent=2))
    return 0


def create_chart(args: argparse.Namespace) -> int:
    settings = {
        "ayanamsa": args.ayanamsa.upper(),
        "nodes": "Mean" if args.mean_nodes else "True",
        "houses": "whole-sign",
        "engine": "PyJHora",
        "pyjhora_commit": PYJHORA_COMMIT,
    }
    birth = birth_input(args)
    identity = {
        "utc_datetime": birth["utc_datetime"], "latitude": birth["latitude"],
        "longitude": birth["longitude"], "settings": settings, "gender": birth["gender"],
        "utc_offset_hours": birth["utc_offset_hours"], "schema_version": SCHEMA_VERSION,
    }
    chart_id = f"{slug(birth['name']) or 'native'}-{sha(identity, 9)}"
    supersedes_chart_id = None
    if getattr(args, "supersedes_chart", None):
        supersedes_chart_id = require_chart(args.supersedes_chart)
        if supersedes_chart_id == chart_id:
            raise ValueError("--supersedes-chart must reference an earlier distinct chart record; use --force for an in-place refresh.")
    profile = {
        "schema_version": SCHEMA_VERSION, "chart_id": chart_id,
        "calculation_version": CALCULATION_VERSION,
        "supersedes_chart_id": supersedes_chart_id,
        "created_at": utc_now(), "birth": birth, "settings": settings,
        "identity_fingerprint": sha(identity, 64),
        "generation": os.urandom(12).hex(),
        "initial_reference_date": supported_date(args.now or today()),
        "files": {"chart": "chart.json", "summary": "summary.json", "reading": "reading.md", "memory": "MEMORY.md"},
    }
    destination = chart_dir(chart_id)
    backup = destination.with_name("." + destination.name + ".backup")
    previous_profile: dict[str, Any] | None = None
    if destination.exists():
        previous = load_profile(chart_id)
        if previous.get("identity_fingerprint") != profile["identity_fingerprint"]:
            raise ValueError("The chart ID collides with an existing profile. Use a different name.")
        if not args.force and previous.get("calculation_version") == CALCULATION_VERSION:
            prev_birth = previous["birth"]
            if (prev_birth.get("time_accuracy") != birth.get("time_accuracy")
                    or prev_birth.get("uncertainty_minutes") != birth.get("uncertainty_minutes")
                    or prev_birth.get("time_range") != birth.get("time_range")
                    or prev_birth.get("rectification") != birth.get("rectification")):
                raise ValueError("Birth-time reliability or range differs from the cached profile. Confirm the change and use --force to update it.")
            for name in ("chart.json", "chart_index.json", "summary.json", "MEMORY.md"):
                if not (destination / name).is_file():
                    raise ValueError(f"Cached chart is missing {name}. Recreate with --force.")
            cached_meta = load_canonical(previous).get("__meta__") or {}
            if cached_meta.get("runtime_verified") is not True or cached_meta.get("core_ephemeris_verified") is not True:
                raise ValueError("Cached chart has unverified computational provenance. Recreate with --force.")
            atomic_text(WORKSPACE / "active_chart", chart_id + "\n")
            update_global_memory()
            print(f"Using cached chart {chart_id}; no natal recomputation was needed.")
            return 0
        previous_profile = previous
        profile["created_at"] = previous.get("created_at", profile["created_at"])
        profile["last_recomputed_at"] = utc_now()
        if not supersedes_chart_id and previous.get("supersedes_chart_id"):
            profile["supersedes_chart_id"] = previous["supersedes_chart_id"]
        prior_revs = list(previous.get("previous_revisions") or [])
        prior_revs.append({
            "calculation_version": previous.get("calculation_version"),
            "schema_version": previous.get("schema_version"),
            "generation": previous.get("generation"),
            "chart_sha256": previous.get("chart_sha256"),
            "time_accuracy": (previous.get("birth") or {}).get("time_accuracy"),
            "uncertainty_minutes": (previous.get("birth") or {}).get("uncertainty_minutes"),
            "time_range": (previous.get("birth") or {}).get("time_range"),
            "superseded_at": profile["last_recomputed_at"],
        })
        profile["previous_revisions"] = prior_revs
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".chart-build-", dir=CHARTS))
    try:
        reference_date = profile["initial_reference_date"]
        anchor = dt.date.fromisoformat(reference_date)
        start = max(dt.date(1800, 1, 1), anchor - dt.timedelta(days=365)).isoformat()
        end = min(dt.date(2399, 12, 31), anchor + dt.timedelta(days=730)).isoformat()
        raw_path = temporary / "chart.raw.json"
        engine_args = engine_birth_args(profile) + [
            "--full", "--now", reference_date, "--transit", reference_date,
            "--fine-dasha", f"{start},{end}", "--max-depth", "4",
            "--out", str(raw_path),
        ]
        run_engine(engine_args)
        raw = load_json(raw_path)
        core = raw.get("core")
        if (not isinstance(core, dict) or core.get("__error__")
                or len(core.get("planets", [])) != 9 or len(core.get("houses", [])) != 12
                or not core.get("lagna")
                or any(row.get("section") == "core" for row in raw.get("__errors__", []))):
            raise RuntimeError(f"Core chart computation failed: {raw.get('core')}")
        clean_chart_metadata(raw, profile, reference_date)
        schema_check.enforce_schema("chart", raw, allow_legacy=False)
        profile["chart_sha256"] = sha(raw, 64)
        atomic_json(temporary / "chart.json", raw)
        raw_path.unlink(missing_ok=True)
        profile["engine"] = {
            "name": "PyJHora", "version": raw["__meta__"]["engine_version"],
            "commit": raw["__meta__"]["pyjhora_commit_installed"], "computed_at": utc_now(),
        }
        profile["section_count"] = sum(not key.startswith("__") for key in raw)
        profile["computation_error_count"] = len(raw.get("__errors__", []))
        atomic_json(temporary / "profile.json", profile)
        atomic_json(temporary / "chart_index.json", build_chart_index(raw, profile))
        summary = build_summary(raw, profile, raw)
        atomic_json(temporary / "summary.json", summary)
        atomic_text(temporary / "summary.md", summary_markdown(summary))
        atomic_text(temporary / "MEMORY.md", initial_memory(profile))
        atomic_text(temporary / "reading.md", initial_reading(profile))
        atomic_json(temporary / "state.json", {"queries_completed": 0, "last_event": None})
        (temporary / "queries").mkdir()
        (temporary / "contexts").mkdir()
        (temporary / "memory").mkdir()
        if destination.exists():
            for name in ("queries", "memory"):
                source = destination / name
                target = temporary / name
                if source.exists():
                    shutil.rmtree(target, ignore_errors=True)
                    shutil.copytree(source, target)
            for name in ("reading.md", "MEMORY.md", "state.json"):
                source = destination / name
                if source.is_file():
                    shutil.copy2(source, temporary / name)
        if destination.exists():
            os.replace(destination, backup)
        os.replace(temporary, destination)
        if backup.exists():
            shutil.rmtree(backup)
        if previous_profile is not None:
            prev_calc = previous_profile.get("calculation_version")
            prev_acc = (previous_profile.get("birth") or {}).get("time_accuracy")
            new_acc = birth.get("time_accuracy")
            rev_note = (
                f"Chart record refreshed in place (calc v{prev_calc} -> v{CALCULATION_VERSION}; "
                f"time_accuracy {prev_acc} -> {new_acc}); earlier readings remain preserved with their original versions."
            )
            record_provenance_event(profile, rev_note, provenance={
                "action": "chart_refresh",
                "previous_calculation_version": prev_calc,
                "new_calculation_version": CALCULATION_VERSION,
                "previous_generation": previous_profile.get("generation"),
                "new_generation": profile["generation"],
            })
        if supersedes_chart_id:
            old_profile = load_profile(supersedes_chart_id)
            old_profile["superseded_by_chart_id"] = chart_id
            old_profile["superseded_at"] = utc_now()
            atomic_json(chart_dir(supersedes_chart_id) / "profile.json", old_profile)
            record_provenance_event(
                old_profile,
                f"Birth record superseded by corrected chart {chart_id} ({birth['local_datetime']}, {birth['place']}); "
                f"all earlier readings remain preserved under calc v{old_profile.get('calculation_version')}.",
                supersedes_chart_id=supersedes_chart_id,
                provenance={
                    "action": "birth_record_superseded",
                    "superseded_by_chart_id": chart_id,
                    "preserved_calculation_version": old_profile.get("calculation_version"),
                },
            )
            record_provenance_event(
                profile,
                f"Supersedes earlier birth record {supersedes_chart_id}; prior consultations remain archived on {supersedes_chart_id} with their original method and calculation versions.",
                supersedes_chart_id=supersedes_chart_id,
                provenance={
                    "action": "supersedes_birth_record",
                    "supersedes_chart_id": supersedes_chart_id,
                    "calculation_version": CALCULATION_VERSION,
                    "source_policy": source_policy.VERSION,
                },
            )
        atomic_text(WORKSPACE / "active_chart", chart_id + "\n")
        update_global_memory()
        print(f"Chart ID: {chart_id}")
        print(f"Cached at: {destination}")
        print(f"Computed sections: {profile['section_count']}; disclosed section errors: {profile['computation_error_count']}")
        print("Next: run './astro study --question \"...\"' to study the relevant classical rules.")
        return 0
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        if backup.exists() and not destination.exists():
            os.replace(backup, destination)
        raise


def merge_verdict_ledgers(natal: dict[str, Any], dynamic: dict[str, Any]) -> dict[str, Any]:
    """Preserve natal evaluations and add, rather than replace with, dynamic verdicts."""
    natal_rows = natal.get("by_name", {}) if isinstance(natal, dict) else {}
    dynamic_rows = dynamic.get("by_name", {}) if isinstance(dynamic, dict) else {}
    by_name = {**dynamic_rows, **natal_rows}
    present = sorted(name for name, row in by_name.items() if isinstance(row, dict) and row.get("present") is True)
    absent = sorted(name for name, row in by_name.items() if isinstance(row, dict) and row.get("present") is False)
    unknown = sorted(name for name, row in by_name.items() if isinstance(row, dict) and row.get("present") is None)
    merged = {**dynamic, **natal, "by_name": by_name, "present": present, "absent": absent, "unknown": unknown}
    merged["counts"] = {"present": len(present), "absent": len(absent), "unknown": len(unknown), "total": len(by_name)}
    return merged


def merged_context(chart: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    merged = {key: value for key, value in chart.items() if key not in DATED_SECTIONS}
    for key, value in context.items():
        if key == "__meta__":
            merged["__meta__"] = {**chart.get("__meta__", {}), **value}
        elif key == "verdicts":
            merged[key] = merge_verdict_ledgers(chart.get("verdicts", {}), value)
        else:
            merged[key] = value
    return merged


def supported_date(value: str) -> str:
    parsed = dt.date.fromisoformat(value)
    if parsed.isoformat() != value or not 1800 <= parsed.year <= 2399:
        raise ValueError("Use YYYY-MM-DD within the supported 1800–2399 ephemeris range.")
    return value


def requested_window(args: argparse.Namespace, timing: bool) -> tuple[str, str, str]:
    """Resolve explicit CLI dates first, then user-local relative & calendar expressions, excluding past background years."""
    reference_date = supported_date(getattr(args, "date", None) or today())
    start = getattr(args, "start", None)
    end = getattr(args, "end", None)
    if timing and not start and not end:
        resolved = planner.resolve_temporal_expression(
            getattr(args, "question", "") or "",
            reference_date=reference_date,
        )
        start, end = resolved["start"], resolved["end"]
    start = start or reference_date
    end = end or min(dt.date(2399, 12, 31), dt.date.fromisoformat(start) + dt.timedelta(days=730)).isoformat()
    supported_date(start)
    supported_date(end)
    if dt.date.fromisoformat(end) < dt.date.fromisoformat(start):
        raise ValueError("--end must not be earlier than --start")
    if (dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days >= 3660:
        raise ValueError("Use a timing window of at most 10 years per consultation.")
    return reference_date, start, end


def birth_sensitivity(
    profile: dict[str, Any],
    reference_date: str,
    margin: int | None,
    start: str | None = None,
    end: str | None = None,
    specs: tuple[str, ...] | list[str] = (),
    *,
    birth_time_range: str | None = None,
    include_narayana: bool = False,
    base_doc: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Recompute chart & period facts across interior and endpoint samples of the birth interval."""
    birth = profile["birth"]
    plan = sensitivity_tools.build_sampling_plan(
        birth, override_margin=margin, override_range=birth_time_range,
    )
    instant = dt.datetime.fromisoformat(birth["local_datetime"])
    sample_sections = ["core", "planet_flags", "vargas", "vargas_all", "strengths"]
    if start and end:
        sample_sections.append("dasha")
        if include_narayana and plan["ascendant_established"]:
            sample_sections.append("narayana")
    elif not plan["ascendant_established"]:
        sample_sections.append("dasha")

    cases = []
    with tempfile.TemporaryDirectory(prefix="jyotish-sensitivity-") as folder:
        output = Path(folder) / "case.json"
        for offset in plan["sample_offsets_minutes"]:
            shifted = instant + dt.timedelta(minutes=float(offset))
            norm_off: int | float = int(offset) if float(offset).is_integer() else round(float(offset), 2)
            case: dict[str, Any] = {"offset_minutes": norm_off, "status": "unavailable"}
            cases.append(case)
            try:
                supported_date(shifted.date().isoformat())
                shifted_profile = {**profile, "birth": {**birth, "date": shifted.date().isoformat(),
                                                       "time": shifted.time().isoformat(timespec="seconds")}}
                args = engine_birth_args(shifted_profile) + [
                    "--sections", ",".join(sample_sections), "--now", reference_date,
                    "--out", str(output),
                ]
                if start and end:
                    args += ["--fine-dasha", f"{start},{end}", "--max-depth", "4",
                             "--transit-search-from", start, "--transit-search-to", end]
                    for spec in specs:
                        args += ["--transit-search", spec]
                run_engine(args)
                raw = load_json(output)
                for section in (*sample_sections, "fine_dasha", "transit_search"):
                    if section in raw:
                        case[section] = raw[section]
                if case.get("core", {}).get("lagna"):
                    case["status"] = "ok"
                case["errors"] = raw.get("__errors__", [])
            except (ValueError, OSError, RuntimeError) as exc:
                case["error"] = str(exc)

    summary = sensitivity_tools.summarize_interval_invariance(base_doc or {}, cases, plan)
    return {
        "margin_minutes": int(plan["margin_minutes"]),
        "mode": plan["mode"],
        "time_accuracy": plan["time_accuracy"],
        "ascendant_established": plan["ascendant_established"],
        "rectification_verified": plan.get("rectification_verified"),
        "low_offset_minutes": plan["low_offset_minutes"],
        "high_offset_minutes": plan["high_offset_minutes"],
        "time_range": plan["time_range"],
        "sample_offsets_minutes": plan["sample_offsets_minutes"],
        "invariants": summary["invariants"],
        "changed_paths": summary["changed_paths"],
        "disclosure_policy": "Disclose birth-time sensitivity only when a changed path materially affects a conclusion.",
        "cases": cases,
    }


def context_for_query(profile: dict[str, Any], args: argparse.Namespace, topic: str, timing: bool) -> tuple[dict[str, Any], Path, bool]:
    reference_date, start, end = requested_window(args, timing)
    specs = getattr(args, "transit_specs", []) if timing else []
    margin = getattr(args, "birth_margin_minutes", None)
    birth_time_range = getattr(args, "birth_time_range", None)
    include_narayana = bool(getattr(args, "include_narayana_sensitivity", False))
    catalog = topic_catalog()
    active_topics = list(getattr(args, "topics", None) or [topic])
    requested_paths: list[str] = []
    for t in active_topics:
        for p in catalog.get(t, {}).get("paths", ()):
            if p not in requested_paths:
                requested_paths.append(p)
    for extra_p in getattr(args, "method_requested_paths", None) or ():
        if isinstance(extra_p, str) and extra_p and extra_p not in requested_paths:
            requested_paths.append(extra_p)
    if timing:
        for p in catalog["timing"]["paths"]:
            if p not in requested_paths:
                requested_paths.append(p)
    requested_sections = {path.split(".", 1)[0] for path in requested_paths} | {"dasha", "narayana"}
    sections = [section for section in DYNAMIC_SECTIONS if section in requested_sections]
    cache_identity = {
        "sections": sections, "source_policy": source_policy.VERSION,
        "calculation_version": CALCULATION_VERSION,
        "chart": profile["identity_fingerprint"], "date": reference_date,
        "start": start if timing else None, "end": end if timing else None, "specs": specs,
        "birth_margin_minutes": margin, "birth_time_range": birth_time_range,
        "birth_uncertainty": profile["birth"].get("uncertainty_minutes"),
        "profile_time_range": profile["birth"].get("time_range"),
        "time_accuracy": profile["birth"].get("time_accuracy"),
        "include_narayana": include_narayana,
        "generation": profile.get("generation", profile["created_at"]),
    }
    cache_name = f"{reference_date}-{sha(cache_identity, 12)}.json"
    cache_path = chart_dir(profile["chart_id"]) / "contexts" / cache_name
    if cache_path.is_file() and not args.recompute_context:
        try:
            context = load_evidence(cache_path)
        except (ValueError, OSError):
            context = {}
        if context.get("__meta__", {}).get("schema_version") == SCHEMA_VERSION:
            return context, cache_path, True
    engine_args = engine_birth_args(profile) + [
        "--sections", ",".join(sections), "--now", reference_date,
        "--transit", reference_date,
    ]
    if not timing:
        engine_args.append("--transit-no-events")
    if timing:
        engine_args += ["--fine-dasha", f"{start},{end}", "--max-depth", "4"]
        for spec in specs:
            engine_args += ["--transit-search", spec]
        engine_args += ["--transit-search-from", start, "--transit-search-to", end]
    if not timing and not args.recompute_context and reference_date == profile["initial_reference_date"]:
        chart = load_canonical(profile)
        scope = {*sections, "transits"}
        context = {key: value for key, value in chart.items() if key in scope}
        context["__meta__"] = {**chart["__meta__"], "sections_computed": sorted(context)}
        context["__errors__"] = [row for row in chart.get("__errors__", []) if row["section"] in scope]
        context["__status__"] = {key: value for key, value in chart.get("__status__", {}).items() if key in scope}
    else:
        with tempfile.TemporaryDirectory(prefix="jyotish-context-") as folder:
            output = Path(folder) / "context.json"
            run_engine(engine_args + ["--out", str(output)])
            context = load_json(output)
        clean_chart_metadata(context, profile, reference_date)
    context["__meta__"]["timing_window"] = {"start": start, "end": end} if timing else None
    context["__meta__"]["transit_search_specs"] = specs
    base_chart = load_canonical(profile)
    base_merged = merged_context(base_chart, context)
    context["birth_sensitivity"] = birth_sensitivity(
        profile, reference_date, margin, start if timing else None, end if timing else None, specs,
        birth_time_range=birth_time_range, include_narayana=include_narayana, base_doc=base_merged,
    )
    schema_check.enforce_schema("context", context, allow_legacy=False)
    write_evidence(cache_path, context)
    return context, cache_path, False


def resolve_path(document: Any, path: str) -> tuple[bool, Any]:
    node = document
    for token in path.split("."):
        match = re.fullmatch(r"([^[]+)((?:\[\d+\])*)", token)
        if not match:
            return False, None
        key = match.group(1)
        if not isinstance(node, dict) or key not in node:
            return False, None
        node = node[key]
        for index in re.findall(r"\[(\d+)\]", match.group(2) or ""):
            i = int(index)
            if not isinstance(node, list) or i >= len(node):
                return False, None
            node = node[i]
    return True, node


def set_path(document: dict[str, Any], path: str, value: Any) -> None:
    tokens = path.split(".")
    node = document
    for token in tokens[:-1]:
        if "[" in token:
            raise ValueError("Automatic evidence paths should name whole lists, not list indices")
        node = node.setdefault(token, {})
    node[tokens[-1]] = value


def filter_date_rows(rows: Any, start: str, end: str) -> Any:
    if not isinstance(rows, list):
        return rows
    selected = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_start = str(row.get("start") or row.get("date") or "")[:10]
        row_end = str(row.get("end") or row_start)[:10]
        if row_start and (row_end < start or (row.get("end") and str(row["end"]).endswith(" 00:00") and row_end == start)):
            continue
        if row_start and row_start > end:
            continue
        selected.append(row)
    return selected


def filter_open_started_rows(rows: Any, start: str, end: str) -> Any:
    """Keep every overlapping row plus the next start that proves an inferred end."""
    if not isinstance(rows, list):
        return rows
    from tools.timing_contract import bound, span
    query = span(start, end)
    if not query or any(not isinstance(r, dict) or bound(r.get("start")) is None for r in rows):
        return rows
    # Do not sort/reindex a malformed timeline into an apparently valid one.
    stamps = [bound(r["start"]) for r in rows]
    if any(b < a for a, b in zip(stamps, stamps[1:])):
        return rows
    indices = set()
    for i, (r, lo) in enumerate(zip(rows, stamps)):
        explicit = r.get("end")
        hi = bound(explicit, inclusive_day=True) if explicit else (stamps[i+1] if i+1 < len(rows) else None)
        overlaps = lo < query[1] and (hi is None or hi > query[0])
        if overlaps:
            indices.add(i)
            if not explicit and i+1 < len(rows):
                indices.add(i+1)
    return [r for i, r in enumerate(rows) if i in indices]


def compact_rasi_dasha(value: Any, start: str, end: str) -> Any:
    if not isinstance(value, dict):
        return value
    result = copy.deepcopy(value)
    for key, rows in result.items():
        if isinstance(rows, list):
            result[key] = filter_open_started_rows(rows, start, end)
    return result


def evidence_pack(chart: dict[str, Any], context: dict[str, Any], profile: dict[str, Any], args: argparse.Namespace, topic: str, timing: bool, query_id: str) -> tuple[dict[str, Any], list[str]]:
    document = merged_context(chart, context)
    reference_date, window_start, window_end = requested_window(args, timing)
    base_paths = [
        "core", "planet_flags", "house_vars", "karakas", "vargas", "doshas", "yogas",
        "applicability", "dasha.vimsottari_start", "dasha.running_vimsottari", "dasha.running_depth",
        "dasha.dasha_year_duration_effective", "dasha.sandhi_chidra_entry",
        "narayana.running", "narayana.running_depth", "narayana.depth", "transits", "strengths.shad_bala_summary",
    ]
    catalog = topic_catalog()
    active_topics = list(getattr(args, "topics", None) or [topic])
    paths = list(base_paths)
    for t in active_topics:
        for p in catalog.get(t, {}).get("paths", ()):
            if p not in paths:
                paths.append(p)
    for extra_p in getattr(args, "method_requested_paths", None) or ():
        if isinstance(extra_p, str) and extra_p and not extra_p.startswith("__") and extra_p not in paths:
            paths.append(extra_p)
    if timing and "timing" not in active_topics:
        paths += [p for p in catalog["timing"]["paths"] if p not in paths]
    if not getattr(args, "transit_specs", []):
        paths = [path for path in paths if path != "transit_search"]
    panchanga_parts = [
        "tithi", "yoga", "karana", "weekday", "moon_nakshatra", "vara_lord",
        "janma_hora_lord", "ayana", "sunrise", "sunset", "is_night_birth",
    ]
    evidence: dict[str, Any] = {
        "__query__": {
            "id": query_id, "question": args.question, "topic": topic,
            "topics": active_topics,
            "background_events": list(getattr(args, "background_events", None) or []),
            "people": list(getattr(args, "people", None) or ["native"]),
            "tradition": getattr(args, "tradition", None) or {"primary": "parashari", "active_traditions": ["parashari"], "unsupported_requests": []},
            "reference_date": reference_date, "timing_window": {"start": window_start, "end": window_end} if timing else None,
            "chart_id": profile["chart_id"], "birth": profile["birth"], "settings": profile["settings"],
            "canonical_chart": "../../chart.json", "context_file": "context.json",
            "chart_generation": profile.get("generation"),
            "computation_provenance_verified": all(
                (snapshot.get("__meta__") or {}).get("runtime_verified") is True
                and (snapshot.get("__meta__") or {}).get("core_ephemeris_verified") is True
                and (snapshot.get("__meta__") or {}).get("diagnostic_only") is not True
                for snapshot in (chart, context)),
            "house_list_warning": "core.houses is zero-based; use __views__.houses.H1..H12 for direct house lookup.",
        },
        "__views__": {
            "planets": {row["name"]: row for row in document.get("core", {}).get("planets", []) if isinstance(row, dict) and row.get("name")},
            "houses": {f"H{row['house']}": row for row in document.get("core", {}).get("houses", []) if isinstance(row, dict) and row.get("house")},
        },
        "__errors__": list(chart.get("__errors__", [])) + list(context.get("__errors__", [])),
        "__included_paths__": [],
        "__unavailable_paths__": [],
    }
    if "birth_sensitivity" in context:
        evidence["birth_sensitivity"] = context["birth_sensitivity"]
    evidence["panchanga"] = {key: document.get("panchanga", {})[key] for key in panchanga_parts if key in document.get("panchanga", {})}
    for path in paths:
        found, value = resolve_path(document, path)
        if not found:
            evidence["__unavailable_paths__"].append(path)
            continue
        included_path = path
        if timing and path in ("dasha.sandhi_chidra_entry", "fine_dasha"):
            value = dict(value) if isinstance(value, dict) else value
            if isinstance(value, dict):
                for key, item in list(value.items()):
                    if isinstance(item, list) and item and isinstance(item[0], dict) and ("start" in item[0] or "date" in item[0]):
                        value[key] = filter_date_rows(item, window_start, window_end)
        if timing and path == "rasi_dasha":
            value = compact_rasi_dasha(value, window_start, window_end)
            included_path += " [active-at-start plus starts inside window]"
        set_path(evidence, path, value)
        evidence["__included_paths__"].append(included_path)
    verdicts = document.get("verdicts", {})
    if verdicts:
        compact_verdicts = {}
        for key, value in verdicts.get("by_name", {}).items():
            if not isinstance(value, dict):
                continue
            if value.get("present") is True:
                compact_verdicts[key] = value
            else:
                compact_verdicts[key] = {
                    "present": value.get("present"), "status": value.get("status"), "source": value.get("source"),
                }
        evidence["verdicts"] = {
            "by_name": compact_verdicts, "present": verdicts.get("present", []),
            "absent": verdicts.get("absent", []), "unknown": verdicts.get("unknown", []),
            "counts": verdicts.get("counts", {}),
        }
        evidence["__included_paths__"].append("verdicts (full present details + compact absent/unknown verdicts)")
    if timing:
        for path in ("dasha.vimsottari_timeline", "narayana.antardasha_timeline"):
            found, value = resolve_path(document, path)
            if found:
                set_path(evidence, path, filter_open_started_rows(value, window_start, window_end))
                evidence["__included_paths__"].append(path + " [active-at-start plus starts inside window]")
    errors = evidence["__errors__"]
    evidence["__errors__"] = list({
        (row.get("section"), row.get("path"), row.get("error")): row for row in errors
    }.values())
    return evidence, paths


def evidence_markdown(evidence: dict[str, Any], summary: dict[str, Any]) -> str:
    query = evidence["__query__"]
    birth_summary = summary_markdown(summary).split("## Ascendant and planets", 1)[0]
    birth_summary = birth_summary.replace("# Computed chart summary", "## Birth and settings").strip()
    lines = [
        f"# Evidence brief — {query['id']}", "", f"Question: {query['question']}",
        f"Topic: {query['topic']}", f"Reference date: {query['reference_date']}", "",
        "Read this brief, then inspect only the needed paths in `evidence.json`. "
        "All interpretive claims must also cite classical research in `research/`.", "",
        birth_summary, "", "## Ascendant and planets", "",
        "| Point | Sign | Degree | House | Dignity/state |", "|---|---|---:|---:|---|",
    ]
    asc_ok = (evidence.get("birth_sensitivity") or {}).get("ascendant_established", True) is not False
    lagna = evidence.get("core", {}).get("lagna", {})
    if asc_ok:
        lines.append(f"| Ascendant | {lagna.get('sign')} | {lagna.get('degree', round((lagna.get('longitude') or 0) % 30, 4))} | 1 | — |")
    else:
        lines.append("| Ascendant | not established | — | — | unknown/wide birth-time interval |")
    for row in evidence.get("core", {}).get("planets", []):
        states = []
        if row.get("is_retrograde"):
            states.append("retrograde")
        if row.get("is_combust"):
            states.append("combust")
        elif row.get("combustion_library_mismatch"):
            states.append("uncombust per BPHS orb (library flag differs)")
        if row.get("dignity") not in (None, "In_other_sign"):
            states.append(str(row.get("dignity")).replace("_", " "))
        h_cell = row.get("house") if asc_ok else "—"
        lines.append(f"| {row.get('name')} | {row.get('sign')} | {row.get('degree')} | {h_cell} | {', '.join(states) or '—'} |")
    topic = query["topic"]
    houses = topic_catalog()[topic].get("houses", [])
    lines += ["", "## Relevant houses", "", "| House | Sign | Ruler | Occupants |", "|---:|---|---|---|"]
    for number in houses:
        row = evidence["__views__"]["houses"].get(f"H{number}")
        if row:
            lines.append(f"| {number} | {row.get('sign')} | {row.get('sign_lord')} | {', '.join(row.get('planets_in_house', [])) or '—'} |")
    running = evidence.get("dasha", {}).get("running_vimsottari")
    if running:
        lines += ["", "## Current main/sub-period evidence", "", "```json", json.dumps(running, ensure_ascii=False, indent=2), "```"]
    transit_rows = current_transit_rows(evidence)
    if transit_rows:
        lines += ["", "## Current transit rows", "", "```json", json.dumps(transit_rows, ensure_ascii=False, indent=2), "```"]
    sensitivity = evidence.get("birth_sensitivity")
    if sensitivity:
        lines += ["", "## Birth-time sensitivity", ""]
        if sensitivity.get("ascendant_established") is False:
            inv = sensitivity.get("invariants") or {}
            lines.append("- **Ascendant not established** across the recorded birth-time interval; use only interval-invariant factors:")
            lines.append(f"  - Invariant Moon sign: `{inv.get('moon_sign')}`; Moon nakshatra: `{inv.get('moon_nakshatra')}`")
            lines.append(f"  - Invariant planet signs: `{json.dumps(inv.get('invariant_planet_signs', {}), ensure_ascii=False)}`")
            if inv.get("vimshottari_running_md"):
                lines.append(f"  - Invariant Vimshottari period: MD `{inv.get('vimshottari_running_md')}`, AD `{inv.get('vimshottari_running_ad')}`")
        for case in sensitivity["cases"]:
            ascendant = case.get("core", {}).get("lagna", {}).get("sign", "unavailable")
            division_signs = ", ".join(f"{name} {case['vargas'][name].get('lagna_sign', 'unavailable')}"
                                       for name in ("D9", "D10") if name in case.get("vargas", {}))
            off = case["offset_minutes"]
            off_str = f"{off:+d}" if isinstance(off, int) else f"{off:+.2f}"
            lines.append(f"- {off_str} minutes: {case['status']}, rising sign {ascendant}"
                         + (f", {division_signs}" if division_signs else ""))
        changed_keys = sorted((sensitivity.get("changed_paths") or {}).keys())
        if changed_keys:
            lines.append(f"- Paths moving inside interval ({len(changed_keys)}): {', '.join(f'`{k}`' for k in changed_keys[:12])}"
                         + (" ..." if len(changed_keys) > 12 else ""))
        lines += ["", "Disclose birth-time sensitivity to the reader ONLY when a changed path materially affects a conclusion."]
    lines += ["", "## Included evidence paths", ""]
    lines.extend(f"- `{path}`" for path in evidence["__included_paths__"])
    if evidence["__unavailable_paths__"]:
        lines += ["", "## Unavailable evidence paths", ""]
        lines.extend(f"- `{path}`" for path in evidence["__unavailable_paths__"])
    if evidence["__errors__"]:
        lines += ["", "## Computation errors affecting this query", "", "```json", json.dumps(evidence["__errors__"], ensure_ascii=False, indent=2), "```"]
    return "\n".join(lines) + "\n"


def write_research(
    query_dir: Path,
    topic: str,
    question: str,
    timing: bool,
    *,
    qplan: dict[str, Any] | None = None,
) -> None:
    research_dir = query_dir / "research"
    research_dir.mkdir(parents=True, exist_ok=True)
    index_rows = []
    if qplan and qplan.get("candidate_searches"):
        search_specs = list(qplan["candidate_searches"])
    else:
        search_specs = ([{"kind": "user_question", "topic": topic, "query": question}]
                        if reference_search.terms(question, expand=True) else [])
        for q in topic_catalog()[topic]["reference_queries"][:2]:
            search_specs.append({"kind": "method", "topic": topic, "query": q})
        if timing and topic != "timing":
            for q in topic_catalog()["timing"]["reference_queries"][:1]:
                search_specs.append({"kind": "timing_method", "topic": "timing", "query": q})

    study_books = [book for book in reference_search.APPROVED_BOOKS if book != "BHR"]
    for number, spec in enumerate(search_specs, 1):
        query = spec["query"]
        results = reference_search.search(query, books=study_books, limit=6, anchorable_only=True)
        filename = f"{number:02d}.md"
        content = [f"# Classical search ({spec['kind']} / {spec['topic']}): {query}", ""]
        for row in results:
            meta_line = (
                f"Lines {row['lines'][0]}–{row['lines'][1]} | class={row.get('passage_class')} | "
                f"verification={row.get('verification_status')}"
            )
            if row.get("exception_ids"):
                meta_line += f" | exceptions={', '.join(row['exception_ids'][:4])}"
            content += [
                f"## {row['id']} — {row['heading']}", "",
                meta_line, "", row["excerpt"], "",
            ]
        atomic_text(research_dir / filename, "\n".join(content) + "\n")
        index_rows.append({
            "file": filename,
            "kind": spec["kind"],
            "topic": spec["topic"],
            "query": query,
            "reference_ids": [row["id"] for row in results],
        })
    # Also attach structured verified rule candidates for each detected topic!
    structured_rules = reference_search.lookup_rules(
        question, topic=topic, include_exceptions=True, limit=6,
    )
    atomic_json(research_dir / "index.json", {
        "question": question,
        "topic": topic,
        "topics": list(qplan.get("topics", [topic])) if qplan else [topic],
        "searches": index_rows,
        "verified_rule_candidates": [
            {
                "ref_id": r["ref_id"],
                "phase": r.get("phase"),
                "rule_summary": r.get("rule_summary"),
                "reference_frame": r.get("reference_frame"),
                "exception_refs": r.get("exception_refs", []),
            }
            for r in structured_rules
        ],
        "next_required_step": "Open the relevant full sections and their exception_refs with `source` (or query with `book-query`) before finalizing method.json.",
    })
    lines = ["# Classical research map", "", f"Question: {question}", ""]
    for row in index_rows:
        lines.append(f"## {row['file']} [{row['kind']} · {row['topic']}] — {row['query']}")
        lines.extend(f"- `{ref_id}`" for ref_id in row["reference_ids"])
        lines.append("")
    lines += [
        "## Agent research requirement", "",
        "These searches and optional curated leads assist recall; your chosen method drives required capabilities and dates. "
        "Open complete rule passages and controlling exception/cancellation sections before preparing chart evidence.",
    ]
    atomic_text(research_dir / "README.md", "\n".join(lines) + "\n")


def study_query(args: argparse.Namespace) -> int:
    chart_id = require_chart(args.chart)
    args.date = supported_date(args.date or today())
    question = args.question.strip()
    if not question:
        raise ValueError("The question cannot be empty.")
    catalog = topic_catalog()
    qplan = planner.build_question_plan(
        question,
        reference_date=args.date,
        catalog=catalog,
        override_topic=args.topic,
        explicit_start=args.start,
        explicit_end=args.end,
    )
    topic = qplan["primary_topic"]
    topics = qplan["topics"]
    timing = bool(qplan["timing"])
    _, start, end = requested_window(args, timing)
    profile = load_profile(chart_id)
    if profile.get("calculation_version") != CALCULATION_VERSION:
        raise ValueError("This chart uses an older calculation version. Repeat create with the saved birth inputs to refresh it.")
    if timing:
        birth_date = profile["birth"]["date"]
        if end < birth_date:
            raise ValueError("The requested timing window ends before birth.")
        start = max(start, birth_date)
    margin = args.birth_margin_minutes
    birth_time_range = getattr(args, "birth_time_range", None)
    if margin is not None and not 1 <= margin <= 720:
        raise ValueError("Use a birth-time sensitivity margin of 1–720 minutes.")
    plan = sensitivity_tools.build_sampling_plan(
        profile["birth"], override_margin=margin, override_range=birth_time_range,
    )
    checks = [
        "Whole-chart context, including Ascendant and ruler, Moon, Sun, competing frame strength, functional roles and major patterns",
        "Conditions, exceptions, cancellations and birth-time sensitivity that could change the answer",
        "The decisive tests for each distinct outcome in this question. Define them in method.json and request any extra chart paths in requested_paths.",
    ]
    checks = {f"C{index:02d}": check for index, check in enumerate(checks, 1)}
    queries = chart_dir(chart_id) / "queries"
    numbers = [int(path.name[1:]) for path in queries.iterdir()
               if path.is_dir() and re.fullmatch(r"Q[0-9]{4,}", path.name)]
    query_id = f"Q{max(numbers, default=0) + 1:04d}"
    with tempfile.TemporaryDirectory(prefix=".study-", dir=queries) as folder:
        draft = Path(folder)
        atomic_json(draft / "study.json", {
            "question": question, "date": args.date, "topic": topic, "topics": topics,
            "is_compound": qplan["is_compound"],
            "timing": timing,
            "start": start if timing else None, "end": end if timing else None,
            "window_kind": qplan["window"]["kind"] if qplan.get("window") else None,
            "window_expression": qplan["window"]["expression"] if qplan.get("window") else None,
            "background_events": qplan["background_events"],
            "people": qplan["people"],
            "requires_partner_chart": qplan["requires_partner_chart"],
            "tradition": qplan["tradition"],
            "requested_outputs": qplan["requested_outputs"],
            "linked_outcomes": qplan["linked_outcomes"],
            "revision": 0,
            "chart_generation": profile.get("generation"), "checks": checks,
            "birth_margin_minutes": margin,
            "birth_time_range": birth_time_range,
            "effective_margin_minutes": plan["margin_minutes"],
            "ascendant_established": plan["ascendant_established"],
            "source_policy": source_policy.VERSION,
        })
        atomic_text(draft / "question.txt", question + "\n")
        atomic_json(
            draft / "method.json",
            reading_method.method_template(
                list(checks),
                timing=timing,
                linked_outcomes=qplan["linked_outcomes"] if qplan["is_compound"] else None,
            ),
        )
        write_research(draft, topic, question, timing, qplan=qplan)
        houses = qplan["houses"] or catalog[topic]["houses"]
        sens_desc = (
            f"Birth-time sensitivity will sample interval {plan['time_range']['start_time']}..{plan['time_range']['end_time']} "
            f"({len(plan['sample_offsets_minutes'])} samples; Ascendant established: {plan['ascendant_established']})."
            if plan.get("time_range")
            else f"Birth-time sensitivity will check interior and endpoint samples across ±{plan['margin_minutes']} minutes."
        )
        lines = [
            f"# Study the method for {query_id}", "",
            f"Question: {question}",
            f"Primary topic: {topic} | All detected facets: {', '.join(topics)}",
            f"Reference date (user-local): {args.date}" + (f" | Timing window: {start}..{end} ({qplan['window']['kind']})" if timing and qplan.get("window") else " | Timing: natal (no window requested)"),
            f"People referenced: {', '.join(qplan['people'])} | Tradition: {', '.join(qplan['tradition']['active_traditions'])}",
        ]
        if qplan["background_events"]:
            lines.append("Reported background events (kept separate from query timing window): "
                         + "; ".join(f"{e['text']} ({e.get('year', 'undated')})" for e in qplan["background_events"]))
        for unsup in qplan["tradition"]["unsupported_requests"]:
            lines.append(f"CORPUS BOUNDARY ({unsup['tradition']}): {unsup['disclosure']}")
        lines += [
            "",
            "Read instructions/BOOK_GUIDE.md for the source order and instructions/SOURCE_FIRST.md for the workflow.",
            "Search structured rules with `python astro.py book-query \"...\"` and open full passages with `python astro.py source --query " + query_id + " REF_ID [...]`.",
            "The curated IDs below are optional retrieval aids; select exact rules and exceptions for every linked outcome.",
            "If evidence later reveals an ambiguity or missing method, run `python astro.py revise --query " + query_id + " --reason \"...\"` to reopen with full audit history.",
            sens_desc,
            "Separate natal tendency, active_period (month/quarter/period activation), and narrower event windows in method.json.",
            "",
        ]
        if qplan["is_compound"]:
            lines += ["## Linked outcomes identified in question", ""]
            for out in qplan["linked_outcomes"]:
                lines.append(f"- `{out['id']}` ({out['topic']} / {out['kind']}): {out['label']}")
            lines.append("")
        # Merge optional curated retrieval aids across all detected topics
        merged_routes: dict[str, tuple[list[str], str]] = {}
        for t in topics:
            t_houses = catalog.get(t, {}).get("houses", houses)
            for heading, refs, purpose in source_policy.study_route(t, t_houses, timing):
                if heading not in merged_routes:
                    merged_routes[heading] = (list(refs), purpose)
                else:
                    cur_refs, cur_purpose = merged_routes[heading]
                    for r in refs:
                        if r not in cur_refs:
                            cur_refs.append(r)
                    merged_routes[heading] = (cur_refs, cur_purpose)
        for index, (heading, (refs, purpose)) in enumerate(merged_routes.items(), 1):
            lines.extend([f"## {index}. {heading} (optional retrieval aid)", "", purpose, "",
                          " ".join(f"`{ref}`" for ref in refs), ""])
        lines.extend(["", "## Checks to plan", ""])
        lines.extend(f"- {key} — {check}" for key, check in checks.items())
        atomic_text(draft / "study.md", "\n".join(lines) + "\n")
        os.replace(draft, queries / query_id)
    print(f"Study {query_id}: {queries / query_id / 'study.md'}")
    return 0


def open_study_sources(args: argparse.Namespace) -> int:
    query = chart_dir(require_chart(args.chart)) / "queries" / valid_query_id(args.query)
    if not (query / "study.json").is_file():
        raise ValueError("Start the query with study before opening its sources.")
    receipts = query / "opened_sources.json"
    opened = load_json(receipts) if receipts.exists() else {}
    for ref in args.refs:
        source_policy.book_for(ref)
    try:
        sources = [reference_search.get_chunk(ref, descend_navigation=True) for ref in args.refs]
    except KeyError as exc:
        raise ValueError(exc.args[0]) from exc
    for ref, source in zip(args.refs, sources):
        if source.get("anchorable", True):
            opened[source["id"]] = reading_method.digest(source["chunks"])
            # get_chunk transparently resolves legacy redirect keys to their
            # anchorable target. Register the requested key as well so a method
            # may cite either the redirect key or the resolved target id.
            if source["id"] != ref:
                opened[ref] = reading_method.digest(source["chunks"])
    atomic_json(receipts, opened)
    for source in sources:
        nav = source.get("navigation") or {}
        ed = source.get("edition") or {}
        for chunk in source["chunks"]:
            print(f"# {chunk['id']} — {chunk['heading']}")
            meta = [
                f"class={chunk.get('passage_class')}",
                f"verification={chunk.get('verification_status')}",
            ]
            if ed.get("translator"):
                meta.append(f"trans. {ed['translator']}")
            if chunk.get("verses"):
                meta.append(str(chunk["verses"]))
            if chunk.get("book_pages"):
                meta.append(f"pp. {chunk['book_pages']}")
            print("Metadata: " + " | ".join(meta))
            if not chunk.get("anchorable", True):
                kids = nav.get("eligible_children") or []
                redir = nav.get("legacy_redirect")
                print("NOTE: Navigation/non-rule entry (not registered as a rule anchor)."
                      + (f" Eligible rule children: {', '.join(kids[:8])}." if kids else "")
                      + (f" Legacy redirect: {redir['default']}." if isinstance(redir, dict) and redir.get("default") else ""))
            if nav.get("prev_id") or nav.get("next_id"):
                print(f"Neighbors: prev={nav.get('prev_id')} | next={nav.get('next_id')}"
                      + (f" | chapter exceptions={', '.join(nav['exception_ids'][:5])}" if nav.get("exception_ids") else ""))
            print(f"\n{chunk['text']}\n")
    return 0


def prepare_query(args: argparse.Namespace) -> int:
    chart_id = require_chart(args.chart)
    profile = load_profile(chart_id)
    query_id = valid_query_id(args.query)
    query = chart_dir(chart_id) / "queries" / query_id
    if (query / "evidence.json").exists():
        marker = load_evidence(query / "evidence.json")["__query__"].get("reading_method") or {}
        if marker.get("source_policy") != source_policy.VERSION:
            raise ValueError("This query uses an older reading policy. Start a new study.")
        if args.recompute_context:
            raise ValueError("Prepared evidence is frozen. Start a new study to recompute its context.")
        print(f"Evidence already prepared: {query / 'evidence.json'}")
        return 0
    study = load_json(query / "study.json")
    if study.get("source_policy") != source_policy.VERSION:
        raise ValueError("This query uses an older reading policy. Start a new study.")
    if study["chart_generation"] != profile.get("generation"):
        raise ValueError("The chart changed after this study started. Start a new study.")
    method = load_json(query / "method.json")
    receipts = query / "opened_sources.json"
    opened = load_json(receipts) if receipts.exists() else {}
    refs, checks = reading_method.verify_method(method, study["checks"], opened)
    transit_checks = reading_method.verify_transit_checks(method, study["timing"])
    planned_systems = reading_method.allowed_period_systems_for_method(method)
    method_req_paths = [p for p in (method.get("requested_paths") or []) if isinstance(p, str) and p.strip()]
    rev_ledger_path = query / "revisions" / "ledger.json"
    rev_history = load_json(rev_ledger_path) if rev_ledger_path.is_file() else []
    args = argparse.Namespace(
        **study,
        recompute_context=args.recompute_context,
        transit_specs=[check["spec"] for check in transit_checks],
        method_requested_paths=method_req_paths,
        include_narayana_sensitivity=("narayana" in planned_systems),
    )
    topic, timing = study["topic"], study["timing"]
    context, _, cache_hit = context_for_query(profile, args, topic, timing)
    with tempfile.TemporaryDirectory(prefix=".evidence-", dir=query) as folder:
        draft = Path(folder)
        build_query(draft, chart_id, profile, context, args, topic, timing, query_id, method["checks"])
        evidence = load_json(draft / "evidence.json")
        schema_check.enforce_schema("method", method, allow_legacy=True)
        schema_check.enforce_schema("evidence", evidence, allow_legacy=True)
        evidence["__query__"]["reading_method"] = {
            "method_sha256": reading_method.digest(method), "study_sha256": reading_method.digest(study),
            "source_refs": refs, "source_policy": source_policy.VERSION,
            "context_sha256": sha(context, 64),
            "revision": int(study.get("revision", 0)),
            "revision_history": rev_history,
        }
        write_evidence(draft / "evidence.json", evidence)
        atomic_json(draft / "synthesis.json", reading_method.synthesis_template(checks, method["outcomes"]))
        # Publish evidence.json last so a retry can recover an interrupted preparation.
        for path in list(draft.iterdir()):
            if path.name != "evidence.json":
                os.replace(path, query / path.name)
        os.replace(draft / "evidence.json", query / "evidence.json")
    print(f"Prepared {query_id} ({topic}); context cache {'hit' if cache_hit else 'computed'}.")
    print(f"Query folder: {query}")
    return 0


def revise_study(args: argparse.Namespace) -> int:
    """Reopen a study for recorded mid-reading method revision while preserving both plans & reason."""
    chart_id = require_chart(args.chart)
    directory = chart_dir(chart_id)
    query_id = valid_query_id(args.query)
    query = directory / "queries" / query_id
    if not (query / "study.json").is_file():
        raise ValueError(f"Unknown study {query_id!r}.")
    if any(item.get("kind") == "consultation" and item.get("query_id") == query_id
           for item in read_events(directory / "memory" / "events.jsonl")):
        raise ValueError("Logged consultations are immutable. Start a new study and use --supersedes when logging.")
    reason = (args.reason or "").strip()
    if len(reason) < 12:
        raise ValueError("Provide a concrete --reason (at least 12 characters) explaining why the study is being revised.")

    prior_study = load_json(query / "study.json")
    prior_method = load_json(query / "method.json") if (query / "method.json").is_file() else {}
    prior_opened = load_json(query / "opened_sources.json") if (query / "opened_sources.json").is_file() else {}
    had_evidence = (query / "evidence.json").is_file()
    prior_rm: dict[str, Any] = {}
    if had_evidence:
        ev = load_evidence(query / "evidence.json", allow_legacy=True)
        prior_rm = dict((ev.get("__query__") or {}).get("reading_method") or {})

    rev_root = query / "revisions"
    rev_root.mkdir(parents=True, exist_ok=True)
    ledger_path = rev_root / "ledger.json"
    ledger: list[dict[str, Any]] = load_json(ledger_path) if ledger_path.is_file() else []
    next_rev = len(ledger) + 1
    snap_dir = rev_root / f"rev_{next_rev:02d}"
    snap_dir.mkdir(parents=True, exist_ok=True)

    # Archive complete prior plan artifacts for full auditability
    atomic_json(snap_dir / "study.json", prior_study)
    atomic_json(snap_dir / "method.json", prior_method)
    atomic_json(snap_dir / "opened_sources.json", prior_opened)
    if (query / "synthesis.json").is_file():
        shutil.copy2(query / "synthesis.json", snap_dir / "synthesis.json")
    if (query / "analysis.md").is_file():
        shutil.copy2(query / "analysis.md", snap_dir / "analysis.md")
    if prior_rm:
        atomic_json(snap_dir / "evidence_reading_method.json", prior_rm)

    entry = {
        "revision": next_rev,
        "revised_at": utc_now(),
        "reason": reason,
        "reopened_after_evidence": had_evidence,
        "snapshot_dir": f"revisions/rev_{next_rev:02d}",
        "prior_study_sha256": reading_method.digest(prior_study),
        "prior_method_sha256": reading_method.digest(prior_method),
        "prior_source_refs": sorted(prior_opened.keys()),
        "prior_topics": list(prior_study.get("topics") or [prior_study.get("topic")]),
        "prior_window": {"start": prior_study.get("start"), "end": prior_study.get("end")} if prior_study.get("timing") else None,
    }
    ledger.append(entry)
    atomic_json(ledger_path, ledger)

    # Apply optional scope expansions without discarding the anchored question
    updated = copy.deepcopy(prior_study)
    updated["revision"] = next_rev
    updated["last_revision_reason"] = reason
    catalog = topic_catalog()
    topics = list(updated.get("topics") or [updated["topic"]])
    for add_t in getattr(args, "add_topic", None) or ():
        if add_t not in catalog:
            raise ValueError(f"Unknown topic {add_t!r}.")
        if add_t not in topics:
            topics.append(add_t)
    updated["topics"] = topics
    updated["is_compound"] = len([t for t in topics if t not in ("timing", "general")]) >= 2
    if args.start or args.end:
        updated["timing"] = True
        s = supported_date(args.start or updated.get("start") or updated["date"])
        e = supported_date(args.end or updated.get("end") or s)
        if dt.date.fromisoformat(e) < dt.date.fromisoformat(s):
            raise ValueError("--end must not be earlier than --start")
        updated["start"], updated["end"] = s, e
        updated["window_kind"] = "revised_explicit"
    atomic_json(query / "study.json", updated)

    # Remove stale prepared evidence & verification so the revised method must pass source-first prepare again
    for stale_name in ("evidence.json", "evidence.md", "context.json", "verification.json"):
        stale = query / stale_name
        if stale.exists():
            stale.unlink()

    print(json.dumps({
        "query_id": query_id,
        "revision": next_rev,
        "reason": reason,
        "archived_prior_plan": entry["snapshot_dir"],
        "prior_method_sha256": entry["prior_method_sha256"],
        "next_step": f"Open any additional sources, update method.json, and run `prepare --query {query_id}`.",
    }, ensure_ascii=False, indent=2))
    return 0


def book_query_cmd(args: argparse.Namespace) -> int:
    """Structured classical book retrieval returning rules, frames, conditions, exceptions & verbatim anchors."""
    books = args.book or [b for b in reference_search.APPROVED_BOOKS if b != "BHR"]
    rules = reference_search.lookup_rules(
        args.query,
        topic=args.topic,
        phase=args.phase,
        books=books,
        verified_only=args.verified_only,
        include_exceptions=not args.no_exceptions,
        limit=args.limit,
    )
    if args.expand_neighbors:
        for item in rules:
            try:
                src = reference_search.get_chunk(item["ref_id"])
                item["navigation"] = src.get("navigation")
            except KeyError:
                pass
    payload: dict[str, Any] = {
        "query": args.query,
        "topic": args.topic,
        "phase": args.phase,
        "count": len(rules),
        "rules": rules,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def chart_query_cmd(args: argparse.Namespace) -> int:
    """Compact, deterministic, frame-aware chart retrieval & capability discovery."""
    if args.discover:
        print(json.dumps(chart_query.discover_capabilities(), ensure_ascii=False, indent=2))
        return 0
    if not args.factors:
        raise ValueError("Pass one or more factors (e.g. `Mercury --frame D9`, `lord:H10 --expand-competing`) or `--discover`.")
    chart_id = require_chart(args.chart)
    document, identity = load_access_snapshot(chart_id, args.query, args.dated, getattr(args, "computation", None))
    request = {"factors": args.factors, "frame": args.frame, "date": args.date, "start": args.start,
               "end": args.end, "expand_competing": args.expand_competing, "expand_counter": args.expand_counter}
    request_digest = sha({"source": identity, "request": request}, 64)
    if args.snapshot and args.snapshot != identity["sha256"]:
        raise ValueError("stale_snapshot: the source changed; start a new query.")
    if args.cursor:
        try:
            token_digest, page_text = args.cursor.split(":", 1)
            page = int(page_text)
        except (ValueError, TypeError):
            raise ValueError("invalid_cursor: expected the returned continuation token.") from None
        if token_digest != request_digest or page < 2 or args.page != 1:
            raise ValueError("stale_cursor: snapshot, filters, or page do not match.")
        args.page = page
    elif args.page > 1 and not args.snapshot:
        raise ValueError("unbound_page: use --cursor or supply the original --snapshot digest.")
    if args.page < 1:
        raise ValueError("page must be positive.")
    results = [
        chart_query.query_chart(
            document,
            factor=fac,
            frame=args.frame,
            date=args.date,
            start=args.start,
            end=args.end,
            page=args.page,
            expand_competing_frame=args.expand_competing,
            expand_counter=args.expand_counter,
        )
        for fac in args.factors
    ]
    paged = []
    for result in results:
        result["chart_id"] = chart_id
        result["source_snapshot"] = identity
        if not identity["authoritative"] and result["availability"] == "available":
            result["availability"] = "unverified_legacy"
        val = result.get("value")
        if isinstance(val, dict):
            paged.extend(v for v in val.values() if isinstance(v, dict) and "next_cursor" in v and "rows" in v)
    if args.page > 1 and not any(s["rows"] for s in paged):
        raise ValueError("page_out_of_range: no returned rows on this page.")
    out = results[0] if len(results) == 1 else {"chart_id": chart_id, "count": len(results), "results": results}
    out["source_snapshot"] = identity
    out["continuation"] = ({"cursor": f"{request_digest}:{args.page + 1}", "next_page": args.page + 1}
                           if any(not s.get("complete") for s in paged) else None)
    print_bounded_json(out, args.max_bytes)
    return 0


def print_bounded_json(value, max_bytes):
    if not 1024 <= max_bytes <= 2_000_000:
        raise ValueError("max-bytes must be between 1024 and 2000000.")
    encoded = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    size = len(encoded.encode("utf-8")) + 1
    if size > max_bytes:
        raise ValueError(f"response_budget_exceeded: {size} bytes exceeds {max_bytes}; request narrower paths or a larger explicit budget.")
    print(encoded)


def verify_source_first(query: Path, analysis: str) -> dict:
    evidence = load_evidence(query / "evidence.json")
    scope = evidence["__query__"]
    if scope["id"] != query.name or scope["chart_id"] != query.parent.parent.name:
        raise ValueError("Evidence belongs to a different consultation.")
    marker = scope.get("reading_method") or {}
    if marker.get("source_policy") != source_policy.VERSION:
        raise ValueError("This query uses an older reading policy. Start a new study.")
    method = load_json(query / "method.json")
    method_sha = reading_method.digest(method)
    if method_sha != marker["method_sha256"]:
        raise ValueError("method.json changed after evidence was prepared. Start a new study for a different method.")
    study = load_json(query / "study.json")
    study_sha = reading_method.digest(study)
    if study_sha != marker["study_sha256"]:
        raise ValueError("The question scope changed after evidence was prepared. Start a new study.")
    frozen_question = str(study.get("question") or "").strip()
    if not frozen_question or str(scope.get("question") or "").strip() != frozen_question:
        raise ValueError("Evidence question does not match the frozen study question. Start a new study.")
    qfile = query / "question.txt"
    if not qfile.is_file() or qfile.read_text(encoding="utf-8").strip() != frozen_question:
        raise ValueError("question.txt changed after the study was frozen. Restore the frozen question or start a new study.")
    opened = load_json(query / "opened_sources.json")
    refs, checks = reading_method.verify_method(method, study["checks"], opened)
    unplanned = set(reference_search.REFERENCE_ID.findall(analysis)) - set(refs)
    if unplanned:
        raise ValueError("Analysis cites passages outside the accepted method: " + ", ".join(sorted(unplanned)))
    synthesis = load_json(query / "synthesis.json")
    schema_check.enforce_schema("method", method, allow_legacy=True)
    schema_check.enforce_schema("synthesis", synthesis, allow_legacy=True)
    reading_method.verify_transit_checks(method, study["timing"])
    findings = reading_method.verify_synthesis(synthesis, method, checks, evidence, resolve_path)
    mat_sens = reading_method.material_sensitivity_report(evidence, synthesis, resolve_path)
    for finding in findings:
        if not re.search(r"^#{2,4} " + finding + r"\b", analysis, re.M):
            raise ValueError(f"Explain {finding} under its own heading in analysis.md.")
    profile_path = query.parent.parent / "profile.json"
    calc_ver = load_json(profile_path).get("calculation_version", CALCULATION_VERSION) if profile_path.is_file() else CALCULATION_VERSION
    provenance = {
        "calculation_version": calc_ver,
        "schema_version": SCHEMA_VERSION,
        "source_policy": source_policy.VERSION,
        "pyjhora_commit": PYJHORA_COMMIT,
        "chart_generation": scope.get("chart_generation"),
        "study_sha256": study_sha,
        "method_sha256": method_sha,
        "synthesis_sha256": reading_method.digest(synthesis),
        "frozen_question": frozen_question,
        "reference_date": scope.get("reference_date"),
    }
    return {
        "study": study,
        "method": method,
        "synthesis": synthesis,
        "findings": findings,
        "material_sensitivity": mat_sens,
        "provenance": provenance,
    }


def build_query(query_dir, chart_id, profile, context, args, topic, timing, query_id, checks):
    chart = load_canonical(profile)
    evidence, _ = evidence_pack(chart, context, profile, args, topic, timing, query_id)
    atomic_json(query_dir / "evidence.json", evidence)
    summary = build_summary(chart, profile, context)
    atomic_text(query_dir / "evidence.md", evidence_markdown(evidence, summary))
    # A query snapshot must not share a writable inode with the reusable context cache.
    write_evidence(query_dir / "context.json", context)
    plan = [
        f"# Reading plan — {query_id}", "", f"Question: {args.question}", f"Topic: {topic}",
        f"Reference date: {args.date or today()}", "", "## Tests selected for this consultation", "",
    ]
    for check in checks:
        plan += [f"- {check['id']} {check['test']}", f"  Counter-test: {check['counter_test']}"]
    plan += [
        "", "## Evidence files", "",
        "- `evidence.md`: compact computed brief",
        "- `evidence.json`: focused facts for this question",
        "- `context.json`: dated facts for this study",
        "- `method.json`: accepted rules and tests",
        "- `synthesis.json`: findings, counter-evidence and the excerpts used in the public reading",
    ]
    atomic_text(query_dir / "plan.md", "\n".join(plan) + "\n")
    analysis_template = (ROOT / "templates" / "analysis.md").read_text(encoding="utf-8")
    answer_template = (ROOT / "templates" / "public_answer.md").read_text(encoding="utf-8")
    replacements = {"{{QUERY_ID}}": query_id, "{{QUESTION}}": args.question, "{{DATE}}": args.date or today()}
    markers = re.compile(r"\{\{(?:QUERY_ID|QUESTION|DATE)\}\}")
    analysis_template = markers.sub(lambda match: replacements[match[0]], analysis_template)
    answer_template = markers.sub(lambda match: replacements[match[0]], answer_template)
    atomic_text(query_dir / "analysis.md", analysis_template)
    atomic_text(query_dir / "public_answer.md", answer_template)


def extend_evidence(args: argparse.Namespace) -> int:
    chart_id = require_chart(args.chart)
    directory = chart_dir(chart_id)
    query = directory / "queries" / valid_query_id(args.query)
    if any(item.get("kind") == "consultation" and item.get("query_id") == args.query
           for item in read_events(directory / "memory" / "events.jsonl")):
        raise ValueError("This consultation is already logged. Prepare a new query for additional evidence.")
    evidence_path = query / "evidence.json"
    evidence = load_evidence(evidence_path)
    if args.dated:
        source = load_evidence(query / "context.json")
        if sha(source, 64) != evidence["__query__"]["reading_method"]["context_sha256"]:
            raise ValueError("The dated context does not belong to this prepared query.")
    else:
        profile = load_profile(chart_id)
        if evidence["__query__"].get("chart_generation") != profile.get("generation"):
            raise ValueError("The natal chart has been recomputed. Prepare a new query for current evidence.")
        source = load_canonical(profile)
    added = []
    for path in args.paths:
        section = path.split(".", 1)[0]
        if section.startswith("__") or (not args.dated and section in DATED_SECTIONS):
            raise ValueError(f"Cannot add {path!r} from that source. Use --dated for query-date data.")
        if resolve_path(evidence, path)[0]:
            continue
        if "[" in path:
            raise ValueError("Add the containing array as a whole, without an index.")
        found, value = resolve_path(source, path)
        if not found:
            raise ValueError(f"Evidence path not found: {path}")
        if not args.dated and section == "verdicts":
            raise ValueError("The query already contains a combined verdict ledger.")
        set_path(evidence, path, value)
        evidence["__included_paths__"].append(path)
        if path in evidence["__unavailable_paths__"]:
            evidence["__unavailable_paths__"].remove(path)
        added.append(path)
    write_evidence(evidence_path, evidence)
    print(json.dumps({"added": added}, ensure_ascii=False))
    return 0


def compute_data(args: argparse.Namespace) -> int:
    """Compute a separate, immutable data-only snapshot without corpus access."""
    from engine.compute_chart import computation_catalog, technique_catalog
    from engine.compute_inventory import inventory
    from engine.specialist_registry import flags as specialist_flags
    profile = load_profile(require_chart(args.chart))
    canonical = load_canonical(profile)
    if not profile.get("chart_sha256") or not profile.get("generation"):
        raise ValueError("Compute snapshots require a digest-bound chart generation.")
    catalog = computation_catalog()
    sections = sorted(set(part.strip() for part in args.sections.split(",") if part.strip()))
    if not sections or any(s not in catalog or catalog[s]["route"] != "section" for s in sections):
        raise ValueError("--sections requires registered engine section names (see inventory --catalog).")
    # Flags are explicit, never inferred from a user's question.
    if set(sections) & {"prashna", "experiments"}:
        raise ValueError("Prashna requires a question-moment chart; experiments require a separate workflow.")
    if "asta_udaya" in sections and not args.asta_udaya:
        raise ValueError("asta_udaya requires --asta-udaya START END.")
    if "varga_transits" in sections and not args.transit:
        raise ValueError("varga_transits requires --transit DATE.")
    reference = supported_date(args.now)
    flags = ["--sections", ",".join(sections), "--now", reference, "--running-depth", str(args.running_depth)]
    expected = set(sections) | {"verdicts"}
    if args.transit:
        flags += ["--transit", supported_date(args.transit)]
        expected.add("transits")
    if args.fine_dasha:
        start, end = map(supported_date, args.fine_dasha)
        if end < start:
            raise ValueError("Fine-dasha end precedes start.")
        flags += ["--fine-dasha", f"{start},{end}", "--max-depth", str(args.max_depth)]
        expected.add("fine_dasha")
    if args.transit_search:
        if not args.search_window:
            raise ValueError("--transit-search requires --search-window START END.")
        start, end = map(supported_date, args.search_window)
        if end < start:
            raise ValueError("Transit-search end precedes start.")
        flags += ["--transit-search-from", start, "--transit-search-to", end]
        for spec in args.transit_search:
            flags += ["--transit-search", spec]
        expected.add("transit_search")
    elif args.search_window:
        raise ValueError("--search-window requires --transit-search.")
    if args.asta_udaya:
        start, end = map(supported_date, args.asta_udaya)
        if end < start:
            raise ValueError("Asta-Udaya end precedes start.")
        flags += ["--asta-udaya", f"{start},{end}"]
        expected.add("asta_udaya")
    flags += specialist_flags(args, expected, technique_catalog())
    with tempfile.TemporaryDirectory(prefix="jyotish-compute-") as folder:
        target = Path(folder) / "computed.json"
        run_engine(engine_birth_args(profile) + flags + ["--out", str(target)])
        doc = load_json(target)
    clean_chart_metadata(doc, profile, reference)
    cid = "C" + os.urandom(16).hex()
    doc["__compute_snapshot__"] = {
        "id": cid, "chart_id": profile["chart_id"], "chart_generation": profile["generation"],
        "canonical_sha256": sha(canonical, 64), "requested_outputs": sorted(expected),
        "engine_args": flags, "created_at": utc_now(),
    }
    doc["__computation__"] = {**(doc.get("__computation__") or {}), "requested_outputs": sorted(expected)}
    directory = chart_dir(profile["chart_id"]) / "computations"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (cid + ".json")
    if path.exists():
        raise RuntimeError("Compute snapshot ID collision.")
    write_evidence(path, doc)
    _, identity = load_compute_snapshot(profile, cid)
    report = inventory(doc, catalog, authoritative=True)
    print_bounded_json({"source_snapshot": identity, "requested_outputs": sorted(expected),
                        "counts": report["counts"],
                        "requested_states": {row["section"]: row["state"] for row in report["sections"] if row["requested"]},
                        "usage": "Use inventory, data, extract or chart-query with --computation " + cid}, 16384)
    return 0


def inventory_cmd(args):
    from engine.compute_chart import computation_catalog, technique_catalog
    from engine.compute_inventory import inventory
    from engine.specialist_registry import snapshot_routes
    catalog = computation_catalog()
    if args.techniques:
        if args.catalog:
            raise ValueError("Select --catalog or --techniques, not both.")
        rows = [r for r in technique_catalog() if not args.family or r["family"] == args.family]
        if args.chart or args.computation or args.query or args.dated:
            doc, identity = load_access_snapshot(require_chart(args.chart), args.query, args.dated, args.computation)
            if args.snapshot and args.snapshot != identity["sha256"]:
                raise ValueError("stale_snapshot: the source changed.")
            print_bounded_json({"schema":"technique_inventory.v1","source_snapshot":identity,
                                "techniques":snapshot_routes(doc,rows)}, args.max_bytes)
        else:
            if args.snapshot:
                raise ValueError("--snapshot requires a chart selector.")
            print_bounded_json({"schema":"technique_registry.v1","count":len(rows),"techniques":rows}, args.max_bytes)
        return 0
    if args.family:
        raise ValueError("--family requires --techniques.")
    if args.catalog:
        if args.chart or args.query or args.dated or args.computation:
            raise ValueError("--catalog is global; omit snapshot selectors.")
        print_bounded_json({"schema": "compute_catalog.v1", "sections": list(catalog.values())}, args.max_bytes)
        return 0
    chart_id = require_chart(args.chart)
    doc, identity = load_access_snapshot(chart_id, args.query, args.dated, args.computation)
    if args.snapshot and args.snapshot != identity["sha256"]:
        raise ValueError("stale_snapshot: the source changed; start a new query.")
    report = inventory(doc, catalog, authoritative=identity["authoritative"])
    print_bounded_json({**report, "source_snapshot": identity}, args.max_bytes)
    return 0


def browse_snapshot(args: argparse.Namespace) -> int:
    """Discover every stored JSON field without a technique-specific projection."""
    from tools.snapshot_browser import browse
    chart_id = require_chart(args.chart)
    document, identity = load_access_snapshot(chart_id, args.query, args.dated, getattr(args, "computation", None))
    if args.snapshot and args.snapshot != identity["sha256"]:
        raise ValueError("stale_snapshot: the source changed; start a new query.")
    out = browse(document, identity, pointer=args.pointer, mode=args.mode,
                 cursor=args.cursor, max_bytes=args.max_bytes, limit=args.limit)
    print_bounded_json(out, args.max_bytes)
    return 0


def extract_value(args: argparse.Namespace) -> int:
    if getattr(args, "discover", False):
        print(json.dumps(chart_query.discover_capabilities(), ensure_ascii=False, indent=2))
        return 0
    if not args.paths:
        raise ValueError("Pass one or more paths to extract, or use --discover to list supported factors/frames.")
    chart_id = require_chart(args.chart)
    document, identity = load_access_snapshot(chart_id, args.query, args.dated, getattr(args, "computation", None))
    if args.snapshot and args.snapshot != identity["sha256"]:
        raise ValueError("stale_snapshot: the source changed; start a new query.")
    output = {}
    missing = []
    for path in args.paths:
        found, value = resolve_path(document, path)
        if found:
            output[path] = value
        else:
            missing.append(path)
    print_bounded_json({"source": identity["source"], "source_snapshot": identity,
                        "values": output, "missing": missing}, args.max_bytes)
    return 1 if missing else 0


def replace_managed_block(text: str, start: str, end: str, replacement: str) -> str:
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    block = start + "\n" + replacement.strip() + "\n" + end
    if pattern.search(text):
        return pattern.sub(lambda _: block, text, count=1)
    return text.rstrip() + "\n\n" + block + "\n"


def replace_markdown_section(text: str, heading: str, body: str) -> str:
    pattern = re.compile(r"^" + re.escape(heading) + r"\s*\n.*?(?=^##\s|\Z)", re.M | re.S)
    replacement = heading + "\n" + body.strip() + "\n\n"
    if pattern.search(text):
        return pattern.sub(lambda _: replacement, text, count=1)
    return text.rstrip() + "\n\n" + replacement


def append_reading(chart_path: Path, marker_id: str, answer: str, supersedes=()) -> Path:
    reading_path = chart_path / "reading.md"
    text = reading_path.read_text(encoding="utf-8") if reading_path.exists() else initial_reading(load_profile(chart_path.name))
    marker = f"<!-- {marker_id} -->"
    if marker in text.splitlines():
        return reading_path
    for earlier in supersedes:
        old_marker = f"<!-- {earlier} -->"
        pattern = rf"^{re.escape(old_marker)}\n(?:> Superseded by reading Q[0-9]+\.\n\n)?"
        text = re.sub(pattern, f"{old_marker}\n> Superseded by reading {marker_id}.\n\n", text, count=1, flags=re.M)
    section = f"\n\n---\n\n{marker}\n{answer.strip()}\n"
    text = text.rstrip() + section + "\n"
    atomic_text(reading_path, text)
    return reading_path


def validate_query(args: argparse.Namespace) -> int:
    chart_id = require_chart(args.chart)
    query_dir = chart_dir(chart_id) / "queries" / valid_query_id(args.query)
    if not query_dir.is_dir():
        raise FileNotFoundError(f"Unknown query {args.query!r} for {chart_id}")
    from tools.validate_reading import validate_content
    analysis = (query_dir / "analysis.md").read_text(encoding="utf-8")
    answer = (query_dir / "public_answer.md").read_text(encoding="utf-8")
    source_first = verify_source_first(query_dir, analysis)
    result = validate_content(
        query_dir / "evidence.json",
        analysis,
        answer,
        skip_mechanical=args.skip_mechanical,
        public_excerpts=reading_method.public_excerpts(source_first["synthesis"]),
        synthesis=source_first["synthesis"],
        method=source_first["method"],
        material_sensitivity=source_first["material_sensitivity"],
    )
    if source_first:
        result["verified_findings"] = source_first["findings"]
        result["material_sensitivity"] = source_first["material_sensitivity"]
        result["provenance"] = source_first["provenance"]
    events = read_events(chart_dir(chart_id) / "memory" / "events.jsonl")
    if not any(event.get("kind") == "consultation" and event.get("query_id") == args.query for event in events):
        atomic_json(query_dir / "verification.json", result)
    compact = {key: value for key, value in result.items() if key not in ("claims",)}
    print(json.dumps(compact, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


def read_events(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    events = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Malformed consultation event at {path}:{number}; repair it before logging") from exc
    return events


def _event_version_tag(event: dict[str, Any]) -> str:
    prov = event.get("provenance") or {}
    rm = event.get("reading_method") or {}
    cver = prov.get("calculation_version") or (rm.get("provenance") or {}).get("calculation_version")
    spol = prov.get("source_policy") or (rm.get("provenance") or {}).get("source_policy")
    msha = prov.get("method_sha256") or (rm.get("provenance") or {}).get("method_sha256")
    parts = []
    if cver is not None:
        parts.append(f"calc=v{cver}")
    if spol:
        parts.append(f"policy={spol}")
    if msha:
        parts.append(f"method={str(msha)[:8]}")
    return f" ({', '.join(parts)})" if parts else ""


def update_chart_memory(profile: dict[str, Any], events: list[dict[str, Any]], latest: dict[str, Any]) -> None:
    path = chart_dir(profile["chart_id"]) / "MEMORY.md"
    text = path.read_text(encoding="utf-8") if path.exists() else initial_memory(profile)
    successors = {old: event["query_id"] for event in events for old in event.get("supersedes", [])}
    corrected_ids = {
        event.get("query_id") for event in events
        if event.get("kind") == "correction" and event.get("query_id") and event.get("query_id") != "NOTE"
    }
    durable = [event for event in events if event.get("kind") == "consultation" and event.get("durable_note")
               and event.get("query_id") not in successors]
    if durable or successors:
        lines = []
        for event in durable[-12:]:
            qid = event.get("query_id", "NOTE")
            vtag = _event_version_tag(event)
            corr_tag = " [see Corrections]" if qid in corrected_ids else ""
            lines.append(f"- [{qid}]{vtag}{corr_tag} {event['durable_note']}")
        for old_q, new_q in sorted(successors.items()):
            old_ev = next((e for e in events if e.get("kind") == "consultation" and e.get("query_id") == old_q), None)
            vtag = _event_version_tag(old_ev) if old_ev else ""
            lines.append(f"- [{old_q}]{vtag} Superseded by {new_q}; original record preserved in `memory/events.jsonl` and `queries/{old_q}/`.")
        lines.append("- Confidence, counter-evidence and birth-time sensitivity remain part of each finding; consult the complete event before reuse.")
        text = replace_markdown_section(text, "## Durable astrological synthesis", "\n".join(lines))
    for categories, heading in (
        ({"fact", "preference"}, "## User preferences and confirmed personal facts"),
        ({"follow-up"}, "## Open questions and pending follow-ups"),
    ):
        notes = [item for item in events if item.get("category") in categories]
        if notes:
            text = replace_markdown_section(text, heading, "\n".join(
                f"- {item['timestamp'][:10]} ({item['category']}, user-reported) {item['text']}" for item in notes[-12:]
            ))
    corrections = [event for event in events if event.get("kind") == "correction"]
    if corrections:
        lines = [f"- [{event.get('query_id', 'NOTE')}] {event.get('text') or event.get('durable_note') or event.get('summary')}" for event in corrections[-12:]]
        text = replace_markdown_section(text, "## Corrections", "\n".join(lines))
    consultations = [event for event in events if event.get("kind") == "consultation"]
    if consultations:
        if "Complete the initial reference-driven reading and log it." in text:
            text = text.replace("- Complete the initial reference-driven reading and log it.",
                                "- No outstanding follow-ups recorded.")
        recent = []
        for event in consultations[-8:]:
            query_id = event["query_id"]
            vtag = _event_version_tag(event)
            if query_id in successors:
                recent.append(f"- {query_id}{vtag}: Superseded by {successors[query_id]} (original preserved).")
            else:
                recent.append(f"- {query_id}{vtag}: {event.get('summary') or event.get('question')}")
        recent.append("Complete records: `memory/events.jsonl` and `queries/`.")
        text = replace_markdown_section(text, "## Recent consultations", "\n".join(recent))
    latest_text = (
        f"Latest: **{latest.get('query_id', 'NOTE')}** — {latest.get('summary') or latest.get('question')}; "
        f"event `{latest['event_id']}` recorded at {latest['timestamp']}."
    )
    text = replace_managed_block(text, "<!-- LAST_EVENT_START -->", "<!-- LAST_EVENT_END -->", latest_text)
    atomic_text(path, text)


def record_provenance_event(
    profile: dict[str, Any],
    note_text: str,
    *,
    supersedes_chart_id: str | None = None,
    provenance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Append an explicit birth-record or calculation-version supersession event without altering prior events."""
    directory = chart_dir(profile["chart_id"])
    timestamp = utc_now()
    event = {
        "event_id": f"E-{timestamp}-{os.urandom(8).hex()}",
        "timestamp": timestamp,
        "kind": "correction",
        "category": None,
        "chart_id": profile["chart_id"],
        "supersedes_chart_id": supersedes_chart_id,
        "query_id": "NOTE",
        "question": "Record revision",
        "summary": textwrap.shorten(" ".join(note_text.split()), width=220, placeholder="…"),
        "durable_note": "",
        "memory_origin": "note_or_correction",
        "analysis": "",
        "reading_method": None,
        "answer": "",
        "text": note_text,
        "reference_ids": [],
        "paths": {"query_dir": None, "reading": "reading.md", "verification": None},
        "verification": None,
        "provenance": provenance,
        "update_reading": False,
        "supersedes": [],
        "evidence_sha256": None,
        "birth": profile["birth"],
        "settings": profile["settings"],
        "reading_sha256": sha(note_text, 64),
        "schema_version": SCHEMA_VERSION,
    }
    schema_check.enforce_schema("event", event, allow_legacy=False)
    events_path = directory / "memory" / "events.jsonl"
    events = read_events(events_path)
    events.append(event)
    write_events(events_path, events)
    sync_consultations(profile, events)
    return event


def log_consultation(args: argparse.Namespace) -> int:
    from tools.validate_reading import (
        generate_validated_durable_note,
        generate_validated_summary,
        validate_content,
        validate_memory_text,
    )
    chart_id = require_chart(args.chart)
    directory = chart_dir(chart_id)
    profile = load_profile(chart_id)
    query_id = valid_query_id(args.query) if args.query else "NOTE"
    query_dir = directory / "queries" / query_id if args.query else None
    if query_dir and not query_dir.is_dir():
        raise FileNotFoundError(f"Unknown query {query_id!r}; prepare it before logging")
    question = args.question
    if query_dir and (not question or args.kind == "consultation"):
        prepared_question = (query_dir / "question.txt").read_text(encoding="utf-8").strip()
        if question and question.strip() != prepared_question:
            raise ValueError("Log the exact frozen study question, or omit --question.")
        question = prepared_question
    question = question or args.kind.capitalize()
    analysis_path = Path(args.analysis) if args.analysis else query_dir / "analysis.md" if query_dir else None
    answer_path = Path(args.answer) if args.answer else query_dir / "public_answer.md" if query_dir else None
    analysis = analysis_path.read_text(encoding="utf-8") if analysis_path and args.kind == "consultation" else ""
    answer = answer_path.read_text(encoding="utf-8") if answer_path and args.kind == "consultation" else ""
    verification = None
    source_first = None
    evidence_doc = None
    provenance = None
    if args.kind == "consultation":
        if not query_dir or not analysis.strip() or not answer.strip():
            raise ValueError("A consultation requires a prepared query with completed analysis.md and public_answer.md")
        source_first = verify_source_first(query_dir, analysis)
        # Strictly bind logged question to the hash-frozen study record.
        frozen_q = source_first["study"]["question"].strip()
        if question.strip() != frozen_q:
            raise ValueError("Logged question differs from frozen study.json question; omit --question or match the frozen study.")
        question = frozen_q
        evidence_doc = load_evidence(query_dir / "evidence.json")
        verification = validate_content(
            query_dir / "evidence.json",
            analysis,
            answer,
            public_excerpts=reading_method.public_excerpts(source_first["synthesis"]),
            synthesis=source_first["synthesis"],
            method=source_first["method"],
            material_sensitivity=source_first["material_sensitivity"],
        )
        verification["verified_findings"] = source_first["findings"]
        verification["material_sensitivity"] = source_first["material_sensitivity"]
        verification["provenance"] = source_first["provenance"]
        provenance = source_first["provenance"]
        if not verification["ok"]:
            raise ValueError("Consultation validation failed; repair analysis/answer before logging: " + " | ".join(verification["errors"][:8]))
    elif args.verification:
        verification = load_json(Path(args.verification))

    text = args.text.strip()
    if args.category and args.kind != "note":
        raise ValueError("--category applies to notes only.")
    if args.kind != "consultation" and not text:
        raise ValueError("Notes and corrections require --text.")

    update_reading = args.kind == "consultation" and not args.no_reading_update
    raw_summary = args.summary.strip()
    raw_durable = args.durable.strip()

    if args.kind == "consultation" and source_first is not None:
        syn = source_first["synthesis"]
        meth = source_first["method"]
        if raw_summary:
            s_check = validate_memory_text(
                raw_summary, evidence=evidence_doc, synthesis=syn, method=meth, kind="summary",
            )
            if not s_check["ok"]:
                raise ValueError("Rejected --summary before logging: " + " | ".join(s_check["errors"][:6]))
            summary = raw_summary
        else:
            summary = generate_validated_summary(syn, meth)
        if raw_durable:
            d_check = validate_memory_text(
                raw_durable, evidence=evidence_doc, synthesis=syn, method=meth, kind="durable_note",
            )
            if not d_check["ok"]:
                raise ValueError("Rejected --durable note before logging: " + " | ".join(d_check["errors"][:6]))
            durable_note = raw_durable
        elif update_reading:
            durable_note = generate_validated_durable_note(syn, source_first["material_sensitivity"])
        else:
            durable_note = ""
        memory_origin = "verified_user_supplied" if (raw_summary or raw_durable) else "auto_from_findings"
    else:
        chart_doc = load_json(directory / "chart.json") if (directory / "chart.json").is_file() else None
        t_check = validate_memory_text(
            text, evidence=chart_doc, kind=args.kind, category=args.category,
        )
        if not t_check["ok"]:
            raise ValueError(f"Rejected {args.kind} text before logging: " + " | ".join(t_check["errors"][:6]))
        if raw_summary:
            s_check = validate_memory_text(
                raw_summary, evidence=chart_doc, kind=args.kind, category=args.category,
            )
            if not s_check["ok"]:
                raise ValueError("Rejected --summary before logging: " + " | ".join(s_check["errors"][:6]))
        if raw_durable:
            d_check = validate_memory_text(
                raw_durable, evidence=chart_doc, kind=args.kind, category=args.category,
            )
            if not d_check["ok"]:
                raise ValueError("Rejected --durable before logging: " + " | ".join(d_check["errors"][:6]))
        plain = re.sub(r"[#*_`>]+", " ", text)
        summary = raw_summary or textwrap.shorten(" ".join(plain.split()), width=220, placeholder="…")
        durable_note = raw_durable
        memory_origin = "note_or_correction"
        provenance = {
            "calculation_version": profile.get("calculation_version", CALCULATION_VERSION),
            "schema_version": SCHEMA_VERSION,
            "source_policy": source_policy.VERSION,
            "corrects_query_id": query_id if (args.kind == "correction" and query_id != "NOTE") else None,
        }

    reference_ids = sorted(set(reference_search.REFERENCE_ID.findall(analysis)))
    snapshot = evidence_doc["__query__"] if evidence_doc else profile
    timestamp = utc_now()
    supersedes = sorted({valid_query_id(value) for value in args.supersedes})
    if supersedes and (args.kind != "consultation" or args.no_reading_update or query_id in supersedes):
        raise ValueError("A cumulative consultation can only supersede a different, completed consultation.")
    event = {
        "event_id": f"E-{timestamp}-{os.urandom(8).hex()}",
        "timestamp": timestamp,
        "kind": args.kind,
        "category": args.category if args.kind == "note" else None,
        "chart_id": chart_id,
        "supersedes_chart_id": profile.get("supersedes_chart_id"),
        "query_id": query_id,
        "question": question,
        "summary": summary,
        "durable_note": durable_note,
        "memory_origin": memory_origin,
        "analysis": analysis,
        "reading_method": source_first,
        "answer": answer,
        "text": text,
        "reference_ids": reference_ids,
        "paths": {
            "query_dir": f"queries/{query_id}" if query_dir else None,
            "reading": "reading.md",
            "verification": f"queries/{query_id}/verification.json" if query_dir else None,
        },
        "verification": verification,
        "provenance": provenance,
        "update_reading": update_reading,
        "supersedes": supersedes,
        "evidence_sha256": sha(evidence_doc, 64) if evidence_doc else None,
        "birth": snapshot["birth"],
        "settings": snapshot["settings"],
        "reading_sha256": sha(answer or text, 64),
        "schema_version": SCHEMA_VERSION,
    }
    schema_check.enforce_schema("event", event, allow_legacy=False)
    events_path = directory / "memory" / "events.jsonl"
    events = read_events(events_path)
    completed = {old["query_id"] for old in events
                 if old.get("kind") == "consultation" and old.get("update_reading")}
    if not set(supersedes) <= completed:
        raise ValueError("Superseded readings must be completed cumulative readings for this chart.")
    payload_fields = ["kind", "category", "chart_id", "query_id", "question", "summary", "durable_note", "analysis", "reading_method", "answer", "text", "reference_ids", "reading_sha256", "update_reading"]
    duplicate = next((old for old in events if old.get("supersedes", []) == supersedes
                      and all(old.get(key) == event.get(key) for key in payload_fields)), None)
    if duplicate:
        event = duplicate
    elif args.kind == "consultation" and any(old.get("kind") == "consultation" and old.get("query_id") == query_id for old in events):
        raise ValueError(f"{query_id} already has a different logged payload; use a correction event rather than rewriting consultation history")
    else:
        events.append(event)
        write_events(events_path, events)
    sync_consultations(profile, events)
    update_global_memory()
    print(("Already logged: " if duplicate else "Logged consultation event: ") + event["event_id"])
    print(f"Events: {events_path}")
    if event.get("update_reading"):
        print(f"Reading: {directory / 'reading.md'}")
    return 0


def sync_consultations(profile: dict[str, Any], events: list[dict[str, Any]]) -> None:
    """Replay committed events when a process stopped before publishing its views."""
    if not events:
        return
    directory = chart_dir(profile["chart_id"])
    state_path = directory / "state.json"
    state = load_json(state_path) if state_path.is_file() else {}
    last_id = (state.get("last_event") or {}).get("event_id")
    committed = next((i + 1 for i, item in enumerate(events) if item["event_id"] == last_id), 0)
    if not (directory / "reading.md").is_file() and any(event.get("update_reading") for event in events):
        committed = 0
    if committed == len(events):
        return
    for event in events[committed:]:
        query_id = event["query_id"]
        if event.get("kind") == "consultation" and query_id != "NOTE":
            query = directory / "queries" / valid_query_id(query_id)
            atomic_json(query / "event.json", event)
            if event.get("verification") is not None:
                atomic_json(query / "verification.json", event["verification"])
        if event.get("update_reading"):
            append_reading(directory, query_id, event["answer"], event.get("supersedes", []))
    latest = events[-1]
    update_chart_memory(profile, events, latest)
    atomic_json(state_path, {
        "event_count": len(events),
        "queries_completed": len({item["query_id"] for item in events if item["kind"] == "consultation"}),
        "last_event": {key: latest[key] for key in ("event_id", "timestamp", "query_id", "summary")},
    })


def update_global_memory() -> None:
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in sorted(CHARTS.glob("*/profile.json")) if CHARTS.exists() else []:
        try:
            profile = load_json(path)
            state_path = path.parent / "state.json"
            state = load_json(state_path) if state_path.is_file() else {}
            last = state.get("last_event") or {}
            rows.append((profile, state, last))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
    active = active_chart_id()
    lines = [
        "# Personal astrology workspace memory", "",
        "Run `./astro context` before every new user message. This file is a router; each chart has a curated `MEMORY.md` and complete append-only history.", "",
        f"Active chart: `{active or 'none'}`", "", "## Cached charts", "",
    ]
    if not rows:
        lines.append("- No charts have been created yet.")
    for profile, state, last in rows:
        birth = profile["birth"]
        lines.append(
            f"- `{profile['chart_id']}` — {birth['name']}; {birth['local_datetime']}, {birth['place']}; "
            f"{state.get('queries_completed', 0)} logged consultations; last interaction {last.get('timestamp', 'never')}."
        )
    lines += [
        "", "## Operating rule", "",
        "Use only the active chart's memory for that native. Read earlier queries selectively when relevant; do not mix one person's facts or synthesis into another chart.",
    ]
    atomic_text(WORKSPACE / "MEMORY.md", "\n".join(lines) + "\n")


def pending_queries(directory: Path) -> list[Path]:
    completed = {event["query_id"] for event in read_events(directory / "memory" / "events.jsonl")
                 if event["kind"] == "consultation"}
    return sorted((path for path in (directory / "queries").glob("Q*")
                   if re.fullmatch(r"Q[0-9]{4,}", path.name)
                   and (path / "question.txt").is_file()
                   and path.name not in completed),
                  key=lambda path: int(path.name[1:]))


def remember_turn(args: argparse.Namespace) -> int:
    from tools.validate_reading import validate_memory_text
    question, response = args.question.strip(), args.response.strip()
    if not question or not response:
        raise ValueError("Both the user message and the response are required.")
    chart_id = require_chart(args.chart) if args.chart else None
    check_chart_id = chart_id or active_chart_id()
    chart_doc = None
    latest_syn = None
    latest_meth = None
    if check_chart_id:
        cpath = chart_dir(check_chart_id) / "chart.json"
        if cpath.is_file():
            chart_doc = load_json(cpath)
        ev_rows = read_events(chart_dir(check_chart_id) / "memory" / "events.jsonl")
        for old in reversed(ev_rows):
            if old.get("kind") == "consultation" and isinstance(old.get("reading_method"), dict):
                latest_syn = old["reading_method"].get("synthesis")
                latest_meth = old["reading_method"].get("method")
                break
    # Validate response against chart mechanics, fatalism, fabricated identity, and (when chart-bound) finding windows.
    is_intake_prompt = bool(re.search(
        r"\b(?:birth\s+(?:date|time|place|details)|shall\s+i|would\s+you\s+like\s+me\s+to|could\s+you\s+(?:share|confirm))\b",
        response,
        re.IGNORECASE,
    ))
    use_finding_gate = bool(chart_id and latest_syn and not is_intake_prompt)
    mcheck = validate_memory_text(
        response,
        evidence=chart_doc if chart_id else None,
        synthesis=latest_syn if use_finding_gate else None,
        method=latest_meth if use_finding_gate else None,
        kind="summary" if use_finding_gate else "turn_response",
    )
    if not mcheck["ok"]:
        raise ValueError("Rejected turn response before saving memory: " + " | ".join(mcheck["errors"][:6]))
    path = WORKSPACE / "turns.jsonl"
    events = read_events(path)
    item = {"question": question, "answer": response, "chart_id": chart_id}
    if events and all(events[-1].get(key) == value for key, value in item.items()):
        print("Turn already recorded.")
        return 0
    events.append({
        **item,
        "timestamp": utc_now(),
        "kind": "turn",
        "calculation_version": CALCULATION_VERSION,
        "source_policy": source_policy.VERSION,
    })
    write_events(path, events)
    print("Turn recorded.")
    return 0


def show_history(args: argparse.Namespace) -> int:
    if args.global_turns and args.chart:
        raise ValueError("Use either --global or --chart.")
    if args.global_turns:
        events = [event for event in read_events(WORKSPACE / "turns.jsonl") if not event.get("chart_id")]
    else:
        chart_id = require_chart(args.chart)
        events = read_events(chart_dir(chart_id) / "memory" / "events.jsonl")
        events += [event for event in read_events(WORKSPACE / "turns.jsonl") if event.get("chart_id") == chart_id]
        events.sort(key=lambda event: event["timestamp"])
    if args.query:
        valid_query_id(args.query)
        events = [event for event in events if event.get("query_id") == args.query]
    if args.search:
        terms = args.search.casefold().split()
        events = [event for event in events
                  if all(term in json.dumps(event, ensure_ascii=False).casefold() for term in terms)]
    if not args.full:
        fields = ("timestamp", "kind", "chart_id", "query_id", "question", "summary")
        events = [{key: event[key] for key in fields if key in event} for event in events]
    print(json.dumps(events[-args.limit:], ensure_ascii=False, indent=2))
    return 0


def show_context(args: argparse.Namespace) -> int:
    selected = args.chart or active_chart_id()
    if selected:
        profile = load_profile(selected)
        sync_consultations(profile, read_events(chart_dir(selected) / "memory" / "events.jsonl"))
    update_global_memory()
    print((WORKSPACE / "MEMORY.md").read_text(encoding="utf-8"))
    turns = [event for event in read_events(WORKSPACE / "turns.jsonl")
             if event.get("chart_id") in (None, selected)]
    if turns:
        print("Recent intake and follow-up messages. Use history for the full text.")
        for event in turns[-6:]:
            print(f"- {event['timestamp']}: {textwrap.shorten(event['question'], width=220, placeholder='…')}"
                  f" — {textwrap.shorten(event['answer'], width=240, placeholder='…')}")
    if not args.chart and not active_chart_id():
        print("\nNo active chart yet. Ask for birth details, then run './astro create ...'.")
        return 0
    chart_id = require_chart(args.chart)
    print("\n" + "=" * 72 + "\n")
    print((chart_dir(chart_id) / "MEMORY.md").read_text(encoding="utf-8"))
    pending = pending_queries(chart_dir(chart_id))
    if pending:
        print("Pending queries (resume or address before repeating):")
        for path in pending[-8:]:
            stage = "evidence ready" if (path / "evidence.json").is_file() else "source study"
            print(f"- {path.name} ({stage}): {(path / 'question.txt').read_text(encoding='utf-8').strip()}")
    return 0


def activate_chart(args: argparse.Namespace) -> int:
    chart_id = require_chart(args.chart)
    atomic_text(WORKSPACE / "active_chart", chart_id + "\n")
    update_global_memory()
    print(f"Active chart: {chart_id}")
    return 0


def list_charts() -> int:
    update_global_memory()
    rows = []
    for path in sorted(CHARTS.glob("*/profile.json")) if CHARTS.exists() else []:
        profile = load_json(path)
        state_path = path.parent / "state.json"
        state = load_json(state_path) if state_path.is_file() else {}
        rows.append({
            "chart_id": profile["chart_id"], "name": profile["birth"]["name"],
            "birth": profile["birth"]["local_datetime"], "place": profile["birth"]["place"],
            "sections": profile.get("section_count"), "errors": profile.get("computation_error_count"),
            "queries_completed": state.get("queries_completed", 0),
            "active": profile["chart_id"] == active_chart_id(),
        })
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


def status() -> int:
    from engine.derived_facts import inspect_engine_installation
    info = inspect_engine_installation()
    sources = []
    index_ok = False
    reference_error = None
    try:
        sources = reference_search.source_manifest()
        index_ok = bool(reference_search.current_index_count(reference_search.DEFAULT_DB, sources))
        if not set(reference_search.APPROVED_BOOKS) <= {source["code"] for source in sources}:
            index_ok = False
    except (OSError, ValueError, RuntimeError) as exc:
        reference_error = str(exc)
    result = {
        "ok": bool(info["runtime_verified"] and index_ok),
        "compute_ready": info["runtime_verified"],
        "reference_index_ready": index_ok,
        "reference_error": reference_error,
        "python": sys.version.split()[0],
        "pyjhora": info["distribution_version"],
        "pyjhora_runtime": info["runtime_version"],
        "swiss_ephemeris_binding": info["swiss_ephemeris_version"],
        "pyjhora_revision_verified": info["revision_matches_baseline"],
        "pyjhora_commit_expected": PYJHORA_COMMIT,
        "pyjhora_commit_installed": info["source_commit_installed"],
        "installation_attestation": info["installation_attestation"],
        "runtime_failures": info["runtime_failures"],
        "calculation_version": CALCULATION_VERSION,
        "schema_version": SCHEMA_VERSION,
        "ephemeris": info["ephemeris_ok"],
        "ephemeris_sha256_verified": info["ephemeris_ok"],
        "ephemeris_digests": info["ephemeris_digests"],
        "reference_books": len(sources),
        "reference_index": str(reference_search.DEFAULT_DB),
        "workspace": str(WORKSPACE),
        "active_chart": active_chart_id(),
        "cached_charts": len(list(CHARTS.glob("*/profile.json"))) if CHARTS.exists() else 0,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


def add_birth_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--name", default="Native")
    parser.add_argument("--date", required=True)
    parser.add_argument("--time", help="Birth time HH:MM[:SS]; may be omitted only with --time-accuracy unknown or --time-range")
    parser.add_argument("--place")
    parser.add_argument("--lat", type=float)
    parser.add_argument("--lon", type=float)
    parser.add_argument("--tz", help="UTC offset at birth, e.g. +05:30 or -4; never a present-day substitute")
    parser.add_argument("--timezone", help="IANA zone, e.g. Asia/Kolkata or America/New_York")
    parser.add_argument("--gender", choices=["unspecified", "male", "female"], default="unspecified")
    parser.add_argument("--time-accuracy", choices=["exact", "stated", "approximate", "unknown", "rectified"], default="stated")
    parser.add_argument("--uncertainty-minutes", type=float,
                        help="Recorded symmetric uncertainty ±N minutes around --time")
    parser.add_argument("--time-range",
                        help="Recorded birth-time interval START,END in HH:MM[:SS] (e.g. 10:15,10:45)")
    parser.add_argument("--rectification-record",
                        help="JSON file with candidate_times, anchoring_events, rejected_alternatives, and holdout_events")
    parser.add_argument("--accept-place", action="store_true", help="Accept the first geocoder candidate after inspecting it")
    parser.add_argument("--fold", type=int, choices=[0, 1], help="Required for a repeated local time: 0=first occurrence, 1=second")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Personal, reference-driven Vedic astrology workspace")
    sub = parser.add_subparsers(dest="command", required=True)
    birth = sub.add_parser("birth", help="Resolve a birth record without computing or writing a chart")
    add_birth_arguments(birth)
    birth.set_defaults(func=preview_birth)
    remember = sub.add_parser("remember", help="Record a turn that did not produce a consultation")
    remember.add_argument("--chart", help="Associate this turn with a specific native")
    remember.add_argument("--question", required=True)
    remember.add_argument("--response", required=True)
    remember.set_defaults(func=remember_turn)
    history = sub.add_parser("history", help="Retrieve exact earlier consultations or intake turns")
    history.add_argument("--chart")
    history.add_argument("--global", dest="global_turns", action="store_true")
    history.add_argument("--query")
    history.add_argument("--search")
    history.add_argument("--full", action="store_true")
    history.add_argument("--limit", type=int, choices=range(1, 51), default=10)
    history.set_defaults(func=show_history)
    create = sub.add_parser("create", help="Compute and permanently cache a new natal chart")
    add_birth_arguments(create)
    create.add_argument("--ayanamsa", default="LAHIRI")
    create.add_argument("--mean-nodes", action="store_true")
    create.add_argument("--now", help="Initial reference date; default today")
    create.add_argument("--force", action="store_true", help="Recompute the identical chart while retaining consultation history and memory")
    create.add_argument("--supersedes-chart", help="Record explicit supersession of an earlier chart when birth details are corrected")
    create.set_defaults(func=create_chart)
    study = sub.add_parser("study", help="Start a consultation with classical research before chart evidence")
    study.add_argument("--chart")
    study.add_argument("--question", required=True)
    study.add_argument("--topic", choices=list(topic_catalog()))
    study.add_argument("--date", help="Reference date YYYY-MM-DD")
    study.add_argument("--start", help="Timing-window start YYYY-MM-DD")
    study.add_argument("--end", help="Timing-window end YYYY-MM-DD")
    study.add_argument("--birth-margin-minutes", type=int,
                       help="Override symmetric birth uncertainty margin ±N minutes (1–720)")
    study.add_argument("--birth-time-range",
                       help="Override birth-time interval START,END in HH:MM[:SS] (e.g. 10:15,10:45)")
    study.set_defaults(func=study_query)
    source = sub.add_parser("source", help="Open and register complete reference passages for a study")
    source.add_argument("--chart")
    source.add_argument("--query", required=True)
    source.add_argument("refs", nargs="+")
    source.set_defaults(func=open_study_sources)
    prepare = sub.add_parser("prepare", help="Verify the source-based method and prepare chart evidence")
    prepare.add_argument("--chart")
    prepare.add_argument("--query", required=True)
    prepare.add_argument("--recompute-context", action="store_true")
    prepare.set_defaults(func=prepare_query)
    revise = sub.add_parser("revise", help="Reopen a study for recorded method revision while retaining prior plan and reason")
    revise.add_argument("--chart")
    revise.add_argument("--query", required=True)
    revise.add_argument("--reason", required=True, help="Why the study is being revised (stored in audit ledger)")
    revise.add_argument("--add-topic", action="append", default=[], help="Optional extra domain facet to add")
    revise.add_argument("--start", help="Optional revised timing-window start YYYY-MM-DD")
    revise.add_argument("--end", help="Optional revised timing-window end YYYY-MM-DD")
    revise.set_defaults(func=revise_study)
    book_q = sub.add_parser("book-query", help="Structured classical rule retrieval (frame, conditions, exceptions, anchor)")
    book_q.add_argument("query")
    book_q.add_argument("--topic", choices=list(topic_catalog()))
    book_q.add_argument("--phase", choices=["foundation", "application", "qualification", "timing", "comparison"])
    book_q.add_argument("--book", action="append", choices=list(reference_search.APPROVED_BOOKS))
    book_q.add_argument("--verified-only", action="store_true")
    book_q.add_argument("--no-exceptions", action="store_true")
    book_q.add_argument("--expand-neighbors", action="store_true")
    book_q.add_argument("--limit", type=int, default=5)
    book_q.set_defaults(func=book_query_cmd)
    chart_q = sub.add_parser("chart-query", help="Compact frame-aware chart retrieval and capability discovery")
    chart_q.add_argument("--chart")
    chart_q.add_argument("--computation", help="Read a separate data-only computation snapshot")
    chart_q.add_argument("--query", help="Optional Q0001 evidence pack")
    chart_q.add_argument("--dated", action="store_true", help="Read query's dated context")
    chart_q.add_argument("--frame", default="D1", help="D1/lagna, moon/chandra, sun/surya, D9/navamsa, D10/dasamsa, ...")
    chart_q.add_argument("--date", help="Target YYYY-MM-DD for period/transit lookup")
    chart_q.add_argument("--start", help="Interval start YYYY-MM-DD")
    chart_q.add_argument("--end", help="Interval end YYYY-MM-DD")
    chart_q.add_argument("--page", type=int, default=1, help="Page number; pages after the first require --snapshot")
    chart_q.add_argument("--cursor", help="Resume with the returned snapshot/filter-bound continuation token")
    chart_q.add_argument("--snapshot", help="Require this exact source SHA-256")
    chart_q.add_argument("--max-bytes", type=int, default=131072, help="Maximum JSON response bytes; never silently truncate")
    chart_q.add_argument("--expand-competing", action="store_true", help="Include competing frame (e.g. Moon vs Lagna)")
    chart_q.add_argument("--expand-counter", action="store_true", help="Include counter-indications / Vedha / combustion")
    chart_q.add_argument("--discover", action="store_true", help="List supported factors, frames, aliases, and date rules")
    chart_q.add_argument("factors", nargs="*")
    chart_q.set_defaults(func=chart_query_cmd)
    extract = sub.add_parser("extract", help="Extract exact paths from the canonical chart or a query evidence pack")
    extract.add_argument("--chart")
    extract.add_argument("--computation", help="Read a separate data-only computation snapshot")
    extract.add_argument("--query", help="Optional Q0001 evidence pack")
    extract.add_argument("--dated", action="store_true", help="Read the query's dated context")
    extract.add_argument("--snapshot", help="Require this exact source SHA-256")
    extract.add_argument("--max-bytes", type=int, default=131072, help="Maximum JSON response bytes; never silently truncate")
    extract.add_argument("--discover", action="store_true", help="List supported fields, aliases, frames, and date rules")
    extract.add_argument("paths", nargs="*")
    extract.set_defaults(func=extract_value)
    browser = sub.add_parser("data", help="Browse every computed JSON field with exact pointers and byte-bounded pages")
    browser.add_argument("--chart")
    browser.add_argument("--computation", help="Read a separate data-only computation snapshot")
    browser.add_argument("--query", help="Optional prepared query snapshot")
    browser.add_argument("--dated", action="store_true", help="Read the query's dated context")
    browser.add_argument("--pointer", default="", help="RFC 6901 JSON pointer; empty string is root")
    browser.add_argument("--mode", choices=("children", "value"), default="children")
    browser.add_argument("--snapshot", help="Require the exact source SHA-256")
    browser.add_argument("--cursor", help="Resume the preceding children page with unchanged options")
    browser.add_argument("--limit", type=int, default=50)
    browser.add_argument("--max-bytes", type=int, default=16384)
    browser.set_defaults(func=browse_snapshot)
    inv = sub.add_parser("inventory", help="List all registered outputs and distinguish stored, missing and failed computations")
    inv.add_argument("--catalog", action="store_true")
    inv.add_argument("--techniques", action="store_true")
    inv.add_argument("--family", choices=("dasha","varga","strength","festival"))
    inv.add_argument("--chart")
    inv.add_argument("--query")
    inv.add_argument("--dated", action="store_true")
    inv.add_argument("--computation")
    inv.add_argument("--snapshot")
    inv.add_argument("--max-bytes", type=int, default=65536)
    inv.set_defaults(func=inventory_cmd)
    compute = sub.add_parser("compute-data", help="Create a separate data-only snapshot without a reading or reference index")
    compute.add_argument("--chart")
    compute.add_argument("--sections", required=True, help="Comma-separated registered section names")
    compute.add_argument("--now", required=True, help="Explicit reference date")
    compute.add_argument("--running-depth", type=int, choices=range(1, 7), default=3)
    compute.add_argument("--max-depth", type=int, choices=range(2, 7), default=4)
    compute.add_argument("--transit")
    compute.add_argument("--fine-dasha", nargs=2, metavar=("START", "END"))
    compute.add_argument("--transit-search", action="append")
    compute.add_argument("--search-window", nargs=2, metavar=("START", "END"))
    from engine.specialist_registry import add_options
    add_options(compute)
    compute.set_defaults(func=compute_data)
    include = sub.add_parser("include", help="Add an exact path to a pending query's evidence")
    include.add_argument("--chart")
    include.add_argument("--query", required=True)
    include.add_argument("--dated", action="store_true")
    include.add_argument("paths", nargs="+")
    include.set_defaults(func=extend_evidence)
    verify = sub.add_parser("validate", help="Validate a prepared analysis and plain-English answer")
    verify.add_argument("--chart")
    verify.add_argument("--query", required=True)
    verify.add_argument("--skip-mechanical", action="store_true")
    verify.set_defaults(func=validate_query)
    log = sub.add_parser("log", help="Atomically log a consultation and update the cumulative reading")
    log.add_argument("--chart")
    log.add_argument("--query", help="Q0001 for a prepared consultation")
    log.add_argument("--kind", choices=["consultation", "note", "correction"], default="consultation")
    log.add_argument("--category", choices=["fact", "preference", "follow-up"])
    log.add_argument("--question")
    log.add_argument("--analysis", help="Internal analysis Markdown file")
    log.add_argument("--answer", help="Plain-English public answer Markdown file")
    log.add_argument("--summary", default="")
    log.add_argument("--durable", default="", help="One concise durable finding or confirmed correction")
    log.add_argument("--text", default="", help="Text for a note/correction event")
    log.add_argument("--verification", help="Verification JSON report")
    log.add_argument("--supersedes", action="append", default=[],
                     help="Mark an earlier cumulative query as superseded; repeat for multiple readings")
    log.add_argument("--no-reading-update", action="store_true", help="Honour a chat-only/separate-file request")
    log.set_defaults(func=log_consultation)
    context = sub.add_parser("context", help="Read global and active-chart memory before a new message")
    context.add_argument("--chart")
    context.set_defaults(func=show_context)
    activate = sub.add_parser("activate", help="Select a cached chart")
    activate.add_argument("--chart", required=True)
    activate.set_defaults(func=activate_chart)
    charts = sub.add_parser("charts", help="List cached charts")
    charts.set_defaults(func=lambda _: list_charts())
    status_parser = sub.add_parser("status", help="Check installation, ephemeris, references and cache")
    status_parser.set_defaults(func=lambda _: status())
    return parser


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    try:
        if argv and argv[0] == "refs":
            return reference_search.main(argv[1:])
        parser = build_parser()
        args = parser.parse_args(argv)
        with workspace_lock(WORKSPACE):
            for backup in CHARTS.glob(".*.backup"):
                destination = chart_dir(backup.name[1:-7])
                if destination.exists():
                    shutil.rmtree(backup)
                else:
                    os.replace(backup, destination)
            return int(args.func(args) or 0)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    local_venv = ROOT / ".venv"
    local_python = local_venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if local_python.is_file() and Path(sys.prefix).resolve() != local_venv.resolve():
        raise SystemExit(subprocess.call([local_python, __file__, *sys.argv[1:]]))
    raise SystemExit(main())

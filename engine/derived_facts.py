"""Authoritative Jyotish derived calculations, boundary normalization, and engine provenance.

Centralizes calculations that previously had conflicting inline vs. section views:
- Traditional Parashari Navamsa (D9) sign and within-D9 degree (matches vargas.D9).
- Classical combustion (Astangata) per BPHS Ch. 7 vv. 28–30 (BPHS1:L000553) and
  Phaladeepika Ch. 2 v. 36 (PHALA:L000230), with alternate upstream library result
  preserved separately and never mixed into headline flags.
- D60 Shashtiamsa index normalization across 0–59 (baseline/patched) and 1–60 (upstream 5.0.2).
- Complete engine, ephemeris-digest, Swiss-flag, and convention provenance record.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import sys
from pathlib import Path
from typing import Any

from engine.config import (
    CALCULATION_VERSION,
    DEFAULT_COMBUSTION_RULE,
    DEFAULT_DASHA_YEAR_MODE,
    DEFAULT_TITHI_END_METHOD,
    EPHEMERIS_FILES,
    EPHEMERIS_SHA256,
    PYJHORA_COMMIT,
    PYJHORA_VERSION,
    SWISSEPH_PACKAGE,
)

RAASI_NAMES = [
    "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
]

# Classical combustion orbs (degrees of minimal ecliptic elongation from the Sun).
# Verified against supplied corpus:
#   - BPHS Vol. 1, Ch. 7, Shlokas 28–30 (BPHS1:L000553)
#   - Phaladeepika, Ch. 2, Verse 36 (PHALA:L000230)
COMBUSTION_ORBS_DIRECT: dict[str, float] = {
    "Moon": 12.0,
    "Mars": 17.0,
    "Mercury": 14.0,
    "Jupiter": 11.0,
    "Venus": 10.0,
    "Saturn": 15.0,
}
COMBUSTION_ORBS_RETROGRADE: dict[str, float] = {
    "Mercury": 12.0,
    "Venus": 8.0,
}
COMBUSTION_RULE_SOURCES = ["BPHS1:L000553", "PHALA:L000230"]
CAZIMI_MAX_DEG = 17.0 / 60.0  # 0°17' — non-Parashari informational field only.


def angular_separation(lon_a: float, lon_b: float) -> float:
    """Minimal unsigned ecliptic arc in [0, 180] degrees."""
    diff = abs(float(lon_a) - float(lon_b)) % 360.0
    return min(diff, 360.0 - diff)


def traditional_varga_position(longitude: float, factor: int) -> dict[str, Any]:
    """Compute continuous traditional Parashari D9 / D10 sign and within-varga degree.

    For D9 (Navamsa): each 3°20' segment maps sequentially along the zodiac wheel
    (fire signs from Aries, earth from Capricorn, air from Libra, water from Cancer —
    mathematically identical to `int((lon % 360) * 9 / 30) % 12`), and the within-D9
    degree scales linearly across each 3°20' arc: `((lon % 30) * 9) % 30`.

    For D10 (Dasamsa): each 3° segment counts from the same sign in odd signs
    (0-based even sign_index: Aries=0, Gemini=2, ...) and from the 9th sign in even
    signs (0-based odd sign_index: Taurus=1, Cancer=3, ...); within-D10 degree is
    `((lon % 30) * 10) % 30`.
    """
    lon = float(longitude) % 360.0
    sign_idx = int(lon // 30.0) % 12
    deg_in_sign = lon - sign_idx * 30.0
    scaled = deg_in_sign * int(factor)
    part = min(int(factor) - 1, max(0, int(scaled // 30.0)))
    within_deg = scaled - part * 30.0
    if within_deg >= 30.0:
        within_deg = 29.9999

    if factor == 9:
        start_sign = (0, 9, 6, 3)[sign_idx % 4]
        varga_sign = (start_sign + part) % 12
        method = "parashari_d9_traditional"
    elif factor == 10:
        start_sign = sign_idx if (sign_idx % 2 == 0) else (sign_idx + 8) % 12
        varga_sign = (start_sign + part) % 12
        method = "parashari_d10_traditional"
    else:
        raise ValueError(f"Unsupported direct varga helper factor: D{factor}")

    varga_lon = varga_sign * 30.0 + within_deg
    return {
        "sign_index": varga_sign,
        "sign": RAASI_NAMES[varga_sign],
        "degree": round(within_deg, 3),
        "longitude": round(varga_lon, 3),
        "segment_index": part,
        "method": method,
    }


def authoritative_navamsa(longitude: float, drik_module: Any = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return `(navamsa, library_navamsa)` with consistent within-D9 degree.

    `drik.navamsa_from_long(lon)` in PyJHora 5.0 and 5.0.2 returns `[d9_sign, d1_deg_in_sign]`,
    preserving the natal within-sign degree rather than scaling into the 3°20' Navamsa arc.
    Both returned dicts expose `degree` from the authoritative traditional D9 calculation
    (matching `vargas.D9.planets[planet].degree`), while recording the raw upstream second
    element under `upstream_natal_degree_passthrough` purely for diagnostic audit.
    """
    d9 = traditional_varga_position(longitude, 9)
    navamsa = {
        "sign_index": d9["sign_index"],
        "sign": d9["sign"],
        "degree": d9["degree"],
        "longitude": d9["longitude"],
        "pada_index": d9["segment_index"] + 1,
        "method": d9["method"],
        "source": "traditional_d9_divisional",
    }
    lib_info: dict[str, Any] = {
        "sign_index": d9["sign_index"],
        "sign": d9["sign"],
        "degree": d9["degree"],
        "method": d9["method"],
        "source": "drik.navamsa_from_long (sign corroborated; degree from traditional D9)",
    }
    try:
        if drik_module is None:
            from jhora.panchanga import drik as drik_module
        raw = drik_module.navamsa_from_long(float(longitude))
        if isinstance(raw, (list, tuple)) and len(raw) >= 2:
            lib_sign = int(raw[0]) % 12
            lib_info["sign_index"] = lib_sign
            lib_info["sign"] = RAASI_NAMES[lib_sign]
            lib_info["sign_agrees_with_d9"] = (lib_sign == d9["sign_index"])
            lib_info["upstream_natal_degree_passthrough"] = round(float(raw[1]), 4)
    except Exception as exc:
        lib_info["library_check_error"] = str(exc)
    return navamsa, lib_info


def evaluate_combustion(
    planet_name: str,
    planet_lon: float | None,
    sun_lon: float | None,
    is_retrograde: bool | None,
    library_is_combust: bool | None = None,
    *,
    rule: str = DEFAULT_COMBUSTION_RULE,
) -> dict[str, Any]:
    """Evaluate classical combustion (Astangata) with complete provenance and conflict flags."""
    if planet_name == "Sun":
        return {
            "evaluated": False,
            "is_combust": False,
            "combust_per_standard_orb": False,
            "selected_rule": rule,
            "rule_refs": list(COMBUSTION_RULE_SOURCES),
            "note": "The Sun is the combustion reference body and is never combust.",
        }
    if planet_name in ("Rahu", "Ketu"):
        return {
            "evaluated": False,
            "is_combust": False,
            "combust_per_standard_orb": False,
            "selected_rule": rule,
            "rule_refs": list(COMBUSTION_RULE_SOURCES),
            "note": "Lunar nodes (Rahu and Ketu) are excluded from classical BPHS combustion orbs.",
        }
    if planet_name not in COMBUSTION_ORBS_DIRECT or planet_lon is None or sun_lon is None:
        return {
            "evaluated": False,
            "is_combust": None,
            "combust_per_standard_orb": None,
            "selected_rule": rule,
            "rule_refs": list(COMBUSTION_RULE_SOURCES),
            "note": "Planet or Sun longitude unavailable.",
        }

    sep = angular_separation(planet_lon, sun_lon)
    sep_rounded = round(sep, 4)
    retro = bool(is_retrograde)
    uses_retro_orb = retro and planet_name in COMBUSTION_ORBS_RETROGRADE
    threshold = COMBUSTION_ORBS_RETROGRADE[planet_name] if uses_retro_orb else COMBUSTION_ORBS_DIRECT[planet_name]
    # Evaluate threshold against full-precision separation so exact boundary tests are faithful.
    derived = bool(sep <= threshold)
    mismatch = bool(library_is_combust != derived) if library_is_combust is not None else False
    return {
        "evaluated": True,
        "angular_distance_from_sun": sep_rounded,
        "units": "deg",
        "motion": "retrograde" if retro else "direct",
        "is_retrograde": retro,
        "selected_rule": rule,
        "rule_refs": list(COMBUSTION_RULE_SOURCES),
        "threshold_deg": threshold,
        "standard_orb_deg": threshold,
        "orb_variant": "retrograde-reduced" if uses_retro_orb else "standard",
        "is_combust": derived,
        "combust_per_standard_orb": derived,
        "library_is_combust": library_is_combust,
        "library_vs_standard_mismatch": mismatch,
        "cazimi_within_17_arcmin": bool(sep <= CAZIMI_MAX_DEG),
        "cazimi_tradition_note": "Informational non-Parashari flag (not part of BPHS1:L000553).",
    }


def compute_d60_index_zero_based(degree_in_sign: float, sign_index: int, odd_signs=(0, 2, 4, 6, 8, 10)) -> int:
    """Compute canonical 0-based Shashtiamsa (D60) deity index in 0..59.

    Each sign of 30° divides into sixty 0.5° parts (`part = clamp(floor(deg * 2), 0, 59)`):
    - Odd zodiac signs (0-based 0=Aries, 2=Gemini, 4=Leo, 6=Libra, 8=Sagittarius, 10=Aquarius):
      forward counting 0..59 (Ghora=0 in [0.0°, 0.5°), Indurekha=59 in [29.5°, 30.0°)).
    - Even zodiac signs (0-based 1=Taurus, 3=Cancer, 5=Virgo, 7=Scorpio, 9=Capricorn, 11=Pisces):
      reverse counting 59..0 (Indurekha=59 in [0.0°, 0.5°), Ghora=0 in [29.5°, 30.0°)).
    """
    deg = max(0.0, min(29.9999999, float(degree_in_sign)))
    sign = int(sign_index) % 12
    part = min(59, max(0, int(deg * 2.0)))
    if sign in odd_signs:
        return part
    return 59 - part


def normalize_upstream_d60_index(raw_index: int, *, index_base: str = "one_based") -> int:
    """Normalize an upstream D60 index (1..60 or 0..59) to canonical 0..59 at a named boundary."""
    idx = int(raw_index)
    if index_base == "one_based":
        if not 1 <= idx <= 60:
            raise ValueError(f"Expected 1-based D60 ruler index in 1..60, got {idx}")
        return idx - 1
    if index_base == "zero_based":
        if not 0 <= idx <= 59:
            raise ValueError(f"Expected 0-based D60 ruler index in 0..59, got {idx}")
        return idx
    raise ValueError(f"Unknown D60 index_base: {index_base!r}")


def resolve_d60_deity(degree_in_sign: float, sign_index: int, const_mod: Any) -> dict[str, Any]:
    """Return canonical D60 deity entry with 0-based index, 1-based amsa, name, nature, and parity."""
    odd_signs = tuple(getattr(const_mod, "odd_signs", (0, 2, 4, 6, 8, 10)))
    idx0 = compute_d60_index_zero_based(degree_in_sign, sign_index, odd_signs=odd_signs)
    names = const_mod.amsa_rulers[60]
    kroora = set(getattr(const_mod, "shashti_amsa_rulers_kroora", ()))
    soumya = set(getattr(const_mod, "shashti_amsa_rulers_soumya", ()))
    is_odd = (int(sign_index) % 12) in odd_signs
    part = min(59, max(0, int(max(0.0, min(29.9999999, float(degree_in_sign))) * 2.0)))
    return {
        "deity": str(names[idx0]),
        "deity_index": idx0,
        "amsa_number_1based": idx0 + 1,
        "half_degree_segment": part + 1,
        "counting_direction": "forward" if is_odd else "reverse",
        "nature": (
            "kroora (cruel)" if idx0 in kroora
            else ("soumya (gentle)" if idx0 in soumya else "unclassified")
        ),
    }


def inspect_engine_installation() -> dict[str, Any]:
    """Inspect installed PyJHora, Swiss Ephemeris, commit marker, and ephemeris SHA-256 digests."""
    dist_version = None
    try:
        dist_version = importlib.metadata.version("PyJHora")
    except importlib.metadata.PackageNotFoundError:
        dist_version = None

    runtime_version = None
    jhora_origin = None
    try:
        import jhora
        jhora_origin = Path(jhora.__path__[0])
        runtime_version = getattr(jhora, "__version__", None)
        if not runtime_version:
            import jhora._package_info as pi
            runtime_version = str(getattr(pi, "version", "unknown"))
        else:
            runtime_version = str(runtime_version)
    except Exception:
        runtime_version = None

    swiss_version = None
    try:
        swiss_version = importlib.metadata.version("pyswisseph")
    except importlib.metadata.PackageNotFoundError:
        swiss_version = None

    from engine.installation_integrity import verify_manifest, runtime_failures
    try:
        import swisseph as swe
        swiss_module = swe.__file__
    except Exception:
        swiss_module = None
    attestation = verify_manifest(sys.prefix, jhora_origin, swiss_module, PYJHORA_COMMIT)
    installed_commit = attestation.get("commit")

    ephemeris_ok: dict[str, bool] = {}
    ephemeris_digests: dict[str, dict[str, Any]] = {}
    if jhora_origin is not None:
        folder = jhora_origin / "data" / "ephe"
        for name, expected_size in EPHEMERIS_FILES.items():
            path = folder / name
            if path.is_file():
                actual_size = path.stat().st_size
                actual_sha = hashlib.sha256(path.read_bytes()).hexdigest()
                expected_sha = EPHEMERIS_SHA256.get(name)
                size_ok = actual_size == expected_size
                sha_ok = (expected_sha is None) or (actual_sha == expected_sha)
                ephemeris_ok[name] = bool(size_ok and sha_ok)
                ephemeris_digests[name] = {
                    "bytes": actual_size,
                    "sha256": actual_sha,
                    "verified": bool(size_ok and sha_ok),
                }
            else:
                ephemeris_ok[name] = False
                ephemeris_digests[name] = {"bytes": None, "sha256": None, "verified": False}
    else:
        for name in EPHEMERIS_FILES:
            ephemeris_ok[name] = False
            ephemeris_digests[name] = {"bytes": None, "sha256": None, "verified": False}

    result = {
        "source_commit_installed": installed_commit,
        "source_commit_expected": PYJHORA_COMMIT,
        "revision_matches_baseline": attestation["verified"],
        "installation_attestation": attestation,
        "distribution_version": dist_version,
        "distribution_version_expected": PYJHORA_VERSION,
        "runtime_version": runtime_version,
        "version_metadata_agrees": bool(dist_version and runtime_version and dist_version == runtime_version),
        "swiss_ephemeris_version": swiss_version,
        "swiss_ephemeris_expected": SWISSEPH_PACKAGE,
        "calculation_version": CALCULATION_VERSION,
        "ephemeris_ok": ephemeris_ok,
        "ephemeris_digests": ephemeris_digests,
    }
    result["runtime_failures"] = runtime_failures(result)
    result["runtime_verified"] = not result["runtime_failures"]
    return result


def resolve_effective_dasha_year(const_mod: Any, drik_mod: Any, jd: float, place: Any,
                                 requested: int | str | None = None) -> tuple[Any, dict[str, Any]]:
    """Resolve and explicitly return the DHASA_YEAR_DURATION enum and measured day length.

    Defaults explicitly to DEFAULT_DASHA_YEAR_MODE (TRUE_SIDEREAL_YEAR) so upgrading
    PyJHora never silently switches to TRUE_TROPICAL_YEAR.
    """
    enum_cls = const_mod.DHASA_YEAR_DURATION
    if requested is None:
        enum_val = getattr(enum_cls, DEFAULT_DASHA_YEAR_MODE)
        origin = "wrapper_explicit_default"
    elif isinstance(requested, str) and not requested.strip().isdigit():
        key = requested.strip().upper()
        enum_val = getattr(enum_cls, key)
        origin = "explicit_argument"
    else:
        enum_val = enum_cls(int(requested))
        origin = "explicit_argument"

    library_default_raw = getattr(const_mod, "dhasa_year_duration_default", None)
    try:
        lib_default_enum = enum_cls(int(library_default_raw))
        lib_default_name = lib_default_enum.name
    except Exception:
        lib_default_name = str(library_default_raw)

    days = float(drik_mod.dhasa_year_duration(dhasa_duration_type=enum_val, jd=jd, place=place))
    record = {
        "enum_name": enum_val.name,
        "enum_value": int(enum_val),
        "days": round(days, 6),
        "passed_explicitly": True,
        "selection_origin": origin,
        "library_ambient_default": lib_default_name,
    }
    return enum_val, record


def effective_swiss_flags_info(drik_mod: Any, const_mod: Any, jd_ut: float) -> dict[str, Any]:
    """Inspect and record the actual Swiss Ephemeris position flags used at runtime."""
    try:
        import swisseph as swe
        requested = int(swe.FLG_SWIEPH)
        if not getattr(const_mod, "_TROPICAL_MODE", False):
            requested |= int(swe.FLG_SIDEREAL)
        _, returned = swe.calc_ut(float(jd_ut), swe.SUN, requested | int(swe.FLG_SPEED))
        return {
            "requested_flags": requested,
            "returned_flags": int(returned),
            "swieph_ephemeris_active": bool(returned & swe.FLG_SWIEPH),
            "moshier_fallback": bool(returned & swe.FLG_MOSEPH),
            "sidereal_active": bool(returned & swe.FLG_SIDEREAL),
            "ayanamsa_value_deg": round(float(swe.get_ayanamsa_ut(float(jd_ut))), 6),
            "drik_rise_flags": getattr(drik_mod, "_rise_flags", None),
            "tithi_end_method": DEFAULT_TITHI_END_METHOD,
            "combustion_rule": DEFAULT_COMBUSTION_RULE,
            "combustion_rule_refs": list(COMBUSTION_RULE_SOURCES),
            "default_dasha_year_mode": DEFAULT_DASHA_YEAR_MODE,
        }
    except Exception as exc:
        return {"__error__": str(exc)}

"""Typed evidence descriptors, availability guards, and canonical factor deduplication.

Gives every scalar evidence path:
- `canonical_factor_id`: stable physical/doctrinal factor identity so alternate encodings
  (e.g. `core.planets[3].sign`, `core.planets[3].sign_index`, `core.planets[3].sankrit`,
  `__views__.planets.Mercury.sign`, `core.planets[3].longitude`) count ONCE.
- `frame`: chart or timing frame (`D1`, `D9`, `D10`, ..., `moon`, `vimshottari`, `narayana`,
  `transit`, `transit_moon`, `panchanga`, `ashtakavarga`, `shadbala`, etc.).
- `units`: `deg`, `sign_index`, `house_number`, `rupas`, `bindus`, `years`, `days`,
  `iso_datetime`, `boolean`, `categorical`, etc.
- `convention`: explicit calculation convention (`drik_sidereal_whole_sign`,
  `parashari_d9_traditional`, `bphs_ch7_v28_30`, `true_sidereal_year`, etc.).
- `origin`: `computed` | `diagnostic` | `explanatory_note` | `library_prose` |
  `alternate_audit` | `unapproved_method` | `custom_varga_fallback`.
- `availability`: `available` | `unavailable` | `error` | `conflicted`.
- `eligible_for_support`: whether the fact may serve as `role == "supports"`.
"""

from __future__ import annotations

import re
from typing import Any

PLANET_ORDER = [
    "Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"
]

ERROR_STRING_MARKERS = (
    "Traceback (most recent call last)",
    "TypeError:",
    "ValueError:",
    "AttributeError:",
    "KeyError:",
    "IndexError:",
    "NameError:",
    "ZeroDivisionError:",
    "RuntimeError:",
    "ImportError:",
    "ModuleNotFoundError:",
    "FileNotFoundError:",
    "AssertionError:",
    "NotImplementedError:",
    "OverflowError:",
    "SyntaxError:",
    "computation_failed",
    "unavailable in this build",
    "unavailable on this polar",
    "NOT WORKING STILL UNDER TESTING",
)

# Sections whose outputs are library prose, non-Vedic, experimental, or lacking approved corpus rules.
UNAPPROVED_SUPPORT_SECTIONS = {
    "prediction": "library_prose",
    "progressions": "unapproved_method",
    "alt_engines": "alternate_audit",
    "experiments": "unapproved_method",
    "hijri": "unapproved_method",
    "aayu": "unapproved_method",
    "tajaka": "unapproved_method",
    "tajaka_deep": "unapproved_method",
    "all_dashas": "alternate_audit",
}

NOTE_LEAF_PATTERN = re.compile(
    r"(?:^__note__$|_note$|^note$|^source$|^source_api$|^retrograde_source_api$|"
    r"^grammar$|^bodies$|^conventions$|^nak_karaka_definition$|"
    r"^cazimi_tradition_note$|^cazimi_within_17_arcmin$|^experimental$|"
    r"^house_list_warning$|^usage$|^limitation$)",
    re.IGNORECASE,
)

AUDIT_ONLY_LEAF_PATTERN = re.compile(
    r"(?:^library_is_combust$|^library_combust$|^transit_library_combust$|"
    r"^library_vs_standard_mismatch$|^combustion_library_mismatch$|"
    r"^combustion_mismatches$|^upstream_natal_degree_passthrough$|"
    r"^library_check_error$|^in_library_membership_band$|"
    r"^library_ambient_default$|^selection_origin$|^vimsottari_adapter$)",
    re.IGNORECASE,
)


def _resolve_tokens(doc: Any, path: str) -> list[tuple[str, Any]]:
    """Walk `path` and return `(prefix_path, node)` for every ancestor and leaf."""
    chain: list[tuple[str, Any]] = []
    node = doc
    prefix = ""
    for token in path.split("."):
        m = re.fullmatch(r"([^[]+)((?:\[\d+\])*)", token)
        if not m:
            return []
        key, idxs = m.group(1), m.group(2) or ""
        if not isinstance(node, dict) or key not in node:
            return []
        node = node[key]
        prefix = f"{prefix}.{key}" if prefix else key
        chain.append((prefix, node))
        for raw_idx in re.findall(r"\[(\d+)\]", idxs):
            idx = int(raw_idx)
            if not isinstance(node, list) or idx >= len(node):
                return []
            node = node[idx]
            prefix = f"{prefix}[{idx}]"
            chain.append((prefix, node))
    return chain


def _error_paths_set(evidence: dict[str, Any]) -> set[str]:
    bad: set[str] = set()
    for row in evidence.get("__errors__", ()) or ():
        if not isinstance(row, dict):
            continue
        sec = str(row.get("section") or "").strip()
        sub = str(row.get("path") or "").strip()
        if sec and sub:
            full = f"{sec}{sub}" if sub.startswith((".", "[")) else f"{sec}.{sub}"
            full = re.sub(r"\.__error__$", "", full)
            bad.add(full)
        elif sec and not sub:
            bad.add(sec)
    return bad


def looks_like_error_string(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    stripped = value.strip()
    if not stripped:
        return False
    if any(marker in stripped for marker in ERROR_STRING_MARKERS):
        return True
    if re.match(r"^[A-Z][A-Za-z0-9_]*(?:Error|Exception)\b", stripped):
        return True
    if re.search(r"\b(?:cannot unpack|has no attribute|unexpected keyword argument|"
                 r"missing \d+ required positional|division by zero|out of range|"
                 r"not subscriptable|is not callable)\b", stripped, re.I):
        return True
    return False


def _planet_name_at(evidence: dict[str, Any], index: int) -> str:
    planets = (evidence.get("core") or {}).get("planets") or []
    if 0 <= index < len(planets) and isinstance(planets[index], dict) and planets[index].get("name"):
        return str(planets[index]["name"])
    if 0 <= index < len(PLANET_ORDER):
        return PLANET_ORDER[index]
    return f"planet_{index}"


def _norm_combo_name(name: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "_", str(name).casefold()).strip("_")
    clean = re.sub(r"_(?:yoga|dosha|multi_reference|check)$", "", clean)
    return clean or str(name).casefold()


def canonical_factor_and_frame(path: str, evidence: dict[str, Any], value: Any) -> tuple[str, str, str, str]:
    """Return `(canonical_factor_id, frame, units, convention)` for a resolved path.

    Key invariant: multiple encodings or copies of the same physical/astronomical fact
    collapse to the SAME `canonical_factor_id`.
    """
    top = path.split(".", 1)[0]

    # 1. Core Lagna & D1 planets & D1 houses
    if path.startswith("core.lagna."):
        attr = path.split("core.lagna.", 1)[1]
        if attr.startswith(("navamsa", "library_navamsa")):
            return "D9:point:Lagna:placement", "D9", _guess_units(attr, value), "parashari_d9_traditional"
        if attr.startswith("nakshatra"):
            return "D1:point:Lagna:nakshatra", "D1", _guess_units(attr, value), "drik_sidereal_27_nakshatra"
        if attr.startswith("pushkara"):
            return "D1:point:Lagna:pushkara", "D1", _guess_units(attr, value), "parashari_pushkara"
        if attr.startswith("kp."):
            return "KP:point:Lagna:sub", "KP", _guess_units(attr, value), "kp_249"
        # sign, sign_index, sankrit, degree, longitude all encode D1 Lagna position
        return "D1:point:Lagna:placement", "D1", _guess_units(attr, value), "drik_sidereal_whole_sign"

    m = re.match(r"^core\.planets\[(\d+)\]\.(.+)$", path)
    if m:
        pname = _planet_name_at(evidence, int(m.group(1)))
        return _classify_d1_planet_attr(pname, m.group(2), value)

    m = re.match(r"^__views__\.planets\.([A-Za-z]+)\.(.+)$", path)
    if m:
        return _classify_d1_planet_attr(m.group(1), m.group(2), value)

    m = re.match(r"^core\.houses\[(\d+)\]\.(.+)$", path)
    if m:
        hno = int(m.group(1)) + 1
        attr = m.group(2)
        return _classify_d1_house_attr(hno, attr, value)

    m = re.match(r"^__views__\.houses\.H(\d+)\.(.+)$", path)
    if m:
        return _classify_d1_house_attr(int(m.group(1)), m.group(2), value)

    # 2. Planet flags (deduplicate with inline core.planets[] flags!)
    if path.startswith("planet_flags."):
        rest = path.split("planet_flags.", 1)[1]
        m = re.match(r"^combustion_detail\.([A-Za-z]+)\.(.+)$", rest)
        if m:
            return f"D1:planet:{m.group(1)}:combustion", "D1", _guess_units(m.group(2), value), "bphs_ch7_v28_30"
        if rest.startswith(("combust", "library_combust", "combustion_")):
            pname = str(value) if value in PLANET_ORDER else "set"
            return f"D1:planet:{pname}:combustion", "D1", _guess_units(rest, value), "bphs_ch7_v28_30"
        if rest.startswith("retrograde"):
            pname = str(value) if value in PLANET_ORDER else "set"
            return f"D1:planet:{pname}:retrograde", "D1", _guess_units(rest, value), "drik_sidereal_speed"
        if rest.startswith("pushkara"):
            pname = str(value) if value in PLANET_ORDER else rest.split("[", 1)[0]
            return f"D1:planet:{pname}:pushkara", "D1", _guess_units(rest, value), "parashari_pushkara"
        head = rest.split(".", 1)[0].split("[", 1)[0]
        return f"D1:flag:{head}:{rest}", "D1", _guess_units(rest, value), "drik_sidereal_whole_sign"

    # 3. Divisional charts (vargas and vargas_all share identical canonical IDs!)
    m = re.match(r"^(?:vargas|vargas_all)\.(D\d+)\.(.+)$", path)
    if m:
        varga, rest = m.group(1), m.group(2)
        conv = f"parashari_{varga.lower()}_traditional"
        if rest.startswith("lagna"):
            return f"{varga}:point:Lagna:placement", varga, _guess_units(rest, value), conv
        pm = re.match(r"^(?:planets|nodes)\.([A-Za-z]+)\.(.+)$", rest)
        if pm:
            return f"{varga}:planet:{pm.group(1)}:placement", varga, _guess_units(pm.group(2), value), conv
        dm = re.match(r"^shashtiamsa_deities\.([A-Za-z]+)\.(.+)$", rest)
        if dm:
            return f"D60:deity:{dm.group(1)}", "D60", _guess_units(dm.group(2), value), "parashari_d60_shashtiamsa"
        return f"{varga}:{rest}", varga, _guess_units(rest, value), conv

    # 4. Strengths (deduplicate strengths.shad_bala_summary vs strength_full.shad_bala_summary!)
    if top in ("strengths", "strength_full"):
        rest = path.split(".", 1)[1]
        for p in PLANET_ORDER:
            if re.search(rf"(?<![A-Za-z]){p}(?![A-Za-z])", rest):
                group = rest.split(".", 1)[0]
                if "shad_bala" in group:
                    group = "shad_bala"
                return f"D1:strength:{group}:{p}", "D1", _guess_units(rest, value), "parashari_shadbala"
        group = rest.split(".", 1)[0]
        return f"D1:strength:{group}", "D1", _guess_units(rest, value), "parashari_strength"

    # 5. Ashtakavarga
    if top in ("ashtakavarga", "ashtakavarga_deep"):
        rest = path.split(".", 1)[1]
        return f"D1:ashtakavarga:{rest.split('[', 1)[0]}", "D1", "bindus", "parashari_ashtakavarga"

    # 6. Yogas, doshas, raja_yogas, verdicts (collapse same combination across views!)
    if top in ("verdicts", "yogas", "yogas_all", "doshas", "raja_yogas"):
        vm = re.match(r"^verdicts\.by_name\.([^.]+)\.", path)
        if vm:
            return f"D1:combination:{_norm_combo_name(vm.group(1))}", "D1", _guess_units(path, value), "classical_yoga_ledger"
        dm = re.match(r"^(?:doshas|yogas|yogas_all|raja_yogas)\.([^.\[]+)", path)
        if dm:
            return f"D1:combination:{_norm_combo_name(dm.group(1))}", "D1", _guess_units(path, value), "classical_yoga_ledger"

    # 7. Periods: Vimshottari, Narayana, Rasi dasha
    m = re.match(r"^(fine_dasha\.calendar\[\d+\]|dasha\.vimsottari_timeline\[\d+\]|dasha\.running_vimsottari\[\d+\]|dasha\.sandhi_chidra_entry\.timeline_annotated\[\d+\])", path)
    if m:
        chain = _resolve_tokens(evidence, m.group(1))
        row = chain[-1][1] if chain else {}
        if isinstance(row, dict):
            lords = row.get("lords") or [x for x in (row.get("mahadasha"), row.get("antardasha")) if x]
            tag = ">".join(str(x) for x in lords[:2]) if lords else m.group(1)
            return f"period:vimshottari:{tag}", "vimshottari", _guess_units(path, value), "true_sidereal_year"
        return "period:vimshottari", "vimshottari", _guess_units(path, value), "true_sidereal_year"

    if top == "narayana":
        m = re.match(r"^(narayana\.(?:running|mahadasha_timeline|antardasha_timeline)\[\d+\])", path)
        if m:
            chain = _resolve_tokens(evidence, m.group(1))
            row = chain[-1][1] if chain else {}
            if isinstance(row, dict):
                signs = row.get("signs") or [x for x in (row.get("mahadasha"), row.get("antardasha"), row.get("sign")) if x]
                tag = ">".join(str(x).split("(")[0] for x in signs[:2]) if signs else m.group(1)
                return f"period:narayana:{tag}", "narayana", _guess_units(path, value), "jaimini_narayana_sidereal"
        if "D9" in path:
            return f"period:narayana_D9:{path.split('.', 2)[-1]}", "narayana_D9", _guess_units(path, value), "jaimini_narayana_d9"
        return f"period:narayana:{path.split('.', 1)[1]}", "narayana", _guess_units(path, value), "jaimini_narayana_sidereal"

    if top in ("dasha", "fine_dasha", "rasi_dasha", "running_dashas"):
        sub = path.split(".", 1)[1].split("[", 1)[0]
        if top == "dasha" and sub == "yogini_proportional":
            # Wrapper-computed BPHS-proportional Yogini antardasha calendar.
            m = re.match(r"^dasha\.yogini_proportional\.timeline\[(\d+)\]", path)
            if m:
                chain = _resolve_tokens(evidence, m.group(0))
                row = chain[-1][1] if chain else {}
                if isinstance(row, dict):
                    y = row.get("yogini") or "?"
                    ad = row.get("antardasha") or "?"
                    return (f"period:yogini_proportional:{y}>{ad}", "yogini_proportional",
                            _guess_units(path, value), "true_sidereal_year")
            return (f"period:yogini_proportional:{sub}", "yogini_proportional",
                    _guess_units(path, value), "true_sidereal_year")
        return f"period:{top}:{sub}", top, _guess_units(path, value), "true_sidereal_year"

    # 8. Transits & transit_search
    m = re.match(r"^(transit_search\.queries\[\d+\])", path)
    if m:
        chain = _resolve_tokens(evidence, m.group(1))
        q = chain[-1][1] if chain else {}
        spec = str(q.get("spec") or m.group(1)).strip().casefold() if isinstance(q, dict) else m.group(1)
        frame = "transit_moon" if "from moon" in spec else "transit_lagna"
        return f"trigger:transit_search:{spec}", frame, _guess_units(path, value), "drik_sidereal_gochara"

    if top in ("transits", "varga_transits"):
        frame = "transit_moon" if "moon" in path.lower() else ("varga_transit" if top == "varga_transits" else "transit")
        tm = re.match(r"^transits\.transits\[(\d+)\]\.(.+)$", path)
        if tm:
            chain = _resolve_tokens(evidence, f"transits.transits[{tm.group(1)}]")
            row = chain[-1][1] if chain else {}
            body = row.get("name") or row.get("planet") or tm.group(1) if isinstance(row, dict) else tm.group(1)
            return f"trigger:transit:{body}", frame, _guess_units(tm.group(2), value), "drik_sidereal_gochara"
        return f"trigger:{top}:{path.split('.', 1)[1].split('[', 1)[0]}", frame, _guess_units(path, value), "drik_sidereal_gochara"

    # 9. Karakas, arudhas, house_vars, panchanga
    if top == "karakas":
        rest = path.split(".", 1)[1]
        return f"jaimini:karaka:{rest}", "D1_jaimini", _guess_units(rest, value), "jaimini_chara_karaka"
    if top == "arudhas":
        rest = path.split(".", 1)[1]
        vm = re.search(r"\b(D\d+)\b", rest)
        fr = vm.group(1) if vm else "D1_arudha"
        return f"arudha:{rest.split('[', 1)[0]}", fr, _guess_units(rest, value), "parashari_arudha"
    if top == "house_vars":
        rest = path.split(".", 1)[1]
        return f"D1:house_role:{rest.split('[', 1)[0]}", "D1", _guess_units(rest, value), "parashari_functional_roles"
    if top == "panchanga":
        rest = path.split(".", 1)[1]
        if rest.startswith("moon_nakshatra"):
            return "D1:planet:Moon:nakshatra", "D1", _guess_units(rest, value), "drik_sidereal_27_nakshatra"
        return f"panchanga:{rest.split('.', 1)[0]}", "panchanga", _guess_units(rest, value), "drik_panchanga"

    return f"{top}:{path.split('.', 1)[-1]}", "D1", _guess_units(path, value), "drik_sidereal_whole_sign"


def _classify_d1_planet_attr(pname: str, attr: str, value: Any) -> tuple[str, str, str, str]:
    # Sign, sign_index, sankrit, degree, longitude, absolute_longitude, house are ALL
    # alternate projections of the planet's single D1 ecliptic placement!
    if attr in ("sign", "sign_index", "sankrit", "degree", "longitude", "absolute_longitude", "house", "name"):
        return f"D1:planet:{pname}:placement", "D1", _guess_units(attr, value), "drik_sidereal_whole_sign"
    if attr == "dignity":
        return f"D1:planet:{pname}:dignity", "D1", "categorical", "parashari_sign_dignity"
    if attr.startswith(("navamsa", "library_navamsa")):
        return f"D9:planet:{pname}:placement", "D9", _guess_units(attr, value), "parashari_d9_traditional"
    if attr.startswith("nakshatra"):
        return f"D1:planet:{pname}:nakshatra", "D1", _guess_units(attr, value), "drik_sidereal_27_nakshatra"
    if attr in ("is_combust", "library_is_combust", "angular_distance_from_sun",
                "combustion_rule", "combustion_threshold_deg", "combustion_library_mismatch"):
        return f"D1:planet:{pname}:combustion", "D1", _guess_units(attr, value), "bphs_ch7_v28_30"
    if attr == "is_retrograde":
        return f"D1:planet:{pname}:retrograde", "D1", "boolean", "drik_sidereal_speed"
    if attr.startswith("pushkara"):
        return f"D1:planet:{pname}:pushkara", "D1", _guess_units(attr, value), "parashari_pushkara"
    if attr.startswith("kp."):
        return f"KP:planet:{pname}:sub", "KP", _guess_units(attr, value), "kp_249"
    return f"D1:planet:{pname}:{attr}", "D1", _guess_units(attr, value), "drik_sidereal_whole_sign"


def _classify_d1_house_attr(hno: int, attr: str, value: Any) -> tuple[str, str, str, str]:
    if attr.startswith("planets_in_house") and isinstance(value, str) and value in PLANET_ORDER:
        # Listing Mercury in H10's occupant array is the exact same physical fact as Mercury in H10!
        return f"D1:planet:{value}:placement", "D1", "planet_name", "drik_sidereal_whole_sign"
    if attr == "sign_lord":
        return f"D1:house:H{hno}:lord", "D1", "planet_name", "parashari_sign_rulership"
    if attr in ("sign", "sign_index", "house"):
        # Every whole-sign house sign is uniquely fixed by Lagna's sign!
        return f"D1:house:H{hno}:sign", "D1", _guess_units(attr, value), "drik_sidereal_whole_sign"
    return f"D1:house:H{hno}:{attr}", "D1", _guess_units(attr, value), "drik_sidereal_whole_sign"


def _guess_units(attr: str, value: Any) -> str:
    low = attr.lower()
    if isinstance(value, bool):
        return "boolean"
    if any(k in low for k in ("degree", "longitude", "angular_distance", "_deg", "orb")):
        return "deg"
    if "sign_index" in low:
        return "sign_index_0_11"
    if low == "house" or low.endswith(".house"):
        return "house_1_12"
    if "years" in low:
        return "years"
    if "days" in low:
        return "days"
    if any(k in low for k in ("start", "end", "date")) and isinstance(value, str):
        return "iso_datetime"
    if "rupa" in low:
        return "rupas"
    if "bindu" in low or "rekha" in low:
        return "bindus"
    if isinstance(value, (int, float)):
        return "numeric"
    return "categorical"


def describe_evidence_fact(evidence: dict[str, Any], path: str) -> dict[str, Any]:
    """Inspect `path` inside `evidence` and return its complete typed fact contract."""
    if not isinstance(path, str) or not path.strip():
        return {
            "path": path,
            "found": False,
            "availability": "unavailable",
            "origin": "invalid",
            "eligible_for_support": False,
            "rejection_reason": "Empty or non-string evidence path.",
        }

    top = path.split(".", 1)[0]
    if top.startswith("__") and top != "__views__":
        return {
            "path": path,
            "found": False,
            "availability": "unavailable",
            "origin": "diagnostic",
            "eligible_for_support": False,
            "rejection_reason": f"Metadata/diagnostic path {path!r} cannot be cited as chart evidence.",
        }

    chain = _resolve_tokens(evidence, path)
    if not chain:
        return {
            "path": path,
            "found": False,
            "availability": "unavailable",
            "origin": "missing",
            "eligible_for_support": False,
            "rejection_reason": f"Path {path!r} does not resolve in evidence.",
        }

    value = chain[-1][1]
    leaf_key = re.sub(r"\[\d+\]$", "", path.rsplit(".", 1)[-1])
    err_paths = _error_paths_set(evidence)

    # Check ancestor and leaf error states
    has_error_ancestor = False
    is_custom_varga_fallback = False
    has_patch_degradation = False
    is_experimental = False
    is_conflicted = False
    for prefix, node in chain:
        if prefix in err_paths:
            has_error_ancestor = True
        if isinstance(node, dict):
            if "__error__" in node:
                has_error_ancestor = True
            if "__patch_degraded__" in node:
                has_patch_degradation = True
            if node.get("experimental") is True:
                is_experimental = True
            ms = node.get("method_status")
            if isinstance(ms, dict) and ms.get("classical_scheme_implemented") is False:
                is_custom_varga_fallback = True
            if node.get("factor_source") == "extended_custom_fallback":
                is_custom_varga_fallback = True
            if node.get("library_vs_standard_mismatch") is True and leaf_key == "library_is_combust":
                is_conflicted = True

    if leaf_key == "__error__" or looks_like_error_string(value):
        has_error_ancestor = True

    # Check if this section failed a required compatibility patch
    degraded = set(
        (((evidence.get("__meta__") or {}).get("compatibility_patches") or {}).get("degraded_sections") or ())
    )
    if top in degraded:
        has_patch_degradation = True

    factor_id, frame, units, convention = canonical_factor_and_frame(path, evidence, value)

    # Determine origin & support eligibility
    origin = "computed"
    availability = "available"
    eligible = True
    reason = None

    if has_error_ancestor:
        origin = "diagnostic"
        availability = "error"
        eligible = False
        reason = f"Diagnostic/error value at {path!r} represents failed computation, not chart evidence."
    elif has_patch_degradation:
        origin = "diagnostic"
        availability = "error"
        eligible = False
        reason = f"Section {top!r} is degraded due to a failed compatibility patch."
    elif value is None:
        availability = "unavailable"
        eligible = False
        reason = f"Null value at {path!r} represents unavailable/unknown data."
    elif NOTE_LEAF_PATTERN.search(leaf_key):
        origin = "explanatory_note"
        eligible = False
        reason = f"Explanatory note/metadata field {path!r} cannot be used as positive chart support."
    elif AUDIT_ONLY_LEAF_PATTERN.search(leaf_key):
        origin = "alternate_audit"
        availability = "conflicted" if is_conflicted else "available"
        eligible = False
        reason = f"Alternate/library audit field {path!r} is retained for diagnostics; cite the authoritative field instead."
    elif top in UNAPPROVED_SUPPORT_SECTIONS:
        origin = UNAPPROVED_SUPPORT_SECTIONS[top]
        eligible = False
        reason = f"Section {top!r} ({origin}) is outside the approved classical reading evidence contract."
    elif frame == "KP" or ".kp." in path:
        origin = "unapproved_method"
        eligible = False
        reason = f"KP field {path!r} is outside the approved Parashari/classical corpus."
    elif is_custom_varga_fallback:
        origin = "custom_varga_fallback"
        eligible = False
        reason = f"Unreviewed generic divisional fallback at {path!r} cannot serve as positive support."
    elif is_experimental:
        origin = "unapproved_method"
        eligible = False
        reason = f"Experimental engine field {path!r} cannot serve as positive support."
    elif path.startswith("dasha.yogini_proportional"):
        # BPHS-proportional Yogini antardasha calendar (AD = MD*years/36) built by
        # the wrapper from the library's own seed: eligible classical timing evidence.
        origin = "classical_timing"
    elif path.startswith("dasha.yogini"):
        origin = "alternate_audit"
        eligible = False
        reason = "Yogini sub-periods use library equal-eighth subdivision and are kept audit-only."

    # Flag polarity tracking for boolean & tri-state verdict paths
    polarity = None
    if isinstance(value, bool):
        polarity = "affirmative" if value else "negative"
    elif path.startswith("verdicts.by_name.") and leaf_key == "status":
        low_v = str(value).lower()
        if low_v in ("unknown", "unavailable", "error"):
            availability = "unavailable"
            eligible = False
            reason = f"Unknown verdict status {value!r} at {path!r} cannot establish positive support."
        elif low_v == "absent":
            polarity = "negative"
        elif low_v == "present":
            polarity = "affirmative"

    # Surface combustion disagreement note cleanly while keeping authoritative field usable
    parent_node = chain[-2][1] if len(chain) >= 2 and isinstance(chain[-2][1], dict) else {}
    disagreement = None
    if leaf_key in ("is_combust", "combust_per_standard_orb") and (
        parent_node.get("library_vs_standard_mismatch") or parent_node.get("combustion_library_mismatch")
    ):
        disagreement = (
            f"Authoritative {convention} gives is_combust={value}; "
            f"upstream charts.planets_in_combustion gives {parent_node.get('library_is_combust')}."
        )

    return {
        "path": path,
        "found": True,
        "value": value,
        "is_scalar": not isinstance(value, (dict, list)),
        "canonical_factor_id": factor_id,
        "frame": frame,
        "units": units,
        "convention": convention,
        "origin": origin,
        "availability": availability,
        "polarity": polarity,
        "eligible_for_support": eligible,
        "rejection_reason": reason,
        "implementation_disagreement": disagreement,
    }

"""Compact, deterministic, frame-aware chart retrieval & capability discovery (Step 5).

Accepts (chart document, frame, factor, date / interval) and returns an authoritative,
owner-tagged record with:
  - value: the computed fact in the requested frame (never substituting D1 for D9 or natal for dated)
  - convention: active ayanamsa, node mode, house system, and factor-specific calculation convention
  - availability: available | unavailable_ascendant_unestablished | wrong_date_scope |
                  wrong_frame | missing_section | computation_error
  - sensitivity: interval stability and competing sample values when birth time is uncertain
  - evidence_path: exact JSON path(s) in evidence.json / chart.json for citation in synthesis.json
  - optional competing_frame and counter_factors expansions.
"""

from __future__ import annotations

from typing import Any

from tools import timing_contract

SIGNS: tuple[str, ...] = (
    "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
)
SIGN_LORDS: dict[str, str] = {
    "Aries": "Mars", "Taurus": "Venus", "Gemini": "Mercury", "Cancer": "Moon",
    "Leo": "Sun", "Virgo": "Mercury", "Libra": "Venus", "Scorpio": "Mars",
    "Sagittarius": "Jupiter", "Capricorn": "Saturn", "Aquarius": "Saturn", "Pisces": "Jupiter",
}
NATURAL_BENEFICS = frozenset({"Jupiter", "Venus", "Mercury", "Moon"})
NATURAL_MALEFICS = frozenset({"Sun", "Mars", "Saturn", "Rahu", "Ketu"})

PLANET_ALIASES: dict[str, str] = {
    "sun": "Sun", "surya": "Sun", "ravi": "Sun", "aditya": "Sun", "arka": "Sun", "सूर्य": "Sun", "रवि": "Sun",
    "moon": "Moon", "chandra": "Moon", "soma": "Moon", "indu": "Moon", "चंद्र": "Moon", "चन्द्र": "Moon",
    "mars": "Mars", "mangal": "Mars", "mangala": "Mars", "kuja": "Mars", "bhauma": "Mars", "angaraka": "Mars", "मंगल": "Mars", "कुज": "Mars",
    "mercury": "Mercury", "budha": "Mercury", "budh": "Mercury", "saumya": "Mercury", "बुध": "Mercury",
    "jupiter": "Jupiter", "guru": "Jupiter", "brihaspati": "Jupiter", "brhaspati": "Jupiter", "jeeva": "Jupiter", "गुरु": "Jupiter", "बृहस्पति": "Jupiter",
    "venus": "Venus", "shukra": "Venus", "sukra": "Venus", "bhrigu": "Venus", "शुक्र": "Venus",
    "saturn": "Saturn", "shani": "Saturn", "sani": "Saturn", "manda": "Saturn", "शनि": "Saturn",
    "rahu": "Rahu", "tamas": "Rahu", "राहु": "Rahu",
    "ketu": "Ketu", "shikhi": "Ketu", "केतु": "Ketu",
}

FRAME_ALIASES: dict[str, str] = {
    "d1": "D1", "rasi": "D1", "rashi": "D1", "lagna": "D1", "ascendant": "D1", "natal": "D1", "राशि": "D1", "लग्न": "D1",
    "moon": "MOON", "chandra": "MOON", "chandra_lagna": "MOON", "lunar": "MOON", "चंद्र": "MOON",
    "sun": "SUN", "surya": "SUN", "surya_lagna": "SUN", "solar": "SUN", "सूर्य": "SUN",
    "d2": "D2", "hora": "D2", "होरा": "D2",
    "d3": "D3", "drekkana": "D3", "dreshkana": "D3", "द्रेष्काण": "D3",
    "d4": "D4", "chaturthamsa": "D4", "turyamsa": "D4", "चतुर्थांश": "D4",
    "d7": "D7", "saptamsa": "D7", "saptamsha": "D7", "सप्तमांश": "D7",
    "d9": "D9", "navamsa": "D9", "navamsha": "D9", "dharmamsa": "D9", "नवांश": "D9", "नवमांश": "D9",
    "d10": "D10", "dasamsa": "D10", "dashamsha": "D10", "karmamsa": "D10", "दशमांश": "D10",
    "d12": "D12", "dwadasamsa": "D12", "dwadashamsha": "D12", "द्वादशांश": "D12",
    "d16": "D16", "shodasamsa": "D16",
    "d20": "D20", "vimsamsa": "D20",
    "d24": "D24", "chaturvimsamsa": "D24", "siddhamsa": "D24",
    "d27": "D27", "saptavimsamsa": "D27", "bhamsa": "D27",
    "d30": "D30", "trimsamsa": "D30", "trimshamsha": "D30",
    "d40": "D40", "khavedamsa": "D40",
    "d45": "D45", "akshavedamsa": "D45",
    "d60": "D60", "shashtyamsa": "D60", "shashtiamsha": "D60", "षष्ट्यंश": "D60",
}

HOUSE_ALIASES: dict[str, int] = {
    "1": 1, "h1": 1, "1st": 1, "first": 1, "tanu": 1, "lagna_bhava": 1, "प्रथम": 1,
    "2": 2, "h2": 2, "2nd": 2, "second": 2, "dhana": 2, "kutumba": 2, "द्वितीय": 2, "धन": 2,
    "3": 3, "h3": 3, "3rd": 3, "third": 3, "sahaja": 3, "bhratru": 3, "parakrama": 3, "तृतीय": 3,
    "4": 4, "h4": 4, "4th": 4, "fourth": 4, "sukha": 4, "bandhu": 4, "matru": 4, "चतुर्थ": 4, "सुख": 4,
    "5": 5, "h5": 5, "5th": 5, "fifth": 5, "putra": 5, "suta": 5, "vidya": 5, "पंचम": 5, "पुत्र": 5,
    "6": 6, "h6": 6, "6th": 6, "sixth": 6, "ari": 6, "ripu": 6, "roga": 6, "shatru": 6, "षष्ठ": 6,
    "7": 7, "h7": 7, "7th": 7, "seventh": 7, "yuvati": 7, "kalatra": 7, "dara": 7, "jaayaa": 7, "सप्तम": 7, "कलत्र": 7,
    "8": 8, "h8": 8, "8th": 8, "eighth": 8, "randhra": 8, "ayur": 8, "mrityu": 8, "अष्टम": 8,
    "9": 9, "h9": 9, "9th": 9, "ninth": 9, "dharma": 9, "bhagya": 9, "pitru": 9, "नवम": 9, "भाग्य": 9,
    "10": 10, "h10": 10, "10th": 10, "tenth": 10, "karma": 10, "rajya": 10, "ajivika": 10, "दशम": 10, "कर्म": 10,
    "11": 11, "h11": 11, "11th": 11, "eleventh": 11, "labha": 11, "aaya": 11, "एकादश": 11, "लाभ": 11,
    "12": 12, "h12": 12, "12th": 12, "twelfth": 12, "vyaya": 12, "moksha": 12, "द्वादश": 12, "व्यय": 12,
}

KARAKA_ALIASES: dict[str, str] = {
    "ak": "atmakaraka", "atmakaraka": "atmakaraka", "आत्मकारक": "atmakaraka",
    "amk": "amatyakaraka", "amatyakaraka": "amatyakaraka", "अमात्यकारक": "amatyakaraka",
    "bk": "bhratrikaraka", "bhratrikaraka": "bhratrikaraka",
    "mk": "matrikaraka", "matrikaraka": "matrikaraka",
    "pik": "pitrikaraka", "pitrikaraka": "pitrikaraka",
    "pk": "putrakaraka", "putrakaraka": "putrakaraka", "पुत्रकारक": "putrakaraka",
    "gk": "gnatikaraka", "gnatikaraka": "gnatikaraka", "jnatikaraka": "gnatikaraka",
    "dk": "darakaraka", "darakaraka": "darakaraka", "दाराकारक": "darakaraka",
}

ARUDHA_ALIASES: dict[str, str] = {
    "al": "A1", "a1": "A1", "arudha_lagna": "A1", "arudha": "A1",
    "a2": "A2", "a3": "A3", "a4": "A4", "a5": "A5", "a6": "A6",
    "a7": "A7", "darapada": "A7",
    "a8": "A8", "a9": "A9",
    "a10": "A10", "rajyapada": "A10", "karmapada": "A10",
    "a11": "A11", "labhapada": "A11",
    "ul": "A12", "a12": "A12", "upapada": "A12", "gaunapada": "A12",
}

# Classical Gochara auspicious houses & Vedha obstruction houses from natal Moon (Phaladeepika Ch. 26, PHALA:L001630).
# Sun & Saturn share a father-son exception (no mutual Vedha); Moon & Mercury share a mother-son exception.
GOCHARA_VEDHA: dict[str, dict[str, Any]] = {
    "Sun": {"favorable": {3: 9, 6: 12, 10: 4, 11: 5}, "exempt_planet": "Saturn"},
    "Moon": {"favorable": {1: 5, 3: 9, 6: 12, 7: 2, 10: 4, 11: 8}, "exempt_planet": "Mercury"},
    "Mars": {"favorable": {3: 12, 6: 9, 11: 5}, "exempt_planet": None},
    "Mercury": {"favorable": {2: 5, 4: 3, 6: 9, 8: 1, 10: 8, 11: 12}, "exempt_planet": "Moon"},
    "Jupiter": {"favorable": {2: 12, 5: 4, 7: 3, 9: 10, 11: 8}, "exempt_planet": None},
    "Venus": {"favorable": {1: 8, 2: 7, 3: 1, 4: 10, 5: 9, 8: 5, 9: 11, 11: 6, 12: 3}, "exempt_planet": None},
    "Saturn": {"favorable": {3: 12, 6: 9, 11: 5}, "exempt_planet": "Sun"},
}

PLANET_ORDER = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]


def discover_capabilities() -> dict[str, Any]:
    """Return full machine-readable catalog of supported chart factors, frames, aliases, and date rules."""
    return {
        "schema": "chart_query_capabilities.v1",
        "supported_frames": {
            "D1": {"aliases": ["lagna", "rasi", "rashi", "ascendant", "natal"], "requires_ascendant": True, "section": "core"},
            "MOON": {"aliases": ["moon", "chandra", "chandra_lagna", "lunar"], "requires_ascendant": False, "section": "core"},
            "SUN": {"aliases": ["sun", "surya", "surya_lagna", "solar"], "requires_ascendant": False, "section": "core"},
            "D9": {"aliases": ["navamsa", "navamsha", "नवांश"], "requires_ascendant_for_houses": True, "section": "vargas.D9"},
            "D10": {"aliases": ["dasamsa", "dashamsha", "दशमांश"], "requires_ascendant_for_houses": True, "section": "vargas.D10"},
            "other_vargas": ["D2", "D3", "D4", "D7", "D12", "D16", "D20", "D24", "D27", "D30", "D40", "D45", "D60"],
        },
        "supported_factors": [
            {"syntax": "lagna", "description": "Ascendant sign, degree, lord (in D1 or requested varga)", "date_required": False},
            {"syntax": "planet:<name> (or bare planet name/alias)", "description": "Planet sign, degree, house, dignity, retrograde, BPHS combustion in requested frame", "date_required": False},
            {"syntax": "house:<1..12|alias>", "description": "Whole-sign house sign, lord, occupants, and classical Graha Drishti aspects in D1/MOON/SUN/varga", "date_required": False},
            {"syntax": "lord:<1..12|alias>", "description": "Ruler of house N in requested frame, its D1 placement, and its D9 Navamsa sign & lord (for PHALA Ch.5 / BJ Ch.10 / JP2 Ch.15)", "date_required": False},
            {"syntax": "frame_strength", "description": "Classical Lagna vs Moon strength comparison (Shadbala + occupancy/aspects + interval stability) for multi-frame rules like PHALA:L000552", "date_required": False},
            {"syntax": "combustion:<planet>", "description": "Authoritative BPHS Ch. 3 combustion check with exact Sun angular separation and retrograde orb", "date_required": False},
            {"syntax": "shadbala:<planet>", "description": "Sixfold planetary strength (rupas, required minimum, ratio, meets_minimum)", "date_required": False},
            {"syntax": "vimshottari", "description": "Running Vimshottari MD/AD/PD at --date or overlapping --start..--end", "date_required": "optional (uses query date/window if omitted)"},
            {"syntax": "narayana", "description": "Active Narayana sign-period MD/AD at --date or overlapping --start..--end", "date_required": "optional"},
            {"syntax": "transit:<planet>", "description": "Sidereal transit sign, house from natal Moon & Lagna, Gochara favorability, and Vedha obstruction check (PHALA:L001630)", "date_required": "optional (exact snapshot date only)"},
            {"syntax": "transit_window:<exact spec>", "description": "Overlapping windows from an exact prepared transit search; not a placement", "date_required": "optional"},
            {"syntax": "sav:<1..12|sign>", "description": "Sarvashtakavarga bindus for a house or sign", "date_required": False},
            {"syntax": "arudha:<AL|UL|A1..A12>", "description": "Parashari Bhava Arudha sign and lord", "date_required": False},
            {"syntax": "karaka:<AK|AmK|DK|PK|...>", "description": "Chara Karaka planet and its placement", "date_required": False},
            {"syntax": "dosha:manglik", "description": "Multi-reference Manglik / Kuja dosha assessment (Lagna, Moon, Venus)", "date_required": False},
            {"syntax": "sensitivity", "description": "Birth-time uncertainty sampling summary, invariants, and changed paths", "date_required": False},
        ],
        "planet_aliases": {p: sorted(k for k, v in PLANET_ALIASES.items() if v == p and k.isascii()) for p in PLANET_ORDER},
        "house_aliases": {f"H{h}": sorted(k for k, v in HOUSE_ALIASES.items() if v == h and k.isascii()) for h in range(1, 13)},
        "expansions": ["--expand-competing (adds competing reference frame, e.g. MOON vs D1)", "--expand-counter (adds controlling counter-indications / Vedha / combustion / affliction)"],
    }


def _whole_sign_house(target_sign_idx: int, ref_sign_idx: int) -> int:
    return ((target_sign_idx - ref_sign_idx) % 12) + 1


def _graha_drishti_offsets(planet: str) -> tuple[int, ...]:
    """Full Parashari Graha Drishti offsets (1-indexed house count from planet)."""
    if planet == "Mars":
        return (4, 7, 8)
    if planet == "Jupiter":
        return (5, 7, 9)
    if planet == "Saturn":
        return (3, 7, 10)
    if planet in ("Rahu", "Ketu"):
        return (7,)
    return (7,)


def _planets_map(doc: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    rows = (doc.get("core") or {}).get("planets") or []
    by_name: dict[str, dict[str, Any]] = {}
    paths: dict[str, str] = {}
    for idx, row in enumerate(rows):
        if isinstance(row, dict) and row.get("name"):
            by_name[row["name"]] = row
            paths[row["name"]] = f"core.planets[{idx}]"
    return by_name, paths


def _varga_block(doc: dict[str, Any], varga: str) -> tuple[dict[str, Any] | None, str]:
    v = (doc.get("vargas") or {}).get(varga)
    if isinstance(v, dict):
        return v, f"vargas.{varga}"
    va = (doc.get("vargas_all") or {}).get(varga)
    if isinstance(va, dict):
        return va, f"vargas_all.{varga}"
    return None, f"vargas.{varga}"


def _varga_planet_row(vb: dict[str, Any] | None, vpath: str, planet: str) -> tuple[dict[str, Any] | None, str | None]:
    """Resolve a planet or node inside a varga block (handles dict-by-planet, nodes dict, or list)."""
    if not isinstance(vb, dict):
        return None, None
    pmap = vb.get("planets")
    if isinstance(pmap, dict) and isinstance(pmap.get(planet), dict):
        return pmap[planet], f"{vpath}.planets.{planet}"
    nmap = vb.get("nodes")
    if isinstance(nmap, dict) and isinstance(nmap.get(planet), dict):
        return nmap[planet], f"{vpath}.nodes.{planet}"
    bmap = vb.get("bodies")
    if isinstance(bmap, dict) and isinstance(bmap.get(planet), dict):
        return bmap[planet], f"{vpath}.bodies.{planet}"
    if isinstance(pmap, list):
        for idx, row in enumerate(pmap):
            if isinstance(row, dict) and row.get("name") == planet:
                return row, f"{vpath}.planets[{idx}]"
    return None, None


def _varga_planets_dict(vb: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    if not isinstance(vb, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for key in ("planets", "nodes"):
        sub = vb.get(key)
        if isinstance(sub, dict):
            for name, row in sub.items():
                if isinstance(row, dict):
                    out[name] = row
        elif isinstance(sub, list):
            for row in sub:
                if isinstance(row, dict) and row.get("name"):
                    out[row["name"]] = row
    return out


def _base_convention(doc: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    meta = doc.get("__meta__") or {}
    q = doc.get("__query__") or {}
    settings = q.get("settings") or {}
    conv: dict[str, Any] = {}
    provenance = {}
    for field, keys in (("ayanamsa", ("ayanamsa",)), ("nodes", ("nodes", "node_mode")),
                        ("houses", ("houses",)), ("calculation_version", ("calculation_version",))):
        candidates = [(meta.get(k), f"__meta__.{k}") for k in keys]
        candidates.extend((settings.get(k), f"__query__.settings.{k}") for k in keys)
        present = [(value, path) for value, path in candidates if value is not None and value != ""]
        conv[field] = present[0][0] if present else None
        provenance[field] = {"status": "recorded", "path": present[0][1]} if present else {"status": "unknown"}
        if any(v != conv[field] for v, _ in present[1:]):
            provenance[field] = {"status": "conflict", "alternatives": [{"value": v, "path": p} for v,p in present]}
            conv[field] = None
    conv["provenance"] = provenance
    if extra:
        conv.update(extra)
        for key in extra:
            provenance.setdefault(key, {"status": "method_description"})
    return conv


def _sensitivity_for_paths(doc: dict[str, Any], paths: list[str], *, needs_ascendant: bool = False) -> dict[str, Any]:
    sens = doc.get("birth_sensitivity") or {}
    if not sens:
        return {"checked": False, "stable": None, "ascendant_established": True}
    asc_ok = sens.get("ascendant_established", True) is not False
    changed = sens.get("changed_paths") or {}
    hits: dict[str, Any] = {}
    for p in paths:
        if p in changed:
            hits[p] = changed[p]
            continue
        for ck, cv in changed.items():
            if ck == p or ck.startswith(p + "."):
                hits[ck] = cv
    stable = (len(hits) == 0) and (asc_ok or not needs_ascendant)
    out: dict[str, Any] = {
        "checked": True,
        "stable": stable,
        "ascendant_established": asc_ok,
        "margin_minutes": sens.get("margin_minutes"),
    }
    if hits:
        out["changed_paths"] = hits
    return out


def _section_error(doc: dict[str, Any], section: str) -> dict[str, Any] | None:
    for err in doc.get("__errors__") or ():
        if isinstance(err, dict) and err.get("section") == section:
            return err
    return None


def _chart_owner(doc: dict[str, Any]) -> str:
    q = doc.get("__query__") or {}
    meta = doc.get("__meta__") or {}
    return str(q.get("chart_id") or meta.get("chart_id") or meta.get("name") or "chart")


def _normalize_frame(raw_frame: str | None) -> str:
    key = (raw_frame or "D1").strip().lower().replace("-", "_").replace(" ", "_")
    if key in FRAME_ALIASES:
        return FRAME_ALIASES[key]
    upper = key.upper()
    if upper.startswith("D") and upper[1:].isdigit():
        return upper
    raise ValueError(f"Unsupported frame {raw_frame!r}. Run chart-query --discover to list valid frames and aliases.")


def _normalize_planet(raw: str) -> str | None:
    return PLANET_ALIASES.get(raw.strip().lower())


def _normalize_house(raw: str) -> int | None:
    k = raw.strip().lower().replace("_bhava", "").replace(" house", "").replace("_house", "").strip()
    return HOUSE_ALIASES.get(k)


def _d1_aspects_on_sign(planets: dict[str, dict[str, Any]], sign_idx: int) -> list[dict[str, Any]]:
    aspects: list[dict[str, Any]] = []
    for name in PLANET_ORDER:
        row = planets.get(name)
        if not row or row.get("sign_index") is None:
            continue
        p_sign = int(row["sign_index"])
        dist = _whole_sign_house(sign_idx, p_sign)
        if dist in _graha_drishti_offsets(name):
            aspects.append({
                "planet": name,
                "from_sign": row.get("sign"),
                "aspect_house": dist,
                "nature": "benefic" if name in NATURAL_BENEFICS else "malefic",
            })
    return aspects


def _planet_counters(row: dict[str, Any], planets: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    counters: list[dict[str, Any]] = []
    if row.get("is_combust") is True:
        orb = row.get("combustion_threshold_deg") or row.get("combustion_orb_deg")
        sep = row.get("angular_distance_from_sun") or row.get("sun_separation_deg")
        counters.append({
            "kind": "combustion",
            "status": "present",
            "detail": f"{row['name']} is combust within {orb}° BPHS orb (separation {sep}°).",
        })
    elif row.get("combustion_library_mismatch"):
        orb = row.get("combustion_threshold_deg") or row.get("combustion_orb_deg")
        sep = row.get("angular_distance_from_sun") or row.get("sun_separation_deg")
        counters.append({
            "kind": "combustion",
            "status": "absent_verified",
            "detail": f"{row['name']} is NOT combust per BPHS orb {orb}° (separation {sep}°).",
        })
    if row.get("is_retrograde"):
        counters.append({"kind": "retrograde", "status": "present", "detail": f"{row['name']} is retrograde (vakra)."})
    dig = str(row.get("dignity") or "")
    if "debil" in dig.lower() or "neecha" in dig.lower():
        counters.append({"kind": "debilitation", "status": "present", "detail": f"{row['name']} in debilitation ({row.get('sign')}); test Neecha Bhanga."})
    house = row.get("house")
    if house in (6, 8, 12):
        counters.append({"kind": "dusthana_placement", "status": "present", "detail": f"{row['name']} placed in dusthana H{house}."})
    if row.get("sign_index") is not None:
        mal_aspects = [a["planet"] for a in _d1_aspects_on_sign(planets, int(row["sign_index"])) if a["nature"] == "malefic" and a["planet"] != row["name"]]
        ben_aspects = [a["planet"] for a in _d1_aspects_on_sign(planets, int(row["sign_index"])) if a["nature"] == "benefic" and a["planet"] != row["name"]]
        if mal_aspects:
            counters.append({"kind": "malefic_graha_drishti", "status": "present", "planets": mal_aspects})
        if ben_aspects:
            counters.append({"kind": "benefic_graha_drishti", "status": "mitigating", "planets": ben_aspects})
    return counters


def compare_lagna_and_moon_strength(doc: dict[str, Any]) -> dict[str, Any]:
    """Deterministic comparison of Lagna vs natal Moon strength for dual-frame rules (e.g. PHALA:L000552).

    Evaluates documented Parashari/Phaladeepika indicators:
    1. Occupant & full Graha Drishti support on Lagna sign vs Moon sign.
    2. Shadbala ratio of Lagna lord vs Moon (and Moon sign lord) when available.
    3. Bhava Bala of H1 vs Moon's house when available.
    4. Birth-time stability: if Lagna is unestablished or shifts sign, status='unresolved'.
    When indicators disagree or lie within a close margin (<0.10 ratio difference and tied occupancy/aspects),
    returns winner='unresolved_tie' with BOTH frames' H10/lord/D9-lord data so downstream rules evaluate both branches.
    """
    planets, p_paths = _planets_map(doc)
    lagna = (doc.get("core") or {}).get("lagna") or {}
    moon = planets.get("Moon") or {}
    sens = doc.get("birth_sensitivity") or {}
    asc_ok = sens.get("ascendant_established", True) is not False and "core.lagna.sign" not in (sens.get("changed_paths") or {})

    if not lagna or not moon or not asc_ok:
        return {
            "winner": "unresolved",
            "reason": "Ascendant sign is not invariant across the birth-time interval; evaluate Moon frame or both branches.",
            "ascendant_established": asc_ok,
            "lagna": {"sign": lagna.get("sign"), "lord": lagna.get("sign_lord")},
            "moon": {"sign": moon.get("sign"), "lord": SIGN_LORDS.get(str(moon.get("sign")), None)},
            "evidence_paths": ["core.lagna", p_paths.get("Moon", "core.planets[1]")],
        }

    lagna_idx = int(lagna["sign_index"])
    moon_idx = int(moon["sign_index"])
    lagna_lord = SIGN_LORDS[lagna["sign"]]
    moon_lord = SIGN_LORDS[moon["sign"]]

    lagna_occ = [n for n, r in planets.items() if r.get("sign_index") == lagna_idx]
    moon_occ = [n for n, r in planets.items() if r.get("sign_index") == moon_idx and n != "Moon"]
    lagna_asp = _d1_aspects_on_sign(planets, lagna_idx)
    moon_asp = _d1_aspects_on_sign(planets, moon_idx)

    # Shadbala lookup (supports either strengths.shad_bala_summary or strength_full.shad_bala_summary)
    sb = ((doc.get("strengths") or {}).get("shad_bala_summary")
          or (doc.get("strength_full") or {}).get("shad_bala_summary") or {})
    sb_path = ("strengths.shad_bala_summary"
               if (doc.get("strengths") or {}).get("shad_bala_summary")
               else ("strength_full.shad_bala_summary" if (doc.get("strength_full") or {}).get("shad_bala_summary") else None))
    rupas = sb.get("total_rupas_by_planet") or {}
    ratios = sb.get("strength_ratio_by_planet") or {}

    lagna_lord_rupas = rupas.get(lagna_lord)
    moon_rupas = rupas.get("Moon")
    moon_lord_rupas = rupas.get(moon_lord)
    lagna_lord_ratio = ratios.get(lagna_lord)
    moon_ratio = ratios.get("Moon")
    moon_lord_ratio = ratios.get(moon_lord)

    # Compute H10 summary for BOTH candidate frames so dual-branch reasoning has zero hidden state
    d9, d9_path = _varga_block(doc, "D9")
    d9_planets = _varga_planets_dict(d9)

    def _h10_branch(ref_sign_idx: int, label: str) -> dict[str, Any]:
        h10_idx = (ref_sign_idx + 9) % 12
        h10_sign = SIGNS[h10_idx]
        h10_lord = SIGN_LORDS[h10_sign]
        occ = [n for n in PLANET_ORDER if (planets.get(n) or {}).get("sign_index") == h10_idx]
        d9_row = d9_planets.get(h10_lord) or {}
        d9_sign = d9_row.get("sign")
        return {
            "frame": label,
            "reference_sign": SIGNS[ref_sign_idx],
            "h10_sign": h10_sign,
            "h10_lord": h10_lord,
            "h10_occupants": occ,
            "h10_lord_d1_sign": (planets.get(h10_lord) or {}).get("sign"),
            "h10_lord_d9_sign": d9_sign,
            "h10_lord_d9_lord": SIGN_LORDS.get(d9_sign) if d9_sign else None,
        }

    branch_lagna = _h10_branch(lagna_idx, "D1")
    branch_moon = _h10_branch(moon_idx, "MOON")

    # Indicator tally (explicitly recorded, never hidden behind a black-box verdict)
    lagna_criteria: list[str] = []
    moon_criteria: list[str] = []

    lagna_ben = sum(1 for n in lagna_occ if n in NATURAL_BENEFICS) + sum(1 for a in lagna_asp if a["nature"] == "benefic")
    moon_ben = sum(1 for n in moon_occ if n in NATURAL_BENEFICS) + sum(1 for a in moon_asp if a["nature"] == "benefic")
    if len(lagna_occ) > len(moon_occ):
        lagna_criteria.append(f"more_occupants({len(lagna_occ)}>{len(moon_occ)})")
    elif len(moon_occ) > len(lagna_occ):
        moon_criteria.append(f"more_occupants({len(moon_occ)}>{len(lagna_occ)})")

    if lagna_ben > moon_ben:
        lagna_criteria.append(f"more_benefic_association({lagna_ben}>{moon_ben})")
    elif moon_ben > lagna_ben:
        moon_criteria.append(f"more_benefic_association({moon_ben}>{lagna_ben})")

    # Compare ruler Shadbala ratio (when Lagna is Cancer, Lagna lord IS Moon, so compare Lagna lord vs Moon's sign lord!)
    comp_right_name = moon_lord if lagna_lord == "Moon" else "Moon"
    comp_right_ratio = moon_lord_ratio if lagna_lord == "Moon" else moon_ratio
    if isinstance(lagna_lord_ratio, (int, float)) and isinstance(comp_right_ratio, (int, float)):
        if lagna_lord_ratio - comp_right_ratio >= 0.10:
            lagna_criteria.append(f"ruler_shadbala_ratio({lagna_lord}={lagna_lord_ratio:.2f}>{comp_right_name}={comp_right_ratio:.2f})")
        elif comp_right_ratio - lagna_lord_ratio >= 0.10:
            moon_criteria.append(f"ruler_shadbala_ratio({comp_right_name}={comp_right_ratio:.2f}>{lagna_lord}={lagna_lord_ratio:.2f})")

    if lagna_criteria and not moon_criteria:
        winner = "D1"
        reason = "Lagna stronger across evaluated Parashari criteria: " + ", ".join(lagna_criteria)
    elif moon_criteria and not lagna_criteria:
        winner = "MOON"
        reason = "Chandra Lagna (Moon) stronger across evaluated Parashari criteria: " + ", ".join(moon_criteria)
    else:
        winner = "both_branches_required"
        reason = (
            f"Competing strength indicators split or remain close (Lagna: {lagna_criteria or ['none']}; "
            f"Moon: {moon_criteria or ['none']}); retain both Lagna and Moon branches explicitly."
        )

    ev_paths = ["core.lagna", p_paths.get("Moon", "core.planets[1]")]
    if sb_path:
        ev_paths.append(sb_path)
    if d9:
        ev_paths.append(d9_path)

    return {
        "method": "Parashari/Phaladeepika rasi-strength comparison (occupancy, benefic association/aspect, ruler Shadbala ratio)",
        "winner": winner,
        "reason": reason,
        "lagna": {
            "sign": lagna["sign"], "degree": lagna.get("degree"), "lord": lagna_lord,
            "occupants": lagna_occ, "benefic_support_count": lagna_ben,
            "lord_shadbala_rupas": lagna_lord_rupas, "lord_shadbala_ratio": lagna_lord_ratio,
            "criteria_won": lagna_criteria,
        },
        "moon": {
            "sign": moon["sign"], "degree": moon.get("degree"), "sign_lord": moon_lord,
            "co_occupants": moon_occ, "benefic_support_count": moon_ben,
            "moon_shadbala_rupas": moon_rupas, "moon_shadbala_ratio": moon_ratio,
            "sign_lord_shadbala_rupas": moon_lord_rupas, "sign_lord_shadbala_ratio": moon_lord_ratio,
            "criteria_won": moon_criteria,
        },
        "branches": {"D1": branch_lagna, "MOON": branch_moon},
        "evidence_paths": ev_paths,
    }


def _parse_factor(raw_factor: str) -> tuple[str, str]:
    s = raw_factor.strip()
    if ":" in s:
        kind, arg = s.split(":", 1)
        return kind.strip().lower(), arg.strip()
    low = s.lower().replace("-", "_").replace(" ", "_")
    if low in ("lagna", "ascendant", "लग्न"):
        return "lagna", "lagna"
    if low in ("frame_strength", "lagna_vs_moon", "stronger_of_lagna_or_moon"):
        return "frame_strength", ""
    if low in ("vimshottari", "vimsottari", "dasha", "mahadasha", "antardasha", "विंशोत्तरी", "दशा"):
        return "vimshottari", ""
    if low in ("narayana", "narayana_dasha", "rasi_dasha", "नारायण"):
        return "narayana", ""
    if low in ("sensitivity", "birth_sensitivity"):
        return "sensitivity", ""
    if low in ("manglik", "kuja_dosha", "मांगलिक"):
        return "dosha", "manglik"
    if low.endswith("_lord") or low.startswith("lord_of_"):
        target = low[:-5] if low.endswith("_lord") else low[8:]
        return "lord", target
    if _normalize_planet(s):
        return "planet", _normalize_planet(s) or s
    if _normalize_house(low):
        return "house", str(_normalize_house(low))
    if low in KARAKA_ALIASES:
        return "karaka", KARAKA_ALIASES[low]
    if low in ARUDHA_ALIASES:
        return "arudha", ARUDHA_ALIASES[low]
    raise ValueError(f"Unsupported factor {raw_factor!r}. Run chart-query --discover to see supported factors and aliases.")


_timing_bound = timing_contract.bound
_timing_span = timing_contract.span


def _interval_overlaps(row_start: str, row_end: str, q_start: str, q_end: str) -> bool:
    row = _timing_span(row_start, row_end)
    query = _timing_span(q_start, q_end)
    return bool(row and query and row[0] < query[1] and query[0] < row[1])


def _hierarchy_depth(rows: Any, minimum: int = 1) -> int:
    rows = rows if isinstance(rows, list) else [rows]
    return max([minimum] + [r["level"] for r in rows
                            if isinstance(r, dict) and isinstance(r.get("level"), int)
                            and r["level"] > 0])


def _running_rows(running: Any, q_start: str | None, q_end: str | None,
                  root: str, *, narayana: bool = False) -> list[dict[str, Any]]:
    """Normalize overlapping hierarchy rows while retaining source indices."""
    import re

    served = _filter_running_levels(running, q_start, q_end)
    source = running if isinstance(running, list) else [running]
    result = []
    for i, row in enumerate(source):
        if not isinstance(row, dict) or row not in served:
            continue
        normalized = {**row, "evidence_path": f"{root}[{i}]" if isinstance(running, list) else root}
        if narayana:
            signs, lords = [], []
            raw_signs = row.get("signs")
            for raw in raw_signs if isinstance(raw_signs, (list, tuple)) else []:
                match = re.fullmatch(r"([^()]+)\(([^()]+)\)", raw) if isinstance(raw, str) else None
                signs.append(match.group(1) if match else raw)
                lords.append(match.group(2) if match else None)
            normalized.update(sign_chain=signs, lord_chain=lords)
        normalized["period_fact"] = timing_contract.fact(normalized, system="narayana" if narayana else "vimshottari", section="running")
        result.append(normalized)
    return result


def _period_scope(doc, scope, rows, declarations, observed, minimum):
    depth, declared, invalid = timing_contract.required_depth(declarations, observed, minimum)
    facts = [row["period_fact"] for row in rows]
    report = timing_contract.assess(facts, scope["requested_start"], scope["requested_end"], depth)
    incomplete = not report["complete"] or bool(invalid)
    scope.update(required_period_depth=depth, depth_declarations=declared,
                 invalid_depth_declarations=invalid, available_period_depth=report["available_depth"],
                 proven_period_depth=report["proven_depth"], periods_incomplete=incomplete,
                 period_conflicts=report["conflicts"], snapshot_sha256=timing_contract.digest(doc),
                 predicate_semantics="any-level occurrence unless a level, ordered chain or whole-window selector is specified")
    return incomplete


def query_period_facts(doc, *, system, date=None, start=None, end=None):
    """Reassemble all public pages, rejecting a stale or stalled continuation."""
    first = query_chart(doc, factor=system, date=date, start=start, end=end)
    if first["availability"] != "available":
        return first, [], False
    digest = first["date_scope"].get("snapshot_sha256")
    facts = []
    current, page = first, 1
    while True:
        if current["availability"] != "available" or current["date_scope"].get("snapshot_sha256") != digest:
            return first, facts, False
        value = current["value"]
        if isinstance(value, list):
            rows = value
            sections = []
        elif isinstance(value, dict):
            sections = [value.get(k) for k in ("overlapping_antardashas", "overlapping_periods",
                       "pratyantardashas", "calendar_ancestor_periods", "running_periods")]
            rows = [r for section in sections for r in paged_rows(section)]
        else:
            return first, facts, False
        for row in rows:
            if not isinstance(row.get("period_fact"), dict):
                return first, facts, False
            facts.append(row["period_fact"])
        pending = [s for s in sections if isinstance(s, dict) and not s.get("complete")]
        if not pending:
            return first, facts, True
        if any(s.get("next_cursor") != page + 1 for s in pending):
            return first, facts, False
        page += 1
        current = query_chart(doc, factor=system, date=date, start=start, end=end, page=page)


def _paged(rows: list[dict[str, Any]], page_size: int, *, page: int = 1) -> dict[str, Any]:
    """Build the bounded-page contract for a list of matched timeline rows.

    Every interval query reports the *total* number of matching rows, the number
    actually returned, a complete flag, a page digest and a next cursor. This
    prevents silent truncation: an agent can always tell whether a page is the
    full result or a partial slice with more rows available.
    """
    total = len(rows)
    lo = (page - 1) * page_size
    hi = lo + page_size
    page_rows = rows[lo:hi]
    import hashlib
    import json as _json
    digest = hashlib.sha256(_json.dumps(page_rows, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
    complete = hi >= total
    return {
        "total_rows": total,
        "returned_rows": len(page_rows),
        "complete": complete,
        "page": page,
        "page_size": page_size,
        "page_digest": digest,
        "next_cursor": (page + 1) if not complete else None,
        "rows": page_rows,
    }


def _running_overlaps(running: Any, q_start: str | None, q_end: str | None) -> bool:
    """True if the running-period value covers the requested scope.

    Accepts the multi-level list form, the degraded single-dict form, or the
    error dict. A running period that does not actually overlap the requested
    interval must never be served as `available` — that is the stale-value bug
    where a 2026 running period was returned for a 2036 request.
    """
    if not running:
        return False
    if isinstance(running, dict) and "__error__" in running:
        return False
    candidates: list[dict[str, Any]] = []
    if isinstance(running, list):
        candidates = [r for r in running if isinstance(r, dict)]
    elif isinstance(running, dict):
        candidates = [running]
    if not candidates or not (q_start and q_end):
        return False
    return any(_interval_overlaps(str(r.get("start") or ""), str(r.get("end") or ""), q_start, q_end) for r in candidates)


def paged_rows(value: Any) -> list[dict[str, Any]]:
    """Return the row list from a paged interval result or a bare list.

    After the pagination fix, interval queries return ``{"overlapping_antardashas":
    <paged dict>}`` where the paged dict carries ``rows`` plus total/continuation
    metadata. Interpreters and the rule evaluator must read the rows through this
    helper so both the legacy list form and the new paged form are consumed
    identically — otherwise iterating a paged dict yields its string keys and
    crashes with ``'str' object has no attribute 'get'``.
    """
    if value is None:
        return []
    if isinstance(value, list):
        return [r for r in value if isinstance(r, dict)]
    if isinstance(value, dict):
        rows = value.get("rows")
        if isinstance(rows, list):
            return [r for r in rows if isinstance(r, dict)]
        return []
    return []


def _filter_running_levels(running: Any, q_start: str | None, q_end: str | None) -> list[dict[str, Any]]:
    """Return only the running-hierarchy levels that overlap the requested scope.

    The running hierarchy is nested (mahadasha → antardasha → pratyantardasha …).
    When a specific date is requested, deeper sub-periods may have already expired
    even though the enclosing mahadasha is still active. Returning the whole list
    serves expired sub-periods as if they were current, so each level is filtered
    independently here. Without an explicit scope, the full hierarchy is returned.
    """
    if not running:
        return []
    if isinstance(running, dict) and "__error__" in running:
        return []
    if isinstance(running, dict):
        running = [running]
    levels = [r for r in running if isinstance(r, dict)]
    if not (q_start and q_end):
        return levels
    return [r for r in levels
            if _interval_overlaps(str(r.get("start") or ""), str(r.get("end") or ""), q_start, q_end)]


def _check_date_scope(doc: dict[str, Any], date: str | None, start: str | None, end: str | None) -> tuple[bool, dict[str, Any], str | None]:
    """Validate requested date/interval against the document's computed timing window / reference date."""
    meta = doc.get("__meta__") or {}
    q = doc.get("__query__") or {}
    ref_date = str(q.get("reference_date") or meta.get("reference_date") or meta.get("now_reference_date") or (doc.get("transits") or {}).get("date") or "")[:10]
    tw = q.get("timing_window") or q.get("window") or meta.get("timing_window") or {}
    w_start = str(tw.get("start") or "")[:10]
    w_end = str(tw.get("end") or "")[:10]

    req_start = start or date or w_start or ref_date
    req_end = end or date or w_end or ref_date
    scope = {
        "requested_start": req_start or None,
        "requested_end": req_end or None,
        "document_reference_date": ref_date or None,
        "document_window": {"start": w_start, "end": w_end} if w_start and w_end else None,
    }
    if req_start and req_end and not _timing_span(req_start, req_end):
        return False, scope, f"Invalid local interval: {req_start}..{req_end}."
    return True, scope, None


def query_chart(
    doc: dict[str, Any],
    *,
    factor: str,
    frame: str = "D1",
    date: str | None = None,
    start: str | None = None,
    end: str | None = None,
    page: int = 1,
    expand_competing_frame: bool = False,
    expand_counter: bool = False,
) -> dict[str, Any]:
    """Execute one compact, deterministic factor query against a chart or query evidence pack."""
    if not isinstance(page, int) or isinstance(page, bool) or page < 1:
        raise ValueError("page must be a positive integer")
    canon_frame = _normalize_frame(frame)
    kind, raw_arg = _parse_factor(factor)
    chart_id = _chart_owner(doc)
    planets, p_paths = _planets_map(doc)
    sens = doc.get("birth_sensitivity") or {}
    asc_established = sens.get("ascendant_established", True) is not False

    def _reply(
        *,
        canonical_factor: str,
        value: Any,
        availability: str,
        evidence_path: str | list[str],
        extra_conv: dict[str, Any] | None = None,
        date_scope: dict[str, Any] | None = None,
        needs_ascendant: bool = False,
        competing: Any = None,
        counters: Any = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        path_list = [evidence_path] if isinstance(evidence_path, str) else list(evidence_path)
        res: dict[str, Any] = {
            "chart_id": chart_id,
            "frame": canon_frame,
            "factor": canonical_factor,
            "date_scope": date_scope or {"kind": "natal"},
            "availability": availability,
            "value": value,
            "convention": _base_convention(doc, extra_conv),
            "sensitivity": _sensitivity_for_paths(doc, path_list, needs_ascendant=needs_ascendant),
            "evidence_path": evidence_path,
        }
        if note:
            res["note"] = note
        if competing is not None:
            res["competing_frame"] = competing
        if counters is not None:
            res["counter_factors"] = counters
        return res

    # --- LAGNA ---
    if kind == "lagna":
        if not asc_established and canon_frame not in ("MOON", "SUN"):
            return _reply(canonical_factor="lagna", value=None,
                          availability="unavailable_ascendant_unestablished",
                          evidence_path="birth_sensitivity.ascendant_established", needs_ascendant=True,
                          note="Birth time does not establish an invariant Ascendant; query frame=MOON instead.")
        if canon_frame == "D1":
            lagna = (doc.get("core") or {}).get("lagna")
            if not lagna:
                return _reply(canonical_factor="lagna", value=None, availability="missing_section", evidence_path="core.lagna")
            val = {"sign": lagna.get("sign"), "degree": lagna.get("degree"), "longitude": lagna.get("longitude"),
                   "sign_lord": lagna.get("sign_lord"), "nakshatra": lagna.get("nakshatra"), "pada": lagna.get("nakshatra_pada")}
            comp = compare_lagna_and_moon_strength(doc) if expand_competing_frame else None
            return _reply(canonical_factor="lagna", value=val, availability="available",
                          evidence_path="core.lagna", needs_ascendant=True, competing=comp)
        if canon_frame in ("MOON", "SUN"):
            target = "Moon" if canon_frame == "MOON" else "Sun"
            row = planets.get(target)
            if not row:
                return _reply(canonical_factor="lagna", value=None, availability="missing_section", evidence_path="core.planets")
            return _reply(canonical_factor=f"reference_lagna:{target}",
                          value={"sign": row.get("sign"), "degree": row.get("degree"), "sign_lord": SIGN_LORDS.get(str(row.get("sign")))},
                          availability="available", evidence_path=p_paths[target], needs_ascendant=False)
        vb, vpath = _varga_block(doc, canon_frame)
        if not vb:
            return _reply(canonical_factor="lagna", value=None, availability="missing_section", evidence_path=vpath,
                          note=f"Section {vpath} is not loaded in this document; include or compute it first.")
        return _reply(
            canonical_factor="lagna",
            value={"sign": vb.get("lagna_sign"), "degree": vb.get("lagna_degree"), "sign_lord": SIGN_LORDS.get(str(vb.get("lagna_sign")))},
            availability="available", evidence_path=f"{vpath}.lagna_sign",
            extra_conv={"varga": canon_frame, "varga_method": "Parashari"}, needs_ascendant=True,
        )

    # --- PLANET ---
    if kind == "planet":
        planet = _normalize_planet(raw_arg)
        if not planet:
            raise ValueError(f"Unknown planet {raw_arg!r}.")
        if canon_frame in ("D1", "MOON", "SUN"):
            row = planets.get(planet)
            if not row:
                return _reply(canonical_factor=f"planet:{planet}", value=None, availability="missing_section", evidence_path="core.planets")
            if canon_frame == "D1":
                house = row.get("house") if asc_established else None
                ref_note = {"reference_point": "Lagna (Ascendant)"}
            else:
                ref_planet = "Moon" if canon_frame == "MOON" else "Sun"
                ref_row = planets.get(ref_planet) or {}
                house = _whole_sign_house(int(row["sign_index"]), int(ref_row["sign_index"])) if ref_row.get("sign_index") is not None else None
                ref_note = {"reference_point": f"Natal {ref_planet} ({ref_row.get('sign')})"}
            val = {
                "planet": planet,
                "sign": row.get("sign"),
                "degree": row.get("degree"),
                "house": house,
                "nakshatra": row.get("nakshatra"),
                "nakshatra_pada": row.get("nakshatra_pada"),
                "dignity": row.get("dignity"),
                "is_retrograde": row.get("is_retrograde"),
                "is_combust": row.get("is_combust"),
            }
            if row.get("sun_separation_deg") is not None:
                val["sun_separation_deg"] = row.get("sun_separation_deg")
            comp = None
            if expand_competing_frame:
                alt = "MOON" if canon_frame == "D1" else "D1"
                comp = query_chart(doc, factor=f"planet:{planet}", frame=alt)
            counters = _planet_counters(row, planets) if expand_counter else None
            ev_path = p_paths[planet] if canon_frame == "D1" else [p_paths[planet], p_paths["Moon" if canon_frame == "MOON" else "Sun"]]
            return _reply(
                canonical_factor=f"planet:{planet}", value=val, availability="available",
                evidence_path=ev_path, extra_conv=ref_note,
                needs_ascendant=(canon_frame == "D1" and house is not None),
                competing=comp, counters=counters,
            )
        # Divisional chart (D2..D60) — strictly returns the requested varga, NEVER D1!
        vb, vpath = _varga_block(doc, canon_frame)
        if not vb:
            err = _section_error(doc, vpath.split(".", 1)[0])
            return _reply(
                canonical_factor=f"planet:{planet}", value=None,
                availability="computation_error" if err else "missing_section",
                evidence_path=vpath,
                extra_conv={"varga": canon_frame},
                note=f"Divisional chart {canon_frame} is not in this document; never substitute D1.",
            )
        vr, vr_path = _varga_planet_row(vb, vpath, planet)
        if vr and vr_path:
            val = {
                "planet": planet,
                "varga": canon_frame,
                "sign": vr.get("sign"),
                "sign_lord": SIGN_LORDS.get(str(vr.get("sign"))),
                "degree": vr.get("degree"),
                "house": vr.get("house") if asc_established else None,
                "dignity": vr.get("dignity"),
            }
            if canon_frame == "D60" and vr.get("shashtyamsa_deity"):
                val["shashtyamsa_deity"] = vr.get("shashtyamsa_deity")
            comp = query_chart(doc, factor=f"planet:{planet}", frame="D1") if expand_competing_frame else None
            return _reply(
                canonical_factor=f"planet:{planet}", value=val, availability="available",
                evidence_path=vr_path,
                extra_conv={"varga": canon_frame, "varga_method": "Parashari"},
                needs_ascendant=False, competing=comp,
            )
        return _reply(canonical_factor=f"planet:{planet}", value=None, availability="missing_section", evidence_path=vpath)

    # --- HOUSE & HOUSE LORD ---
    if kind in ("house", "lord"):
        hnum = _normalize_house(raw_arg)
        if not hnum:
            raise ValueError(f"Unknown house {raw_arg!r}; pass 1..12 or alias (e.g. H10, karma, kalatra).")
        if canon_frame == "D1" and not asc_established:
            return _reply(
                canonical_factor=f"{kind}:H{hnum}", value=None,
                availability="unavailable_ascendant_unestablished",
                evidence_path="birth_sensitivity.ascendant_established", needs_ascendant=True,
                note=f"H{hnum} from Lagna is unestablished across the birth-time interval; query frame=MOON instead.",
            )
        if canon_frame in ("D1", "MOON", "SUN"):
            if canon_frame == "D1":
                lagna = (doc.get("core") or {}).get("lagna") or {}
                if lagna.get("sign_index") is None:
                    return _reply(canonical_factor=f"{kind}:H{hnum}", value=None, availability="missing_section", evidence_path="core.lagna")
                ref_idx = int(lagna["sign_index"])
                ev_base: str | list[str] = f"core.houses[{hnum - 1}]"
                ref_label = f"Lagna ({lagna.get('sign')})"
            else:
                rp = "Moon" if canon_frame == "MOON" else "Sun"
                rrow = planets.get(rp) or {}
                if rrow.get("sign_index") is None:
                    return _reply(canonical_factor=f"{kind}:H{hnum}", value=None, availability="missing_section", evidence_path="core.planets")
                ref_idx = int(rrow["sign_index"])
                ev_base = p_paths[rp]
                ref_label = f"Natal {rp} ({rrow.get('sign')})"
            h_idx = (ref_idx + hnum - 1) % 12
            h_sign = SIGNS[h_idx]
            h_lord = SIGN_LORDS[h_sign]
            occupants = [n for n in PLANET_ORDER if (planets.get(n) or {}).get("sign_index") == h_idx]
            aspects = _d1_aspects_on_sign(planets, h_idx)

            if kind == "house":
                val = {
                    "house": hnum, "frame": canon_frame, "reference": ref_label,
                    "sign": h_sign, "sign_lord": h_lord,
                    "occupants": occupants,
                    "graha_drishti_aspects": aspects,
                }
                comp = None
                if expand_competing_frame:
                    alt = "MOON" if canon_frame == "D1" else "D1"
                    comp = {
                        "alternate_frame": query_chart(doc, factor=f"house:H{hnum}", frame=alt),
                        "frame_strength": compare_lagna_and_moon_strength(doc),
                    }
                counters = _planet_counters(planets[h_lord], planets) if (expand_counter and h_lord in planets) else None
                return _reply(
                    canonical_factor=f"house:H{hnum}", value=val, availability="available",
                    evidence_path=ev_base, extra_conv={"reference_point": ref_label},
                    needs_ascendant=(canon_frame == "D1"), competing=comp, counters=counters,
                )

            # kind == "lord"
            lord_row = planets.get(h_lord) or {}
            d9, d9_path = _varga_block(doc, "D9")
            d9_row, d9_ev = _varga_planet_row(d9, d9_path, h_lord)
            d9_sign = d9_row.get("sign") if d9_row else None
            d9_lord = SIGN_LORDS.get(str(d9_sign)) if d9_sign else None
            ev_list = [ev_base] if isinstance(ev_base, str) else list(ev_base)
            if h_lord in p_paths and p_paths[h_lord] not in ev_list:
                ev_list.append(p_paths[h_lord])
            if d9_ev:
                ev_list.append(d9_ev)
            val = {
                "house": hnum, "frame": canon_frame, "reference": ref_label,
                "house_sign": h_sign, "lord": h_lord,
                "d1_sign": lord_row.get("sign"),
                "d1_degree": lord_row.get("degree"),
                "d1_house_from_frame": _whole_sign_house(int(lord_row["sign_index"]), ref_idx) if lord_row.get("sign_index") is not None else None,
                "dignity": lord_row.get("dignity"),
                "is_retrograde": lord_row.get("is_retrograde"),
                "is_combust": lord_row.get("is_combust"),
                "navamsa_sign": d9_sign,
                "navamsa_sign_lord": d9_lord,
            }
            comp = None
            if expand_competing_frame:
                alt = "MOON" if canon_frame == "D1" else "D1"
                comp = {
                    "alternate_frame": query_chart(doc, factor=f"lord:H{hnum}", frame=alt),
                    "frame_strength": compare_lagna_and_moon_strength(doc),
                }
            counters = _planet_counters(lord_row, planets) if (expand_counter and lord_row) else None
            return _reply(
                canonical_factor=f"lord:H{hnum}", value=val, availability="available",
                evidence_path=ev_list, extra_conv={"reference_point": ref_label},
                needs_ascendant=(canon_frame == "D1"), competing=comp, counters=counters,
            )

        # Divisional house/lord
        if not asc_established:
            return _reply(canonical_factor=f"{kind}:H{hnum}", value=None,
                          availability="unavailable_ascendant_unestablished",
                          evidence_path="birth_sensitivity.ascendant_established", needs_ascendant=True)
        vb, vpath = _varga_block(doc, canon_frame)
        if not vb or not vb.get("lagna_sign"):
            return _reply(canonical_factor=f"{kind}:H{hnum}", value=None, availability="missing_section", evidence_path=vpath)
        ref_idx = SIGNS.index(vb["lagna_sign"])
        h_idx = (ref_idx + hnum - 1) % 12
        h_sign = SIGNS[h_idx]
        h_lord = SIGN_LORDS[h_sign]
        vpmap = _varga_planets_dict(vb)
        occ = [n for n, r in vpmap.items() if r.get("sign") == h_sign]
        lord_v = vpmap.get(h_lord, {})
        val = {
            "house": hnum, "varga": canon_frame, "sign": h_sign, "sign_lord": h_lord,
            "occupants": occ, "lord_sign_in_varga": lord_v.get("sign"), "lord_house_in_varga": lord_v.get("house"),
        }
        return _reply(canonical_factor=f"{kind}:H{hnum}", value=val, availability="available",
                      evidence_path=f"{vpath}.lagna_sign", extra_conv={"varga": canon_frame}, needs_ascendant=True)

    # --- FRAME STRENGTH (Lagna vs Moon) ---
    if kind == "frame_strength":
        cmp_res = compare_lagna_and_moon_strength(doc)
        return _reply(
            canonical_factor="frame_strength",
            value=cmp_res,
            availability="available" if cmp_res["winner"] != "unresolved" else "unavailable_ascendant_unestablished",
            evidence_path=cmp_res["evidence_paths"],
            extra_conv={"rule_context": "PHALA:L000552 / JP2:L000388 dual-frame strength evaluation"},
            needs_ascendant=True,
        )

    # --- COMBUSTION ---
    if kind == "combustion":
        planet = _normalize_planet(raw_arg)
        if not planet or planet in ("Sun", "Rahu", "Ketu"):
            raise ValueError(f"Specify a classical starry planet (Moon..Saturn) for combustion; got {raw_arg!r}.")
        if canon_frame != "D1":
            return _reply(canonical_factor=f"combustion:{planet}", value=None, availability="wrong_frame",
                          evidence_path="core.planets",
                          note="Classical BPHS combustion is defined by D1 ecliptic longitude separation from Sun, not divisional charts.")
        row = planets.get(planet)
        if not row:
            return _reply(canonical_factor=f"combustion:{planet}", value=None, availability="missing_section", evidence_path="core.planets")
        sep = row.get("angular_distance_from_sun") if row.get("angular_distance_from_sun") is not None else row.get("sun_separation_deg")
        orb = row.get("combustion_threshold_deg") if row.get("combustion_threshold_deg") is not None else row.get("combustion_orb_deg")
        val = {
            "planet": planet,
            "is_combust": row.get("is_combust"),
            "is_retrograde": row.get("is_retrograde"),
            "sun_separation_deg": sep,
            "combustion_orb_deg": orb,
            "combustion_rule": row.get("combustion_rule") or "bphs_standard",
            "library_is_combust": row.get("library_is_combust"),
            "combustion_library_mismatch": row.get("combustion_library_mismatch"),
        }
        return _reply(
            canonical_factor=f"combustion:{planet}", value=val, availability="available",
            evidence_path=p_paths[planet],
            extra_conv={"combustion_authority": "BPHS Ch. 3 / Phaladeepika Ch. 2 (retrograde-aware degree orbs)"},
        )

    # --- SHADBALA ---
    if kind == "shadbala":
        planet = _normalize_planet(raw_arg)
        if not planet or planet in ("Rahu", "Ketu"):
            raise ValueError(f"Shadbala is computed for the seven classical planets (Sun..Saturn); got {raw_arg!r}.")
        import math
        summaries = [(name, (doc.get(name) or {}).get("shad_bala_summary"))
                     for name in ("strengths", "strength_full")]
        fields = {"total_rupas": "total_rupas_by_planet",
                  "required_minimum_rupas": "required_minimum_rupas_by_planet",
                  "strength_ratio": "strength_ratio_by_planet",
                  "meets_required_minimum": "meets_required_minimum"}
        # A summary is one calculation profile; never splice missing fields
        # from another summary without explicit matching profile provenance.
        candidates = []
        for name, summary in summaries:
            if not isinstance(summary, dict):
                continue
            vals, paths, states = {}, {}, {}
            for output, source in fields.items():
                table = summary.get(source)
                value = table.get(planet) if isinstance(table, dict) else None
                valid = (isinstance(value, bool) if output == "meets_required_minimum" else
                         isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value))
                vals[output] = value if valid else None
                states[output] = "available" if valid else ("invalid" if value is not None else "missing")
                if valid:
                    paths[output] = f"{name}.shad_bala_summary.{source}.{planet}"
            candidates.append((vals, paths, states))
        available = [c for c in candidates if c[1]]
        if not available:
            return _reply(canonical_factor=f"shadbala:{planet}", value=None,
                          availability="missing_section", evidence_path="strengths.shad_bala_summary",
                          note="No valid Shadbala field for the requested planet.")
        vals, paths, states = available[0]
        conflicts = [field for field in paths if any(field in other_paths and other_vals[field] != vals[field]
                     for other_vals, other_paths, _ in available[1:])]
        status = "conflicting_data" if conflicts else "available" if len(paths) == len(fields) else "partial"
        return _reply(canonical_factor=f"shadbala:{planet}",
                      value={"planet": planet, **vals, "field_availability": states,
                             "field_paths": paths, "conflicting_fields": conflicts},
                      availability=status, evidence_path=list(paths.values()),
                      extra_conv={"strength_system": "Parashari Shadbala (BPHS Ch. 27)"})

    # --- VIMSHOTTARI ---
    if kind == "vimshottari":
        ok, scope, err = _check_date_scope(doc, date, start, end)
        if not ok:
            return _reply(canonical_factor="vimshottari", value=None, availability="wrong_date_scope",
                          evidence_path="dasha", date_scope=scope, note=err)
        dasha = doc.get("dasha") or {}
        q_s, q_e = scope["requested_start"], scope["requested_end"]
        timeline = dasha.get("vimsottari_timeline") or []
        running = dasha.get("running_vimsottari")
        year_conv = dasha.get("dasha_year_duration_effective") or "TRUE_SIDEREAL_YEAR (365.25493d)"
        conv = {"dasha_system": "Vimshottari (from Moon nakshatra longitude)", "year_convention": year_conv}
        served = _running_rows(running, q_s, q_e, "dasha.running_vimsottari")
        fd = doc.get("fine_dasha") or {}
        fine_key = next((k for k in ("calendar", "pratyantardasha", "rows") if k in fd), None)
        source = fd.get(fine_key) if fine_key else None
        fine_rows = []
        calendar_ancestors = []
        overlaps = []
        if q_s and q_e:
            overlaps = [
                {"mahadasha": r.get("mahadasha"), "antardasha": r.get("antardasha"),
                 "start": r.get("start"), "end": r.get("end"),
                 "evidence_path": f"dasha.vimsottari_timeline[{i}]",
                 "variant": r.get("variant"), "profile_id": r.get("profile_id")}
                for i, r in enumerate(timeline)
                if isinstance(r, dict) and _interval_overlaps(r.get("start"), r.get("end"), q_s, q_e)
            ]
            for row in overlaps:
                row["period_fact"] = timing_contract.fact(row, system="vimshottari", section="coarse")
            # Calendar rows are clipped to the prepared window. Never use
            # period_start/period_end to invent coverage outside that window.
            query_span = _timing_span(q_s, q_e)
            calendar_window = (_timing_span(fd.get("from"), fd.get("to"), inclusive_day_end=False)
                               if fd.get("from") or fd.get("to") else None)
            if isinstance(source, list):
                for i, r in enumerate(source):
                    if not isinstance(r, dict):
                        continue
                    span = _timing_span(r.get("start"), r.get("end"))
                    if not span or not query_span:
                        continue
                    if fd.get("from") or fd.get("to"):
                        if not calendar_window:
                            continue
                        span = (max(span[0], calendar_window[0]), min(span[1], calendar_window[1]))
                    if span[0] >= span[1] or span[0] >= query_span[1] or span[1] <= query_span[0]:
                        continue
                    chain = r.get("lords") if fine_key == "calendar" else r.get("chain") or r.get("lords")
                    level = r.get("level")
                    if fine_key != "calendar" and not isinstance(level, int) and isinstance(chain, (list, tuple)):
                        level = len(chain)
                    # Preserve source timestamps/metadata and expose the
                    # actual bounded interval used by the coverage check.
                    row = {**r, "chain": chain, "level": level,
                           "evidence_path": f"fine_dasha.{fine_key}[{i}]"}
                    row["period_fact"] = timing_contract.fact(row, system="vimshottari", section="fine", effective_span=span)
                    if fine_key != "calendar" or level not in (1, 2) or not overlaps:
                        fine_rows.append(row)
                    else:
                        calendar_ancestors.append(row)
        declarations = {}
        if "depth" in fd:
            declarations["fine_dasha.depth"] = fd["depth"]
        if "running_depth" in dasha:
            declarations["dasha.running_depth"] = dasha["running_depth"]
        observed = max(_hierarchy_depth(source), _hierarchy_depth(running),
                       max([1] + [r["period_fact"]["level"] for r in fine_rows + calendar_ancestors]))
        minimum = 3 if timeline or fine_key else 1
        # An explicit shallow calculation is not automatically a request for depth three.
        if timing_contract.positive_depth(fd.get("depth")) or timing_contract.positive_depth(dasha.get("running_depth")):
            minimum = 2 if timeline else 1
        incomplete = _period_scope(doc, scope, overlaps + fine_rows + calendar_ancestors + served,
                                   declarations, observed, minimum)
        if overlaps or fine_rows:
            value = {"overlapping_antardashas": _paged(overlaps, 8, page=page),
                     "fine_periods_incomplete": incomplete}
            if fine_rows:
                value["pratyantardashas"] = _paged(fine_rows, 12, page=page)
            if calendar_ancestors:
                value["calendar_ancestor_periods"] = _paged(calendar_ancestors, 12, page=page)
            if served:
                value["running_periods"] = _paged(served, 8, page=page)
            sources = []
            if overlaps:
                sources.append("dasha.vimsottari_timeline")
            if fine_rows or calendar_ancestors:
                sources.append(f"fine_dasha.{fine_key}")
            if served:
                sources.append("dasha.running_vimsottari")
            return _reply(canonical_factor="vimshottari", value=value, availability="available",
                          evidence_path=sources, date_scope=scope, extra_conv=conv)
        if served:
            dropped = [r for r in _filter_running_levels(running, None, None)
                       if r not in _filter_running_levels(running, q_s, q_e)]
            note = f"Excluded {len(dropped)} non-overlapping running-hierarchy level(s)." if dropped else None
            return _reply(canonical_factor="vimshottari", value=served, availability="available",
                          evidence_path="dasha.running_vimsottari", date_scope=scope,
                          extra_conv=conv, note=note)
        if timeline or running or source:
            return _reply(canonical_factor="vimshottari", value=None, availability="wrong_date_scope",
                          evidence_path="dasha", date_scope=scope,
                          note=f"Loaded Vimshottari evidence does not overlap {q_s}..{q_e}.")
        return _reply(canonical_factor="vimshottari", value=None, availability="missing_section",
                      evidence_path="dasha", date_scope=scope)

    # --- NARAYANA ---
    if kind == "narayana":
        if not asc_established:
            return _reply(canonical_factor="narayana", value=None, availability="unavailable_ascendant_unestablished",
                          evidence_path="birth_sensitivity.ascendant_established", needs_ascendant=True,
                          note="Narayana sign dasha depends on the Ascendant and cannot be asserted when birth time leaves Ascendant unestablished.")
        ok, scope, err = _check_date_scope(doc, date, start, end)
        if not ok:
            return _reply(canonical_factor="narayana", value=None, availability="wrong_date_scope",
                          evidence_path="narayana", date_scope=scope, note=err)
        nar = doc.get("narayana") or {}
        q_s, q_e = scope["requested_start"], scope["requested_end"]
        rows = nar.get("antardasha_timeline") or []
        running = nar.get("running")
        served = _running_rows(running, q_s, q_e, "narayana.running", narayana=True)
        hits = []
        query_span = _timing_span(q_s, q_e)
        if query_span:
            for i, r in enumerate(rows):
                if not isinstance(r, dict):
                    continue
                # Engine timeline rows omit end. An adjacent start is the
                # known boundary; an open final row proves its start only.
                next_row = rows[i + 1] if i + 1 < len(rows) else None
                next_start = next_row.get("start") if isinstance(next_row, dict) else None
                # An inferred boundary is an exclusive instant even when
                # its source is a date-only start at midnight.
                inferred = _timing_bound(next_start) if not r.get("end") else None
                end_at = r.get("end") or (inferred.isoformat() if inferred is not None else None)
                stamp = _timing_bound(r.get("start"))
                start_known = (not end_at and stamp is not None and query_span[0] <= stamp < query_span[1])
                if not (start_known or _interval_overlaps(r.get("start"), end_at, q_s, q_e)):
                    continue
                row = {**r, "end": end_at,
                       "evidence_path": f"narayana.antardasha_timeline[{i}]",
                       **({"end_evidence_path": f"narayana.antardasha_timeline[{i + 1}].start"}
                          if inferred is not None else {})}
                row["period_fact"] = timing_contract.fact(row, system="narayana", section="coarse")
                hits.append(row)
        declarations = {f"narayana.{key}": nar[key] for key in ("running_depth", "depth") if key in nar}
        incomplete = _period_scope(doc, scope, hits + served, declarations,
                                   _hierarchy_depth(running), 2 if rows else 1)
        conv = {"dasha_system": "Narayana Rasi Dasha (sign-based)"}
        # Do not let a partial or non-overlapping timeline suppress running
        # periods. Both sources contribute, each with its own pagination.
        if rows and (hits or served):
            value = {"overlapping_periods": _paged(hits, 8, page=page),
                     "periods_incomplete": incomplete}
            if served:
                value["running_periods"] = _paged(served, 8, page=page)
            sources = (["narayana.antardasha_timeline"] if hits else []) + (["narayana.running"] if served else [])
            return _reply(canonical_factor="narayana", value=value, availability="available",
                          evidence_path=sources, date_scope=scope, extra_conv=conv, needs_ascendant=True)
        if served:
            return _reply(canonical_factor="narayana", value=served, availability="available",
                          evidence_path="narayana.running", date_scope=scope,
                          extra_conv=conv, needs_ascendant=True)
        if rows or running:
            return _reply(canonical_factor="narayana", value=None, availability="wrong_date_scope",
                          evidence_path="narayana", date_scope=scope, needs_ascendant=True,
                          note=f"No Narayana period in loaded evidence overlaps {q_s}..{q_e}.")
        return _reply(canonical_factor="narayana", value=None, availability="missing_section",
                      evidence_path="narayana", date_scope=scope)

    # --- TRANSIT SEARCH PREDICATE WINDOWS (not planetary placements) ---
    if kind == "transit_window":
        ok, scope, err = _check_date_scope(doc, date, start, end)
        if not ok:
            return _reply(canonical_factor=f"transit_window:{raw_arg}", value=None,
                          availability="wrong_date_scope", evidence_path="transit_search", date_scope=scope, note=err)
        searched = (doc.get("transit_search") or {}).get("queries") or []
        query_span = _timing_span(scope["requested_start"], scope["requested_end"])
        matched = [(i, query) for i, query in enumerate(searched)
                   if isinstance(query, dict) and query.get("spec") == raw_arg]
        if not matched or not query_span:
            return _reply(canonical_factor=f"transit_window:{raw_arg}", value=None,
                          availability="missing_section", evidence_path="transit_search.queries", date_scope=scope,
                          note="No exact prepared transit search specification or requested interval.")
        windows, searches = [], []
        complete = False
        for i, query in matched:
            root = f"transit_search.queries[{i}]"
            scan = _timing_span(query.get("from"), query.get("to"), inclusive_day_end=False)
            search_rows = query.get("windows")
            valid_scan = bool(scan and isinstance(search_rows, list) and "__error__" not in query)
            searches.append({"path": root, "from": query.get("from"), "to": query.get("to"),
                             "step_days": query.get("step_days"), "valid_scan": valid_scan})
            if valid_scan and scan[0] <= query_span[0] and scan[1] >= query_span[1]:
                complete = True
            if not valid_scan:
                continue
            for j, row in enumerate(search_rows):
                if not isinstance(row, dict):
                    complete = False
                    continue
                bounds = _timing_span(row.get("start"), row.get("end"), inclusive_day_end=False)
                if not bounds:
                    complete = False
                    continue
                lo, hi = max(bounds[0], scan[0], query_span[0]), min(bounds[1], scan[1], query_span[1])
                if lo < hi:
                    windows.append({**row, "matched_start": lo.isoformat(), "matched_end": hi.isoformat(),
                                    "evidence_path": f"{root}.windows[{j}]"})
        status = "available" if complete else "partial" if windows else "wrong_date_scope"
        return _reply(canonical_factor=f"transit_window:{raw_arg}",
                      value={"spec": raw_arg, "windows": _paged(windows, 12, page=page),
                             "searches": searches, "scan_covers_interval": complete,
                             "semantics": "sampled predicate windows, not planet placements or continuous numerical certification"},
                      availability=status, evidence_path=[s["path"] for s in searches], date_scope=scope)

    # --- TRANSIT (WITH CLASSICAL GOCHARA VEDHA CHECK FROM PHALA:L001630!) ---
    if kind == "transit":
        planet = _normalize_planet(raw_arg)
        if not planet:
            raise ValueError(f"Unknown transit planet {raw_arg!r}.")
        ok, scope, err = _check_date_scope(doc, date, start, end)
        if not ok:
            return _reply(canonical_factor=f"transit:{planet}", value=None, availability="wrong_date_scope",
                          evidence_path="transits", date_scope=scope, note=err)
        tr = doc.get("transits") or {}
        tr_date = str(tr.get("date") or "")[:10]
        # A point placement is only valid on the actual snapshot date.
        # Search windows are predicate evidence, not a substitute placement.
        if not (date or start or end):
            scope["requested_start"] = scope["requested_end"] = tr_date or None
        if not tr_date or scope["requested_start"] != tr_date or scope["requested_end"] != tr_date:
            return _reply(canonical_factor=f"transit:{planet}", value=None, availability="wrong_date_scope",
                          evidence_path="transits.date", date_scope=scope,
                          note=f"Transit snapshot is for {tr_date or 'an unknown date'}; request a matching point snapshot or transit_window:<exact spec>.")

        t_rows = tr.get("transits") or []
        by_planet = {r.get("planet"): (idx, r) for idx, r in enumerate(t_rows) if isinstance(r, dict) and r.get("planet")}
        if planet not in by_planet:
            return _reply(canonical_factor=f"transit:{planet}", value=None, availability="missing_section",
                          evidence_path="transits.transits", date_scope=scope)
        idx, trow = by_planet[planet]
        h_moon = trow.get("transit_house_from_moon")
        vedha_rule = GOCHARA_VEDHA.get(planet)
        gochara_info: dict[str, Any] = {"reference": "Natal Moon (Chandra Lagna)"}
        if vedha_rule and isinstance(h_moon, int):
            fav = vedha_rule["favorable"]
            exempt = vedha_rule["exempt_planet"]
            if h_moon in fav:
                vedha_house = fav[h_moon]
                obstructors = [
                    p for p, (_, pr) in by_planet.items()
                    if p not in (planet, "Rahu", "Ketu", exempt)
                    and pr.get("transit_house_from_moon") == vedha_house
                ]
                gochara_info.update({
                    "classical_favorable_house": True,
                    "vedha_house_from_moon": vedha_house,
                    "vedha_obstructed": bool(obstructors),
                    "vedha_obstructing_planets": obstructors,
                    "father_son_exempt_planet": exempt,
                    "effective_result": "obstructed_by_vedha" if obstructors else "unobstructed_favorable",
                })
            else:
                gochara_info.update({
                    "classical_favorable_house": False,
                    "vedha_obstructed": False,
                    "effective_result": "non_favorable_house",
                })
        val = {
            "date": tr_date,
            "planet": planet,
            "transit_sign": trow.get("transit_sign"),
            "house_from_natal_moon": h_moon,
            "house_from_lagna": trow.get("transit_house_from_lagna") if asc_established else None,
            "gochara": gochara_info,
        }
        counters = None
        if expand_counter and gochara_info.get("vedha_obstructed"):
            counters = [{
                "kind": "gochara_vedha",
                "status": "present",
                "detail": (
                    f"{planet} in H{h_moon} from Moon suffers Vedha from "
                    f"{', '.join(gochara_info['vedha_obstructing_planets'])} in H{gochara_info['vedha_house_from_moon']} (PHALA:L001630)."
                ),
            }]
        return _reply(
            canonical_factor=f"transit:{planet}", value=val, availability="available",
            evidence_path=f"transits.transits[{idx}]", date_scope={**scope, "snapshot_date": tr_date},
            extra_conv={"transit_authority": "Phaladeepika Ch. 26 Gochara from natal Moon with Vedha check"},
            counters=counters,
        )

    # --- SARVASHTAKAVARGA ---
    if kind == "sav":
        av = doc.get("ashtakavarga") or {}
        if not av:
            return _reply(canonical_factor=f"sav:{raw_arg}", value=None, availability="missing_section", evidence_path="ashtakavarga")
        hnum = _normalize_house(raw_arg)
        if hnum:
            if not asc_established:
                return _reply(canonical_factor=f"sav:H{hnum}", value=None, availability="unavailable_ascendant_unestablished",
                              evidence_path="birth_sensitivity.ascendant_established", needs_ascendant=True)
            by_h = av.get("samudhaya_by_house") or {}
            key = f"H{hnum}" if f"H{hnum}" in by_h else str(hnum)
            return _reply(canonical_factor=f"sav:H{hnum}", value={"house": hnum, "bindus": by_h.get(key)},
                          availability="available" if key in by_h else "missing_section",
                          evidence_path=f"ashtakavarga.samudhaya_by_house.{key}",
                          extra_conv={"bindu_convention": "favorable_bindus (Parashari Samudaya Ashtakavarga)"}, needs_ascendant=True)
        sign_match = next((s for s in SIGNS if s.lower() == raw_arg.strip().lower()), None)
        if sign_match:
            by_s = av.get("samudhaya_by_sign") or {}
            return _reply(canonical_factor=f"sav:{sign_match}", value={"sign": sign_match, "bindus": by_s.get(sign_match)},
                          availability="available" if sign_match in by_s else "missing_section",
                          evidence_path=f"ashtakavarga.samudhaya_by_sign.{sign_match}",
                          extra_conv={"bindu_convention": "favorable_bindus"})
        raise ValueError(f"Pass house (H1..H12) or sign (Aries..Pisces) to sav:<target>; got {raw_arg!r}.")

    # --- ARUDHA ---
    if kind == "arudha":
        pada = ARUDHA_ALIASES.get(raw_arg.lower(), raw_arg.upper())
        if not asc_established:
            return _reply(canonical_factor=f"arudha:{pada}", value=None, availability="unavailable_ascendant_unestablished",
                          evidence_path="birth_sensitivity.ascendant_established", needs_ascendant=True)
        rows = ((doc.get("arudhas") or {}).get("bhava_arudhas_signs") or {}).get("by_house") or []
        for idx, r in enumerate(rows):
            if isinstance(r, dict) and r.get("pada") == pada:
                sign = r.get("sign")
                return _reply(
                    canonical_factor=f"arudha:{pada}",
                    value={"pada": pada, "label": r.get("label"), "sign": sign, "sign_lord": SIGN_LORDS.get(str(sign))},
                    availability="available", evidence_path=f"arudhas.bhava_arudhas_signs.by_house[{idx}]",
                    extra_conv={"tradition": "Parashari Bhava Pada (BPHS Ch. 29)"}, needs_ascendant=True,
                )
        return _reply(canonical_factor=f"arudha:{pada}", value=None, availability="missing_section",
                      evidence_path="arudhas.bhava_arudhas_signs")

    # --- CHARA KARAKA ---
    if kind == "karaka":
        role = KARAKA_ALIASES.get(raw_arg.lower(), raw_arg.lower())
        ksec = doc.get("karakas") or {}
        if role not in ksec:
            return _reply(canonical_factor=f"karaka:{role}", value=None, availability="missing_section", evidence_path=f"karakas.{role}")
        pl = ksec[role]
        prow = planets.get(pl) or {}
        d9, d9_path = _varga_block(doc, "D9")
        d9_row, _ = _varga_planet_row(d9, d9_path, pl)
        d9_sign = d9_row.get("sign") if d9_row else None
        return _reply(
            canonical_factor=f"karaka:{role}",
            value={"role": role, "planet": pl, "d1_sign": prow.get("sign"), "d1_degree": prow.get("degree"), "d9_sign": d9_sign},
            availability="available", evidence_path=f"karakas.{role}",
            extra_conv={"karaka_scheme": ksec.get("chara_karaka_scheme", "8-karaka Parashari (BPHS Ch. 32)")},
        )

    # --- DOSHA ---
    if kind == "dosha" and raw_arg.lower() in ("manglik", "kuja", "kuja_dosha"):
        mm = (doc.get("doshas") or {}).get("manglik_multi_reference")
        if mm is None:
            return _reply(canonical_factor="dosha:manglik", value=None, availability="missing_section",
                          evidence_path="doshas.manglik_multi_reference")
        return _reply(canonical_factor="dosha:manglik", value=mm, availability="available",
                      evidence_path="doshas.manglik_multi_reference",
                      extra_conv={"references_checked": "Lagna, Moon, Venus"}, needs_ascendant=True)

    # --- SENSITIVITY ---
    if kind == "sensitivity":
        if not sens:
            return _reply(canonical_factor="sensitivity", value=None, availability="missing_section", evidence_path="birth_sensitivity")
        return _reply(
            canonical_factor="sensitivity",
            value={
                "mode": sens.get("mode"),
                "time_accuracy": sens.get("time_accuracy"),
                "margin_minutes": sens.get("margin_minutes"),
                "time_range": sens.get("time_range"),
                "ascendant_established": sens.get("ascendant_established"),
                "sample_count": len(sens.get("cases") or []),
                "changed_paths": sorted((sens.get("changed_paths") or {}).keys()),
                "invariants": sens.get("invariants"),
            },
            availability="available", evidence_path="birth_sensitivity",
        )

    raise ValueError(f"Unsupported factor {factor!r}. Run chart-query --discover for valid syntax.")

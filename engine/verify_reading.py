"""Frame-aware mechanical checker for astrological analyses and delivered readings.

Verifies explicit chart-path citations, running dasha periods, and natural-language
astrological assertions (planet sign, house, degree, house rulership, Ascendant,
combustion, retrograde motion, yogas/doshas, and period pairs) across:
- Natal D1 (Rasi / birth chart)
- Divisional charts D2..D60 (Navamsa D9, Dasamsa D10, Drekkana D3, etc.)
- Chandra Lagna (from the Moon) and Surya Lagna (from the Sun)
- Gochara transits
- Primary native chart and partner chart (in two-chart compatibility bundles)

Also handles negation ("Mercury is not in Gemini", "is not combust"), classical
hypothetical rule clauses ("if Mercury is in Gemini..."), sensitivity-variant clauses
("5 minutes earlier the D10 Ascendant shifts to Pisces"), and unestablished Ascendant
guards when birth time is unknown or too wide to lock the rising sign.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
import sys

PLANETS = ("Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu")
PLANET_ALT = "|".join(PLANETS)
RAASI_NAMES = (
    "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
)
SIGN_ALT = "|".join(RAASI_NAMES)
SIGN_INDEX = {name: idx for idx, name in enumerate(RAASI_NAMES)}
SIGN_LORDS = {
    "Aries": "Mars", "Taurus": "Venus", "Gemini": "Mercury", "Cancer": "Moon",
    "Leo": "Sun", "Virgo": "Mercury", "Libra": "Venus", "Scorpio": "Mars",
    "Sagittarius": "Jupiter", "Capricorn": "Saturn", "Aquarius": "Saturn", "Pisces": "Jupiter",
}
SIGN_CO_LORDS = {"Scorpio": ["Ketu"], "Aquarius": ["Rahu"]}
WORD_ORDINALS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6,
    "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12,
}
ORDINAL_ALT = r"(?:\d{1,2}(?:st|nd|rd|th)|" + "|".join(WORD_ORDINALS) + r")"

VARGA_ALIASES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("D60", re.compile(r"\b(?:D-?60|shasht[iy]amsa|sixtieth\s+(?:division|chart))\b", re.IGNORECASE)),
    ("D30", re.compile(r"\b(?:D-?30|trimsamsa)\b", re.IGNORECASE)),
    ("D24", re.compile(r"\b(?:D-?24|chaturvimsamsa|siddhamsa)\b", re.IGNORECASE)),
    ("D20", re.compile(r"\b(?:D-?20|vimsamsa)\b", re.IGNORECASE)),
    ("D16", re.compile(r"\b(?:D-?16|shodasamsa|kalamsa)\b", re.IGNORECASE)),
    ("D12", re.compile(r"\b(?:D-?12|dwadasamsa|dvadasamsa|twelfth\s+division)\b", re.IGNORECASE)),
    ("D10", re.compile(r"\b(?:D-?10|dasamsa|dashamsha|dashamsa|tenfold\s+(?:division|chart)|career\s+divisional\s+chart)\b", re.IGNORECASE)),
    ("D9", re.compile(r"\b(?:D-?9|navamsa|navamsha|ninefold\s+(?:division|chart)|dharma[- ]spouse\s+chart)\b", re.IGNORECASE)),
    ("D7", re.compile(r"\b(?:D-?7|saptamsa|saptamsha)\b", re.IGNORECASE)),
    ("D4", re.compile(r"\b(?:D-?4|chaturthamsa|turyamsa)\b", re.IGNORECASE)),
    ("D3", re.compile(r"\b(?:D-?3|drekkana|dreshkana)\b", re.IGNORECASE)),
    ("D2", re.compile(r"\b(?:D-?2|hora\s+(?:chart|division))\b", re.IGNORECASE)),
)
RE_D1_FRAME = re.compile(
    r"\b(?:D-?1|rasi\s+chart|rashi\s+chart|birth\s+chart|natal\s+chart|main\s+birth\s+chart|from\s+(?:the\s+)?(?:ascendant|lagna|udaya\s+lagna))\b",
    re.IGNORECASE,
)
RE_MOON_FRAME = re.compile(
    r"\b(?:from\s+(?:the\s+)?(?:natal\s+)?moon|chandra\s+lagna|moon[- ]chart|counted\s+from\s+(?:the\s+)?moon)\b",
    re.IGNORECASE,
)
RE_SUN_FRAME = re.compile(
    r"\b(?:from\s+(?:the\s+)?(?:natal\s+)?sun|surya\s+lagna|counted\s+from\s+(?:the\s+)?sun)\b",
    re.IGNORECASE,
)
RE_TRANSIT_FRAME = re.compile(
    r"\b(?:in\s+transit|transiting|transit\s+(?:" + PLANET_ALT + r")|gochara|current\s+sky)\b",
    re.IGNORECASE,
)
RE_PARTNER_OWNER = re.compile(
    r"\b(?:partner(?:'s)?|second\s+chart(?:'s)?|person\s+B(?:'s)?|chart\s+B(?:'s)?|counterpart(?:'s)?)\b",
    re.IGNORECASE,
)
RE_NATIVE_OWNER = re.compile(
    r"\b(?:your\s+(?:own\s+)?(?:birth\s+)?chart|primary\s+chart|native(?:'s)?\s+chart|person\s+A(?:'s)?|chart\s+A(?:'s)?)\b",
    re.IGNORECASE,
)
RE_SENSITIVITY_CLAUSE = re.compile(
    r"(?:\b\d+\s*min(?:ute)?s?\s+(?:earlier|later)\b|[+-]\s*\d+\s*m(?:in)?\b|±\s*\d+\s*min|\b(?:if|should|were)\s+(?:your\s+|the\s+)?birth\s+time\b|\bbirth[- ]time\s+(?:shift|shifts|variant|variants)\b)",
    re.IGNORECASE,
)
RE_HYPOTHETICAL_PREFIX = re.compile(
    r"(?:\b(?:if|when|whenever|where|suppose|assuming|should|had|were|whether)\s+[^.,;:\n]{0,45}$"
    r"|\bcheck\s+(?:if|whether)\s+[^.,;:\n]{0,45}$)",
    re.IGNORECASE,
)
RE_CLASSICAL_RULE_STATEMENT = re.compile(
    r"\b(?:classical\s+(?:texts?|works?|sources?|authors?|astrology|rules?|tradition)|"
    r"scriptures?|bphs|brihat\s+parasara|phaladeepika|saravali|jataka\s+parijata|brihat\s+jataka|"
    r"brihat\s+samhita|traditional\s+rules?|the\s+rule|a\s+rule)\s+"
    r"(?:state|states|say|says|teach|teaches|hold|holds|describe|describes|note|notes|indicate|indicates)\b",
    re.IGNORECASE,
)
RE_CHART_SPECIFIC_ANCHOR = re.compile(
    r"\b(?:in\s+your\s+(?:birth\s+|natal\s+)?chart|in\s+this\s+chart|in\s+the\s+native'?s\s+chart|here\s+in\s+your\s+chart)\b",
    re.IGNORECASE,
)
RE_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
RE_CLAUSE_SPLIT = re.compile(
    r"(?:;\s*|,\s*(?=(?:whereas|while|but|however|yet|although|though)\b)|\s+(?=(?:whereas|while|however|although|though)\b))",
    re.IGNORECASE,
)

_TOKEN = re.compile(r"([A-Za-z0-9_]+)|\[(\d+)\]")


def parse_path(path):
    """'core.planets[0].sign' -> ['core', 'planets', 0, 'sign']."""
    out = []
    pos = 0
    for m in _TOKEN.finditer(path):
        gap = path[pos:m.start()]
        if gap not in ("", "."):
            return None
        out.append(m.group(1) if m.group(1) is not None else int(m.group(2)))
        pos = m.end()
    if pos != len(path) or not out:
        return None
    return out


def resolve_path(chart, path):
    """Return (True, value) or (False, missing_prefix)."""
    tokens = parse_path(path)
    if tokens is None:
        return False, path
    cur = chart
    walked = []
    for tok in tokens:
        walked.append(f"[{tok}]" if isinstance(tok, int) else (f".{tok}" if walked else tok))
        if isinstance(tok, int):
            if isinstance(cur, list) and 0 <= tok < len(cur):
                cur = cur[tok]
            else:
                return False, "".join(walked)
        else:
            if isinstance(cur, dict) and tok in cur:
                cur = cur[tok]
            elif isinstance(cur, list) and tok in PLANETS:
                hit = next((p for p in cur if isinstance(p, dict) and p.get("name") == tok), None)
                if hit is None:
                    return False, "".join(walked)
                cur = hit
            else:
                return False, "".join(walked)
    return True, cur


def path_exists_hints(chart, path):
    """Suggest sibling keys when the final segment is misspelled."""
    tokens = parse_path(path)
    if not tokens or len(tokens) < 2:
        return []
    parent_path = ""
    for t in tokens[:-1]:
        parent_path += f"[{t}]" if isinstance(t, int) else (f".{t}" if parent_path else t)
    ok, parent = resolve_path(chart, parent_path)
    if not ok or not isinstance(parent, dict):
        return []
    last = str(tokens[-1]).lower()
    keys = list(parent.keys())
    close = [k for k in keys if last in k.lower() or k.lower() in last]
    return (close or keys)[:8]


def yoga_index(chart):
    by_name = (chart.get("verdicts") or {}).get("by_name")
    if not isinstance(by_name, dict):
        return {}
    idx = {}
    for name, verdict in by_name.items():
        idx[name.lower()] = (name, verdict)
        base = name.split("(", 1)[0].strip().lower()
        idx.setdefault(base, (name, verdict))
        if not base.endswith(" yoga"):
            idx.setdefault(base + " yoga", (name, verdict))
    return idx


def lookup_yoga(index, phrase):
    key = phrase.strip().lower()
    if key in index:
        return index[key]
    for suffix in (" yoga", " raja yoga", " mahapurusha yoga"):
        if key + suffix in index:
            return index[key + suffix]
    if key.endswith(" yoga") and key[:-5] in index:
        return index[key[:-5]]
    return None


def parse_iso_date(s):
    """'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM' -> datetime (time defaults to 12:00)."""
    s = s.strip()
    try:
        if len(s) >= 16 and s[10] in (" ", "T"):
            return datetime.strptime(s[:16].replace("T", " "), "%Y-%m-%d %H:%M")
        return datetime.strptime(s[:10], "%Y-%m-%d").replace(hour=12, minute=0)
    except ValueError:
        return None


def timeline_rows(chart):
    """Return sorted [{'md', 'ad', 'start': datetime, 'end': datetime}] for vimsottari."""
    dd = chart.get("dasha_decoded") or {}
    vim = dd.get("vimsottari") if isinstance(dd, dict) else None
    rows = []
    if isinstance(vim, dict) and isinstance(vim.get("timeline"), list):
        for r in vim["timeline"]:
            s = parse_iso_date(str(r.get("start") or ""))
            e = parse_iso_date(str(r.get("end") or ""))
            if s and e and r.get("md") and r.get("ad"):
                rows.append({"md": r["md"], "ad": r["ad"], "start": s, "end": e})
    if not rows:
        vim2 = (chart.get("dasha") or {}).get("vimsottari") or []
        parsed = []
        for r in vim2:
            if not isinstance(r, dict):
                continue
            label = str(r.get("dasa") or r.get("pair") or "")
            parts = [p.strip() for p in re.split(r"[-/>]", label) if p.strip()]
            s = parse_iso_date(str(r.get("start") or ""))
            if len(parts) >= 2 and s:
                parsed.append((parts[0].title(), parts[1].title(), s, r.get("end")))
        for i, (md, ad, s, raw_end) in enumerate(parsed):
            e = parse_iso_date(str(raw_end)) if raw_end else (
                parsed[i + 1][2] if i + 1 < len(parsed) else _add_days(s, 365 * 3)
            )
            if e:
                rows.append({"md": md, "ad": ad, "start": s, "end": e})
    rows.sort(key=lambda r: r["start"])
    return rows


def yogini_rows(chart):
    """Return sorted [{'md', 'ad', 'start', 'end'}] from the BPHS-proportional Yogini view.

    Rows come from dasha.yogini_proportional.timeline (wrapper-computed
    AD = MD_years * yogini_years / 36). The raw dasha.yogini rows use the
    library's equal-eighth split and are deliberately NOT used here."""
    yp = (chart.get("dasha") or {}).get("yogini_proportional")
    tl = yp.get("timeline") if isinstance(yp, dict) else None
    rows = []
    if isinstance(tl, list):
        for r in tl:
            if not isinstance(r, dict):
                continue
            s = parse_iso_date(str(r.get("start") or ""))
            e = parse_iso_date(str(r.get("end") or ""))
            if s and e and r.get("lord") and r.get("antardasha_lord"):
                rows.append({"md": r["lord"], "ad": r["antardasha_lord"],
                             "start": s, "end": e})
    rows.sort(key=lambda r: r["start"])
    return rows


def _add_days(dtobj, days):
    return dtobj + timedelta(days=days)


def _as_dt(x):
    if isinstance(x, datetime):
        return x
    return datetime(x.year, x.month, x.day, 12, 0)


def running_period(rows, when):
    when = _as_dt(when)
    for r in rows:
        if r["start"] <= when < r["end"]:
            return r
    return None


def fine_pd_at(chart, when):
    when = _as_dt(when)
    fd = chart.get("fine_dasha") or {}
    cal = fd.get("calendar") if isinstance(fd, dict) else None
    if not isinstance(cal, list):
        return None
    best = None
    for r in cal:
        s = parse_iso_date(str(r.get("start") or ""))
        e = parse_iso_date(str(r.get("end") or ""))
        if not s or not e:
            continue
        if s <= when < e:
            lvl = r.get("level") or 0
            if best is None or lvl > best.get("level", 0):
                best = {"level": lvl, "lords": r.get("lords")}
    return best


RE_DATE = re.compile(r"\b(1[89]\d{2}|20\d{2})-(0[1-9]|1[0-2])(?:-(0[1-9]|[12]\d|3[01]))?\b")
RE_MONTH_YEAR = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|"
    r"November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\s+"
    r"(1[89]\d{2}|20\d{2})\b",
    re.IGNORECASE,
)
MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5,
    "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
    "november": 11, "december": 12, "jan": 1, "feb": 2, "mar": 3,
    "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
    "oct": 10, "nov": 11, "dec": 12,
}
RE_PATHISH = re.compile(r"(?<![\w.])([a-z_][a-z0-9_]*(?:\.[A-Za-z0-9_]\w*(?:\[\d+\])*)+)(?![\w\[])")

RE_LORD_IS = re.compile(
    r"\b(" + ORDINAL_ALT + r")\s+(?:house\s+)?(?:lord|ruler)\s+(?:is|remains|being)\s+(" + PLANET_ALT + r")\b"
    r"|\b(" + ORDINAL_ALT + r")\s+(?:house\s+)?(?:lord|ruler)\s+(" + PLANET_ALT + r")\b",
    re.IGNORECASE,
)
RE_LORD_OF = re.compile(
    r"\b(" + PLANET_ALT + r")\b(?:\s*,\s*|\s+)(?:is\s+|as\s+|being\s+)?(?:(?P<neg>not)\s+)?(?:the\s+)?"
    r"(?:(?:lord|ruler)\s+of\s+(?:the\s+|your\s+)?|rules\s+(?:the\s+|your\s+)?)(" + ORDINAL_ALT + r")(?:\s+house)?\b",
    re.IGNORECASE,
)
RE_PLANET_IN_SIGN = re.compile(
    r"\b(" + PLANET_ALT + r")\b\s+"
    r"(?:(?P<neg>(?:is|remains|stands|sits|lies|falls)\s+not|does\s+not\s+(?:occupy|sit\s+in|lie\s+in|fall\s+in|reside\s+in)|never\s+occupies)\s+(?:in\s+)?"
    r"|(?:(?:is|remains|stands|sits|lies|falls|placed|positioned|located|resides)\s+)?(?:in|occupies|occupying|inhabits)\s+)"
    r"(" + SIGN_ALT + r")\b",
    re.IGNORECASE,
)
RE_PLANET_IN_HOUSE = re.compile(
    r"\b(" + PLANET_ALT + r")\b[^.,;:\n]{0,35}?\b"
    r"(?:(?P<neg>not\s+in|does\s+not\s+occupy|outside)\s+(?:the\s+|your\s+)?"
    r"|(?:in|occupies|occupying|placed\s+in|sits\s+in)\s+(?:the\s+|your\s+)?)"
    r"(" + ORDINAL_ALT + r")\s+house\b",
    re.IGNORECASE,
)
RE_HOUSE_PLANET = re.compile(
    r"\b(" + ORDINAL_ALT + r")[- ]house\s+(" + PLANET_ALT + r")\b",
    re.IGNORECASE,
)
RE_PLANET_AT_DEG = re.compile(
    r"\b(" + PLANET_ALT + r")\b[^.,;:\n]{0,18}?\b(\d{1,2}(?:\.\d+)?)\s*(?:deg(?:rees)?|°)\s*(?:of\s+|in\s+)?(" + SIGN_ALT + r")\b",
    re.IGNORECASE,
)
RE_LAGNA_SIGN = re.compile(
    r"\b(" + SIGN_ALT + r")\s+(?:Ascendant|Lagna|rising(?:\s+sign)?)\b"
    r"|\b(?:Ascendant|Lagna|rising\s+sign)\s+(?:is|falls|lies|stands)\s+(?P<neg>not\s+)?(?:in\s+)?(" + SIGN_ALT + r")\b",
    re.IGNORECASE,
)
RE_COMBUST_POST = re.compile(
    r"\b(" + PLANET_ALT + r")\b(?:\s+in\s+[A-Za-z0-9 ]{1,25})?\s+"
    r"(?:is|remains|stands|becomes|appears|being)\s+"
    r"(?P<neg>not\s+|neither\s+|never\s+|non[- ]?|un)?"
    r"(?P<word>combust(?:ed)?|uncombust|non[- ]combust|burned\s+by\s+the\s+Sun|free\s+(?:from|of)\s+combustion)\b",
    re.IGNORECASE,
)
RE_COMBUST_COORD = re.compile(
    r"\b(" + PLANET_ALT + r")\b[^.,;:\n]{0,35}?\band\s+(?:is\s+|remains\s+)?(?P<neg>not\s+|un|non[- ]?)?"
    r"(?P<word>combust(?:ed)?|uncombust|non[- ]combust|free\s+(?:from|of)\s+combustion)\b",
    re.IGNORECASE,
)
RE_COMBUST_PRE = re.compile(
    r"\b(?P<word>uncombust|non[- ]combust|combust)\s+(" + PLANET_ALT + r")\b",
    re.IGNORECASE,
)
RE_RETRO_POST = re.compile(
    r"\b(" + PLANET_ALT + r")\b(?:\s+in\s+(?:" + SIGN_ALT + r"))?\s+(?:is|remains|moves|moving)\s+"
    r"(?P<neg>not\s+)?(?P<word>retrograde|direct)\b",
    re.IGNORECASE,
)
RE_PERIOD_PAIR = re.compile(
    r"\b(" + PLANET_ALT + r")[\-–](" + PLANET_ALT + r")\b"
    r"(?:[^.\n]{0,30}?\b(antardash|bhukti|sub-period|pratyantar|period|dasha))?",
    re.IGNORECASE,
)

PRESENCE_WORDS = ("present", "forms", "formed", "has", "holds", "enjoys", "is active", "operates", "active", "strong")
ABSENCE_WORDS = ("absent", "lacks", "lacks the", "no ", "not present", "cancelled", "canceled", "broken", "does not form", "doesn't form", "without ")
DOSHA_VOCAB = {
    "sade sati": ("transits.saturn_gochara_from_natal_moon.sade_sati", "bool"),
    "kantaka shani": ("transits.saturn_gochara_from_natal_moon.kantaka_shani", "bool"),
    "ashtama shani": ("transits.saturn_gochara_from_natal_moon.ashtama_shani", "bool"),
    "manglik": ("doshas.manglik.present", "bool"),
    "kuja dosha": ("doshas.manglik.present", "bool"),
    "kala sarpa": ("doshas.kala_sarpa.present", "bool"),
    "kaal sarp": ("doshas.kala_sarpa.present", "bool"),
    "pitru dosha": ("doshas.pitru.present", "bool"),
    "guru chandala": ("doshas.guru_chandala.present", "bool"),
    "kemadruma": ("doshas.kemadruma.present", "bool"),
    "shakata": ("doshas.shakata.present", "bool"),
    "grahan": ("doshas.grahan.present", "bool"),
    "gandanta": ("doshas.gandanta.any", "bool"),
    "shrapit": ("doshas.shrapit.present", "bool"),
}
NOT_PATH_PREFIXES = ("e.g", "i.e", "vs.", "mr.", "dr.", "st.", "cf.", "ch.", "vol.", "no.", "fig.", "sec.")
KNOWN_ROOTS = {
    "meta", "core", "vargas", "varga_dignity", "strength", "yogas",
    "doshas", "verdicts", "dasha", "dasha_decoded", "fine_dasha",
    "rasi_dasha", "all_dashas", "jaimini", "arudha", "upagrahas",
    "special_lagnas", "ashtakavarga", "transits", "panchanga",
    "planet_flags", "house_vars", "longevity", "tajaka", "vratha",
    "sahams", "nakshatra_detail", "narayana", "sudasa", "chara_karakas",
    "birth_sensitivity", "derived_facts", "partner_chart",
}


def _canon_planet(raw: str) -> str:
    low = raw.lower()
    for p in PLANETS:
        if p.lower() == low:
            return p
    return raw.title()


def _canon_sign(raw: str) -> str:
    low = raw.lower()
    for s in RAASI_NAMES:
        if s.lower() == low:
            return s
    return raw.title()


def _parse_ordinal(raw: str) -> int | None:
    s = raw.strip().lower()
    if s in WORD_ORDINALS:
        return WORD_ORDINALS[s]
    m = re.match(r"^(\d{1,2})(?:st|nd|rd|th)?$", s)
    if m:
        val = int(m.group(1))
        return val if 1 <= val <= 12 else None
    return None


def _all_frame_hits(text: str) -> list[tuple[int, int, str]]:
    hits: list[tuple[int, int, str]] = []
    for varga, pat in VARGA_ALIASES:
        for m in pat.finditer(text):
            hits.append((m.start(), m.end(), varga))
    for m in RE_MOON_FRAME.finditer(text):
        hits.append((m.start(), m.end(), "MOON"))
    for m in RE_SUN_FRAME.finditer(text):
        hits.append((m.start(), m.end(), "SUN"))
    for m in RE_TRANSIT_FRAME.finditer(text):
        hits.append((m.start(), m.end(), "TRANSIT"))
    for m in RE_D1_FRAME.finditer(text):
        hits.append((m.start(), m.end(), "D1"))
    hits.sort(key=lambda item: item[0])
    return hits


def _infer_frame(clause: str, match_start: int, match_end: int, inherited_frame: str = "D1") -> str:
    # Strip backticked JSON paths so a trailing citation like (`vargas.D9...`) doesn't override an explicit D1 clause.
    scrubbed = re.sub(r"`[^`]*`", lambda m: " " * len(m.group(0)), clause)
    hits = _all_frame_hits(scrubbed)
    if not hits:
        return inherited_frame
    distinct = {h[2] for h in hits}
    if len(distinct) == 1:
        return hits[0][2]
    # Multiple frames mentioned in the same clause: choose the nearest frame cue (preferring the governing cue).
    best_frame = hits[0][2]
    best_dist = 10**9
    for s0, e0, frame in hits:
        if e0 <= match_start:
            dist = match_start - e0
        elif s0 >= match_end:
            dist = s0 - match_end + 4  # slight preference to preceding frame introduction unless right after match
            between = scrubbed[match_end:s0]
            if re.search(r"\b(?:and|or|while|whereas|but)\b", between, re.IGNORECASE):
                dist += 80
        else:
            dist = 0
        if dist < best_dist:
            best_dist = dist
            best_frame = frame
    return best_frame


def _infer_owner(clause: str, inherited_owner: str = "native") -> str:
    has_partner = bool(RE_PARTNER_OWNER.search(clause))
    has_native = bool(RE_NATIVE_OWNER.search(clause))
    if has_partner and not has_native:
        return "partner"
    if has_native and not has_partner:
        return "native"
    return inherited_owner


def _is_hypothetical(clause: str, sentence: str, match_start: int) -> bool:
    prefix = clause[:match_start]
    if RE_HYPOTHETICAL_PREFIX.search(prefix):
        return True
    # Classical general rule statement without binding to the native's chart in this clause.
    if RE_CLASSICAL_RULE_STATEMENT.search(clause) and not RE_CHART_SPECIFIC_ANCHOR.search(clause):
        return True
    # Direct quotation of a classical text.
    if prefix.count('"') % 2 == 1:
        return True
    # Sensitivity shift discussion ("5 minutes earlier, D10 Ascendant shifts to Pisces").
    if RE_SENSITIVITY_CLAUSE.search(clause):
        return True
    return False


def _iter_clauses(text: str):
    """Yield (clause_text, abs_offset, sentence_text, inherited_frame, inherited_owner)."""
    pos = 0
    for sm in RE_SENTENCE_SPLIT.finditer(text + "\n"):
        sent = text[pos:sm.start()]
        sent_off = pos
        pos = sm.end()
        if not sent.strip() or sent.lstrip().startswith("#"):
            continue
        inherited_frame = "D1"
        inherited_owner = "native"
        cpos = 0
        parts: list[tuple[str, int]] = []
        for cm in RE_CLAUSE_SPLIT.finditer(sent):
            parts.append((sent[cpos:cm.start()], sent_off + cpos))
            cpos = cm.end()
        parts.append((sent[cpos:], sent_off + cpos))
        for idx, (clause, coff) in enumerate(parts):
            if not clause.strip():
                continue
            scrubbed = re.sub(r"`[^`]*`", lambda m: " " * len(m.group(0)), clause)
            own_hits = _all_frame_hits(scrubbed)
            # Only inherit frame across additive clauses, not contrastive "whereas/while/but/however".
            contrastive = idx > 0 and bool(re.match(r"^\s*(?:whereas|while|but|however|yet|although|though)\b", clause, re.IGNORECASE))
            eff_inherited = "D1" if contrastive else inherited_frame
            eff_owner = _infer_owner(scrubbed, "native" if contrastive else inherited_owner)
            yield clause, coff, sent, eff_inherited, eff_owner
            if own_hits:
                inherited_frame = own_hits[-1][2]
            elif contrastive:
                inherited_frame = "D1"
            inherited_owner = eff_owner


def _context(text, pos, width):
    lo, hi = max(0, pos - width // 2), min(len(text), pos + width)
    return text[lo:hi].replace("\n", " ").strip()


def extract_claims(text, chart):
    """Return a list of structured claim dicts from reading or analysis text."""
    claims = []
    # 1. Explicit chart paths
    for m in RE_PATHISH.finditer(text):
        p = m.group(1)
        low = p.lower()
        if any(low.startswith(pref) for pref in NOT_PATH_PREFIXES):
            continue
        root = p.split(".", 1)[0].split("[", 1)[0]
        if root not in KNOWN_ROOTS:
            continue
        claims.append({"kind": "citation", "path": p, "context": _context(text, m.start(), 80)})

    # 2. ISO and Month-Year dates (for running-period cross-check)
    for m in RE_DATE.finditer(text):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3) or 15)
        try:
            dt = date(y, mo, d)
        except ValueError:
            claims.append({"kind": "invalid_date", "raw": m.group(0), "context": _context(text, m.start(), 80)})
            continue
        ctx = _context(text, m.start(), 140)
        planets = [p for p in PLANETS if re.search(rf"\b{p}\b", ctx)]
        claims.append({
            "kind": "date", "raw": m.group(0), "when": dt,
            "precision": "day" if m.group(3) else "month",
            "planets_named": planets, "context": ctx,
        })
    for m in RE_MONTH_YEAR.finditer(text):
        mo = MONTHS[m.group(1).lower()]
        y = int(m.group(2))
        ctx = _context(text, m.start(), 140)
        planets = [p for p in PLANETS if re.search(rf"\b{p}\b", ctx)]
        claims.append({
            "kind": "date", "raw": m.group(0), "when": date(y, mo, 15),
            "precision": "month", "planets_named": planets, "context": ctx,
        })

    # 3. Frame-aware, clause-aware astrological claims
    for clause, coff, sent, inherited_frame, inherited_owner in _iter_clauses(text):
        # Scrub backticked paths so JSON path fragments don't look like English sentences.
        clean = re.sub(r"`[^`]*`", lambda m: " " * len(m.group(0)), clause)

        # House lords
        for m in RE_LORD_IS.finditer(clean):
            ord_raw = m.group(1) or m.group(3)
            pl_raw = m.group(2) or m.group(4)
            hno = _parse_ordinal(ord_raw)
            if not hno or _is_hypothetical(clean, sent, m.start()):
                continue
            frame = _infer_frame(clean, m.start(), m.end(), inherited_frame)
            claims.append({
                "kind": "lord_is", "house": hno, "planet": _canon_planet(pl_raw),
                "claimed": True, "frame": frame, "owner": inherited_owner,
                "context": _context(text, coff + m.start(), 100),
            })
        for m in RE_LORD_OF.finditer(clean):
            hno = _parse_ordinal(m.group("neg") and m.group(3) or m.group(3))
            if not hno or _is_hypothetical(clean, sent, m.start()):
                continue
            frame = _infer_frame(clean, m.start(), m.end(), inherited_frame)
            claims.append({
                "kind": "lord_is", "house": hno, "planet": _canon_planet(m.group(1)),
                "claimed": not bool(m.group("neg")), "frame": frame, "owner": inherited_owner,
                "context": _context(text, coff + m.start(), 100),
            })

        # Planet in sign
        for m in RE_PLANET_IN_SIGN.finditer(clean):
            if _is_hypothetical(clean, sent, m.start()):
                continue
            # Skip period labels like "dasha of Mercury in Aries"? No — Mercury in Aries still asserts Mercury's sign!
            frame = _infer_frame(clean, m.start(), m.end(), inherited_frame)
            claims.append({
                "kind": "placement_sign",
                "planet": _canon_planet(m.group(1)),
                "sign": _canon_sign(m.group(3)),
                "claimed": not bool(m.group("neg")),
                "frame": frame,
                "owner": inherited_owner,
                "context": _context(text, coff + m.start(), 100),
            })

        # Planet in house
        house_spans: list[tuple[int, int]] = []
        for m in RE_PLANET_IN_HOUSE.finditer(clean):
            hno = _parse_ordinal(m.group(3))
            if not hno or _is_hypothetical(clean, sent, m.start()):
                continue
            # Avoid misbinding across another planet name ("Mercury rules Gemini and Mars is in the eighth house")
            mid = clean[m.end(1):m.start(3)]
            if any(re.search(rf"\b{p}\b", mid, re.IGNORECASE) for p in PLANETS):
                continue
            if re.search(r"\b(?:lord|ruler|aspect|aspects|aspecting|drishti|from)\b", mid, re.IGNORECASE):
                continue
            frame = _infer_frame(clean, m.start(), m.end(), inherited_frame)
            house_spans.append((m.start(), m.end()))
            claims.append({
                "kind": "placement_house",
                "planet": _canon_planet(m.group(1)),
                "house": hno,
                "claimed": not bool(m.group("neg")),
                "frame": frame,
                "owner": inherited_owner,
                "context": _context(text, coff + m.start(), 100),
            })
        for m in RE_HOUSE_PLANET.finditer(clean):
            hno = _parse_ordinal(m.group(1))
            if not hno or _is_hypothetical(clean, sent, m.start()):
                continue
            if any(s0 <= m.start() < e0 for s0, e0 in house_spans):
                continue
            frame = _infer_frame(clean, m.start(), m.end(), inherited_frame)
            claims.append({
                "kind": "placement_house",
                "planet": _canon_planet(m.group(2)),
                "house": hno,
                "claimed": True,
                "frame": frame,
                "owner": inherited_owner,
                "context": _context(text, coff + m.start(), 100),
            })

        # Planet degree in sign
        for m in RE_PLANET_AT_DEG.finditer(clean):
            if _is_hypothetical(clean, sent, m.start()):
                continue
            mid = clean[m.end(1):m.start(2)]
            if re.search(r"\b(?:from|orb|separation|distance|within|outside)\b", mid, re.IGNORECASE):
                continue
            frame = _infer_frame(clean, m.start(), m.end(), inherited_frame)
            claims.append({
                "kind": "placement_degree",
                "planet": _canon_planet(m.group(1)),
                "degree": float(m.group(2)),
                "sign": _canon_sign(m.group(3)),
                "frame": frame,
                "owner": inherited_owner,
                "context": _context(text, coff + m.start(), 100),
            })

        # Ascendant / Lagna sign
        for m in RE_LAGNA_SIGN.finditer(clean):
            if _is_hypothetical(clean, sent, m.start()):
                continue
            sign_raw = m.group(1) or m.group(3)
            prefix = clean[max(0, m.start() - 20):m.start()]
            negated = bool(m.group("neg")) or bool(re.search(r"\b(?:not|no|neither)\s+(?:a\s+|an\s+)?$", prefix, re.IGNORECASE))
            frame = _infer_frame(clean, m.start(), m.end(), inherited_frame)
            if frame in ("MOON", "SUN", "TRANSIT"):
                frame = "D1"
            claims.append({
                "kind": "lagna_sign",
                "sign": _canon_sign(sign_raw),
                "claimed": not negated,
                "frame": frame,
                "owner": inherited_owner,
                "context": _context(text, coff + m.start(), 100),
            })

        # Combustion claims
        combust_seen: set[tuple[str, int]] = set()
        for pat in (RE_COMBUST_POST, RE_COMBUST_COORD):
            for m in pat.finditer(clean):
                if _is_hypothetical(clean, sent, m.start()):
                    continue
                planet = _canon_planet(m.group(1))
                mid = clean[m.end(1):m.start("word")]
                other = [p for p in PLANETS if p != planet and re.search(rf"\b{p}\b", mid, re.IGNORECASE)]
                if other:
                    continue
                word = (m.group("word") or "").lower()
                neg = bool(m.group("neg")) or word.startswith(("un", "non", "free"))
                key = (planet, m.start("word"))
                if key in combust_seen:
                    continue
                combust_seen.add(key)
                claims.append({
                    "kind": "combustion",
                    "planet": planet,
                    "claimed": not neg,
                    "owner": inherited_owner,
                    "context": _context(text, coff + m.start(), 110),
                })
        for m in RE_COMBUST_PRE.finditer(clean):
            if _is_hypothetical(clean, sent, m.start()):
                continue
            planet = _canon_planet(m.group(2))
            word = m.group("word").lower()
            prefix = clean[max(0, m.start() - 16):m.start()]
            neg = word.startswith(("un", "non")) or bool(re.search(r"\b(?:not|no|without)\s+(?:a\s+)?$", prefix, re.IGNORECASE))
            claims.append({
                "kind": "combustion",
                "planet": planet,
                "claimed": not neg,
                "owner": inherited_owner,
                "context": _context(text, coff + m.start(), 110),
            })

        # Retrograde / direct claims
        for m in RE_RETRO_POST.finditer(clean):
            if _is_hypothetical(clean, sent, m.start()):
                continue
            planet = _canon_planet(m.group(1))
            if planet in ("Sun", "Moon"):
                continue
            frame = _infer_frame(clean, m.start(), m.end(), inherited_frame)
            if frame == "TRANSIT":
                continue
            word = m.group("word").lower()
            neg = bool(m.group("neg"))
            claimed_retro = (word == "retrograde") ^ neg
            claims.append({
                "kind": "retrograde",
                "planet": planet,
                "claimed": claimed_retro,
                "owner": inherited_owner,
                "context": _context(text, coff + m.start(), 100),
            })

    # 4. Yoga and dosha presence/absence claims
    yidx = yoga_index(chart)
    vocab = sorted(set(DOSHA_VOCAB) | set(yidx), key=len, reverse=True)
    low = text.lower()
    raw_spans = []
    for term in vocab:
        if len(term) < 5:
            continue
        pat = re.compile(r"\b" + re.escape(term) + r"\b")
        for m in pat.finditer(low):
            raw_spans.append((m.start(), m.end(), term))
    raw_spans.sort(key=lambda t: (t[0], -(t[1] - t[0])))
    kept, last_end = [], -1
    for s0, e0, term in raw_spans:
        if s0 < last_end:
            continue
        kept.append((s0, e0, term))
        last_end = e0
    for s0, e0, term in kept:
        window = low[max(0, s0 - 60):e0 + 80]
        if re.search(r"\b(?:check\s+(?:if|whether)|if\s+[^.,;\n]{0,25})\b", low[max(0, s0 - 40):s0]):
            continue
        # Check absence first so "not present" / "does not form" is never misread as "present" / "form".
        if any(w in window for w in ABSENCE_WORDS):
            claims.append({"kind": "yoga_presence", "term": term, "claimed": False, "path": None, "context": window[:200]})
        elif any(w in window for w in PRESENCE_WORDS):
            claims.append({"kind": "yoga_presence", "term": term, "claimed": True, "path": None, "context": window[:200]})

    # 5. Vimshottari period pairs
    for m in RE_PERIOD_PAIR.finditer(text):
        a, b, lvl = _canon_planet(m.group(1)), _canon_planet(m.group(2)), m.group(3)
        if a == b:
            continue
        ctx = _context(text, m.start(), 90)
        # Do not confuse conjunction/aspect pairs ("Mars-Saturn aspect", "Sun-Mercury separation") with dasha pairs
        if not lvl and not re.search(r"\b(?:dasha|dasa|mahadasha|antardasha|bhukti|sub[- ]period|period|running)\b", ctx, re.IGNORECASE):
            continue
        claims.append({
            "kind": "period_pair", "md": a, "ad": b,
            "level_word": (lvl or "").lower() or None,
            "context": ctx,
        })

    seen, uniq = set(), []
    for c in claims:
        if c["kind"] == "citation":
            k = (c["kind"], c.get("path"))
            if k in seen:
                continue
            seen.add(k)
        uniq.append(c)
    return uniq


def _select_owner_chart(chart: dict, owner: str) -> dict | None:
    if owner != "partner":
        return chart
    if isinstance(chart.get("partner_chart"), dict):
        return chart["partner_chart"]
    charts = chart.get("charts")
    if isinstance(charts, dict) and isinstance(charts.get("partner"), dict):
        return charts["partner"]
    return None


def _ascendant_established(chart: dict) -> bool:
    bs = chart.get("birth_sensitivity")
    if isinstance(bs, dict) and "ascendant_established" in bs:
        return bool(bs["ascendant_established"])
    birth = (chart.get("__query__") or {}).get("birth") or (chart.get("meta") or {}).get("birth") or {}
    acc = str(birth.get("birthtime_accuracy") or "exact").lower()
    return acc not in ("unknown", "approximate_window")


def _varga_planet(varga_obj: dict, planet: str) -> dict | None:
    for bucket_name in ("bodies", "planets", "nodes"):
        bucket = varga_obj.get(bucket_name)
        if isinstance(bucket, dict) and isinstance(bucket.get(planet), dict):
            return bucket[planet]
        if isinstance(bucket, list):
            hit = next((r for r in bucket if isinstance(r, dict) and r.get("name") == planet), None)
            if hit is not None:
                return hit
    return None


def _varga_lagna_sign(varga_obj: dict) -> str | None:
    if isinstance(varga_obj.get("lagna_sign"), str):
        return varga_obj["lagna_sign"]
    lag = varga_obj.get("lagna")
    if isinstance(lag, dict) and isinstance(lag.get("sign"), str):
        return lag["sign"]
    if isinstance(lag, str) and lag in SIGN_INDEX:
        return lag
    return None


def _frame_label(frame: str, owner: str = "native") -> str:
    prefix = "partner " if owner == "partner" else ""
    if frame == "D9":
        return f"{prefix}Navamsa (D9)"
    if frame == "D10":
        return f"{prefix}Dasamsa (D10)"
    if frame.startswith("D") and frame != "D1":
        return f"{prefix}{frame}"
    if frame == "MOON":
        return f"{prefix}Chandra Lagna (from Moon)"
    if frame == "SUN":
        return f"{prefix}Surya Lagna (from Sun)"
    if frame == "TRANSIT":
        return f"{prefix}transit"
    return f"{prefix}birth chart (D1)"


def _planet_in_frame(chart: dict, planet: str, frame: str) -> tuple[dict | None, str | None]:
    """Return ({sign, house, degree, path}, error_or_None)."""
    core = chart.get("core") or {}
    d1_planets = {p.get("name"): p for p in (core.get("planets") or []) if isinstance(p, dict)}
    if frame in ("D1", "MOON", "SUN"):
        p = d1_planets.get(planet)
        if not p:
            return None, f"{planet} missing from core.planets"
        sign = p.get("sign")
        house = p.get("house")
        path = f"core.planets[{planet}]"
        if frame in ("MOON", "SUN"):
            ref_name = "Moon" if frame == "MOON" else "Sun"
            ref = d1_planets.get(ref_name)
            if not ref or ref.get("sign") not in SIGN_INDEX or sign not in SIGN_INDEX:
                return None, f"{ref_name} sign missing for {frame} frame"
            house = ((SIGN_INDEX[sign] - SIGN_INDEX[ref["sign"]]) % 12) + 1
            path = f"from_{ref_name.lower()}.{planet}"
        return {"sign": sign, "house": house, "degree": p.get("degree"), "path": path}, None
    if frame == "TRANSIT":
        tr = chart.get("transits") or {}
        pos = tr.get("positions") or tr.get("planets")
        rec = None
        if isinstance(pos, dict):
            rec = pos.get(planet)
        elif isinstance(pos, list):
            rec = next((r for r in pos if isinstance(r, dict) and r.get("name") == planet), None)
        if not isinstance(rec, dict):
            return None, f"transit position for {planet} not present in chart"
        return {
            "sign": rec.get("sign"),
            "house": rec.get("house_from_lagna") or rec.get("house"),
            "degree": rec.get("degree"),
            "path": f"transits.positions.{planet}",
        }, None
    if frame.startswith("D"):
        vargas = chart.get("vargas") or {}
        vobj = vargas.get(frame)
        if not isinstance(vobj, dict):
            return None, f"vargas.{frame} not present in chart"
        rec = _varga_planet(vobj, planet)
        if not isinstance(rec, dict):
            return None, f"{planet} not found in vargas.{frame}"
        sign = rec.get("sign")
        house = rec.get("house")
        lag_sign = _varga_lagna_sign(vobj)
        if house is None and sign in SIGN_INDEX and lag_sign in SIGN_INDEX:
            house = ((SIGN_INDEX[sign] - SIGN_INDEX[lag_sign]) % 12) + 1
        return {"sign": sign, "house": house, "degree": rec.get("degree"), "path": f"vargas.{frame}.planets.{planet}"}, None
    return None, f"unsupported frame {frame}"


def _house_sign_in_frame(chart: dict, house_no: int, frame: str) -> tuple[str | None, str | None]:
    core = chart.get("core") or {}
    houses = core.get("houses") or []
    d1_planets = {p.get("name"): p for p in (core.get("planets") or []) if isinstance(p, dict)}
    if frame == "D1":
        if not _ascendant_established(chart):
            return None, "UNESTABLISHED_ASCENDANT"
        if len(houses) >= house_no and isinstance(houses[house_no - 1], dict):
            return houses[house_no - 1].get("sign"), f"core.houses[{house_no - 1}]"
        lag_sign = ((core.get("lagna") or {}).get("sign"))
        if lag_sign in SIGN_INDEX:
            return RAASI_NAMES[(SIGN_INDEX[lag_sign] + house_no - 1) % 12], "core.lagna.sign"
        return None, "house table missing"
    if frame in ("MOON", "SUN"):
        ref_name = "Moon" if frame == "MOON" else "Sun"
        ref = d1_planets.get(ref_name)
        if not ref or ref.get("sign") not in SIGN_INDEX:
            return None, f"{ref_name} sign missing"
        return RAASI_NAMES[(SIGN_INDEX[ref["sign"]] + house_no - 1) % 12], f"from_{ref_name.lower()}.H{house_no}"
    if frame.startswith("D"):
        if not _ascendant_established(chart):
            return None, "UNESTABLISHED_ASCENDANT"
        vobj = (chart.get("vargas") or {}).get(frame)
        if not isinstance(vobj, dict):
            return None, f"vargas.{frame} missing"
        lag_sign = _varga_lagna_sign(vobj)
        if lag_sign not in SIGN_INDEX:
            return None, f"vargas.{frame}.lagna_sign missing"
        return RAASI_NAMES[(SIGN_INDEX[lag_sign] + house_no - 1) % 12], f"vargas.{frame}.lagna_sign"
    return None, f"house lordship not defined for frame {frame}"


def _planet_combust_status(chart: dict, planet: str) -> tuple[bool | None, str]:
    if planet in ("Sun", "Rahu", "Ketu"):
        return False, f"{planet} is never subject to standard planetary combustion"
    core = chart.get("core") or {}
    for p in (core.get("planets") or []):
        if isinstance(p, dict) and p.get("name") == planet:
            if "is_combust" in p and p.get("is_combust") is not None:
                dist = p.get("angular_distance_from_sun")
                orb = p.get("combustion_threshold_deg")
                extra = ""
                if isinstance(dist, (int, float)) and isinstance(orb, (int, float)):
                    extra = f" (separation {dist:.2f}° vs BPHS threshold {orb:.1f}°)"
                return bool(p["is_combust"]), f"core.planets[{planet}].is_combust={bool(p['is_combust'])}{extra}"
    detail = ((chart.get("planet_flags") or {}).get("combustion_detail") or {}).get(planet)
    if isinstance(detail, dict) and "combust_per_standard_orb" in detail:
        val = bool(detail["combust_per_standard_orb"])
        dist = detail.get("angular_distance_from_sun")
        orb = detail.get("standard_orb_deg")
        extra = ""
        if isinstance(dist, (int, float)) and isinstance(orb, (int, float)):
            extra = f" (separation {dist:.2f}° vs BPHS threshold {orb:.1f}°)"
        return val, f"planet_flags.combustion_detail.{planet}.combust_per_standard_orb={val}{extra}"
    return None, f"combustion state missing for {planet}"


def verify_claims(claims, chart):
    results = []
    rows = timeline_rows(chart)
    yogini = yogini_rows(chart)

    for c in claims:
        k = c["kind"]
        owner = c.get("owner", "native")
        target = _select_owner_chart(chart, owner)
        if target is None and k not in ("invalid_date", "citation"):
            results.append(("UNVERIFIABLE", c, f"owner chart {owner!r} not present in evidence"))
            continue

        if k == "invalid_date":
            results.append(("FAIL", c, "invalid calendar date"))
        elif k == "citation":
            ok, val = resolve_path(chart, c["path"])
            if ok:
                results.append(("PASS", c, "path resolves (%s)" % _val_preview(val)))
            else:
                hints = path_exists_hints(chart, c["path"])
                results.append(("FAIL", c, "path not found in JSON" + (" — did you mean: %s?" % ", ".join(hints) if hints else "")))
        elif k == "date":
            when = c["when"]
            row = running_period(rows, when)
            if row is None:
                results.append(("UNVERIFIABLE", c, "no vimsottari row covers %s (timeline truncated?)" % _as_dt(when).date()))
                continue
            pd = fine_pd_at(chart, when)
            detail = (
                "on %s the running Vimshottari is %s > %s%s"
                % (
                    _as_dt(when).date(), row["md"], row["ad"],
                    (" > " + " > ".join(pd["lords"][2:])) if pd and len(pd.get("lords") or []) > 2 else "",
                )
            )
            named = set(c["planets_named"])
            running = {row["md"], row["ad"]} | set(pd["lords"][2:] if pd else [])
            if named and named <= running:
                results.append(("PASS", c, detail))
            elif named and named & running:
                results.append(("INFO", c, detail + " (only a partial match of named lords)"))
            elif named:
                ctx = c["context"]
                negated_ctx = bool(re.search(r"\b(?:does\s+not|do\s+not|cannot|not\s+claim|no\s+dated)\b", ctx, re.IGNORECASE))
                if not negated_ctx and re.search(r"\b(?:vimshottari|vimsottari|mahadasha|antardasha|bhukti|sub[- ]period|running\s+dasha)\b", ctx, re.IGNORECASE):
                    results.append(("FAIL", c, detail + " — but the text names %s as the period" % "/".join(sorted(named))))
                else:
                    results.append(("INFO", c, detail))
            else:
                results.append(("INFO", c, detail))
        elif k == "lord_is":
            frame = c.get("frame", "D1")
            flabel = _frame_label(frame, owner)
            hno = c["house"]
            claimed = c.get("claimed", True)
            sign, meta = _house_sign_in_frame(target, hno, frame)
            if meta == "UNESTABLISHED_ASCENDANT":
                results.append(("FAIL", c, f"cannot assert {hno}th house lord in {flabel}: Ascendant is not established for this birth-time accuracy"))
                continue
            if not sign:
                results.append(("UNVERIFIABLE", c, meta or "house table missing"))
                continue
            actual = SIGN_LORDS.get(sign)
            co = SIGN_CO_LORDS.get(sign, [])
            matches = (c["planet"] == actual) or (c["planet"] in co)
            if claimed and matches:
                if c["planet"] == actual:
                    results.append(("PASS", c, f"in {flabel}, house {hno} ({sign}) lord is {actual} ({meta})"))
                else:
                    results.append(("PASS", c, f"in {flabel}, {c['planet']} is Jaimini co-lord of house {hno} ({sign}); Parashari lord is {actual}"))
            elif (not claimed) and (not matches):
                results.append(("PASS", c, f"in {flabel}, {c['planet']} is indeed not lord of house {hno} ({sign}, ruled by {actual})"))
            elif not claimed and matches:
                results.append(("FAIL", c, f"in {flabel}, {c['planet']} IS lord of house {hno} ({sign}), contradicting negated claim ({meta})"))
            else:
                results.append(("FAIL", c, f"in {flabel}, {hno}th house ({sign}) lord is {actual}, not {c['planet']} ({meta})"))
        elif k == "placement_sign":
            frame = c.get("frame", "D1")
            flabel = _frame_label(frame, owner)
            claimed = c.get("claimed", True)
            rec, err = _planet_in_frame(target, c["planet"], frame)
            if not rec or not rec.get("sign"):
                results.append(("UNVERIFIABLE", c, err or f"{c['planet']} sign missing in {flabel}"))
                continue
            actual = rec["sign"]
            if claimed and actual == c["sign"]:
                results.append(("PASS", c, f"in {flabel}, {c['planet']} is in {actual} ({rec['path']}.sign)"))
            elif (not claimed) and actual != c["sign"]:
                results.append(("PASS", c, f"in {flabel}, {c['planet']} is in {actual} (correctly negated {c['sign']})"))
            elif (not claimed) and actual == c["sign"]:
                results.append(("FAIL", c, f"in {flabel}, {c['planet']} IS in {actual}, contradicting negated claim ({rec['path']}.sign)"))
            else:
                results.append(("FAIL", c, f"in {flabel}, {c['planet']} is in {actual}, not {c['sign']} ({rec['path']}.sign)"))
        elif k == "placement_house":
            frame = c.get("frame", "D1")
            flabel = _frame_label(frame, owner)
            claimed = c.get("claimed", True)
            if frame not in ("MOON", "SUN") and not _ascendant_established(target):
                if claimed:
                    results.append(("FAIL", c, f"cannot assert {c['planet']} in house {c['house']} in {flabel}: Ascendant is not established for this birth-time accuracy"))
                else:
                    results.append(("INFO", c, f"negated house statement noted under unestablished Ascendant ({flabel})"))
                continue
            rec, err = _planet_in_frame(target, c["planet"], frame)
            if not rec or rec.get("house") is None:
                results.append(("UNVERIFIABLE", c, err or f"{c['planet']} house missing in {flabel}"))
                continue
            actual = int(rec["house"])
            if claimed and actual == c["house"]:
                results.append(("PASS", c, f"in {flabel}, {c['planet']} occupies house {actual} ({rec['path']}.house)"))
            elif (not claimed) and actual != c["house"]:
                results.append(("PASS", c, f"in {flabel}, {c['planet']} occupies house {actual} (correctly negated house {c['house']})"))
            elif (not claimed) and actual == c["house"]:
                results.append(("FAIL", c, f"in {flabel}, {c['planet']} DOES occupy house {actual}, contradicting negated claim ({rec['path']}.house)"))
            else:
                results.append(("FAIL", c, f"in {flabel}, {c['planet']} occupies house {actual}, not {c['house']} ({rec['path']}.house)"))
        elif k == "placement_degree":
            frame = c.get("frame", "D1")
            flabel = _frame_label(frame, owner)
            rec, err = _planet_in_frame(target, c["planet"], frame)
            if not rec or not rec.get("sign") or rec.get("degree") is None:
                results.append(("UNVERIFIABLE", c, err or f"{c['planet']} degree missing in {flabel}"))
                continue
            if rec["sign"] != c["sign"]:
                results.append(("FAIL", c, f"in {flabel}, {c['planet']} is in {rec['sign']}, not {c['sign']} ({rec['path']})"))
                continue
            delta = abs(float(rec["degree"]) - c["degree"])
            if delta <= 1.0:
                results.append(("PASS", c, f"in {flabel}, {c['planet']} at {float(rec['degree']):.2f}° {c['sign']} (claimed {c['degree']:.2f}°, within 1°)"))
            else:
                results.append(("FAIL", c, f"in {flabel}, {c['planet']} is at {float(rec['degree']):.2f}° {c['sign']}, not {c['degree']:.2f}°"))
        elif k == "lagna_sign":
            frame = c.get("frame", "D1")
            flabel = _frame_label(frame, owner)
            claimed = c.get("claimed", True)
            if not _ascendant_established(target):
                if claimed:
                    results.append(("FAIL", c, f"cannot assert {c['sign']} Ascendant in {flabel}: Ascendant is not established for this birth-time accuracy"))
                else:
                    results.append(("PASS", c, f"correctly avoids asserting established {c['sign']} Ascendant"))
                continue
            if frame == "D1":
                actual = ((target.get("core") or {}).get("lagna") or {}).get("sign")
                path = "core.lagna.sign"
            else:
                vobj = (target.get("vargas") or {}).get(frame)
                actual = _varga_lagna_sign(vobj) if isinstance(vobj, dict) else None
                path = f"vargas.{frame}.lagna_sign"
            if not actual:
                results.append(("UNVERIFIABLE", c, f"{path} missing"))
                continue
            if claimed and actual == c["sign"]:
                results.append(("PASS", c, f"in {flabel}, Ascendant is {actual} ({path})"))
            elif (not claimed) and actual != c["sign"]:
                results.append(("PASS", c, f"in {flabel}, Ascendant is {actual} (correctly negated {c['sign']})"))
            elif (not claimed) and actual == c["sign"]:
                results.append(("FAIL", c, f"in {flabel}, Ascendant IS {actual}, contradicting negated claim ({path})"))
            else:
                results.append(("FAIL", c, f"in {flabel}, Ascendant is {actual}, not {c['sign']} ({path})"))
        elif k == "combustion":
            actual, detail = _planet_combust_status(target, c["planet"])
            if actual is None:
                results.append(("UNVERIFIABLE", c, detail))
                continue
            if actual == c["claimed"]:
                state = "combust" if actual else "not combust"
                results.append(("PASS", c, f"{c['planet']} is {state} — matches claim ({detail})"))
            else:
                state = "combust" if actual else "not combust"
                claimed_str = "combust" if c["claimed"] else "not combust"
                results.append(("FAIL", c, f"{c['planet']} is {state}, but reading claims {claimed_str} ({detail})"))
        elif k == "retrograde":
            core = target.get("core") or {}
            p = next((row for row in (core.get("planets") or []) if isinstance(row, dict) and row.get("name") == c["planet"]), None)
            if not p:
                results.append(("UNVERIFIABLE", c, f"{c['planet']} missing from core.planets"))
                continue
            raw_ret = p.get("is_retrograde", p.get("retrograde", p.get("retro")))
            if raw_ret is None:
                results.append(("UNVERIFIABLE", c, f"retrograde flag missing for {c['planet']}"))
                continue
            actual = bool(raw_ret)
            if actual == c["claimed"]:
                results.append(("PASS", c, f"{c['planet']} retrograde={actual} matches claim"))
            else:
                results.append(("FAIL", c, f"{c['planet']} retrograde={actual}, but reading claims {'retrograde' if c['claimed'] else 'direct'}"))
        elif k == "yoga_presence":
            term = c["term"]
            fixed = DOSHA_VOCAB.get(term)
            if fixed is not None:
                path, _kind = fixed
                ok, val = resolve_path(target, path)
                if not ok:
                    results.append(("UNVERIFIABLE", c, "path %s not in JSON" % path))
                    continue
                actual = bool(val)
                if actual == c["claimed"]:
                    results.append(("PASS", c, "%s = %s matches (%s)" % (path, actual, path)))
                else:
                    results.append(("FAIL", c, "%s = %s but the reading claims %s" % (path, actual, c["claimed"])))
                continue
            hit = lookup_yoga(yoga_index(target), term)
            if hit is None:
                results.append(("UNVERIFIABLE", c, "%r not in verdicts ledger (not evaluated — never call it absent)" % term))
                continue
            name, v = hit
            actual = v.get("present")
            if actual is None:
                results.append(("UNVERIFIABLE", c, "%s verdict is unknown/null" % name))
            elif actual == c["claimed"]:
                results.append(("PASS", c, "%s present=%s matches the claim (verdicts.by_name[%s])" % (name, actual, name)))
            else:
                results.append(("FAIL", c, "%s present=%s but the reading claims %s (verdicts.by_name[%s])" % (name, actual, c["claimed"], name)))
        elif k == "period_pair":
            t_rows = rows if owner == "native" else timeline_rows(target)
            found = any(r["md"] == c["md"] and r["ad"] == c["ad"] for r in t_rows)
            found_rev = any(r["md"] == c["ad"] and r["ad"] == c["md"] for r in t_rows)
            y_rows = None
            if not (found or found_rev):
                # Yogini sub-periods are lord pairs too, but only the BPHS-proportional
                # view is authoritative (the raw library view splits MDs into equal eighths).
                y_rows = yogini if owner == "native" else yogini_rows(target)
                found = any(r["md"] == c["md"] and r["ad"] == c["ad"] for r in y_rows)
                found_rev = found_rev or any(r["md"] == c["ad"] and r["ad"] == c["md"] for r in y_rows)
            if found:
                in_vim = any(r["md"] == c["md"] and r["ad"] == c["ad"] for r in t_rows)
                src = "vimsottari" if in_vim else "yogini (BPHS-proportional)"
                results.append(("PASS", c, "%s > %s exists in the %s timeline" % (c["md"], c["ad"], src)))
            elif found_rev:
                results.append(("FAIL", c, "the timeline has %s > %s, not %s > %s — check the order (MD first)" % (c["ad"], c["md"], c["md"], c["ad"])))
            else:
                results.append(("FAIL", c, "%s > %s is NOT in the vimsottari timeline" % (c["md"], c["ad"])))
        else:
            results.append(("UNVERIFIABLE", c, "unknown claim kind"))
    return results


def _val_preview(val, maxlen=60):
    if isinstance(val, (dict, list)):
        s = json.dumps(val)[:maxlen]
    else:
        s = repr(val)[:maxlen]
    return s + ("..." if len(s) >= maxlen else "")


def print_report(results, strict=False):
    counts = {"PASS": 0, "FAIL": 0, "UNVERIFIABLE": 0, "INFO": 0}
    for verdict, claim, detail in results:
        counts[verdict] += 1
        print(f"[{verdict}] ({claim['kind']}) {detail}")
        print("       context: " + (claim.get("context") or "")[:150])
    print("PASS %d | FAIL %d | UNVERIFIABLE %d | INFO %d" % tuple(counts.values()))
    ok = counts["FAIL"] == 0 and not (strict and counts["UNVERIFIABLE"])
    print("RESULT: " + ("mechanically consistent" if ok else "failed"))
    return ok, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chart", required=True)
    parser.add_argument("--reading", required=True)
    parser.add_argument("--report")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    chart = json.loads(Path(args.chart).read_text(encoding="utf-8"))
    text = Path(args.reading).read_text(encoding="utf-8")
    results = verify_claims(extract_claims(text, chart), chart)
    ok, counts = print_report(results, strict=args.strict)
    if args.report:
        report = {
            "chart": Path(args.chart).name,
            "reading": Path(args.reading).name,
            "counts": counts,
            "claims": [
                {"verdict": verdict, "kind": claim["kind"], "detail": detail, "claim": claim}
                for verdict, claim, detail in results
            ],
            "limitation": "Frame-aware mechanical verification; pair with tools.validate_reading for whole-answer binding.",
        }
        Path(args.report).write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

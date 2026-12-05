"""Classical rule predicate evaluation, exception handling, frame resolution & specificity guards (Step 6).

Maintains a strict architectural separation between:
  1. `computed` predicates — deterministically evaluated in Python against authoritative chart facts
     to `"met" | "failed" | "unknown"` (never treating errors, nulls, or missing sections as `"met"`).
  2. `interpretive` conditions — explicitly marked `"interpretive"` for reasoned practitioner review,
     requiring concrete `interpretive_reviews` prose and never masquerading as computed booleans.

Also handles:
  - Textual OR/AND/NOT alternatives (`any_of`, `all_of`, `not`)
  - Classical Parashari dignity & Neecha Bhanga cancellation checks
  - Phaladeepika Ch. 5 (`PHALA:L000552`) dual-frame Lagna-vs-Moon strength verification & branch survival
  - Phaladeepika Ch. 26 (`PHALA:L001630`) Gochara + Vedha obstruction checks
  - Activated exception / cancellation propagation (`cancels_positive` vs `mitigates_adverse`)
  - Doctrine-family deduplication so repeated cross-book formulas count ONCE
  - Rule specificity ceilings so broad house significators cannot establish narrow professions, spouse identity, or event dates.
"""

from __future__ import annotations

import re
from typing import Any

from tools import chart_query, evidence_types, source_policy

# Classical Parashari dignity tables (BPHS Ch. 3)
EXALTATION_SIGN: dict[str, str] = {
    "Sun": "Aries", "Moon": "Taurus", "Mars": "Capricorn", "Mercury": "Virgo",
    "Jupiter": "Cancer", "Venus": "Pisces", "Saturn": "Libra",
}
DEBILITATION_SIGN: dict[str, str] = {
    "Sun": "Libra", "Moon": "Scorpio", "Mars": "Cancer", "Mercury": "Pisces",
    "Jupiter": "Capricorn", "Venus": "Virgo", "Saturn": "Aries",
}
EXALTATION_LORD_OF_SIGN: dict[str, str] = {sign: planet for planet, sign in EXALTATION_SIGN.items()}
MOOLATRIKONA_SIGN: dict[str, str] = {
    "Sun": "Leo", "Moon": "Taurus", "Mars": "Aries", "Mercury": "Virgo",
    "Jupiter": "Sagittarius", "Venus": "Libra", "Saturn": "Aquarius",
}
OWN_SIGNS: dict[str, frozenset[str]] = {
    "Sun": frozenset({"Leo"}),
    "Moon": frozenset({"Cancer"}),
    "Mars": frozenset({"Aries", "Scorpio"}),
    "Mercury": frozenset({"Gemini", "Virgo"}),
    "Jupiter": frozenset({"Sagittarius", "Pisces"}),
    "Venus": frozenset({"Taurus", "Libra"}),
    "Saturn": frozenset({"Capricorn", "Aquarius"}),
}

# Cross-book passages transmitting the SAME underlying classical formula count as ONE doctrine family.
REF_TO_DOCTRINE_FAMILY: dict[str, str] = {
    "PHALA:L000552": "tenth_lord_navamsa_livelihood",
    "JP2:L000388": "tenth_lord_navamsa_livelihood",
    "BJ:L000886": "tenth_lord_navamsa_livelihood",
    "BPHS1:L000553": "classical_combustion_orbs",
    "PHALA:L000230": "classical_combustion_orbs",
    "BPHS1:L000511": "planetary_dignity_neecha_bhanga",
    "PHALA:L000915": "planetary_dignity_neecha_bhanga",
    "JP1:L000701": "planetary_dignity_neecha_bhanga",
    "PHALA:L001630": "moon_gochara_vedha",
    "PHALA:L002375": "moon_gochara_vedha",
    "BPHS2:L000073": "vimshottari_fruition",
    "BPHS2:L000195": "vimshottari_fruition",
    "PHALA:L001794": "vimshottari_fruition",
    "BPHS1:L000920": "seventh_bhava_general",
    "PHALA:L001052": "seventh_bhava_marriage",
    "JP2:L000358": "seventh_bhava_marriage",
}

# Passages requiring explicit dual-frame Lagna-vs-Moon strength evaluation when cited for direct vocation claims.
DUAL_FRAME_REFS = frozenset({"PHALA:L000552"})

# Specificity ordering (higher rank requires an equally or more specific applicable rule).
SPECIFICITY_RANK: dict[str, int] = {
    "broad": 1,            # General house/planet signification overview
    "domain": 2,           # Domain-level natal tendency (career direction, marital harmony, financial stability)
    "specific": 3,         # Specific livelihood procedure, yoga result, relationship mechanism, wealth source
    "active_period": 4,    # Month/quarter/year/period activation
    "event_window": 5,     # Narrow event window with natal + period + trigger convergence
    "named_identity": 99,  # Unsupportable from classical horoscopy (e.g. exact spouse name/identity)
}

# Broad house-overview passages that establish general domain significations ("domain" = 2),
# NOT a specific vocation, spouse identity, or event date ("specific" = 3+ / "event_window" = 5).
BROAD_SIGNIFICATOR_REFS = frozenset({
    "BPHS1:L000693",  # Ch. 11 general significations of the 12 houses
    "BPHS1:L000342",  # Ch. 3 general planetary significations
    "BPHS1:L000404",  # Ch. 4 general rasi characteristics
    "PHALA:L000115",  # Ch. 1 general house/karaka table
})

_NARROW_UNTIMED_LABEL_RE = re.compile(
    r"\b(?:exact\s+(?:profession|job|career|occupation|vocation|field|company|role)|"
    r"specific\s+(?:profession|vocation|occupation|livelihood|career\s+field)|"
    r"spouse\s+(?:name|identity|exact\s+profession|initials)|who\s+will\s+i\s+marry|"
    r"exact\s+(?:date|day)\s+of)\b",
    re.I,
)
_FORBIDDEN_IDENTITY_RE = re.compile(
    r"\b(?:spouse(?:'s)?\s+(?:name|identity|initials)|named\s+(?:spouse|person|partner)|who\s+specifically\s+will\s+i\s+marry)\b",
    re.I,
)


def doctrine_family_for_rule(rule: dict[str, Any]) -> str:
    """Return canonical doctrine family so repeated cross-book copies of one formula deduplicate."""
    if isinstance(rule.get("doctrine_family"), str) and rule["doctrine_family"].strip():
        return rule["doctrine_family"].strip().casefold()
    for ref in rule.get("refs") or ():
        if ref in REF_TO_DOCTRINE_FAMILY:
            return REF_TO_DOCTRINE_FAMILY[ref]
    refs = sorted(rule.get("refs") or [rule.get("id", "rule")])
    return f"ref:{refs[0]}"


def rule_max_specificity(rule: dict[str, Any]) -> int:
    """Return the maximum claim specificity rank permitted by `rule`."""
    explicit = rule.get("max_specificity")
    if isinstance(explicit, str) and explicit in SPECIFICITY_RANK:
        return SPECIFICITY_RANK[explicit]
    phase = rule.get("phase")
    refs = set(rule.get("refs") or ())
    if phase == "comparison":
        return 0
    if phase == "foundation":
        return SPECIFICITY_RANK["broad"]
    if phase == "qualification":
        return SPECIFICITY_RANK["domain"]
    if phase == "timing":
        return SPECIFICITY_RANK["event_window"]
    # phase == "application"
    if refs and refs.issubset(BROAD_SIGNIFICATOR_REFS):
        return SPECIFICITY_RANK["broad"]
    return SPECIFICITY_RANK["specific"]


def required_outcome_specificity(outcome: dict[str, Any]) -> int:
    """Determine the specificity rank demanded by an outcome."""
    kind = outcome.get("kind")
    label = str(outcome.get("label") or "")
    explicit = outcome.get("specificity")
    # Forbidden real-world identity claims can never be bypassed by lowering explicit specificity.
    if (kind in ("named_match", "reported_fact")
            or explicit == "named_identity"
            or _FORBIDDEN_IDENTITY_RE.search(label)):
        return SPECIFICITY_RANK["named_identity"]
    if isinstance(explicit, str) and explicit in SPECIFICITY_RANK:
        return SPECIFICITY_RANK[explicit]
    if kind == "event":
        return SPECIFICITY_RANK["event_window"]
    if kind == "active_period":
        return SPECIFICITY_RANK["active_period"]
    if _NARROW_UNTIMED_LABEL_RE.search(label):
        return SPECIFICITY_RANK["specific"]
    if kind in ("tendency", "compatibility", "retrospective"):
        return SPECIFICITY_RANK["domain"]
    return SPECIFICITY_RANK["broad"]


def classical_dignities(planet: str, sign: str | None) -> set[str]:
    """Compute canonical Parashari dignity tags for (planet, sign)."""
    if not sign or planet not in OWN_SIGNS:
        return set()
    tags: set[str] = set()
    if EXALTATION_SIGN.get(planet) == sign:
        tags.add("exalted")
    if DEBILITATION_SIGN.get(planet) == sign:
        tags.add("debilitated")
    if MOOLATRIKONA_SIGN.get(planet) == sign:
        tags.add("moolatrikona")
    if sign in OWN_SIGNS.get(planet, frozenset()):
        tags.add("own")
    if tags & {"exalted", "moolatrikona", "own"}:
        tags.add("strong_dignity")
    if not tags:
        tags.add("neutral_or_other")
    return tags


def evaluate_neecha_bhanga(doc: dict[str, Any], planet: str) -> dict[str, Any]:
    """Evaluate classical Parashari / Phaladeepika Neecha Bhanga (cancellation of debilitation).

    Returns status in {'met', 'failed', 'unknown'} plus the exact classical clauses satisfied.
    """
    p_res = chart_query.query_chart(doc, factor=f"planet:{planet}", frame="D1")
    if p_res["availability"] != "available" or not p_res["value"]:
        return {"status": "unknown", "kind": "computed", "op": "neecha_bhanga",
                "detail": f"Cannot evaluate Neecha Bhanga: {planet} D1 unavailable.", "paths": [p_res["evidence_path"]]}
    sign = p_res["value"].get("sign")
    if DEBILITATION_SIGN.get(planet) != sign:
        return {
            "status": "failed", "kind": "computed", "op": "neecha_bhanga",
            "detail": f"{planet} is in {sign}, not debilitated (debilitated in {DEBILITATION_SIGN.get(planet)}).",
            "is_debilitated": False, "clauses_met": [], "paths": [p_res["evidence_path"]],
        }

    sens = doc.get("birth_sensitivity") or {}
    asc_ok = sens.get("ascendant_established", True) is not False
    dispositor = chart_query.SIGN_LORDS[sign]
    exalt_lord = EXALTATION_LORD_OF_SIGN.get(sign)
    clauses: list[str] = []
    paths: list[str] = [str(p_res["evidence_path"])]

    # Clause 1: Dispositor of debilitation sign in kendra (1, 4, 7, 10) from Lagna or Moon
    disp_d1 = chart_query.query_chart(doc, factor=f"planet:{dispositor}", frame="D1")
    disp_moon = chart_query.query_chart(doc, factor=f"planet:{dispositor}", frame="MOON")
    if asc_ok and disp_d1["availability"] == "available" and disp_d1["value"].get("house") in (1, 4, 7, 10):
        clauses.append(f"dispositor_{dispositor}_in_kendra_H{disp_d1['value']['house']}_from_Lagna")
        paths.append(str(disp_d1["evidence_path"]))
    if disp_moon["availability"] == "available" and disp_moon["value"].get("house") in (1, 4, 7, 10):
        clauses.append(f"dispositor_{dispositor}_in_kendra_H{disp_moon['value']['house']}_from_Moon")

    # Clause 2: Exaltation lord of that sign in kendra from Lagna or Moon
    if exalt_lord and exalt_lord != planet:
        ex_d1 = chart_query.query_chart(doc, factor=f"planet:{exalt_lord}", frame="D1")
        ex_moon = chart_query.query_chart(doc, factor=f"planet:{exalt_lord}", frame="MOON")
        if asc_ok and ex_d1["availability"] == "available" and ex_d1["value"].get("house") in (1, 4, 7, 10):
            clauses.append(f"exaltation_lord_{exalt_lord}_in_kendra_H{ex_d1['value']['house']}_from_Lagna")
            paths.append(str(ex_d1["evidence_path"]))
        if ex_moon["availability"] == "available" and ex_moon["value"].get("house") in (1, 4, 7, 10):
            clauses.append(f"exaltation_lord_{exalt_lord}_in_kendra_H{ex_moon['value']['house']}_from_Moon")

    # Clause 3: Debilitated planet aspected by its sign dispositor (full Parashari Graha Drishti)
    if disp_d1["availability"] == "available" and disp_d1["value"].get("sign") and sign:
        d_idx = chart_query.SIGNS.index(disp_d1["value"]["sign"])
        p_idx = chart_query.SIGNS.index(sign)
        dist = ((p_idx - d_idx) % 12) + 1
        if dist in chart_query._graha_drishti_offsets(dispositor):
            clauses.append(f"aspected_by_dispositor_{dispositor}")

    # Clause 4: Debilitated planet exalted in Navamsa (D9)
    p_d9 = chart_query.query_chart(doc, factor=f"planet:{planet}", frame="D9")
    if p_d9["availability"] == "available" and p_d9["value"].get("sign") == EXALTATION_SIGN.get(planet):
        clauses.append(f"exalted_in_D9_{p_d9['value']['sign']}")
        paths.append(str(p_d9["evidence_path"]))

    met = len(clauses) > 0
    return {
        "status": "met" if met else "failed",
        "kind": "computed",
        "op": "neecha_bhanga",
        "is_debilitated": True,
        "clauses_met": clauses,
        "detail": (
            f"Neecha Bhanga active for {planet} in {sign}: {', '.join(clauses)}."
            if met else f"{planet} is debilitated in {sign} with no classical Neecha Bhanga clause satisfied."
        ),
        "paths": list(dict.fromkeys(paths)),
    }


def _is_error_or_null(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, dict) and ("__error__" in value or value.get("status") == "error"):
        return True
    if evidence_types.looks_like_error_string(value):
        return True
    return False


def evaluate_predicate(pred: dict[str, Any], evidence: dict[str, Any], resolve) -> dict[str, Any]:
    """Evaluate a single structured rule condition or exception predicate.

    Returns dict with:
      - status: 'met' | 'failed' | 'unknown' | 'interpretive'
      - kind: 'computed' | 'interpretive'
      - op: operator name
      - detail: concise deterministic explanation
      - paths: referenced evidence paths
    """
    if not isinstance(pred, dict) or not isinstance(pred.get("op"), str):
        raise ValueError("Each rule predicate must be an object with a string 'op' field.")
    op = pred["op"].strip().lower()
    frame = str(pred.get("frame") or "D1")
    doc = evidence.get("partner_chart", {}) if pred.get("owner") == "partner" else evidence

    # Explicit practitioner interpretive condition (never conflated with computed predicates!)
    if op == "interpretive" or pred.get("kind") == "interpretive":
        cid = str(pred.get("id") or pred.get("label") or "interpretive_condition")
        prompt = str(pred.get("description") or pred.get("label") or cid)
        return {
            "status": "interpretive",
            "kind": "interpretive",
            "id": cid,
            "op": "interpretive",
            "detail": f"Requires reasoned practitioner judgment: {prompt}",
            "paths": [],
        }

    # Boolean combinators for textual OR / AND / NOT alternatives
    if op == "all_of":
        subs = [evaluate_predicate(sub, evidence, resolve) for sub in (pred.get("predicates") or [])]
        if not subs:
            raise ValueError("all_of requires a non-empty 'predicates' list.")
        if any(s["status"] == "failed" for s in subs):
            st = "failed"
        elif any(s["status"] == "unknown" for s in subs):
            st = "unknown"
        elif any(s["status"] == "interpretive" for s in subs):
            st = "interpretive"
        else:
            st = "met"
        return {
            "status": st, "kind": "interpretive" if st == "interpretive" else "computed",
            "op": "all_of", "children": subs,
            "detail": "; ".join(s["detail"] for s in subs),
            "paths": [p for s in subs for p in s.get("paths", [])],
        }

    if op == "any_of":
        subs = [evaluate_predicate(sub, evidence, resolve) for sub in (pred.get("predicates") or [])]
        if not subs:
            raise ValueError("any_of requires a non-empty 'predicates' list.")
        if any(s["status"] == "met" for s in subs):
            st = "met"
        elif any(s["status"] == "interpretive" for s in subs):
            st = "interpretive"
        elif any(s["status"] == "unknown" for s in subs):
            st = "unknown"
        else:
            st = "failed"
        return {
            "status": st, "kind": "interpretive" if st == "interpretive" else "computed",
            "op": "any_of", "children": subs,
            "detail": " | ".join(s["detail"] for s in subs),
            "paths": [p for s in subs for p in s.get("paths", [])],
        }

    if op == "not":
        inner = evaluate_predicate(pred["predicate"], evidence, resolve)
        flip = {"met": "failed", "failed": "met", "unknown": "unknown", "interpretive": "interpretive"}[inner["status"]]
        return {
            "status": flip, "kind": inner["kind"], "op": "not", "child": inner,
            "detail": f"NOT({inner['detail']})", "paths": inner.get("paths", []),
        }

    # --- Computed astrological predicates ---
    if op == "planet_in_house":
        planet = pred["planet"]
        houses = [int(h) for h in (pred.get("houses") if "houses" in pred else [pred["house"]])]
        res = chart_query.query_chart(doc, factor=f"planet:{planet}", frame=frame)
        if res["availability"] != "available" or res["value"].get("house") is None:
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"{planet} house in {frame} unavailable ({res['availability']}).", "paths": []}
        got = int(res["value"]["house"])
        st = "met" if got in houses else "failed"
        return {"status": st, "kind": "computed", "op": op,
                "detail": f"{planet} in {frame} H{got} (required {houses}).",
                "paths": [res["evidence_path"]] if isinstance(res["evidence_path"], str) else res["evidence_path"]}

    if op == "planet_in_sign":
        planet = pred["planet"]
        signs = [str(s) for s in (pred.get("signs") if "signs" in pred else [pred["sign"]])]
        res = chart_query.query_chart(doc, factor=f"planet:{planet}", frame=frame)
        if res["availability"] != "available" or not res["value"].get("sign"):
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"{planet} sign in {frame} unavailable ({res['availability']}).", "paths": []}
        got = str(res["value"]["sign"])
        return {"status": "met" if got in signs else "failed", "kind": "computed", "op": op,
                "detail": f"{planet} in {frame} is {got} (required {signs}).",
                "paths": [res["evidence_path"]] if isinstance(res["evidence_path"], str) else res["evidence_path"]}

    if op == "house_lord_in_house":
        house = int(pred["house"])
        targets = [int(h) for h in pred["in_houses"]]
        res = chart_query.query_chart(doc, factor=f"lord:H{house}", frame=frame)
        if res["availability"] != "available" or res["value"].get("d1_house_from_frame") is None:
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"H{house} lord placement in {frame} unavailable.", "paths": []}
        got = int(res["value"]["d1_house_from_frame"])
        lord = res["value"]["lord"]
        return {"status": "met" if got in targets else "failed", "kind": "computed", "op": op,
                "detail": f"{frame} H{house} lord {lord} is in H{got} (required {targets}).",
                "paths": res["evidence_path"] if isinstance(res["evidence_path"], list) else [res["evidence_path"]]}

    if op == "house_lord_in_sign":
        house = int(pred["house"])
        signs = [str(s) for s in pred["in_signs"]]
        res = chart_query.query_chart(doc, factor=f"lord:H{house}", frame=frame)
        if res["availability"] != "available" or not res["value"].get("d1_sign"):
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"H{house} lord sign in {frame} unavailable.", "paths": []}
        got = str(res["value"]["d1_sign"])
        return {"status": "met" if got in signs else "failed", "kind": "computed", "op": op,
                "detail": f"{frame} H{house} lord {res['value']['lord']} in {got} (required {signs}).",
                "paths": res["evidence_path"] if isinstance(res["evidence_path"], list) else [res["evidence_path"]]}

    if op == "house_lord_navamsa_lord":
        house = int(pred.get("house", 10))
        lords = [str(x) for x in pred["lords"]]
        if frame.upper() in ("STRONGER_OF_LAGNA_OR_MOON", "AUTO_LAGNA_MOON"):
            cmp_res = chart_query.compare_lagna_and_moon_strength(doc)
            w = cmp_res["winner"]
            if w in ("D1", "MOON"):
                res = chart_query.query_chart(doc, factor=f"lord:H{house}", frame=w)
                got = (res.get("value") or {}).get("navamsa_sign_lord")
                if not got:
                    return {"status": "unknown", "kind": "computed", "op": op, "detail": "D9 lord unavailable.", "paths": cmp_res["evidence_paths"]}
                return {"status": "met" if got in lords else "failed", "kind": "computed", "op": op,
                        "detail": f"Stronger frame {w} H{house} lord D9 lord is {got} (required {lords}).",
                        "paths": cmp_res["evidence_paths"]}
            # Unresolved or split strength -> evaluate BOTH branches; only 'met' unconditionally if BOTH satisfy, else 'unknown' if split!
            r_d1 = chart_query.query_chart(doc, factor=f"lord:H{house}", frame="D1")
            r_mn = chart_query.query_chart(doc, factor=f"lord:H{house}", frame="MOON")
            g1 = (r_d1.get("value") or {}).get("navamsa_sign_lord")
            g2 = (r_mn.get("value") or {}).get("navamsa_sign_lord")
            m1, m2 = (g1 in lords if g1 else None), (g2 in lords if g2 else None)
            if m1 is True and m2 is True:
                st = "met"
            elif m1 is False and m2 is False:
                st = "failed"
            else:
                st = "unknown"
            return {
                "status": st, "kind": "computed", "op": op,
                "detail": f"Dual-branch H{house} D9 lords: Lagna->{g1}, Moon->{g2} vs required {lords} ({cmp_res['winner']}).",
                "branches": {"D1": g1, "MOON": g2},
                "paths": cmp_res["evidence_paths"],
            }
        res = chart_query.query_chart(doc, factor=f"lord:H{house}", frame=frame)
        got = (res.get("value") or {}).get("navamsa_sign_lord")
        if res["availability"] != "available" or not got:
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"{frame} H{house} lord D9 ruler unavailable.", "paths": []}
        return {"status": "met" if got in lords else "failed", "kind": "computed", "op": op,
                "detail": f"{frame} H{house} lord {res['value']['lord']} sits in D9 {res['value']['navamsa_sign']} ruled by {got} (required {lords}).",
                "paths": res["evidence_path"] if isinstance(res["evidence_path"], list) else [res["evidence_path"]]}

    if op == "planet_combust":
        planet = pred["planet"]
        expected = bool(pred.get("equals", True))
        res = chart_query.query_chart(doc, factor=f"combustion:{planet}", frame="D1")
        if res["availability"] != "available" or res["value"].get("is_combust") is None:
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"{planet} combustion status unavailable.", "paths": []}
        got = bool(res["value"]["is_combust"])
        return {
            "status": "met" if got is expected else "failed", "kind": "computed", "op": op,
            "detail": f"{planet} BPHS is_combust={got} (sep={res['value'].get('sun_separation_deg')}°, orb={res['value'].get('combustion_orb_deg')}°; expected {expected}).",
            "paths": [str(res["evidence_path"])],
        }

    if op == "planet_retrograde":
        planet = pred["planet"]
        expected = bool(pred.get("equals", True))
        res = chart_query.query_chart(doc, factor=f"planet:{planet}", frame="D1")
        if res["availability"] != "available" or res["value"].get("is_retrograde") is None:
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"{planet} retrograde status unavailable.", "paths": []}
        got = bool(res["value"]["is_retrograde"])
        return {"status": "met" if got is expected else "failed", "kind": "computed", "op": op,
                "detail": f"{planet} is_retrograde={got} (expected {expected}).", "paths": [str(res["evidence_path"])]}

    if op == "planet_dignity":
        planet = pred["planet"]
        wanted = {str(d).lower() for d in pred["in"]}
        res = chart_query.query_chart(doc, factor=f"planet:{planet}", frame=frame)
        if res["availability"] != "available" or not res["value"].get("sign"):
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"{planet} sign in {frame} unavailable.", "paths": []}
        tags = classical_dignities(planet, res["value"]["sign"])
        return {"status": "met" if (tags & wanted) else "failed", "kind": "computed", "op": op,
                "detail": f"{planet} in {frame} {res['value']['sign']} has dignities {sorted(tags)} (required one of {sorted(wanted)}).",
                "paths": [str(res["evidence_path"])]}

    if op == "neecha_bhanga":
        return evaluate_neecha_bhanga(doc, str(pred["planet"]))

    if op in ("planet_aspects_house", "benefic_on_house", "malefic_on_house"):
        house = int(pred["house"])
        res = chart_query.query_chart(doc, factor=f"house:H{house}", frame=frame)
        if res["availability"] != "available" or not res["value"]:
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"{frame} H{house} unavailable ({res['availability']}).", "paths": []}
        occ = res["value"].get("occupants") or []
        asp = res["value"].get("graha_drishti_aspects") or []
        if op == "planet_aspects_house":
            pl = str(pred["planet"])
            hit = any(a["planet"] == pl for a in asp)
            return {"status": "met" if hit else "failed", "kind": "computed", "op": op,
                    "detail": f"{pl} Graha Drishti on {frame} H{house}: {hit}.", "paths": [str(res["evidence_path"])]}
        target_set = chart_query.NATURAL_BENEFICS if op == "benefic_on_house" else chart_query.NATURAL_MALEFICS
        hits = sorted({p for p in occ if p in target_set} | {a["planet"] for a in asp if a["planet"] in target_set})
        return {"status": "met" if hits else "failed", "kind": "computed", "op": op,
                "detail": f"{op} on {frame} H{house}: {hits or 'none'}.", "paths": [str(res["evidence_path"])]}

    if op == "shadbala_ratio_min":
        planet = str(pred["planet"])
        threshold = float(pred["min"])
        res = chart_query.query_chart(doc, factor=f"shadbala:{planet}", frame="D1")
        ratio = (res.get("value") or {}).get("strength_ratio")
        if res["availability"] != "available" or not isinstance(ratio, (int, float)):
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"Shadbala ratio for {planet} unavailable.", "paths": []}
        return {"status": "met" if float(ratio) >= threshold else "failed", "kind": "computed", "op": op,
                "detail": f"{planet} Shadbala ratio {ratio:.3f} vs min {threshold:.3f}.", "paths": [str(res["evidence_path"])]}

    if op == "sav_bindus_min":
        target = f"H{int(pred['house'])}" if "house" in pred else str(pred["sign"])
        threshold = int(pred["min"])
        res = chart_query.query_chart(doc, factor=f"sav:{target}", frame="D1")
        bindus = (res.get("value") or {}).get("bindus")
        if res["availability"] != "available" or not isinstance(bindus, (int, float)):
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"SAV bindus for {target} unavailable.", "paths": []}
        return {"status": "met" if bindus >= threshold else "failed", "kind": "computed", "op": op,
                "detail": f"SAV({target}) = {bindus} vs min {threshold}.", "paths": [str(res["evidence_path"])]}

    if op == "stronger_frame":
        cmp_res = chart_query.compare_lagna_and_moon_strength(doc)
        expected = str(pred["expected"]).upper()
        norm_map = {"LAGNA": "D1", "D1": "D1", "MOON": "MOON", "CHANDRA": "MOON",
                    "BOTH": "BOTH_BRANCHES_REQUIRED", "BOTH_CLOSE": "BOTH_BRANCHES_REQUIRED",
                    "BOTH_BRANCHES_REQUIRED": "BOTH_BRANCHES_REQUIRED"}
        want = norm_map.get(expected, expected)
        got = cmp_res["winner"].upper()
        if got == "UNRESOLVED":
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": cmp_res["reason"], "paths": cmp_res["evidence_paths"]}
        return {"status": "met" if got == want else "failed", "kind": "computed", "op": op,
                "detail": f"Computed frame winner={cmp_res['winner']} (expected {want}): {cmp_res['reason']}",
                "paths": cmp_res["evidence_paths"]}

    if op == "gochara_favorable":
        planet = str(pred["planet"])
        require_unobstructed = bool(pred.get("require_unobstructed", True))
        res = chart_query.query_chart(doc, factor=f"transit:{planet}", frame="MOON", date=pred.get("date"))
        if res["availability"] != "available" or not res["value"]:
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"Transit {planet} unavailable ({res['availability']}).", "paths": []}
        g = res["value"].get("gochara") or {}
        fav = bool(g.get("classical_favorable_house"))
        vedha = bool(g.get("vedha_obstructed"))
        ok = fav and (not vedha if require_unobstructed else True)
        return {
            "status": "met" if ok else "failed", "kind": "computed", "op": op,
            "detail": (
                f"Transit {planet} in H{res['value'].get('house_from_natal_moon')} from Moon: "
                f"favorable={fav}, vedha_obstructed={vedha} (obstructors={g.get('vedha_obstructing_planets', [])})."
            ),
            "paths": [str(res["evidence_path"])],
        }

    if op == "gochara_vedha_obstructed":
        planet = str(pred["planet"])
        res = chart_query.query_chart(doc, factor=f"transit:{planet}", frame="MOON", date=pred.get("date"))
        if res["availability"] != "available" or not res["value"]:
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"Transit {planet} unavailable ({res['availability']}).", "paths": []}
        g = res["value"].get("gochara") or {}
        vedha = bool(g.get("vedha_obstructed"))
        return {
            "status": "met" if vedha else "failed", "kind": "computed", "op": op,
            "detail": f"Transit {planet} Vedha obstructed={vedha} by {g.get('vedha_obstructing_planets', [])}.",
            "paths": [str(res["evidence_path"])],
        }

    if op == "dasha_lord_active":
        system = str(pred.get("system", "vimshottari")).lower()
        wanted = {str(x) for x in pred["lords"]}
        res = chart_query.query_chart(doc, factor=system, frame="D1", start=pred.get("start"), end=pred.get("end"), date=pred.get("date"))
        if res["availability"] != "available" or not res["value"]:
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"{system} period unavailable ({res['availability']}).", "paths": []}
        val = res["value"]
        active_lords: set[str] = set()
        matched_paths: list[str] = []
        checked_paths: list[str] = []
        incomplete = bool((res.get("date_scope") or {}).get("periods_incomplete"))

        def _absorb(rows, section: str) -> None:
            nonlocal incomplete
            for row in rows:
                if not isinstance(row, dict):
                    incomplete = True
                    continue
                names = []
                if system == "narayana":
                    if section == "running":
                        signs, lords = row.get("sign_chain"), row.get("lord_chain")
                        if (not isinstance(signs, list) or not isinstance(lords, list)
                                or not signs or len(signs) != len(lords)
                                or (isinstance(row.get("level"), int) and len(signs) != row["level"])):
                            incomplete = True
                        if isinstance(lords, list):
                            names.extend(lords)
                        if isinstance(signs, list) and any(not isinstance(s, str) or not s for s in signs):
                            incomplete = True
                    else:
                        names = [row.get("maha_lord"), row.get("antar_lord")]
                        if not row.get("maha_sign") or not row.get("antar_sign"):
                            incomplete = True
                elif section == "coarse":
                    names = [row.get("mahadasha"), row.get("antardasha")]
                else:
                    chain = row.get("chain") if section == "fine" else row.get("lords")
                    if isinstance(chain, (list, tuple)):
                        names = list(chain)
                        if section == "fine" and isinstance(row.get("level"), int) and len(names) != row["level"]:
                            incomplete = True
                    elif isinstance(chain, str) and section == "running":
                        names = [chain]
                    else:
                        incomplete = True
                if not names or any(not isinstance(n, str) or not n.strip() for n in names):
                    incomplete = True
                valid = {n.strip() for n in names if isinstance(n, str) and n.strip()}
                active_lords.update(valid)
                path = row.get("evidence_path")
                if isinstance(path, str):
                    if path not in checked_paths:
                        checked_paths.append(path)
                    if wanted & valid and path not in matched_paths:
                        matched_paths.append(path)

        interval_key = ("overlapping_antardashas" if system == "vimshottari"
                        else "overlapping_periods")
        if isinstance(val, list):
            _absorb(val, "running")
        else:
            page = 1
            while True:
                if page == 1:
                    cur = val
                else:
                    result = chart_query.query_chart(doc, factor=system, frame="D1",
                                                     start=pred.get("start"), end=pred.get("end"),
                                                     date=pred.get("date"), page=page)
                    if result["availability"] != "available" or not isinstance(result["value"], dict):
                        incomplete = True
                        break
                    cur = result["value"]
                incomplete |= bool(cur.get("fine_periods_incomplete") or cur.get("periods_incomplete"))
                _absorb(chart_query.paged_rows(cur.get(interval_key)), "coarse")
                _absorb(chart_query.paged_rows(cur.get("pratyantardashas")), "fine")
                _absorb(chart_query.paged_rows(cur.get("running_periods")), "running")
                sections = (cur.get(interval_key), cur.get("pratyantardashas"), cur.get("running_periods"))
                if any(isinstance(section, dict) and not section.get("complete")
                       and not section.get("next_cursor") for section in sections):
                    incomplete = True
                cursors = [
                    int(section["next_cursor"])
                    for section in sections
                    if (isinstance(section, dict) and not section.get("complete")
                        and section.get("next_cursor"))
                ]
                if not cursors:
                    break
                next_page = max(cursors)
                if next_page <= page:
                    incomplete = True
                    break
                page = next_page
        hit = bool(wanted & active_lords)
        status = "met" if hit else "unknown" if incomplete or not active_lords else "failed"
        detail = f"Active {system} lords {sorted(active_lords)} vs required {sorted(wanted)}."
        if incomplete:
            detail += " Some required period data is missing or incomplete."
        paths = matched_paths if hit else checked_paths
        if not paths:
            source = res["evidence_path"]
            paths = source if isinstance(source, list) else [source]
        return {"status": status, "kind": "computed", "op": op,
                "detail": detail, "paths": paths}

    # Direct scalar path predicates (with strict error/null guard!)
    if op in ("path_equals", "path_in", "path_gte", "path_lte"):
        path = str(pred["path"])
        found, value = resolve(doc, path)
        if not found or _is_error_or_null(value):
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"Path {path!r} missing, null, or error — treated as unknown, never met.", "paths": [path]}
        desc = evidence_types.describe_evidence_fact(doc, path)
        if not desc.get("eligible_for_support", False):
            return {"status": "unknown", "kind": "computed", "op": op,
                    "detail": f"Path {path!r} ineligible ({desc.get('rejection_reason')}).", "paths": [path]}
        if op == "path_equals":
            ok = value == pred["value"]
        elif op == "path_in":
            ok = value in pred["values"]
        elif op == "path_gte":
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                return {"status": "unknown", "kind": "computed", "op": op, "detail": f"{path!r} non-numeric.", "paths": [path]}
            ok = float(value) >= float(pred["value"])
        else:
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                return {"status": "unknown", "kind": "computed", "op": op, "detail": f"{path!r} non-numeric.", "paths": [path]}
            ok = float(value) <= float(pred["value"])
        return {"status": "met" if ok else "failed", "kind": "computed", "op": op,
                "detail": f"{path}={value!r} ({op}).", "paths": [path]}

    raise ValueError(f"Unsupported rule predicate operator {op!r}.")


def _exception_backing_is_verified(rule: dict[str, Any]) -> bool:
    """True if the rule's exception_refs do not restrict the exception to unverified sources.

    An exception can only *independently* cancel or mitigate a conclusion when its
    doctrine is backed by a verified source. If the rule declares exception_refs
    and every one points to an unverified book (Saravali I/II, Bhrigu), the
    exception may qualify a reading but cannot independently cancel a conclusion —
    it needs verified corroboration. When no exception_refs are declared the
    exception is a computed condition with no sourced-doctrine restriction, so it
    is not gated here.
    """
    refs = rule.get("exception_refs") or []
    if not refs:
        return True
    for ref in refs:
        book = str(ref).split(":", 1)[0]
        if book not in source_policy.UNVERIFIED_BOOKS:
            return True
    return False


def evaluate_rule_application(
    rule: dict[str, Any],
    evidence: dict[str, Any],
    resolve,
) -> dict[str, Any]:
    """Evaluate all required predicates, interpretive flags, and exception predicates on `rule`."""
    preds = rule.get("predicates") or []
    exc_preds = rule.get("exception_predicates") or []

    cond_results = [evaluate_predicate(p, evidence, resolve) for p in preds]
    failed = [r for r in cond_results if r["status"] == "failed"]
    unknown = [r for r in cond_results if r["status"] == "unknown"]
    interpretive = [r for r in cond_results if r["status"] == "interpretive"]
    met = [r for r in cond_results if r["status"] == "met"]

    exc_results: list[dict[str, Any]] = []
    cancels_positive: list[dict[str, Any]] = []
    mitigates_adverse: list[dict[str, Any]] = []
    unknown_exceptions: list[dict[str, Any]] = []
    unverified_cancellations: list[dict[str, Any]] = []
    # An exception may only independently cancel/mitigate when its doctrine is
    # backed by a verified source. Unverified-only backing downgrades a met
    # cancellation to a non-decisive qualification.
    backing_verified = _exception_backing_is_verified(rule)

    for ep in exc_preds:
        if not isinstance(ep, dict):
            raise ValueError(f"{rule.get('id')} exception_predicates entries must be objects.")
        effect = str(ep.get("effect") or "cancels_positive")
        if effect not in ("cancels_positive", "mitigates_adverse", "qualifies"):
            raise ValueError(f"{rule.get('id')} invalid exception effect {effect!r}.")
        inner = ep.get("predicate") if isinstance(ep.get("predicate"), dict) else ep
        res = evaluate_predicate(inner, evidence, resolve)
        res = {**res, "effect": effect, "label": ep.get("label") or res["detail"]}
        exc_results.append(res)
        if res["status"] == "met":
            if effect == "cancels_positive":
                if backing_verified:
                    cancels_positive.append(res)
                else:
                    unverified_cancellations.append(res)
            elif effect == "mitigates_adverse":
                if backing_verified:
                    mitigates_adverse.append(res)
                else:
                    unverified_cancellations.append(res)
        elif res["status"] == "unknown":
            unknown_exceptions.append(res)

    if failed:
        overall = "failed"
    elif unknown:
        overall = "unknown"
    elif interpretive and not met:
        overall = "interpretive_only"
    elif interpretive:
        overall = "met_with_interpretive"
    else:
        overall = "met"

    return {
        "rule_id": rule.get("id"),
        "doctrine_family": doctrine_family_for_rule(rule),
        "max_specificity": rule_max_specificity(rule),
        "overall": overall,
        "conditions": cond_results,
        "failed": failed,
        "unknown": unknown,
        "interpretive": interpretive,
        "met": met,
        "exceptions": exc_results,
        "cancels_positive": cancels_positive,
        "mitigates_adverse": mitigates_adverse,
        "unverified_cancellations": unverified_cancellations,
        "unknown_exceptions": unknown_exceptions,
    }


def evaluate_rule_predicates(
    predicates: list[dict[str, Any]],
    evidence: dict[str, Any],
    resolve,
) -> tuple[bool, str]:
    """Backwards-compatible tuple wrapper returning (passed, reason) for required rule predicates."""
    for pred in predicates:
        res = evaluate_predicate(pred, evidence, resolve)
        if res["status"] == "failed":
            return False, res["detail"]
        if res["status"] == "unknown":
            return False, f"Prerequisite condition unknown/unavailable: {res['detail']}"
    return True, "ok"


def verify_frame_resolution_against_chart(
    comp: dict[str, Any],
    res: dict[str, Any],
    evidence: dict[str, Any],
) -> dict[str, Any]:
    """Cross-check a declared Lagna-vs-Moon frame resolution against deterministic chart metrics."""
    computed = chart_query.compare_lagna_and_moon_strength(evidence)
    declared = str(res.get("selected_frame") or "").lower()
    comp_winner = computed["winner"]  # 'D1' | 'MOON' | 'both_branches_required' | 'unresolved'

    if comp_winner == "D1" and declared == "moon":
        raise ValueError(
            f"Frame comparison {comp.get('id')!r} claims 'moon' is stronger, contradicting computed inputs: {computed['reason']}"
        )
    if comp_winner == "MOON" and declared == "lagna":
        raise ValueError(
            f"Frame comparison {comp.get('id')!r} claims 'lagna' is stronger, contradicting computed inputs: {computed['reason']}"
        )
    if comp_winner in ("both_branches_required", "unresolved") and declared in ("lagna", "moon"):
        # Only permitted if the author supplies an explicit secondary_branch_summary acknowledging the split!
        sec = str(res.get("secondary_branch_summary") or "").strip()
        if len(sec) < 16:
            raise ValueError(
                f"Frame comparison {comp.get('id')!r} cannot pick single frame {declared!r} without evaluating both branches: "
                f"{computed['reason']} Set selected_frame='both_close' and populate secondary_branch_summary."
            )

    b_d1 = (computed.get("branches") or {}).get("D1") or {}
    b_mn = (computed.get("branches") or {}).get("MOON") or {}
    branches_diverge = (
        b_d1.get("h10_lord") != b_mn.get("h10_lord")
        or b_d1.get("h10_lord_d9_lord") != b_mn.get("h10_lord_d9_lord")
    )
    return {
        "computed": computed,
        "selected_frame": declared,
        "requires_dual_branch_caution": declared == "both_close" or comp_winner in ("both_branches_required", "unresolved"),
        "branches_diverge": branches_diverge,
    }

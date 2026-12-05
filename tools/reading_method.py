"""Validate the source-first method, period-system eligibility, sensitivity, and synthesis links."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, time, timedelta
from itertools import product
from typing import Any

from tools import chart_query, evidence_types, rule_eval, sensitivity, source_policy, timing_contract
from tools.references import get_chunk

LAYERS = {
    "natal": ("core", "house_vars", "house_systems", "planet_flags", "karakas", "arudhas", "panchanga",
              "special", "charts_extras", "sphutas", "sahams", "avakahada", "chakras"),
    "division": ("vargas", "vargas_all"),
    "condition": ("planet_flags", "strengths", "strength_full", "ashtakavarga", "core"),
    "combination": ("yogas", "yogas_all", "doshas", "raja_yogas", "verdicts"),
    "period": ("dasha", "fine_dasha", "narayana", "rasi_dasha", "running_dashas"),
    "trigger": ("transits", "varga_transits", "transit_search"),
}
VERDICTS = {"favorable", "mixed", "adverse", "insufficient"}
OUTCOME_KINDS = {
    "tendency", "active_period", "event", "background",
    "named_match", "reported_fact", "retrospective", "compatibility",
}
TIMED_OUTCOME_KINDS = {"active_period", "event"}
APPROVED_PERIOD_SYSTEMS = {"vimshottari", "narayana"}
TRADITIONS = {"parashari", "classical-crosscheck", "jaimini", "bhrigu"}
ACTIVE_PERIOD_PRECISIONS = {"year", "quarter", "month", "period"}
EVENT_PRECISIONS = {"year", "quarter", "month", "day", "period"}

PLACEHOLDER_TEXTS = {
    "checked", "ok", "done", "yes", "no", "none", "n/a", "na", "tbd", "todo",
    "verified", "tested", "evaluated", "applicable", "see above", "same", "same as above",
}


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def text(value: Any, label: str, *, reject_placeholder: bool = True) -> str:
    if not isinstance(value, str) or not value.strip() or value.lstrip().startswith("["):
        raise ValueError(f"Complete {label} with specific text.")
    cleaned = value.strip()
    if reject_placeholder and cleaned.casefold().rstrip(".!") in PLACEHOLDER_TEXTS:
        raise ValueError(f"{label} cannot use bare placeholder text {cleaned!r}; state the concrete check.")
    return cleaned


def array(value: Any, label: str, minimum: int = 1) -> list:
    if not isinstance(value, list) or len(value) < minimum:
        raise ValueError(f"{label} needs at least {minimum} entries.")
    return value


def records(value: Any, label: str, minimum: int = 1) -> list[dict]:
    rows = array(value, label, minimum)
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"{label} entries must be JSON objects.")
    return rows


def keyed(rows: Any, label: str, pattern: str) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for row in records(rows, label):
        key = row.get("id")
        if not isinstance(key, str) or not re.fullmatch(pattern, key) or key in result:
            raise ValueError(f"{label} IDs must be unique and match {pattern}.")
        result[key] = row
    return result


def identifiers(value: Any, known: Any, label: str, minimum: int = 1) -> list[str]:
    ids = array(value, label, minimum)
    if any(not isinstance(key, str) or key not in known for key in ids) or len(set(ids)) != len(ids):
        raise ValueError(f"{label} must use distinct IDs already registered for this study.")
    return ids


def method_template(
    checks: list[str],
    *,
    timing: bool = False,
    linked_outcomes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if linked_outcomes:
        outcomes = []
        for row in linked_outcomes:
            item: dict[str, Any] = {
                "id": row["id"],
                "label": row.get("label", ""),
                "kind": row.get("kind", "active_period" if row.get("timed") else "tendency"),
            }
            if row.get("topic"):
                item["domain"] = row["topic"]
            if row.get("linked_to"):
                item["linked_to"] = list(row["linked_to"])
            outcomes.append(item)
        if timing and not any(o["kind"] == "event" for o in outcomes):
            outcomes.append({"id": f"O{len(outcomes) + 1}", "label": "", "kind": "event", "domain": "timing"})
    else:
        outcomes = [{"id": "O1", "label": "", "kind": "tendency"}]
        if timing:
            outcomes.extend([
                {"id": "O2", "label": "", "kind": "active_period"},
                {"id": "O3", "label": "", "kind": "event"},
            ])
    return {
        "schema_version": 2,
        "scope": "",
        "tradition": "parashari",
        "period_systems": ["vimshottari"] if timing else [],
        "frame_comparisons": [],
        "requested_paths": [],
        "outcomes": outcomes,
        "rules": [{"id": "R1", "phase": "foundation", "tradition": "parashari", "refs": [],
                   "anchors": {}, "rule": "",
                   "conditions": "", "exceptions": "", "weight": "", "direct_outcomes": []}],
        "source_comparison": "",
        "transit_checks": [],
        "checks": [{"id": key, "rule_ids": [], "test": "", "counter_test": ""}
                   for key in checks],
    }


def allowed_period_systems_for_method(method: dict[str, Any]) -> set[str]:
    """Determine which approved period systems were explicitly planned and rule-backed."""
    declared = method.get("period_systems")
    systems: set[str] = set()
    if isinstance(declared, list) and declared:
        for item in declared:
            if item in APPROVED_PERIOD_SYSTEMS:
                systems.add(item)
    else:
        systems.add("vimshottari")
    for rule in method.get("rules") or ():
        if isinstance(rule, dict) and rule.get("phase") == "timing":
            ps = rule.get("period_system")
            if ps in APPROVED_PERIOD_SYSTEMS:
                systems.add(ps)
    return systems or {"vimshottari"}


def verify_method(method: dict[str, Any], checks: list[str], opened: dict[str, str]) -> tuple[list[str], list[str]]:
    if not isinstance(method, dict):
        raise ValueError("method.json must be an object.")
    text(method.get("scope"), "method scope")
    text(method.get("source_comparison"), "source comparison and tradition boundaries")
    top_tradition = method.get("tradition", "parashari")
    if top_tradition not in ("parashari", "jaimini", "mixed-classical"):
        raise ValueError("method.tradition must be 'parashari', 'jaimini', or 'mixed-classical'.")

    declared_systems = method.get("period_systems")
    if declared_systems is not None:
        if not isinstance(declared_systems, list) or len(declared_systems) != len(set(declared_systems)):
            raise ValueError("period_systems must be a list of distinct period system names.")
        bad_sys = [s for s in declared_systems if s not in APPROVED_PERIOD_SYSTEMS]
        if bad_sys:
            raise ValueError(
                f"Period system(s) {bad_sys} are not approved for dated claims; "
                f"supported rule-backed systems are {sorted(APPROVED_PERIOD_SYSTEMS)}."
            )

    outcomes = keyed(method.get("outcomes"), "outcomes", r"O[1-9]\d*")
    labels = set()
    for key, outcome in outcomes.items():
        label = text(outcome.get("label"), f"{key}.label")
        if len(label) > 100 or not re.fullmatch(r"[^\n|*<>]+", label) or label.casefold() in labels:
            raise ValueError(f"{key} needs a unique, plain-English verdict label on one line.")
        labels.add(label.casefold())
        if not isinstance(outcome.get("kind"), str) or outcome["kind"] not in OUTCOME_KINDS:
            raise ValueError(f"{key} needs a supported outcome kind.")
        if outcome.get("owner") is not None and outcome["owner"] not in ("native", "partner", "pair"):
            raise ValueError(f"{key}.owner must be 'native', 'partner', or 'pair'.")

    rules = keyed(method.get("rules"), "rules", r"R[1-9]\d*")
    if next(iter(rules.values())).get("phase") != "foundation":
        raise ValueError("Begin with a BPHS I foundation rule.")
    refs: dict[str, dict] = {}
    narayana_rule_backed = False
    for rule_id, rule in rules.items():
        tradition = rule.get("tradition")
        phase = rule.get("phase")
        if not isinstance(tradition, str) or tradition not in TRADITIONS:
            raise ValueError(f"{rule_id} requires a supported Vedic tradition label.")
        if top_tradition == "parashari" and tradition == "jaimini":
            raise ValueError(
                f"{rule_id} uses Jaimini doctrine in a strictly Parashari method; "
                "set method.tradition to 'mixed-classical' or 'jaimini' and keep frames separate."
            )
        if not isinstance(phase, str) or phase not in source_policy.PHASES:
            raise ValueError(f"{rule_id} needs a phase from the ordered source guide.")
        references = array(rule.get("refs"), f"{rule_id} source passages")
        books = {source_policy.book_for(ref) for ref in references}
        identifiers(references, opened, f"{rule_id} source passages")
        if not books <= set(source_policy.PHASES[phase]):
            raise ValueError(f"{rule_id} uses a book outside the {phase} phase. Split methods into separate rules.")
        if phase == "foundation" and tradition != "parashari":
            raise ValueError(f"{rule_id} must use the Parashari foundation.")
        if (tradition == "bhrigu") != (books == {"BHR"}) or ("BHR" in books and phase != "comparison"):
            raise ValueError(f"{rule_id} may use the Bhrigu compilation only as a separately labeled comparison.")
        if tradition == "jaimini" and not books <= {"BPHS1", "BPHS2"}:
            raise ValueError(f"{rule_id} needs an explicitly documented BPHS rule for this Jaimini method.")

        ps = rule.get("period_system")
        if ps is not None:
            if phase != "timing":
                raise ValueError(f"{rule_id}.period_system is only valid on timing rules.")
            if ps not in APPROVED_PERIOD_SYSTEMS:
                raise ValueError(
                    f"{rule_id} selects unapproved period system {ps!r}; "
                    f"approved systems are {sorted(APPROVED_PERIOD_SYSTEMS)}."
                )
            if ps == "narayana":
                if not (books <= {"BPHS1", "BPHS2"}):
                    raise ValueError(f"{rule_id} Narayana timing requires a BPHS sign-dasha source rule.")
                narayana_rule_backed = True

        direct = identifiers(rule.get("direct_outcomes", []), outcomes, f"{rule_id}.direct_outcomes", 0)
        if direct and phase in ("foundation", "comparison"):
            raise ValueError(f"{rule_id} is a baseline or comparison rule and cannot establish a specific outcome.")
        anchors = rule.get("anchors")
        if not isinstance(anchors, dict) or set(anchors) != set(references):
            raise ValueError(f"{rule_id} needs an exact source excerpt in anchors for every cited passage.")
        for ref in references:
            if ref not in refs:
                try:
                    refs[ref] = get_chunk(ref)
                except KeyError as exc:
                    raise ValueError(exc.args[0]) from exc
                if opened[ref] != digest(refs[ref]["chunks"]):
                    raise ValueError(f"{ref} changed since it was opened. Open it again and revise the rule.")
            source_policy.verify_anchor(refs[ref], anchors[ref], phase=phase)
        for field in ("rule", "conditions", "exceptions", "weight"):
            text(rule.get(field), f"{rule_id}.{field}")

    if isinstance(declared_systems, list) and "narayana" in declared_systems and not narayana_rule_backed:
        raise ValueError(
            "method.period_systems includes 'narayana' without a BPHS timing rule declaring "
            "period_system='narayana'."
        )
    if len(refs) < 2:
        raise ValueError("Use at least two distinct opened passages.")
    planned = keyed(method.get("checks"), "method checks", r"C\d{2,}")
    if not set(checks) <= set(planned):
        raise ValueError("The plan must address every check in study.md.")
    for key, row in planned.items():
        identifiers(row.get("rule_ids"), rules, f"{key}.rule_ids")
        text(row.get("test"), f"{key}.test")
        text(row.get("counter_test"), f"{key}.counter_test")
    return sorted(refs), list(planned)


def verify_transit_checks(method: dict[str, Any], timing: bool) -> list[dict[str, str]]:
    """Require a textual timing rule for every optional transit scan."""
    from engine.compute_chart import _ts_parse_condition

    rows = records(method.get("transit_checks", []), "transit_checks", minimum=0)
    if len(rows) > 8 or (rows and not timing):
        raise ValueError("Use at most eight source-backed transit checks, and only for a dated question.")
    rules = {row["id"]: row["phase"] for row in method["rules"]}
    seen = set()
    for row in rows:
        spec = text(row.get("spec"), "transit_checks.spec")
        rule_id = row.get("rule_id")
        if not isinstance(rule_id, str) or rules.get(rule_id) != "timing":
            raise ValueError("Each transit check requires a linked timing rule.")
        key = spec.casefold()
        if key in seen or len(spec) > 160:
            raise ValueError("Transit checks must be distinct and at most 160 characters.")
        seen.add(key)
        for condition in spec.split(","):
            if _ts_parse_condition(condition)["kind"] == "double_transit":
                raise ValueError("Modern double-transit rules are outside the approved reading sources.")
    return [{"spec": row["spec"].strip(), "rule_id": row["rule_id"]} for row in rows]


def calendar_day(value: Any) -> date:
    if not isinstance(value, str):
        raise ValueError("A timing date must use YYYY-MM-DD.")
    day = date.fromisoformat(value)
    if day.isoformat() != value:
        raise ValueError("A timing date must use YYYY-MM-DD.")
    return day


def _parse_local_interval(row: Any) -> tuple[datetime, datetime] | None:
    if not isinstance(row, dict):
        return None
    try:
        start, end = (datetime.fromisoformat(row[key]) for key in ("start", "end"))
    except (KeyError, TypeError, ValueError):
        return None
    if start.tzinfo is not None or end.tzinfo is not None or end <= start:
        return None
    return start, end


def row_covers(row: Any, window: tuple[date, date]) -> bool:
    """Check complete local days against an end-exclusive interval."""
    bounds = _parse_local_interval(row)
    if not bounds:
        return False
    start, end = bounds
    first = datetime.combine(window[0], time.min)
    after_last = datetime.combine(window[1] + timedelta(days=1), time.min)
    return start <= first and end >= after_last


def _normalize_narayana_chain(row: dict[str, Any]) -> list[str] | None:
    """Extract canonical sign sequence (e.g. ['Taurus', 'Sagittarius']) from a Narayana row."""
    raw = row.get("signs")
    if isinstance(raw, list) and raw:
        signs = [str(s).split("(", 1)[0].strip() for s in raw if str(s).strip()]
        return signs or None
    parts = []
    for k in ("maha_sign", "antar_sign", "mahadasha", "antardasha", "sign"):
        v = row.get(k)
        if isinstance(v, str) and v.strip():
            s = v.split("(", 1)[0].strip()
            if s not in parts:
                parts.append(s)
    return parts or None


def dated_support(
    evidence: dict[str, Any],
    path: str,
    window: tuple[date, date],
    resolve,
    *,
    allowed_period_systems: set[str] | None = None,
    rule_period_system: str | None = None,
) -> tuple[str, tuple[str, Any]] | None:
    """Return verified `('period', (system, chain))` or `('trigger', ('transit_search', spec))`."""
    allowed = allowed_period_systems or {"vimshottari"}

    # Period evidence uses the same normalized interval/chain contract as
    # the public query and predicates. A row or its exact leaf can be cited.
    # A broad occurrence is NOT enough for a full-day reading claim.
    period = re.fullmatch(
        r"(fine_dasha\.(?:calendar|pratyantardasha|rows)\[\d+\]|dasha\.vimsottari_timeline\[\d+\]|"
        r"dasha\.running_vimsottari(?:\[\d+\])?|narayana\.(?:running|antardasha_timeline)(?:\[\d+\])?)(?:\..+)?",
        path,
    )
    if period:
        system = "narayana" if period[1].startswith("narayana.") else "vimshottari"
        if system not in allowed or (rule_period_system and rule_period_system != system):
            return None
        if system == "narayana" and rule_period_system != "narayana":
            return None
        if not resolve(evidence, path)[0]:
            return None
        first, facts, complete = chart_query.query_period_facts(
            evidence, system=system, start=window[0].isoformat(), end=window[1].isoformat())
        if not complete:
            return None
        query = timing_contract.span(window[0].isoformat(), window[1].isoformat())
        identity = "sign" if system == "narayana" else "lord"
        for fact in facts:
            if fact["row_path"] != period[1]:
                continue
            chain = fact["signs" if identity == "sign" else "lords"]
            bounds = timing_contract.span(fact["start"], fact["end"], False)
            if not bounds or not query or bounds[0] > query[0] or bounds[1] < query[1]:
                continue
            if not chain or len(chain) != fact["level"] or any(not isinstance(v, str) or not v for v in chain):
                continue
            report = timing_contract.assess(facts, window[0].isoformat(), window[1].isoformat(),
                                            len(chain), chain=chain, identity=identity, quantifier="whole")
            if report["status"] == "met":
                return "period", (system, list(chain))
        return None

    # 3. Transit-search trigger support (with sub-day scan guard for fast Moon windows)
    transit = re.fullmatch(r"(transit_search\.queries\[\d+\])\.(windows\[\d+\])\..+", path)
    if transit:
        _, q = resolve(evidence, transit[1])
        _, row = resolve(evidence, f"{transit[1]}.{transit[2]}")
        spec = q.get("spec") if isinstance(q, dict) else None
        if isinstance(spec, str) and row_covers(row, window):
            # Refuse coarse >=1-day grid if someone cites a fast Moon condition on a tight window.
            step_days = q.get("step_days") if isinstance(q, dict) else None
            if (isinstance(step_days, (int, float)) and step_days >= 0.99
                    and re.search(r"\bmoon\b", spec, re.I)
                    and not re.search(r"\bfrom\s+moon\b", spec, re.I)):
                return None
            return "trigger", ("transit_search", spec)
        return None

    return None


def _case_covers_period(case: dict[str, Any], system: str, chain: list[str], window: tuple[date, date]) -> bool:
    if system == "vimshottari":
        candidates = []
        candidates.extend((case.get("fine_dasha") or {}).get("calendar") or ())
        candidates.extend((case.get("dasha") or {}).get("vimsottari_timeline") or ())
        candidates.extend((case.get("dasha") or {}).get("running_vimsottari") or ())
        matches = []
        for item in candidates:
            if not isinstance(item, dict):
                continue
            lords = item.get("lords") or [x for x in (item.get("mahadasha"), item.get("antardasha")) if x]
            if list(lords) == list(chain):
                matches.append(item)
        return any(row_covers(item, window) for item in matches)

    if system == "narayana":
        nara = case.get("narayana") or {}
        candidates = []
        for key in ("running", "antardasha_timeline", "mahadasha_timeline"):
            candidates.extend(nara.get(key) or ())
        matches = [
            item for item in candidates
            if isinstance(item, dict) and _normalize_narayana_chain(item) == list(chain)
        ]
        return any(row_covers(item, window) for item in matches)

    return False


def verify_timing_sensitivity(
    evidence: dict[str, Any],
    row: dict[str, Any],
    window: tuple[date, date],
    supports: list[tuple[str, Any]],
    resolve,
) -> None:
    key = row["id"]
    sens = evidence.get("birth_sensitivity") or {}
    cases = sens.get("cases") or []
    if len(cases) < 2 or any(case.get("status") != "ok" for case in cases):
        raise ValueError(f"{key} needs complete birth-time sensitivity runs across the uncertainty interval.")

    paths = array(row.get("sensitivity_paths"), f"{key}.sensitivity_paths")
    if any(not isinstance(path, str) for path in paths):
        raise ValueError(f"{key} sensitivity paths must be strings.")

    # Always recheck all categorical supports in core/vargas/planet_flags/house_vars and numeric strength thresholds.
    required = {
        item["path"] for item in row["evidence"]
        if item["role"] == "supports"
        and item["path"].split(".", 1)[0] in {"core", "vargas", "vargas_all"}
        and type(item["value"]) in (str, bool, int)
    }
    if not required <= set(paths):
        raise ValueError(f"{key} must include its categorical natal and divisional supports in sensitivity_paths.")

    for path in paths:
        found, value = resolve(evidence, path)
        if not found or isinstance(value, (dict, list)) or value is None:
            raise ValueError(f"{key} sensitivity paths must name exact scalar chart values.")
        stable, reason = sensitivity.check_value_stability(evidence, path, value, resolve)
        if not stable:
            raise ValueError(f"{key} birth-time sensitivity changes or cannot verify {path}: {reason}.")

    for case in cases:
        off = case.get("offset_minutes", 0)
        off_label = f"{int(off):+d}" if float(off).is_integer() else f"{float(off):+.2f}"
        for kind, target in supports:
            # Backward-compatible unpack if caller passed bare chain/spec
            if kind == "period":
                if isinstance(target, tuple) and len(target) == 2 and target[0] in APPROVED_PERIOD_SYSTEMS:
                    system, chain = target
                else:
                    system, chain = "vimshottari", target
                if not _case_covers_period(case, system, chain, window):
                    raise ValueError(f"{key} window loses period support ({system}) at {off_label} minutes.")
            else:
                spec = target[1] if isinstance(target, tuple) and len(target) == 2 else target
                queries = (case.get("transit_search") or {}).get("queries") or []
                matches = [
                    item for query in queries if query.get("spec") == spec
                    for item in (query.get("windows") or [])
                ]
                if not any(row_covers(item, window) for item in matches):
                    raise ValueError(f"{key} window loses trigger support at {off_label} minutes.")


def _infer_window_precision(start: date, end: date, req_start: date, req_end: date) -> str:
    days = (end - start).days + 1
    if days == 1:
        return "day"
    if days <= 10 and (req_end - req_start).days + 1 > 14:
        return "day"
    if days <= 62:
        return "month"
    if days <= 185:
        return "quarter"
    if days <= 400:
        return "year"
    return "period"


def synthesis_template(checks: list[str], outcomes: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "frame_resolutions": [],
        "coverage": [{"id": key, "status": "", "reason": "", "paths": []} for key in checks],
        "conclusions": [
            {"id": f"F{index}", "outcome_id": outcome["id"], "check_ids": [], "finding": "",
             "verdict": "", "confidence": "", "public_excerpt": "",
             "counter_status": "",
             "timed": outcome.get("kind") in TIMED_OUTCOME_KINDS,
             "permitted_precision": (
                 "month" if outcome.get("kind") == "active_period"
                 else ("month" if outcome.get("kind") == "event" else "none")
             ),
             "window": None, "sensitivity_paths": [],
             "connections": "", "countercheck": "", "weighting": "",
             "evidence": [{"layer": "natal", "rule_id": "R1", "path": "", "value": None,
                           "role": "supports", "factor": "", "application": "",
                           "conditions_checked": "", "exceptions_checked": ""}]}
            for index, outcome in enumerate(outcomes, 1)
        ],
    }


def _effective_factor_key(
    evidence: dict[str, Any],
    path: str,
    declared_factor: str,
    desc: dict[str, Any],
) -> str:
    """Return a deduplicated factor key combining physical/doctrinal canonical ID and declared label.

    Two citations collapse if EITHER they share the same physical `canonical_factor_id`
    (e.g. Mercury's sign and Mercury's house, or D1 inline navamsa and `vargas.D9`)
    OR the author explicitly gave them the same `factor` label.
    """
    return str(desc.get("canonical_factor_id") or path)


def _factors_distinct(pair_a: tuple[str, str], pair_b: tuple[str, str]) -> bool:
    """Two `(canonical_id, declared_label)` pairs are distinct iff BOTH components differ."""
    return pair_a[0] != pair_b[0] and pair_a[1] != pair_b[1]


def verify_synthesis(
    synthesis: dict[str, Any],
    method: dict[str, Any],
    checks: list[str],
    evidence: dict[str, Any],
    resolve,
) -> list[str]:
    if not isinstance(synthesis, dict):
        raise ValueError("synthesis.json must be an object.")
    coverage = keyed(synthesis.get("coverage"), "coverage", r"C\d{2,}")
    if set(coverage) != set(checks):
        raise ValueError("Record the result of every planned check in synthesis.json.")
    for key, row in coverage.items():
        status = row.get("status")
        if status not in ("checked", "not_applicable", "unavailable"):
            raise ValueError(f"{key} needs checked, not_applicable, or unavailable.")
        text(row.get("reason"), f"{key}.reason")
        available = False
        for path in array(row.get("paths"), f"{key}.paths", int(status == "checked")):
            if not isinstance(path, str):
                raise ValueError(f"{key} needs exact evidence paths.")
            found, value = resolve(evidence, path)
            if not found:
                raise ValueError(f"{key} evidence path does not resolve: {path!r}.")
            is_err = (
                (isinstance(value, dict) and "__error__" in value)
                or evidence_types.looks_like_error_string(value)
            )
            available |= value is not None and not is_err
        if status == "checked" and not available:
            raise ValueError(f"{key} requires at least one available non-error evidence value.")

    sens = evidence.get("birth_sensitivity") or {}
    asc_established = sens.get("ascendant_established", True) is not False

    if coverage["C01"]["status"] != "checked" or not any(
        row["status"] == "checked" for key, row in coverage.items() if key not in {"C01", "C02"}
    ):
        raise ValueError("Check the whole chart and at least one topic-specific factor.")
    anchors = {path.split(".")[1].split("[")[0] for path in coverage["C01"]["paths"]
               if path.startswith("core.")}
    if asc_established and len(anchors & {"lagna", "planets", "houses"}) < 2:
        raise ValueError("C01 needs whole-chart evidence from at least two of Ascendant, planets, and houses.")
    if not asc_established and "planets" not in anchors:
        raise ValueError("C01 for an unknown-time chart must inspect invariant core.planets placements.")
    if coverage["C02"]["status"] == "not_applicable":
        raise ValueError("Assess relevant exceptions and birth-time sensitivity, or explain what is unavailable.")

    checked = {key for key, row in coverage.items() if row["status"] == "checked"}
    planned = {row["id"]: row["rule_ids"] for row in method["checks"]}
    rules_by_id = {row["id"]: row for row in method["rules"]}
    rule_phases = {rid: r["phase"] for rid, r in rules_by_id.items()}
    allowed_systems = allowed_period_systems_for_method(method)
    scans = {row["spec"].strip(): row["rule_id"] for row in method.get("transit_checks", [])}
    conclusions = keyed(synthesis.get("conclusions"), "conclusions", r"F[1-9]\d*")
    outcomes = {row["id"]: row for row in method["outcomes"]}
    identifiers([row.get("outcome_id") for row in conclusions.values()], outcomes, "Finding outcomes")
    if {row["outcome_id"] for row in conclusions.values()} != set(outcomes):
        raise ValueError("Give a separate verdict for every planned outcome.")
    direct_outcomes = {row["id"]: row.get("direct_outcomes", []) for row in method["rules"]}

    # Evaluate structured frame comparisons (e.g. Lagna vs Moon per PHALA:L000552)
    frame_checks = _verify_frame_comparisons(method, synthesis, evidence, resolve)
    interp_reviews = _index_interpretive_reviews(synthesis)
    rule_eval_cache: dict[str, dict[str, Any]] = {}

    excerpts = set()
    for key, row in conclusions.items():
        excerpt = " ".join(text(row.get("public_excerpt"), f"{key}.public_excerpt").split()).casefold()
        if not 12 <= len(excerpt) <= 600 or excerpt in excerpts:
            raise ValueError(f"{key} needs a distinct, substantive excerpt from the public reading.")
        excerpts.add(excerpt)
        outcome = outcomes[row["outcome_id"]]
        kind = outcome["kind"]
        req_spec = rule_eval.required_outcome_specificity(outcome)
        verdict, counter_status = row.get("verdict"), row.get("counter_status")
        if not isinstance(verdict, str) or verdict not in VERDICTS or counter_status not in ("present", "absent", "mitigated", "unresolved"):
            raise ValueError(f"{key} needs a verdict and an explicit counter-evidence status (present|absent|mitigated|unresolved).")
        if (kind in {"named_match", "reported_fact"} or req_spec >= rule_eval.SPECIFICITY_RANK["named_identity"]) and verdict != "insufficient":
            raise ValueError(f"{key} cannot establish a named spouse or a real-world identity/fact from chart evidence.")
        if kind == "event" and verdict != "insufficient" and not row.get("timed"):
            raise ValueError(f"{key} needs a validated time window for a concrete event verdict.")
        if kind == "active_period" and verdict != "insufficient" and not row.get("timed"):
            raise ValueError(f"{key} needs a validated period window for an active_period verdict.")

        for field in ("finding", "connections", "countercheck", "weighting"):
            text(row.get(field), f"{key}.{field}")
        linked = identifiers(row.get("check_ids"), sorted(checked), f"{key}.check_ids")
        if not any(check not in {"C01", "C02"} for check in linked):
            raise ValueError(f"{key} needs a checked topic-specific test.")
        rules = {rule for check in linked for rule in planned[check]}
        confidence = row.get("confidence")
        timed = row.get("timed")
        if confidence not in ("strong", "moderate", "qualified", "insufficient") or not isinstance(timed, bool):
            raise ValueError(f"{key} needs a confidence label and a true/false timed field.")
        if (confidence == "insufficient") != (verdict == "insufficient"):
            raise ValueError(f"{key} must distinguish insufficient evidence from an adverse verdict.")

        window: tuple[date, date] | None = None
        requested = (evidence.get("__query__") or {}).get("timing_window")
        if timed and kind not in TIMED_OUTCOME_KINDS:
            raise ValueError(f"{key} only active_period and concrete event outcomes may carry predictive windows.")
        if timed:
            if confidence == "insufficient":
                raise ValueError(f"{key} cannot give a timing claim with insufficient evidence.")
            finding_window = row.get("window")
            if not requested or not isinstance(finding_window, dict):
                raise ValueError(f"{key} needs a dated window within the prepared timing question.")
            req_start, req_end = calendar_day(requested["start"]), calendar_day(requested["end"])
            window = calendar_day(finding_window.get("start")), calendar_day(finding_window.get("end"))
            if not req_start <= window[0] <= window[1] <= req_end:
                raise ValueError(f"{key} timing window is outside the prepared question.")
            inferred_prec = _infer_window_precision(window[0], window[1], req_start, req_end)
            declared_prec = row.get("permitted_precision") or inferred_prec
            if kind == "active_period":
                if declared_prec not in ACTIVE_PERIOD_PRECISIONS or (
                    inferred_prec == "day" and (req_end - req_start).days + 1 > 7
                ):
                    raise ValueError(
                        f"{key} is an active_period outcome and may only report month/quarter/year/period "
                        "precision; narrow event windows require an 'event' outcome with independent trigger support."
                    )
            elif declared_prec not in EVENT_PRECISIONS:
                raise ValueError(f"{key} has invalid permitted_precision {declared_prec!r}.")
        elif row.get("window") is not None:
            raise ValueError(f"{key} gives a date window but is not marked timed.")

        paths: set[str] = set()
        supports: dict[str, list[tuple[str, str]]] = {}
        dated: list[tuple[str, tuple[str, Any]]] = []
        counters = False
        qualifiers = False
        direct = False
        sensitive_qualifier_or_counter = False
        supporting_rule_ids: list[str] = []
        active_cancellations: list[str] = []
        active_mitigations: list[str] = []
        unknown_rule_exceptions: list[str] = []
        has_computed_support = False
        has_interpretive_support = False

        for item in records(row.get("evidence"), f"{key}.evidence", minimum=int(confidence != "insufficient")):
            layer, path, rule_id = item.get("layer"), item.get("path"), item.get("rule_id")
            if not isinstance(layer, str) or layer not in LAYERS or not isinstance(path, str):
                raise ValueError(f"{key} has an invalid evidence layer or path.")
            # Allow partner_chart.<section>... in two-chart compatibility studies
            effective_path = path.split("partner_chart.", 1)[1] if path.startswith("partner_chart.") else path
            top_sec = effective_path.split(".", 1)[0]
            if top_sec not in LAYERS[layer] or path in paths:
                raise ValueError(f"{key} reuses a path or assigns it to the wrong layer: {path}.")
            if not isinstance(rule_id, str) or rule_id not in rules:
                raise ValueError(f"{key} uses an unplanned rule: {rule_id!r}.")
            paths.add(path)
            found, value = resolve(evidence, path)
            if not found or isinstance(value, (dict, list)) or "value" not in item or digest(value) != digest(item["value"]):
                raise ValueError(f"{key} must give the exact computed scalar value at {path}.")
            for field in ("application", "conditions_checked", "exceptions_checked"):
                text(item.get(field), f"{key}.{field} at {path}")
            factor = text(item.get("factor"), f"{key}.factor at {path}").casefold()
            role = item.get("role")
            if role not in ("supports", "qualifies", "counters", "unavailable"):
                raise ValueError(f"{key} needs an evidence role at {path}.")
            if (value is None) != (role == "unavailable"):
                raise ValueError(f"{key} must treat null data as unavailable at {path}.")

            # Typed evidence inspection (blocks error scalars, notes, audit-only, unapproved sections, false-flag misuse)
            target_doc = evidence.get("partner_chart", {}) if path.startswith("partner_chart.") else evidence
            desc = evidence_types.describe_evidence_fact(target_doc, effective_path)
            if path.startswith("partner_chart.") and desc.get("canonical_factor_id"):
                desc = {**desc, "canonical_factor_id": f"partner:{desc['canonical_factor_id']}"}
            if role in ("supports", "counters") and not desc.get("eligible_for_support", False):
                raise ValueError(
                    f"{key} cannot use {path} as {role}: {desc.get('rejection_reason')}"
                )
            # Flag polarity check: a False boolean or 'absent' status cannot prove presence of that condition
            if role == "supports" and desc.get("polarity") == "negative":
                if not item.get("negated_condition_support"):
                    app_low = item["application"].lower()
                    # Refuse when application claims the flag IS present/active/combust/retrograde while value is False!
                    if not any(w in app_low for w in ("not ", "non-", "free of", "uncombust", "direct", "absent", "no ")):
                        raise ValueError(
                            f"{key} cites negative/false flag {path}={value!r} as positive support without "
                            "an explicit absence/non-affliction rule application."
                        )

            counters |= role == "counters"
            qualifiers |= role == "qualifies"
            eval_mode = item.get("eval_mode") or "computed"
            if eval_mode not in ("computed", "interpretive"):
                raise ValueError(f"{key} invalid eval_mode {eval_mode!r} at {path}; use 'computed' or 'interpretive'.")
            if role in ("qualifies", "counters") and value is not None and sens.get("cases"):
                stable, _ = sensitivity.check_value_stability(evidence, path, value, resolve)
                if not stable:
                    sensitive_qualifier_or_counter = True
            # Evaluate exception/mitigation predicates on qualifier/counter rules too (e.g. Neecha Bhanga)
            if rule_id not in rule_eval_cache:
                rule_eval_cache[rule_id] = rule_eval.evaluate_rule_application(rules_by_id[rule_id], evidence, resolve)
            r_app = rule_eval_cache[rule_id]
            for mit in r_app["mitigates_adverse"]:
                if mit["label"] not in active_mitigations:
                    active_mitigations.append(mit["label"])

            if role == "supports":
                rule_obj = rules_by_id[rule_id]
                supporting_rule_ids.append(rule_id)
                direct |= row["outcome_id"] in direct_outcomes[rule_id]
                phase = rule_phases[rule_id]
                if phase == "comparison":
                    raise ValueError(f"{key} comparison evidence can qualify or counter a finding at {path}.")
                if layer in ("period", "trigger") and phase != "timing":
                    raise ValueError(f"{key} needs a rule for the matching timing method at {path}.")
                # Verify structured prerequisites, interpretive judgments, and active cancellations
                _verify_rule_application_for_support(
                    key, rule_obj, r_app, eval_mode, interp_reviews,
                    active_cancellations, unknown_rule_exceptions,
                )
                if eval_mode == "interpretive" or r_app["overall"] == "interpretive_only":
                    has_interpretive_support = True
                else:
                    has_computed_support = True
                # Automatic Gochara + Vedha check when citing Phaladeepika Ch. 26 (PHALA:L001630) on a transit row
                if "PHALA:L001630" in (rule_obj.get("refs") or ()) and effective_path.startswith("transits.transits[") and verdict == "favorable":
                    m_tr = re.match(r"^(transits\.transits\[\d+\])", effective_path)
                    if m_tr:
                        ok_tr, trow = resolve(target_doc, m_tr.group(1))
                        if ok_tr and isinstance(trow, dict) and trow.get("planet"):
                            gq = chart_query.query_chart(target_doc, factor=f"transit:{trow['planet']}", frame="MOON")
                            ginfo = (gq.get("value") or {}).get("gochara") or {}
                            if ginfo.get("vedha_obstructed"):
                                raise ValueError(
                                    f"{key} claims favorable Gochara support for {trow['planet']}, but Vedha obstruction "
                                    f"from {ginfo.get('vedha_obstructing_planets')} is active (PHALA:L001630); downgrade verdict."
                                )
                            if ginfo.get("classical_favorable_house") is False:
                                raise ValueError(
                                    f"{key} claims favorable Gochara support for {trow['planet']} in non-favorable Moon house "
                                    f"H{(gq.get('value') or {}).get('house_from_natal_moon')} (PHALA:L001630)."
                                )
                if effective_path.startswith("transit_search."):
                    match = re.match(r"^(transit_search\.queries\[\d+\])\.windows\[\d+\]\.", effective_path)
                    spec_found, spec = resolve(target_doc, match[1] + ".spec") if match else (False, None)
                    if not spec_found or scans.get(spec) != rule_id:
                        raise ValueError(f"{key} needs a searched transit window tied to its planned rule at {path}.")
                if timed and window is not None and layer in ("period", "trigger"):
                    # Explicit rejection for unapproved period systems
                    if layer == "period" and effective_path.startswith(("rasi_dasha.", "running_dashas.")):
                        raise ValueError(
                            f"{key} cites unvalidated period system at {path}; "
                            f"approved timed period systems are {sorted(allowed_systems)}."
                        )
                    if layer == "period" and effective_path.startswith("narayana."):
                        if "narayana" not in allowed_systems or rule_obj.get("period_system") != "narayana":
                            raise ValueError(
                                f"{key} cites Narayana period {path} without an approved BPHS timing rule "
                                "setting period_system='narayana'."
                            )
                    match = dated_support(
                        target_doc, effective_path, window, resolve,
                        allowed_period_systems=allowed_systems,
                        rule_period_system=rule_obj.get("period_system"),
                    )
                    if not match or match[0] != layer:
                        raise ValueError(f"{key} lacks full-day, dated support at {path}.")
                    dated.append(match)
                canon_id = _effective_factor_key(target_doc, effective_path, factor, desc)
                supports.setdefault(layer, []).append((canon_id, factor))

        if counter_status == "present" and not counters:
            raise ValueError(f"{key} sets counter_status='present' without citing role='counters' evidence.")
        if counters and counter_status not in ("present", "mitigated"):
            raise ValueError(f"{key} cites counter-evidence so counter_status must be 'present' or 'mitigated'.")
        if counter_status == "mitigated" and not (qualifiers or active_mitigations):
            raise ValueError(f"{key} sets counter_status='mitigated' without citing qualifying/cancellation evidence.")
        if verdict == "favorable" and counter_status == "present":
            raise ValueError(
                f"{key} cannot claim an unmitigated 'favorable' verdict while counter_status='present'; "
                "downgrade verdict to 'mixed' or prove a classical cancellation (counter_status='mitigated')."
            )
        if verdict == "mixed" and not (counters or counter_status == "mitigated" or active_cancellations):
            raise ValueError(f"{key} a mixed verdict needs explicit opposing evidence.")

        # Validate optional structured counter_evaluation record when supplied
        c_eval = row.get("counter_evaluation")
        if isinstance(c_eval, dict):
            text(c_eval.get("factor"), f"{key}.counter_evaluation.factor")
            c_res = c_eval.get("result")
            if c_res not in ("absent", "present", "mitigated", "unresolved"):
                raise ValueError(f"{key}.counter_evaluation.result must be absent|present|mitigated|unresolved.")
            if c_res != counter_status:
                raise ValueError(f"{key}.counter_evaluation.result ({c_res!r}) must match counter_status ({counter_status!r}).")
            text(c_eval.get("impact"), f"{key}.counter_evaluation.impact")
            for cp in c_eval.get("paths") or ():
                ok_cp, _ = resolve(evidence, cp)
                if not ok_cp:
                    raise ValueError(f"{key}.counter_evaluation path does not resolve: {cp!r}.")

        # Propagate activated rule cancellations & mitigations into verdict & confidence
        if active_cancellations:
            if verdict == "favorable":
                raise ValueError(
                    f"{key} cannot keep verdict='favorable' because a controlling cancellation/exception is active: "
                    f"{'; '.join(active_cancellations)}. Downgrade verdict to 'mixed', 'adverse', or 'insufficient'."
                )
            if confidence == "strong":
                raise ValueError(
                    f"{key} cannot claim 'strong' confidence with active cancellation: {'; '.join(active_cancellations)}."
                )
        if active_mitigations and verdict == "adverse" and confidence == "strong":
            raise ValueError(
                f"{key} cannot claim unmitigated 'strong' adverse verdict when a classical cancellation/mitigation "
                f"is active ({'; '.join(active_mitigations)}); moderate to 'mixed' or lower confidence."
            )
        if active_mitigations and verdict == "favorable":
            # A cancellation of difficulty (e.g. Neecha Bhanga) moderates severity; it cannot be the SOLE basis for a favorable claim!
            non_qual_supports = [rid for rid in supporting_rule_ids if rule_phases.get(rid) in ("application", "timing")]
            if not non_qual_supports:
                raise ValueError(
                    f"{key} cannot establish a 'favorable' outcome solely from a cancellation/mitigation rule; "
                    "cancellation reduces difficulty without proving a positive event."
                )

        if confidence == "strong" and (
            counter_status in ("unresolved", "present", "mitigated")
            or sensitive_qualifier_or_counter
            or unknown_rule_exceptions
            or (has_interpretive_support and not has_computed_support)
        ):
            raise ValueError(
                f"{key} cannot claim 'strong' confidence when counter-evidence is present/mitigated/unresolved, "
                "a rule exception is unknown, support is purely interpretive, or a cited qualifier shifts with birth time."
            )

        # Enforce dual-frame resolution for dual-frame rules (e.g. PHALA:L000552 stronger of Lagna or Moon)
        for rid in set(supporting_rule_ids):
            robj = rules_by_id[rid]
            decl_frame = str(robj.get("frame") or "").lower()
            cites_dual = bool(set(robj.get("refs") or ()) & rule_eval.DUAL_FRAME_REFS)
            needs_fc = (
                decl_frame in ("stronger_of_lagna_or_moon", "auto_lagna_moon", "lagna_or_moon")
                or (cites_dual and (req_spec >= rule_eval.SPECIFICITY_RANK["specific"] or bool(method.get("frame_comparisons"))))
            )
            if needs_fc:
                fc = frame_checks.get(rid) or frame_checks.get("__any__")
                if not fc:
                    raise ValueError(
                        f"{key} cites dual-frame rule {rid} ({', '.join(robj.get('refs', ()))}) requiring "
                        "an explicit Lagna-vs-Moon comparison in method.frame_comparisons and synthesis.frame_resolutions."
                    )
                if fc["requires_dual_branch_caution"] and fc["branches_diverge"] and confidence == "strong":
                    if row.get("survives_both_branches") is not True:
                        raise ValueError(
                            f"{key} cannot claim 'strong' confidence under {rid} when Lagna and Moon strength branches "
                            "remain close/split and yield diverging 10th-house indicators; lower confidence or prove survives_both_branches."
                        )
        if confidence == "strong":
            # Restrict strong classical claims to edition-verified / clean attributed rule passages.
            cited_refs = [
                ref
                for item in row.get("evidence") or ()
                if item.get("role") == "supports"
                for ref in (rules_by_id.get(item.get("rule_id"), {}).get("refs") or ())
            ]
            if cited_refs:
                verified_any = False
                for ref in cited_refs:
                    try:
                        src = get_chunk(ref)
                    except Exception:
                        continue
                    if not source_policy.passage_supports_strong_claim(src):
                        raise ValueError(
                            f"{key} cannot claim 'strong' confidence using non-rule/summary/example passage {ref}; "
                            "downgrade confidence or anchor on an edition-verified classical rule."
                        )
                    if src.get("verification_status") == "verified_edition":
                        verified_any = True
                if not verified_any:
                    raise ValueError(
                        f"{key} requires at least one edition-verified rule passage (instructions/verified_rules.json) "
                        "to claim 'strong' confidence; use 'moderate' or 'qualified' for unverified passages."
                    )
        if confidence == "insufficient":
            if timed:
                raise ValueError(f"{key} cannot give a timing claim with insufficient evidence.")
            continue

        if "natal" not in supports:
            raise ValueError(f"{key} needs natal support. Leave unsupported outcomes out of conclusions.")

        # Enforce rule specificity ceiling AND outcome-specific direct rule for narrow untimed & timed findings
        if supporting_rule_ids:
            max_rule_spec = max(rule_eval.rule_max_specificity(rules_by_id[rid]) for rid in supporting_rule_ids)
            if max_rule_spec < req_spec:
                raise ValueError(
                    f"{key} outcome {row['outcome_id']!r} requires specificity rank {req_spec}, "
                    f"but supporting rules only reach rank {max_rule_spec} (a broad house significator cannot establish "
                    "a specific profession, narrow trait, or event date)."
                )
        if req_spec >= rule_eval.SPECIFICITY_RANK["specific"] and not direct:
            raise ValueError(
                f"{key} evaluates a narrow/specific outcome ({row['outcome_id']!r}) and requires at least one "
                "outcome-specific applicable rule listing it in direct_outcomes."
            )
        if kind in {"tendency", "active_period", "event", "compatibility"} and any(
            direct_outcomes.values()
        ):
            targeted_outcomes = {oid for oids in direct_outcomes.values() for oid in oids}
            if row["outcome_id"] in targeted_outcomes and not direct:
                raise ValueError(f"{key} lacks supporting evidence from a rule directly establishing {row['outcome_id']}.")
        if kind in {"tendency", "compatibility"} and all(
            rule_phases[item["rule_id"]] in ("foundation", "qualification")
            for item in row["evidence"] if item.get("role") == "supports"
        ):
            raise ValueError(f"{key} cannot rest solely on generic foundation or qualification rules; cite a direct application rule.")

        # Require physically distinct canonical factors across layers for moderate/strong confidence.
        # Repeated cross-book rules from the same doctrine_family or duplicate encodings of one planet count ONCE.
        all_distinct_canon: list[tuple[str, str]] = []
        for l_pairs in supports.values():
            for pair in l_pairs:
                if all(_factors_distinct(pair, prev) for prev in all_distinct_canon):
                    all_distinct_canon.append(pair)
        if confidence in {"moderate", "strong"} and (
            len(all_distinct_canon) < 2
            or not any(
                _factors_distinct(natal_pair, other_pair)
                for natal_pair in supports["natal"]
                for layer, pairs in supports.items() if layer != "natal"
                for other_pair in pairs
            )
        ):
            raise ValueError(
                f"{key} requires at least two physically distinct supporting factors across layers "
                "(repeated passages, synonyms, or alternate encodings of one placement count once); use 'qualified' confidence."
            )

        # Birth-time interval sensitivity check across ALL sample cases + unknown-time + threshold crossings
        if sens.get("cases"):
            for item in row["evidence"]:
                path = item["path"]
                if item["role"] == "supports" and not path.startswith("partner_chart."):
                    top = path.split(".", 1)[0]
                    if top in {"core", "vargas", "vargas_all", "planet_flags", "house_vars", "strengths", "arudhas"}:
                        stable, reason = sensitivity.check_value_stability(evidence, path, item["value"], resolve)
                        if not stable:
                            raise ValueError(
                                f"{key} supporting chart value changes or is unavailable at {path} ({reason}). "
                                "Use it as a qualifier or withhold the Lagna-dependent claim."
                            )

        if timed and window is not None:
            if kind == "event":
                req_layers = ("natal", "period", "trigger")
                has_period_dated = any(k == "period" for k, _ in dated)
                has_trigger_dated = any(k == "trigger" for k, _ in dated)
                distinct_triple = any(
                    _factors_distinct(a, b) and _factors_distinct(a, c) and _factors_distinct(b, c)
                    for a, b, c in product(*(supports.get(layer, ()) for layer in req_layers))
                )
                if not direct or not has_period_dated or not has_trigger_dated or not distinct_triple:
                    raise ValueError(
                        f"{key} needs an outcome-specific rule and distinct natal, period and trigger support."
                    )
                verify_timing_sensitivity(evidence, row, window, dated, resolve)
            elif kind == "active_period":
                has_period_dated = any(k == "period" for k, _ in dated)
                distinct_pair = any(
                    _factors_distinct(a, b)
                    for a, b in product(supports.get("natal", ()), supports.get("period", ()))
                )
                if not direct or not has_period_dated or not distinct_pair:
                    raise ValueError(
                        f"{key} active_period needs an outcome-specific timing rule and distinct natal and period support."
                    )
                period_only = [d for d in dated if d[0] == "period"]
                verify_timing_sensitivity(evidence, row, window, period_only, resolve)

    return list(conclusions)


def _index_interpretive_reviews(synthesis: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Index explicit practitioner interpretive judgments, enforcing strict separation from computed predicates."""
    out: dict[str, dict[str, Any]] = {}
    for row in synthesis.get("interpretive_reviews") or ():
        if not isinstance(row, dict):
            raise ValueError("interpretive_reviews entries must be JSON objects.")
        cid = text(row.get("id"), "interpretive_reviews.id")
        if row.get("kind", "interpretive") != "interpretive":
            raise ValueError(
                f"interpretive_reviews.{cid} must keep kind='interpretive'; never label an interpretive judgment as computed."
            )
        j = row.get("judgment")
        if j not in ("supports", "qualifies", "counters", "inconclusive"):
            raise ValueError(f"interpretive_reviews.{cid}.judgment must be supports|qualifies|counters|inconclusive.")
        basis = text(row.get("reasoning"), f"interpretive_reviews.{cid}.reasoning")
        if len(basis) < 16:
            raise ValueError(f"interpretive_reviews.{cid}.reasoning must explain the practitioner judgment concretely.")
        out[cid] = row
    return out


def _verify_frame_comparisons(
    method: dict[str, Any],
    synthesis: dict[str, Any],
    evidence: dict[str, Any],
    resolve,
) -> dict[str, dict[str, Any]]:
    """Verify Lagna-vs-Moon (and competing-frame) comparisons against actual chart metrics."""
    comparisons = method.get("frame_comparisons") or []
    if not comparisons:
        return {}
    resolutions = {
        r.get("id"): r for r in (synthesis.get("frame_resolutions") or [])
        if isinstance(r, dict) and r.get("id")
    }
    by_target: dict[str, dict[str, Any]] = {}
    for comp in comparisons:
        if not isinstance(comp, dict):
            raise ValueError("frame_comparisons entries must be objects.")
        cid = text(comp.get("id"), "frame_comparisons.id")
        text(comp.get("method", "Parashari rasi & lord strength comparison"), f"frame_comparisons.{cid}.method")
        if cid not in resolutions:
            raise ValueError(f"Synthesis must resolve planned reference-frame comparison {cid!r} (e.g. Lagna vs Moon).")
        res = resolutions[cid]
        winner = res.get("selected_frame")
        if winner not in ("lagna", "moon", "both_close"):
            raise ValueError(f"Frame resolution {cid!r} must set selected_frame to 'lagna', 'moon', or 'both_close'.")
        ev_paths = array(res.get("paths"), f"frame_resolutions.{cid}.paths", minimum=2)
        for p in ev_paths:
            ok, val = resolve(evidence, p)
            if not ok or val is None:
                raise ValueError(f"Frame resolution {cid!r} cites missing/unavailable path {p!r}.")
        text(res.get("basis"), f"frame_resolutions.{cid}.basis")
        if winner == "both_close":
            text(res.get("secondary_branch_summary"), f"frame_resolutions.{cid}.secondary_branch_summary")
        checked = rule_eval.verify_frame_resolution_against_chart(comp, res, evidence)
        by_target[cid] = checked
        by_target["__any__"] = checked
        for rid in comp.get("rule_ids") or ([comp["rule_id"]] if comp.get("rule_id") else ()):
            by_target[str(rid)] = checked
    return by_target


def _verify_rule_application_for_support(
    key: str,
    rule_obj: dict[str, Any],
    r_app: dict[str, Any],
    eval_mode: str,
    interp_reviews: dict[str, dict[str, Any]],
    active_cancellations: list[str],
    unknown_rule_exceptions: list[str],
) -> None:
    """Enforce deterministic prerequisites, interpretive review tracking, and exception propagation."""
    rid = rule_obj["id"]
    if r_app["failed"]:
        raise ValueError(
            f"{key} cites {rid} as support, but a required computed prerequisite FAILED on this chart: "
            f"{r_app['failed'][0]['detail']}"
        )
    if r_app["unknown"]:
        raise ValueError(
            f"{key} cites {rid} as support, but a required computed prerequisite is UNKNOWN/unavailable: "
            f"{r_app['unknown'][0]['detail']} Move to role='qualifies'/'unavailable' or downgrade verdict."
        )
    # Enforce explicit separation between computed predicates and interpretive reviews
    for ic in r_app["interpretive"]:
        ic_id = ic["id"]
        if ic_id not in interp_reviews:
            raise ValueError(
                f"{key} cites {rid} which contains interpretive condition {ic_id!r}; record a reasoned entry "
                f"in synthesis.interpretive_reviews (kind='interpretive')."
            )
        if interp_reviews[ic_id]["judgment"] in ("counters", "inconclusive"):
            raise ValueError(
                f"{key} cites {rid} as positive support while interpretive condition {ic_id!r} was judged "
                f"{interp_reviews[ic_id]['judgment']!r}."
            )
    if r_app["overall"] == "interpretive_only" and eval_mode == "computed" and r_app["interpretive"]:
        raise ValueError(
            f"{key} marks evidence under {rid} as eval_mode='computed', but {rid} has only interpretive conditions; "
            "set eval_mode='interpretive' to preserve the computed vs interpretive boundary."
        )
    for canc in r_app["cancels_positive"]:
        if canc["label"] not in active_cancellations:
            active_cancellations.append(canc["label"])
    for uex in r_app["unknown_exceptions"]:
        if uex["label"] not in unknown_rule_exceptions:
            unknown_rule_exceptions.append(uex["label"])


def material_sensitivity_report(
    evidence: dict[str, Any],
    synthesis: dict[str, Any],
    resolve,
) -> dict[str, dict[str, Any]]:
    """Return per-finding material birth-time sensitivity so only impactful shifts are disclosed."""
    out: dict[str, dict[str, Any]] = {}
    for row in synthesis.get("conclusions") or ():
        if isinstance(row, dict) and row.get("id"):
            out[row["id"]] = sensitivity.compute_material_sensitivity(evidence, row, resolve)
    return out


def evidence_weight_summary(
    conclusion: dict[str, Any],
    method: dict[str, Any],
    evidence: dict[str, Any],
) -> dict[str, Any]:
    """Summarize deduplicated physical factors, doctrine families, and maximum justified confidence."""
    rules_by_id = {r["id"]: r for r in method.get("rules") or ()}
    distinct_pairs: list[tuple[str, str]] = []
    layers_seen: set[str] = set()
    doctrine_families: set[str] = set()
    computed_items = 0
    interpretive_items = 0
    verified_edition = False
    for item in conclusion.get("evidence") or ():
        if item.get("role") != "supports":
            continue
        path = str(item.get("path") or "")
        eff = path.split("partner_chart.", 1)[1] if path.startswith("partner_chart.") else path
        target = evidence.get("partner_chart", {}) if path.startswith("partner_chart.") else evidence
        desc = evidence_types.describe_evidence_fact(target, eff)
        if not desc.get("eligible_for_support", False):
            continue
        cid = str(desc.get("canonical_factor_id") or eff)
        if path.startswith("partner_chart."):
            cid = f"partner:{cid}"
        fac = str(item.get("factor") or "").strip().casefold()
        pair = (cid, fac)
        if all(_factors_distinct(pair, prev) for prev in distinct_pairs):
            distinct_pairs.append(pair)
        if item.get("layer"):
            layers_seen.add(str(item["layer"]))
        robj = rules_by_id.get(item.get("rule_id"), {})
        if robj:
            doctrine_families.add(rule_eval.doctrine_family_for_rule(robj))
            for ref in robj.get("refs") or ():
                try:
                    if get_chunk(ref).get("verification_status") == "verified_edition":
                        verified_edition = True
                except Exception:
                    pass
        if item.get("eval_mode") == "interpretive":
            interpretive_items += 1
        else:
            computed_items += 1

    c_status = conclusion.get("counter_status")
    cross_layer = "natal" in layers_seen and len(layers_seen) >= 2 and len(distinct_pairs) >= 2
    if not distinct_pairs:
        max_conf = "insufficient"
    elif not cross_layer:
        max_conf = "qualified"
    elif c_status in ("present", "mitigated", "unresolved") or not verified_edition or computed_items == 0:
        max_conf = "moderate"
    else:
        max_conf = "strong"
    return {
        "distinct_physical_factors": len(distinct_pairs),
        "canonical_factor_ids": [p[0] for p in distinct_pairs],
        "distinct_layers": sorted(layers_seen),
        "distinct_doctrine_families": len(doctrine_families),
        "doctrine_families": sorted(doctrine_families),
        "computed_support_count": computed_items,
        "interpretive_support_count": interpretive_items,
        "has_verified_edition_rule": verified_edition,
        "recommended_max_confidence": max_conf,
    }


def public_excerpts(synthesis: dict[str, Any]) -> dict[str, str]:
    """Identify each finding's answer without dictating how the reading is written."""
    return {row["id"]: row["public_excerpt"] for row in synthesis["conclusions"]}

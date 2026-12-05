"""Machine-readable inventory of registered computations and actual snapshot state.

The catalog describes wrapper routes, not proof of numerical correctness.
Presence, availability and provenance are deliberately separate axes.
"""
from tools.snapshot_browser import escape, canonical_bytes

FLAG_ROUTES = {
    "transits": ["--transit"],
    "fine_dasha": ["--fine-dasha"],
    "transit_search": ["--transit-search", "--transit-search-from", "--transit-search-to"],
    "match": ["--match-date", "--match-time", "second person's coordinates and gender"],
    "varga_transits": ["--transit"],
    "prashna": ["--prashna"],
    "experiments": ["--experiments"],
    "asta_udaya": ["--asta-udaya"],
}
EXTRA_OUTPUTS = {
    "transits": "Dated planetary positions and Gochara.",
    "fine_dasha": "Fine Vimshottari calendar for an explicit date window.",
    "transit_search": "Sampled transit predicate windows for explicit specifications.",
    "match": "Pairwise compatibility (requires a second chart).",
    "verdicts": "Derived combination verdict ledger from available sections.",
}
DATED = frozenset({
    "dasha", "narayana", "rasi_dasha", "running_dashas", "tajaka", "tajaka_deep",
    "varga_transits", "remedies", "transits", "fine_dasha", "transit_search",
    "asta_udaya", "prashna", "progressions",
})


def catalog(sections, descriptions):
    result = {}
    for name in sorted(set(sections) | set(EXTRA_OUTPUTS)):
        registered = name in sections
        flags = FLAG_ROUTES.get(name, [])
        result[name] = {
            "section": name,
            "pointer": "/" + escape(name),
            "description": descriptions.get(name, EXTRA_OUTPUTS.get(name, "")),
            "route": "section" if registered else "derived" if name == "verdicts" else "flag",
            "default_requested": bool(sections[name][1]) if registered else name == "verdicts",
            "required_flags": flags,
            "contains_dated_values": name in DATED,
            "numerical_validation": "not_certified_by_catalog",
        }
    return result


def _walk_states(node):
    """Count explicit errors, nulls and empty containers without treating false as missing."""
    errors = nulls = empties = 0
    stack = [node]
    while stack:
        value = stack.pop()
        if value is None:
            nulls += 1
        elif isinstance(value, dict):
            if "__error__" in value:
                errors += 1
            if not value:
                empties += 1
            stack.extend(v for k, v in value.items() if k != "__error__")
        elif isinstance(value, list):
            if not value:
                empties += 1
            stack.extend(value)
    return errors, nulls, empties


def inventory(document, registered, *, authoritative=False):
    meta = document.get("__meta__") or {}
    selection = document.get("__computation__") or {}
    requested = selection.get("requested_outputs")
    requested = set(requested) if isinstance(requested, list) else None
    stored = {k for k in document if not k.startswith("__")}
    rows = []
    error_manifest = document.get("__errors__") or []
    for name in sorted(set(registered) | stored):
        known = name in registered
        row = dict(registered[name]) if known else {
            "section": name, "pointer": "/" + escape(name), "route": "unregistered_snapshot_field",
            "numerical_validation": "not_certified_by_catalog",
        }
        row["requested"] = name in requested if requested is not None else None
        row["stored"] = name in stored
        row["snapshot_provenance"] = "verified_runtime_and_core" if authoritative else "unverified"
        if name not in stored:
            row["state"] = ("requested_but_missing" if row["requested"] else
                            "not_requested" if requested is not None else "not_in_snapshot")
        else:
            value = document[name]
            errors, nulls, empties = _walk_states(value)
            manifest_errors = sum(isinstance(e, dict) and e.get("section") == name for e in error_manifest)
            top = value if isinstance(value, dict) else {}
            if "__error__" in top:
                state = "computation_error"
            elif value is None:
                state = "null"
            elif (isinstance(value, (dict, list)) and not value):
                state = "empty"
            elif set(top) == {"__note__"}:
                state = "note_only"
            elif errors or manifest_errors or "__patch_degraded__" in top:
                state = "partial_or_error"
            else:
                state = "stored"
            row.update(state=state, bytes=len(canonical_bytes(value)),
                       explicit_errors=errors, manifest_errors=manifest_errors,
                       null_values=nulls, empty_containers=empties)
        rows.append(row)
    counts = {}
    for row in rows:
        counts[row["state"]] = counts.get(row["state"], 0) + 1
    return {"schema": "compute_inventory.v1", "registered_count": len(registered),
            "stored_count": len(stored), "counts": counts, "sections": rows,
            "calculation_version": meta.get("calculation_version"),
            "scope": "Section-level presence and explicit errors; stored does not mean complete or numerically validated."}

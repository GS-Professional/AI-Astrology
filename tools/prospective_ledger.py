#!/usr/bin/env python3
"""Separate append-only prospective prediction ledger for real-world outcome tracking.

Kept strictly separate from doctrinal/practitioner consultation fidelity metrics:
- Every prediction must be logged prospectively (recorded_at < window.start).
- Stores exact observable event definition, date window, permitted precision,
  confidence, calculation_version, source_policy, and method_sha256.
- Outcome resolutions are appended (never overwriting prior entries) and retain
  every miss, partial outcome, and expired window without filtering.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

VALID_OUTCOMES = ("hit", "miss", "partial", "expired_unobserved", "invalidated_birth_data")
VALID_PRECISIONS = ("year", "quarter", "month", "day", "period")
VALID_CONFIDENCES = ("strong", "moderate", "qualified")


def _parse_day(raw: str) -> date:
    return date.fromisoformat(raw.strip()[:10])


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows = []
    for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Corrupt prospective ledger line {path}:{idx}") from exc
    return rows


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line)
        handle.flush()


def record_prediction(
    ledger_path: Path,
    *,
    chart_id: str,
    query_id: str,
    finding_id: str,
    event_definition: str,
    window_start: str,
    window_end: str,
    permitted_precision: str,
    confidence: str,
    calculation_version: int,
    source_policy: str,
    method_sha256: str,
    recorded_at: str | None = None,
) -> dict[str, Any]:
    """Append a prospective prediction; rejects retroactive windows or vague definitions."""
    rec_ts = recorded_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rec_day = _parse_day(rec_ts)
    ws = _parse_day(window_start)
    we = _parse_day(window_end)
    if ws > we:
        raise ValueError(f"window_start {ws} must not be after window_end {we}.")
    if rec_day >= ws:
        raise ValueError(
            f"Prospective predictions must be recorded strictly before window_start "
            f"(recorded_at={rec_day.isoformat()} >= window_start={ws.isoformat()})."
        )
    defn = " ".join(event_definition.split())
    if len(defn) < 15:
        raise ValueError("event_definition must state an explicit observable criterion (>= 15 characters).")
    if permitted_precision not in VALID_PRECISIONS:
        raise ValueError(f"permitted_precision must be one of {VALID_PRECISIONS}.")
    if confidence not in VALID_CONFIDENCES:
        raise ValueError(f"confidence must be one of {VALID_CONFIDENCES} (insufficient claims are never logged as predictions).")
    if not chart_id.strip() or not query_id.strip() or not finding_id.strip():
        raise ValueError("chart_id, query_id, and finding_id are required.")

    seed = f"{chart_id}|{query_id}|{finding_id}|{ws}|{we}|{defn}|{rec_ts}"
    pid = "PRED-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
    entry = {
        "entry_type": "prediction",
        "prediction_id": pid,
        "recorded_at": rec_ts,
        "chart_id": chart_id,
        "query_id": query_id,
        "finding_id": finding_id,
        "event_definition": defn,
        "window": {"start": ws.isoformat(), "end": we.isoformat()},
        "permitted_precision": permitted_precision,
        "confidence": confidence,
        "provenance": {
            "calculation_version": calculation_version,
            "source_policy": source_policy,
            "method_sha256": method_sha256,
        },
    }
    _append_jsonl(ledger_path, entry)
    return entry


def resolve_prediction(
    ledger_path: Path,
    *,
    prediction_id: str,
    outcome: str,
    observed_date: str | None = None,
    notes: str = "",
    resolved_at: str | None = None,
) -> dict[str, Any]:
    """Append an outcome resolution (including all misses) without deleting or hiding prior entries."""
    if outcome not in VALID_OUTCOMES:
        raise ValueError(f"outcome must be one of {VALID_OUTCOMES}.")
    rows = _read_jsonl(ledger_path)
    pred = next(
        (r for r in rows if r.get("entry_type") == "prediction" and r.get("prediction_id") == prediction_id),
        None,
    )
    if pred is None:
        raise KeyError(f"Unknown prediction_id {prediction_id!r}.")
    res_ts = resolved_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    res_day = _parse_day(res_ts)
    ws = _parse_day(pred["window"]["start"])
    we = _parse_day(pred["window"]["end"])
    if outcome == "miss" and res_day <= we:
        raise ValueError(
            f"Cannot close {prediction_id} as a complete-window 'miss' before window_end {we.isoformat()} "
            f"(resolved_at={res_day.isoformat()})."
        )
    obs_iso = None
    if observed_date:
        obs_d = _parse_day(observed_date)
        obs_iso = obs_d.isoformat()
        if outcome == "hit" and not (ws <= obs_d <= we):
            raise ValueError(
                f"Cannot mark {prediction_id} as 'hit': observed_date {obs_iso} falls outside "
                f"logged window {ws.isoformat()}..{we.isoformat()} (record as 'miss')."
            )
    elif outcome == "hit":
        raise ValueError("Marking a prediction as 'hit' requires an explicit observed_date inside the window.")

    entry = {
        "entry_type": "resolution",
        "prediction_id": prediction_id,
        "resolved_at": res_ts,
        "outcome": outcome,
        "observed_date": obs_iso,
        "notes": " ".join(notes.split()),
    }
    _append_jsonl(ledger_path, entry)
    return entry


def summarize_ledger(ledger_path: Path, *, as_of: str | None = None) -> dict[str, Any]:
    """Summarize prospective predictions with full miss retention, strictly separate from method fidelity."""
    rows = _read_jsonl(ledger_path)
    predictions: dict[str, dict[str, Any]] = {}
    resolutions: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        pid = row.get("prediction_id")
        if row.get("entry_type") == "prediction" and pid:
            predictions[pid] = row
            resolutions.setdefault(pid, [])
        elif row.get("entry_type") == "resolution" and pid in predictions:
            resolutions[pid].append(row)

    ref_day = _parse_day(as_of) if as_of else None
    counts = {k: 0 for k in (*VALID_OUTCOMES, "pending", "overdue_unresolved")}
    by_confidence: dict[str, dict[str, int]] = {
        c: {"total": 0, "hit": 0, "miss": 0, "partial": 0, "unresolved": 0}
        for c in VALID_CONFIDENCES
    }
    all_misses: list[dict[str, Any]] = []

    for pid, pred in predictions.items():
        conf = pred["confidence"]
        by_confidence.setdefault(conf, {"total": 0, "hit": 0, "miss": 0, "partial": 0, "unresolved": 0})
        by_confidence[conf]["total"] += 1
        res_list = resolutions.get(pid) or []
        if not res_list:
            we = _parse_day(pred["window"]["end"])
            if ref_day and ref_day > we:
                counts["overdue_unresolved"] += 1
            else:
                counts["pending"] += 1
            by_confidence[conf]["unresolved"] += 1
            continue
        latest = res_list[-1]
        out = latest["outcome"]
        counts[out] = counts.get(out, 0) + 1
        if out in ("hit", "miss", "partial"):
            by_confidence[conf][out] += 1
        else:
            by_confidence[conf]["unresolved"] += 1
        if out == "miss":
            all_misses.append({
                "prediction_id": pid,
                "chart_id": pred["chart_id"],
                "query_id": pred["query_id"],
                "event_definition": pred["event_definition"],
                "window": pred["window"],
                "confidence": conf,
                "observed_date": latest.get("observed_date"),
                "notes": latest.get("notes", ""),
            })

    return {
        "measurement_scope": "prospective_empirical_outcomes_only (strictly separate from classical method fidelity)",
        "total_predictions_logged": len(predictions),
        "total_ledger_entries": len(rows),
        "outcome_counts": counts,
        "by_confidence": by_confidence,
        "misses_retained_count": len(all_misses),
        "all_misses": all_misses,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    rep = sub.add_parser("summary", help="Summarize prospective prediction ledger")
    rep.add_argument("--ledger", required=True)
    rep.add_argument("--as-of")
    args = parser.parse_args()
    if args.cmd == "summary":
        print(json.dumps(summarize_ledger(Path(args.ledger), as_of=args.as_of), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

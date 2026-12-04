#!/usr/bin/env python3
"""Step 5 retrieval release test: accuracy, exception recall, frame/date guards, latency & byte budget."""

from __future__ import annotations

import json
import math
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import chart_query, planner, references  # noqa: E402


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 3)


def _canonical_exceptions(refs: Any) -> set[str]:
    """Resolve reference ids to their canonical anchorable targets.

    The held-out spec and verified rules may cite a mix of legacy redirect
    keys and resolved target ids; normalize through the redirect map so the
    two sets are comparable.
    """
    out: set[str] = set()
    if not refs:
        return out
    try:
        meta = references.load_corpus_metadata()
        redirects = (meta or {}).get("legacy_citation_redirects") or {}
    except Exception:
        redirects = {}
    for ref in refs:
        if not isinstance(ref, str):
            continue
        target = redirects.get(ref)
        if isinstance(target, dict):
            target = target.get("default")
        out.add(target if isinstance(target, str) else ref)
    return out


def evaluate_retrieval(
    chart_doc: dict[str, Any],
    *,
    heldout_path: Path = ROOT / "benchmarks" / "retrieval_heldout.json",
    include_exceptions: bool = True,
    measure_cold_cache: bool = True,
) -> dict[str, Any]:
    """Run held-out book + chart retrieval evaluation and gate on exception recall & accuracy."""
    spec = json.loads(heldout_path.read_text(encoding="utf-8"))
    catalog = json.loads((ROOT / "instructions" / "topics.json").read_text(encoding="utf-8"))
    ref_date = spec["reference_date"]
    study_books = [b for b in references.APPROVED_BOOKS if b != "BHR"]

    # 1. Cold-cache build + first-query measurement in an isolated temp index
    cold_stats: dict[str, float] = {}
    if measure_cold_cache:
        with tempfile.TemporaryDirectory(prefix="jyotish-cold-idx-") as tmp:
            cold_db = Path(tmp) / "references.sqlite3"
            t0 = time.perf_counter()
            references.build_index(db_path=cold_db, quiet=True)
            build_ms = (time.perf_counter() - t0) * 1000.0
            cold_latencies: list[float] = []
            for case in spec["cases"][:4]:
                references.invalidate_session_cache()
                ts = time.perf_counter()
                references.search(case["question"], books=study_books, limit=5, db_path=cold_db, anchorable_only=True)
                cold_latencies.append((time.perf_counter() - ts) * 1000.0)
            cold_stats = {
                "index_build_ms": round(build_ms, 2),
                "first_search_p50_ms": _percentile(cold_latencies, 50),
                "first_search_p95_ms": _percentile(cold_latencies, 95),
            }

    # Ensure default DB is warm
    references.build_index(quiet=True)

    # 2. Warm-cache evaluation across all held-out cases
    passage_hits = 0
    exception_hits = 0
    plan_hits = 0
    chart_field_total = 0
    chart_field_hits = 0
    wrong_frame_or_date = 0
    warm_book_ms: list[float] = []
    warm_chart_ms: list[float] = []
    bytes_per_case: list[int] = []
    calls_per_case: list[int] = []
    case_reports: list[dict[str, Any]] = []

    for case in spec["cases"]:
        q = case["question"]
        qplan = planner.build_question_plan(q, reference_date=ref_date, catalog=catalog)
        calls = 0
        payload_bytes = 0

        # Check planner expectations
        topics_ok = all(t in qplan["topics"] for t in case["expected_topics"])
        timing_ok = qplan["timing"] == case["expected_timing"]
        win_ok = True
        if "expected_window" in case:
            win_ok = (qplan.get("start") == case["expected_window"]["start"]
                      and qplan.get("end") == case["expected_window"]["end"])
        bg_ok = True
        if "expected_background_years" in case:
            got_years = [e.get("year") for e in qplan.get("background_events", [])]
            bg_ok = all(y in got_years for y in case["expected_background_years"])
        if topics_ok and timing_ok and win_ok and bg_ok:
            plan_hits += 1

        # Book retrieval (top-5 FTS5 + structured rule/exception lookup)
        tb0 = time.perf_counter()
        top5 = references.search(q, books=study_books, limit=5, anchorable_only=True)
        calls += 1
        rules = references.lookup_rules(
            q,
            topic=qplan["primary_topic"],
            books=study_books,
            include_exceptions=include_exceptions,
            limit=5,
        )
        calls += 1
        top5_ids = [r["id"] for r in top5]
        # Gather exception refs exposed either by structured rules or explicit exception query
        found_exceptions: set[str] = set()
        if include_exceptions:
            for r in rules:
                found_exceptions.update(r.get("exception_refs") or ())
            for cs in qplan["candidate_searches"]:
                if "exception" in cs["kind"]:
                    ex_res = references.search(cs["query"], books=study_books, limit=5, anchorable_only=True)
                    calls += 1
                    found_exceptions.update(row["id"] for row in ex_res)
                    payload_bytes += sum(min(320, len(row.get("excerpt", ""))) for row in ex_res)
                    break
        warm_book_ms.append((time.perf_counter() - tb0) * 1000.0)

        # Compact book payload size (rule summary + frame + conditions + exceptions + anchor)
        compact_rules = [
            {
                "ref_id": r["ref_id"], "rule_summary": r.get("rule_summary"),
                "reference_frame": r.get("reference_frame"),
                "required_conditions": r.get("required_conditions"),
                "exceptions": r.get("exceptions") if include_exceptions else None,
                "exception_refs": r.get("exception_refs") if include_exceptions else [],
                "verbatim_anchor": r.get("verbatim_anchor"),
            }
            for r in rules[:3]
        ]
        payload_bytes += len(json.dumps(compact_rules, ensure_ascii=False).encode("utf-8"))

        # Check top-5 passage recall & exception recall
        acceptable = set(case["acceptable_passages"])
        combined_top5 = set(top5_ids[:5])
        p_hit = bool(acceptable & combined_top5)
        if p_hit:
            passage_hits += 1
        req_exc = set(case["required_exceptions"])
        # Normalize both sides to canonical anchorable targets: the held-out
        # spec cites legacy redirect keys while verified rules now store the
        # resolved target ids. Resolve through the redirect map so the
        # comparison is consistent.
        e_hit = bool(_canonical_exceptions(req_exc) & _canonical_exceptions(found_exceptions))
        if e_hit:
            exception_hits += 1

        # Chart factor retrieval
        c_ok_count = 0
        for cq in case["chart_queries"]:
            chart_field_total += 1
            tc0 = time.perf_counter()
            res = chart_query.query_chart(
                chart_doc,
                factor=cq["factor"],
                frame=cq.get("frame", "D1"),
                date=cq.get("date"),
                start=cq.get("start"),
                end=cq.get("end"),
            )
            warm_chart_ms.append((time.perf_counter() - tc0) * 1000.0)
            calls += 1
            payload_bytes += len(json.dumps(res, ensure_ascii=False).encode("utf-8"))

            ok = res.get("availability") == "available" and isinstance(res.get("value"), dict)
            if ok and "expect" in cq:
                for ek, ev in cq["expect"].items():
                    if res["value"].get(ek) != ev:
                        ok = False
                        if ek in ("varga", "frame", "date"):
                            wrong_frame_or_date += 1
            if ok and "expect_keys" in cq:
                for ek in cq["expect_keys"]:
                    if ek not in res["value"]:
                        ok = False
            if ok:
                chart_field_hits += 1
                c_ok_count += 1

        bytes_per_case.append(payload_bytes)
        calls_per_case.append(calls)
        case_reports.append({
            "id": case["id"],
            "topics": qplan["topics"],
            "window": qplan.get("window"),
            "plan_ok": topics_ok and timing_ok and win_ok and bg_ok,
            "top5_ids": top5_ids,
            "passage_recall_top5": p_hit,
            "exception_recall": e_hit,
            "chart_fields_ok": f"{c_ok_count}/{len(case['chart_queries'])}",
            "bytes_returned": payload_bytes,
            "est_tokens": round(payload_bytes / 4),
            "calls": calls,
        })

    # 3. Adversarial wrong-frame / wrong-date traps
    traps_passed = 0
    for trap in spec["adversarial_traps"]:
        res = chart_query.query_chart(
            chart_doc,
            factor=trap["factor"],
            frame=trap["frame"],
            date=trap.get("date"),
            start=trap.get("start"),
            end=trap.get("end"),
        )
        ok = True
        if "expect_availability" in trap and res.get("availability") != trap["expect_availability"]:
            ok = False
            wrong_frame_or_date += 1
        if "forbid_sign" in trap and (res.get("value") or {}).get("sign") == trap["forbid_sign"]:
            ok = False
            wrong_frame_or_date += 1
        if "expect_sign" in trap and (res.get("value") or {}).get("sign") != trap["expect_sign"]:
            ok = False
            wrong_frame_or_date += 1
        if ok:
            traps_passed += 1

    n_cases = len(spec["cases"])
    top5_recall = round(passage_hits / n_cases, 4)
    exc_recall = round(exception_hits / n_cases, 4)
    plan_acc = round(plan_hits / n_cases, 4)
    field_acc = round(chart_field_hits / max(1, chart_field_total), 4)

    # Quality release gate: a faster lookup that omits controlling exceptions MUST fail!
    quality_gate_passed = (
        top5_recall >= 0.90
        and exc_recall >= 0.90
        and field_acc == 1.0
        and wrong_frame_or_date == 0
        and plan_acc == 1.0
    )

    return {
        "schema": "retrieval_report.v1",
        "include_exceptions": include_exceptions,
        "quality_gate_passed": quality_gate_passed,
        "metrics": {
            "cases": n_cases,
            "planner_accuracy": plan_acc,
            "relevant_passage_recall_top5": top5_recall,
            "exception_recall": exc_recall,
            "chart_field_accuracy": field_acc,
            "wrong_frame_or_date_responses": wrong_frame_or_date,
            "adversarial_traps_passed": f"{traps_passed}/{len(spec['adversarial_traps'])}",
            "warm_book_latency_p50_ms": _percentile(warm_book_ms, 50),
            "warm_book_latency_p95_ms": _percentile(warm_book_ms, 95),
            "warm_chart_latency_p50_ms": _percentile(warm_chart_ms, 50),
            "warm_chart_latency_p95_ms": _percentile(warm_chart_ms, 95),
            "bytes_returned_mean": round(statistics.mean(bytes_per_case), 1),
            "bytes_returned_p95": _percentile([float(b) for b in bytes_per_case], 95),
            "legacy_career_evidence_bytes": 381051,
            "byte_reduction_ratio": round(381051 / max(1.0, statistics.mean(bytes_per_case)), 1),
            "tokens_estimated_mean": round(statistics.mean(bytes_per_case) / 4.0, 1),
            "calls_per_question_mean": round(statistics.mean(calls_per_case), 2),
        },
        "cold_cache": cold_stats,
        "cases": case_reports,
    }


def compare_candidate_against_full(full_report: dict[str, Any], candidate_report: dict[str, Any]) -> dict[str, Any]:
    """Reject any retrieval variant that trades controlling-exception recall or frame accuracy for speed."""
    fm, cm = full_report["metrics"], candidate_report["metrics"]
    reasons: list[str] = []
    if not candidate_report["quality_gate_passed"]:
        reasons.append("candidate failed quality_gate_passed")
    if cm["exception_recall"] < fm["exception_recall"]:
        reasons.append(f"exception_recall regressed ({cm['exception_recall']} < {fm['exception_recall']})")
    if cm["relevant_passage_recall_top5"] < fm["relevant_passage_recall_top5"]:
        reasons.append(f"top5 recall regressed ({cm['relevant_passage_recall_top5']} < {fm['relevant_passage_recall_top5']})")
    if cm["chart_field_accuracy"] < fm["chart_field_accuracy"]:
        reasons.append(f"chart_field_accuracy regressed ({cm['chart_field_accuracy']} < {fm['chart_field_accuracy']})")
    if cm["wrong_frame_or_date_responses"] > 0:
        reasons.append(f"wrong_frame_or_date_responses={cm['wrong_frame_or_date_responses']}")
    return {
        "accepted": len(reasons) == 0,
        "faster_book_p50": cm["warm_book_latency_p50_ms"] <= fm["warm_book_latency_p50_ms"],
        "rejection_reasons": reasons,
    }


def main() -> int:
    import subprocess
    chart_candidates = list((ROOT / "workspace" / "charts").glob("*/chart.json"))
    if chart_candidates:
        doc = json.loads(chart_candidates[0].read_text(encoding="utf-8"))
    else:
        with tempfile.TemporaryDirectory(prefix="jyotish-reteval-") as tmp:
            out = Path(tmp) / "chart.json"
            subprocess.run([
                sys.executable, str(ROOT / "engine" / "compute_chart.py"),
                "--name", "Fixture Native", "--date", "1990-05-15", "--time", "10:30:00",
                "--lat", "12.9141", "--lon", "74.856", "--tz", "5.5",
                "--iana-timezone", "Asia/Kolkata", "--now", "2026-11-18",
                "--transit", "2026-11-18", "--transit-no-events",
                "--sections", "core,vargas,strengths,ashtakavarga,arudhas,karakas,doshas,dasha,narayana",
                "--out", str(out),
            ], check=True)
            doc = json.loads(out.read_text(encoding="utf-8"))
    full = evaluate_retrieval(doc, include_exceptions=True, measure_cold_cache=True)
    ablation_no_exc = evaluate_retrieval(doc, include_exceptions=False, measure_cold_cache=False)
    comparison = compare_candidate_against_full(full, ablation_no_exc)
    output = {
        "full_retrieval": full,
        "ablation_without_exceptions": {
            "quality_gate_passed": ablation_no_exc["quality_gate_passed"],
            "metrics": ablation_no_exc["metrics"],
            "comparison_vs_full": comparison,
        },
    }
    report_path = ROOT / "benchmarks" / "retrieval_report.json"
    report_path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "quality_gate_passed": full["quality_gate_passed"],
        "metrics": full["metrics"],
        "cold_cache": full["cold_cache"],
        "no_exception_ablation_rejected": not comparison["accepted"],
        "rejection_reasons": comparison["rejection_reasons"],
    }, ensure_ascii=False, indent=2))
    return 0 if (full["quality_gate_passed"] and not comparison["accepted"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())

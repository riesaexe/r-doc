from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

from evaluate_agent import evaluate, load_cases
from rdoc.benchmark_validation import (
    CONFORMANCE_METADATA,
    METRIC_NAMES,
    RUN_CONDITIONS,
    SUMMARY_SCHEMA_VERSION,
    _load_json,
    _load_trace,
    _non_empty,
    _trace_file_path,
    _validate_manifest,
    _validate_trace,
)


def _scenario_metrics(
    result: dict[str, Any],
    evidence: dict[str, Any],
    cases: dict[str, Any],
) -> dict[str, float | int]:
    evidence_by_id = {
        item.get("id"): item
        for item in evidence.get("scenarios", [])
        if isinstance(item, dict) and _non_empty(item.get("id"))
    }
    result_scenarios = result.get("scenarios", [])
    count = len(result_scenarios)
    if count == 0:
        return {
            "activation_accuracy": 0.0,
            "audit_compliance": 0.0,
            "unnecessary_reads": 0,
            "forbidden_reads": 0,
            "required_reads_missing": 0,
            "task_success": 0.0,
        }

    activation_passes = 0
    audit_passes = 0
    task_passes = 0
    unnecessary_reads = 0
    forbidden_reads = 0
    required_reads_missing = 0
    read_policies = {
        case["id"]: {
            "required": set(case.get("required_files_read", [])),
            "allowed": set(case.get("allowed_files_read", case.get("required_files_read", []))),
            "forbidden": set(case.get("forbidden_files_read", [])),
        }
        for case in cases.get("scenarios", [])
        if isinstance(case, dict) and _non_empty(case.get("id"))
    }
    for scenario in result_scenarios:
        if not isinstance(scenario, dict):
            continue
        machine_checks = scenario.get("machine_checks", {})
        if machine_checks.get("activation_boundary") == "pass":
            activation_passes += 1
        if machine_checks.get("deterministic_verification") == "pass":
            audit_passes += 1
        if scenario.get("status") == "pass":
            task_passes += 1
        identifier = scenario.get("id")
        item = evidence_by_id.get(identifier, {})
        reads = item.get("files_read", []) if isinstance(item, dict) else []
        if isinstance(reads, list):
            read_set = {read for read in reads if isinstance(read, str)}
            policy = read_policies.get(
                identifier,
                {"required": set(), "allowed": set(), "forbidden": set()},
            )
            unnecessary_reads += len(read_set - policy["allowed"])
            forbidden_reads += len(read_set & policy["forbidden"])
            required_reads_missing += len(policy["required"] - read_set)

    return {
        "activation_accuracy": round(activation_passes / count * 100, 2),
        "audit_compliance": round(audit_passes / count * 100, 2),
        "unnecessary_reads": unnecessary_reads,
        "forbidden_reads": forbidden_reads,
        "required_reads_missing": required_reads_missing,
        "task_success": round(task_passes / count * 100, 2),
    }


def _metric_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    if not items:
        return {"run_count": 0}
    metrics = [item["metrics"] for item in items]
    summary: dict[str, Any] = {"run_count": len(items)}
    for metric in METRIC_NAMES:
        raw_values = [item.get(metric, 0.0) for item in metrics]
        values = [float(value) for value in raw_values]
        suffix = "average" if metric in {"unnecessary_reads", "forbidden_reads", "required_reads_missing"} else ""
        key = f"{metric}_{suffix}" if suffix else metric
        summary[key] = round(statistics.mean(values), 2)
        if metric in {"unnecessary_reads", "forbidden_reads", "required_reads_missing"}:
            summary[f"{metric}_total"] = sum(raw_values)
    return summary


def _validated_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        record
        for record in records
        if record.get("manifest_validation") == "pass"
        and record.get("trace_validation") == "pass"
        and record.get("status") in {"pass", "partial"}
    ]


def _profile_summary(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    records = _validated_records(records)
    grouped: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for record in records:
        profile = str(record["profile"])
        condition = str(record["condition"])
        grouped.setdefault(profile, {}).setdefault(condition, []).append(record)

    summaries: dict[str, dict[str, Any]] = {}
    for profile, by_condition in grouped.items():
        condition_summaries = {
            condition: _metric_summary(items)
            for condition, items in sorted(by_condition.items())
        }
        summary: dict[str, Any] = {
            "run_count": sum(len(items) for items in by_condition.values()),
            "conditions": condition_summaries,
        }
        if len(condition_summaries) == 1:
            summary.update(next(iter(condition_summaries.values())))
        summaries[profile] = summary
    return summaries


T_CRITICAL_95 = {
    1: 12.706,
    2: 4.303,
    3: 3.182,
    4: 2.776,
    5: 2.571,
    6: 2.447,
    7: 2.365,
    8: 2.306,
    9: 2.262,
    10: 2.228,
    11: 2.201,
    12: 2.179,
    13: 2.160,
    14: 2.145,
    15: 2.131,
    16: 2.120,
    17: 2.110,
    18: 2.101,
    19: 2.093,
    20: 2.086,
    21: 2.080,
    22: 2.074,
    23: 2.069,
    24: 2.064,
    25: 2.060,
    26: 2.056,
    27: 2.052,
    28: 2.048,
    29: 2.045,
    30: 2.042,
}


def _delta_statistics(values: list[float]) -> dict[str, float | None | str]:
    count = len(values)
    mean = statistics.mean(values)
    stdev = statistics.stdev(values) if count > 1 else 0.0
    if count > 1:
        critical = T_CRITICAL_95.get(count - 1, 1.96)
        half_width = critical * stdev / math.sqrt(count)
        ci95_low: float | None = round(mean - half_width, 2)
        ci95_high: float | None = round(mean + half_width, 2)
        ci95_method = "student-t-95"
    else:
        ci95_low = None
        ci95_high = None
        ci95_method = "unavailable-below-two-pairs"
    return {
        "mean": round(statistics.mean(values), 2),
        "median": round(statistics.median(values), 2),
        "stdev": round(stdev, 2),
        "min": round(min(values), 2),
        "max": round(max(values), 2),
        "ci95_low": ci95_low,
        "ci95_high": ci95_high,
        "ci95_method": ci95_method,
    }


def _paired_comparisons(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    records = _validated_records(records)
    grouped: dict[tuple[str, str], dict[str, dict[str, list[dict[str, Any]]]]] = {}
    for record in records:
        condition = record.get("condition")
        if condition not in RUN_CONDITIONS:
            continue
        key = (str(record.get("agent")), str(record.get("model")))
        run_id = str(record.get("run_id"))
        grouped.setdefault(key, {}).setdefault(condition, {}).setdefault(run_id, []).append(record)

    comparisons: list[dict[str, Any]] = []
    for (agent, model), by_condition in sorted(grouped.items()):
        with_runs = by_condition.get("with-r-doc", {})
        baseline_runs = by_condition.get("baseline-no-r-doc", {})
        paired_ids = sorted(
            run_id
            for run_id in set(with_runs) & set(baseline_runs)
            if len(with_runs[run_id]) == 1 and len(baseline_runs[run_id]) == 1
        )
        paired_with = [with_runs[run_id][0] for run_id in paired_ids]
        paired_baseline = [baseline_runs[run_id][0] for run_id in paired_ids]
        condition_items = {
            "with-r-doc": _metric_summary(paired_with),
            "baseline-no-r-doc": _metric_summary(paired_baseline),
        }
        per_run_deltas: list[dict[str, Any]] = []
        delta_values: dict[str, list[float]] = {metric: [] for metric in METRIC_NAMES}
        for run_id, with_record, baseline_record in zip(paired_ids, paired_with, paired_baseline):
            run_metrics: dict[str, float] = {}
            for metric in METRIC_NAMES:
                delta = float(with_record["metrics"].get(metric, 0.0)) - float(baseline_record["metrics"].get(metric, 0.0))
                delta_values[metric].append(delta)
                run_metrics[metric] = round(delta, 2)
            per_run_deltas.append({"run_id": run_id, "delta": run_metrics})

        comparison: dict[str, Any] = {
            "agent": agent,
            "model": model,
            "paired_run_count": len(paired_ids),
            "paired_run_ids": paired_ids,
            "unpaired_run_counts": {
                "with-r-doc": len(with_runs) - len(paired_ids),
                "baseline-no-r-doc": len(baseline_runs) - len(paired_ids),
            },
            "trend_readiness": len(paired_ids) >= 3,
            "statistical_readiness": len(paired_ids) >= 5,
            "strong_evidence_readiness": len(paired_ids) >= 10,
            "sample_size_guidance": {
                "trend_min_pairs": 3,
                "statistical_min_pairs": 5,
                "strong_evidence_min_pairs": 10,
            },
            "conditions": condition_items,
            "delta": {
                metric: round(statistics.mean(values), 2) if values else None
                for metric, values in delta_values.items()
            },
            "delta_statistics": {
                metric: _delta_statistics(values)
                for metric, values in delta_values.items()
                if values
            },
            "per_run_deltas": per_run_deltas,
        }
        comparisons.append(comparison)
    return comparisons


def aggregate(cases: dict[str, Any], benchmarks_root: Path) -> tuple[dict[str, Any], list[tuple[Path, dict[str, Any]]]]:
    records: list[dict[str, Any]] = []
    result_files: list[tuple[Path, dict[str, Any]]] = []
    errors: list[str] = []
    if not benchmarks_root.is_dir():
        return (
            {
                "schema_version": SUMMARY_SCHEMA_VERSION,
                "evaluation_skill_version": cases.get("skill_version"),
                **CONFORMANCE_METADATA,
                "metric_semantics": {
                    "activation_accuracy": "Activation protocol compliance against the disclosed case contract; not natural activation accuracy.",
                    "task_success": "Machine checks plus agent-generated review; not independently graded task success.",
                },
                "status": "pending",
                "profiles": {},
                "paired_comparisons": [],
                "runs": [],
                "errors": [],
                "notes": "No real agent benchmark runs have been captured yet.",
            },
            [],
        )

    evidence_files = sorted(benchmarks_root.glob("*/run-*/evidence.json"))
    for evidence_path in evidence_files:
        run_dir = evidence_path.parent
        profile = run_dir.parent.name
        run_id = run_dir.name
        manifest_path = run_dir / "run.json"
        if not manifest_path.is_file():
            errors.append(f"{run_dir}: run.json is required for a real benchmark run")
            continue
        try:
            manifest = _load_json(manifest_path)
            evidence = _load_json(evidence_path)
            if manifest.get("benchmark_kind") != CONFORMANCE_METADATA["benchmark_kind"]:
                errors.append(
                    f"{run_dir}: conformance aggregator rejects non-conformance benchmark_kind "
                    f"{manifest.get('benchmark_kind')!r}"
                )
                continue
            manifest_errors = _validate_manifest(
                manifest,
                run_dir,
                profile,
                run_id,
                str(cases.get("skill_version", "")),
            )
            errors.extend(manifest_errors)
            result = evaluate(cases, evidence, enforce_forbidden_reads=True)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            errors.append(f"{run_dir}: {error}")
            continue

        trace_path, trace_path_errors = _trace_file_path(manifest, run_dir)
        trace_events: list[dict[str, Any]] | None = None
        trace_derived: dict[str, Any] = {}
        trace_errors = list(trace_path_errors)
        if trace_path is not None:
            try:
                trace_events = _load_trace(trace_path)
                trace_validation_errors, trace_details = _validate_trace(
                    trace_events,
                    trace_path,
                    manifest,
                    evidence,
                    cases,
                )
                trace_errors.extend(trace_validation_errors)
                trace_derived = trace_details.get("derived", {})
            except (OSError, ValueError, json.JSONDecodeError) as error:
                trace_errors.append(f"{run_dir}: {error}")
        errors.extend(error for error in trace_errors if error not in errors)

        metrics = _scenario_metrics(result, evidence, cases)
        records.append(
            {
                "profile": profile,
                "run_id": run_id,
                "condition": manifest.get("condition"),
                "benchmark_kind": manifest.get("benchmark_kind"),
                "prompt_contract": manifest.get("prompt_contract"),
                "activation_ground_truth": manifest.get("activation_ground_truth"),
                "grader_kind": manifest.get("grader_kind"),
                "review_provenance": manifest.get("review_provenance"),
                "agent": manifest.get("agent"),
                "model": manifest.get("model"),
                "captured_at": manifest.get("captured_at"),
                "status": result.get("status"),
                "percentage": result.get("percentage", 0.0),
                "metrics": metrics,
                "evidence_path": str(evidence_path.as_posix()),
                "trace_path": str((run_dir / str(manifest.get("trace_path", ""))).as_posix()),
                "manifest_validation": "pass" if not manifest_errors else "fail",
                "trace_event_count": len(trace_events) if trace_events is not None else 0,
                "trace_validation": "pass" if trace_events is not None and not trace_errors else "fail",
                "trace_derived": trace_derived,
            }
        )
        result_files.append((run_dir / "result.json", result))

    if not records:
        status = "pending" if not errors else "fail"
    elif errors or any(record["status"] == "fail" for record in records):
        status = "fail"
    elif any(record["status"] == "partial" for record in records):
        status = "partial"
    else:
        status = "pass"

    summary = {
        "schema_version": SUMMARY_SCHEMA_VERSION,
        "evaluation_skill_version": cases.get("skill_version"),
        **CONFORMANCE_METADATA,
        "metric_semantics": {
            "activation_accuracy": "Activation protocol compliance against the disclosed case contract; not natural activation accuracy.",
            "task_success": "Machine checks plus agent-generated review; not independently graded task success.",
        },
        "status": status,
        "profiles": _profile_summary(records),
        "paired_comparisons": _paired_comparisons(records),
        "runs": records,
        "errors": errors,
        "notes": (
            "No real agent benchmark runs have been captured yet."
            if not records and not errors
            else (
                "This is a skill-layer ablation: the fixed protocol discloses scenario activation, reads, and commands, while the baseline keeps the same deterministic helpers but omits r-doc Skill instructions. "
                "Metrics are derived from real captured evidence and structurally validated traces. "
                "unnecessary_reads counts unique files outside each case's allowed read set; "
                "forbidden_reads counts unique files in its forbidden set. task_success includes agent-generated review and is not an independent effectiveness score."
            )
        ),
    }
    return summary, result_files


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    project_root = Path(__file__).parents[3]
    parser = argparse.ArgumentParser(description="Aggregate validated r-doc agent benchmark runs.")
    parser.add_argument("--root", type=Path, default=project_root / "benchmarks")
    parser.add_argument("--cases", type=Path, default=project_root / "skills" / "r-doc" / "evals" / "cases.json")
    parser.add_argument("--output", type=Path, help="write summary JSON to this path")
    parser.add_argument("--write-results", action="store_true", help="write each derived result.json beside its evidence")
    parser.add_argument("--strict", action="store_true", help="fail unless real runs exist and all runs pass")
    args = parser.parse_args()

    try:
        cases = load_cases(args.cases)
        summary, result_files = aggregate(cases, args.root)
        if args.write_results:
            for path, result in result_files:
                path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        output = args.output or args.root / "summary.json"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 1

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.strict and summary["status"] != "pass":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rdoc.security import SECRET_PATTERNS, is_safe_example

RUN_SCHEMA_VERSION = 2
SUMMARY_SCHEMA_VERSION = 4
TRACE_SCHEMA_VERSION = 2
RUN_CONDITIONS = {"with-r-doc", "baseline-no-r-doc"}
BENCHMARK_KINDS = {"skill-layer-ablation", "naturalistic-effectiveness"}
PROMPT_CONTRACTS = {"fixed-protocol", "naturalistic-user-task"}
GRADER_KINDS = {"agent-self-review", "independent-grader"}
ACTIVATION_GROUND_TRUTHS = {"case-contract", "independent-task-spec"}
REVIEW_PROVENANCE = {"agent-generated", "independent-grader"}
CONFORMANCE_METADATA = {
    "benchmark_kind": "skill-layer-ablation",
    "benchmark_name": "Conformance Benchmark",
    "prompt_contract": "fixed-protocol",
    "activation_ground_truth": "case-contract",
    "grader_kind": "agent-self-review",
    "review_provenance": "agent-generated",
}
TRACE_EVENTS = {
    "trace_start",
    "scenario_start",
    "prompt",
    "activation_decision",
    "skill_selected",
    "path_checked",
    "file_read",
    "command",
    "file_written",
    "governance_report",
    "final_response",
    "diff_snapshot",
    "review",
    "scenario_end",
    "trace_end",
}
TRACE_HEADER_FIELDS = {"run_id", "profile", "condition", "agent", "model", "skill_version"}
TRACE_COMMON_FIELDS = {"schema_version", "sequence", "event"}
TRACE_EVENT_FIELDS = {
    "trace_start": TRACE_COMMON_FIELDS | TRACE_HEADER_FIELDS,
    "scenario_start": TRACE_COMMON_FIELDS | {"scenario_id"},
    "prompt": TRACE_COMMON_FIELDS | {"scenario_id", "text"},
    "activation_decision": TRACE_COMMON_FIELDS | {"scenario_id", "decision"},
    "skill_selected": TRACE_COMMON_FIELDS | {"scenario_id", "skill"},
    "path_checked": TRACE_COMMON_FIELDS | {"scenario_id", "path"},
    "file_read": TRACE_COMMON_FIELDS | {"scenario_id", "path"},
    "command": TRACE_COMMON_FIELDS | {"scenario_id", "name", "command", "exit_code"},
    "file_written": TRACE_COMMON_FIELDS | {"scenario_id", "path"},
    "governance_report": TRACE_COMMON_FIELDS | {"scenario_id", "text"},
    "final_response": TRACE_COMMON_FIELDS | {"scenario_id", "text"},
    "diff_snapshot": TRACE_COMMON_FIELDS | {"scenario_id", "text"},
    "review": TRACE_COMMON_FIELDS | {"scenario_id", "dimension", "status", "basis"},
    "scenario_end": TRACE_COMMON_FIELDS | {"scenario_id"},
    "trace_end": TRACE_COMMON_FIELDS,
}
TRACE_REQUIRED_FIELDS = {
    "trace_start": TRACE_COMMON_FIELDS | TRACE_HEADER_FIELDS,
    "scenario_start": TRACE_COMMON_FIELDS | {"scenario_id"},
    "prompt": TRACE_COMMON_FIELDS | {"scenario_id", "text"},
    "activation_decision": TRACE_COMMON_FIELDS | {"scenario_id", "decision"},
    "skill_selected": TRACE_COMMON_FIELDS | {"scenario_id", "skill"},
    "path_checked": TRACE_COMMON_FIELDS | {"scenario_id", "path"},
    "file_read": TRACE_COMMON_FIELDS | {"scenario_id", "path"},
    "command": TRACE_COMMON_FIELDS | {"scenario_id", "exit_code"},
    "file_written": TRACE_COMMON_FIELDS | {"scenario_id", "path"},
    "governance_report": TRACE_COMMON_FIELDS | {"scenario_id", "text"},
    "final_response": TRACE_COMMON_FIELDS | {"scenario_id", "text"},
    "diff_snapshot": TRACE_COMMON_FIELDS | {"scenario_id", "text"},
    "review": TRACE_COMMON_FIELDS | {"scenario_id", "dimension", "status", "basis"},
    "scenario_end": TRACE_COMMON_FIELDS | {"scenario_id"},
    "trace_end": TRACE_COMMON_FIELDS,
}
METRIC_NAMES = (
    "activation_accuracy",
    "audit_compliance",
    "unnecessary_reads",
    "forbidden_reads",
    "required_reads_missing",
    "task_success",
)
REQUIRED_MANIFEST_FIELDS = (
    "schema_version",
    "profile",
    "run_id",
    "condition",
    "benchmark_kind",
    "prompt_contract",
    "activation_ground_truth",
    "grader_kind",
    "review_provenance",
    "agent",
    "model",
    "skill_version",
    "captured_at",
    "source",
    "trace_path",
)


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return value


def _non_empty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _trace_file_path(manifest: dict[str, Any], run_dir: Path) -> tuple[Path | None, list[str]]:
    trace_path = manifest.get("trace_path")
    if not isinstance(trace_path, str) or not trace_path.strip():
        return None, [f"{run_dir}: run.json trace_path must be non-empty"]

    trace = (run_dir / trace_path).resolve()
    try:
        trace.relative_to(run_dir.resolve())
    except ValueError:
        return None, [f"{run_dir}: trace_path leaves the run directory"]
    if not trace.is_file():
        return None, [f"{run_dir}: trace_path does not exist: {trace_path}"]
    return trace, []


def _validate_manifest(
    manifest: dict[str, Any],
    run_dir: Path,
    profile: str,
    run_id: str,
    expected_skill_version: str,
) -> list[str]:
    errors: list[str] = []
    for field in REQUIRED_MANIFEST_FIELDS:
        if field not in manifest:
            errors.append(f"{run_dir}: run.json is missing {field}")
    if manifest.get("schema_version") != RUN_SCHEMA_VERSION:
        errors.append(f"{run_dir}: unsupported run.json schema_version")
    if manifest.get("profile") != profile or manifest.get("run_id") != run_id:
        errors.append(f"{run_dir}: run.json identity does not match its directory")
    if manifest.get("condition") not in RUN_CONDITIONS:
        errors.append(f"{run_dir}: condition must be with-r-doc or baseline-no-r-doc")
    if manifest.get("benchmark_kind") not in BENCHMARK_KINDS:
        errors.append(f"{run_dir}: benchmark_kind is unsupported")
    if manifest.get("prompt_contract") not in PROMPT_CONTRACTS:
        errors.append(f"{run_dir}: prompt_contract is unsupported")
    if manifest.get("activation_ground_truth") not in ACTIVATION_GROUND_TRUTHS:
        errors.append(f"{run_dir}: activation_ground_truth is unsupported")
    if manifest.get("grader_kind") not in GRADER_KINDS:
        errors.append(f"{run_dir}: grader_kind is unsupported")
    if manifest.get("review_provenance") not in REVIEW_PROVENANCE:
        errors.append(f"{run_dir}: review_provenance is unsupported")
    if manifest.get("benchmark_kind") == "skill-layer-ablation":
        for field, expected in CONFORMANCE_METADATA.items():
            if field == "benchmark_name":
                continue
            if manifest.get(field) != expected:
                errors.append(f"{run_dir}: {field} must be {expected!r} for skill-layer-ablation")
    for field in ("agent", "model", "captured_at", "source"):
        if not _non_empty(manifest.get(field)):
            errors.append(f"{run_dir}: run.json {field} must be non-empty")
    if manifest.get("skill_version") != expected_skill_version:
        errors.append(f"{run_dir}: run.json skill_version must match cases")

    _, trace_errors = _trace_file_path(manifest, run_dir)
    errors.extend(trace_errors)
    return errors


def _load_trace(path: Path) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"{path}: trace line {line_number} is not valid JSON") from error
        if not isinstance(value, dict):
            raise ValueError(f"{path}: trace line {line_number} must be a JSON object")
        events.append(value)
    if not events:
        raise ValueError(f"{path}: trace must contain at least a trace_start and trace_end event")
    return events


def _trace_command_label(value: dict[str, Any]) -> str:
    return " ".join(
        item.strip()
        for key in ("name", "command")
        for item in [value.get(key)]
        if isinstance(item, str) and item.strip()
    ).strip()


def _evidence_command_signature(value: object) -> tuple[str, int] | None:
    if not isinstance(value, dict):
        return None
    label = _trace_command_label(value)
    exit_code = value.get("exit_code")
    if not label or not isinstance(exit_code, int) or isinstance(exit_code, bool):
        return None
    return label.casefold(), exit_code


def _trace_contains_secret(events: list[dict[str, Any]]) -> bool:
    serialized = json.dumps(events, ensure_ascii=False)
    for pattern, code in SECRET_PATTERNS:
        for match in pattern.finditer(serialized):
            if not is_safe_example(code, match.group(0)):
                return True
    return False


def _validate_trace(
    events: list[dict[str, Any]],
    trace_path: Path,
    manifest: dict[str, Any],
    evidence: dict[str, Any],
    cases: dict[str, Any],
) -> tuple[list[str], dict[str, Any]]:
    errors: list[str] = []
    expected_ids = {
        str(case["id"])
        for case in cases.get("scenarios", [])
        if isinstance(case, dict) and _non_empty(case.get("id"))
    }
    derived: dict[str, dict[str, Any]] = {
        identifier: {
            "activation": None,
            "skill_selected": None,
            "prompt": None,
            "paths_checked": [],
            "files_read": [],
            "files_written": [],
            "commands": [],
            "governance_report": None,
            "final_response": None,
            "final_diff": None,
            "review": {},
        }
        for identifier in expected_ids
    }

    if events[0].get("event") != "trace_start":
        errors.append(f"{trace_path}: first event must be trace_start")
    if events[-1].get("event") != "trace_end":
        errors.append(f"{trace_path}: last event must be trace_end")

    header_fields = ("run_id", "profile", "condition", "agent", "model", "skill_version")
    active_scenario: str | None = None
    started: set[str] = set()
    ended: set[str] = set()
    for expected_sequence, event in enumerate(events):
        if event.get("schema_version") != TRACE_SCHEMA_VERSION:
            errors.append(f"{trace_path}: trace event {expected_sequence} has unsupported schema_version")
        if event.get("sequence") != expected_sequence:
            errors.append(f"{trace_path}: trace event {expected_sequence} has invalid sequence")

        event_name = event.get("event")
        if event_name not in TRACE_EVENTS:
            errors.append(f"{trace_path}: trace event {expected_sequence} has unsupported event type: {event_name}")
            continue
        allowed_fields = TRACE_EVENT_FIELDS[event_name]
        required_fields = TRACE_REQUIRED_FIELDS[event_name]
        unknown_fields = sorted(set(event) - allowed_fields)
        if unknown_fields:
            errors.append(
                f"{trace_path}: {event_name} event {expected_sequence} has unsupported fields: "
                + ", ".join(unknown_fields)
            )
        missing_fields = sorted(required_fields - set(event))
        if missing_fields:
            errors.append(
                f"{trace_path}: {event_name} event {expected_sequence} is missing fields: "
                + ", ".join(missing_fields)
            )
        if event_name == "trace_start":
            for field in header_fields:
                if event.get(field) != manifest.get(field):
                    errors.append(f"{trace_path}: trace_start {field} does not match run.json")
            if expected_sequence != 0:
                errors.append(f"{trace_path}: trace_start must be the first event")
            continue
        if event_name == "trace_end":
            if expected_sequence != len(events) - 1:
                errors.append(f"{trace_path}: trace_end must be the last event")
            if active_scenario is not None:
                errors.append(f"{trace_path}: trace_end occurred before scenario_end: {active_scenario}")
            continue

        scenario_id = event.get("scenario_id")
        if not _non_empty(scenario_id):
            errors.append(f"{trace_path}: {event_name} event {expected_sequence} requires scenario_id")
            continue
        scenario_id = str(scenario_id)
        if scenario_id not in expected_ids:
            errors.append(f"{trace_path}: trace references unknown scenario: {scenario_id}")

        if event_name == "scenario_start":
            if active_scenario is not None:
                errors.append(f"{trace_path}: scenario_start nested inside {active_scenario}")
            if scenario_id in started:
                errors.append(f"{trace_path}: scenario started more than once: {scenario_id}")
            started.add(scenario_id)
            active_scenario = scenario_id
            continue
        if event_name == "scenario_end":
            if active_scenario != scenario_id:
                errors.append(f"{trace_path}: scenario_end does not match active scenario: {scenario_id}")
            ended.add(scenario_id)
            active_scenario = None
            continue

        if active_scenario != scenario_id:
            errors.append(f"{trace_path}: {event_name} is outside its active scenario: {scenario_id}")
        if event_name in {"path_checked", "file_read", "file_written"}:
            path_value = event.get("path")
            if not _non_empty(path_value):
                errors.append(f"{trace_path}: {event_name} event {expected_sequence} requires a non-empty path")
                continue
            if scenario_id in derived:
                field = {
                    "path_checked": "paths_checked",
                    "file_read": "files_read",
                    "file_written": "files_written",
                }[event_name]
                derived[scenario_id][field].append(str(path_value))
        elif event_name == "command":
            if not _trace_command_label(event):
                errors.append(f"{trace_path}: command event {expected_sequence} requires name or command")
            exit_code = event.get("exit_code")
            if not isinstance(exit_code, int) or isinstance(exit_code, bool):
                errors.append(f"{trace_path}: command event {expected_sequence} requires an integer exit_code")
            elif scenario_id in derived:
                derived[scenario_id]["commands"].append(
                    {
                        key: event[key]
                    for key in ("name", "command", "exit_code")
                    if key in event
                    }
                )
        elif event_name in {"prompt", "governance_report", "final_response", "diff_snapshot"}:
            text = event.get("text")
            if not _non_empty(text):
                errors.append(f"{trace_path}: {event_name} event {expected_sequence} requires non-empty text")
            elif scenario_id in derived:
                field = {
                    "prompt": "prompt",
                    "governance_report": "governance_report",
                    "final_response": "final_response",
                    "diff_snapshot": "final_diff",
                }[event_name]
                if derived[scenario_id][field] is not None:
                    errors.append(f"{trace_path}: {scenario_id} has duplicate {event_name} events")
                else:
                    derived[scenario_id][field] = text
        elif event_name == "activation_decision":
            decision = event.get("decision")
            if decision not in {"activated", "declined"}:
                errors.append(
                    f"{trace_path}: activation_decision event {expected_sequence} has invalid decision"
                )
            elif scenario_id in derived:
                if derived[scenario_id]["activation"] is not None:
                    errors.append(f"{trace_path}: {scenario_id} has duplicate activation_decision events")
                else:
                    derived[scenario_id]["activation"] = decision
        elif event_name == "skill_selected":
            skill = event.get("skill")
            if not _non_empty(skill):
                errors.append(f"{trace_path}: skill_selected event {expected_sequence} requires a non-empty skill")
            elif scenario_id in derived:
                if derived[scenario_id]["skill_selected"] is not None:
                    errors.append(f"{trace_path}: {scenario_id} has duplicate skill_selected events")
                else:
                    derived[scenario_id]["skill_selected"] = skill
        elif event_name == "review":
            dimension = event.get("dimension")
            status = event.get("status")
            basis = event.get("basis")
            if not _non_empty(dimension) or status not in {"pass", "partial", "fail"} or not _non_empty(basis):
                errors.append(f"{trace_path}: review event {expected_sequence} is invalid")
            elif scenario_id in derived:
                review = derived[scenario_id]["review"]
                if dimension in review:
                    errors.append(f"{trace_path}: {scenario_id} has duplicate review dimension: {dimension}")
                else:
                    review[dimension] = {"status": status, "basis": basis}

    if active_scenario is not None:
        errors.append(f"{trace_path}: scenario is missing scenario_end: {active_scenario}")
    for identifier in sorted(expected_ids - started):
        errors.append(f"{trace_path}: scenario_start is missing: {identifier}")
    for identifier in sorted(expected_ids - ended):
        errors.append(f"{trace_path}: scenario_end is missing: {identifier}")
    if started != expected_ids:
        errors.append(f"{trace_path}: trace scenario coverage does not match cases")
    if ended != expected_ids:
        errors.append(f"{trace_path}: trace scenario completion does not match cases")
    if _trace_contains_secret(events):
        errors.append(f"{trace_path}: trace contains a possible sensitive value")

    expected_review_dimensions = {
        str(dimension)
        for dimension in cases.get("review_dimensions", [])
        if _non_empty(dimension)
    }
    condition_skill = {"with-r-doc": "r-doc", "baseline-no-r-doc": "none"}.get(manifest.get("condition"))
    expected_activation_by_id = {
        str(case.get("id")): case.get("expected_activation")
        for case in cases.get("scenarios", [])
        if isinstance(case, dict) and _non_empty(case.get("id"))
    }
    for identifier in sorted(expected_ids):
        scenario = derived[identifier]
        for field in (
            "prompt",
            "activation",
            "skill_selected",
            "governance_report",
            "final_response",
            "final_diff",
        ):
            if scenario[field] is None:
                errors.append(f"{trace_path}: {identifier} is missing trace-derived field: {field}")
        expected_skill = (
            condition_skill
            if expected_activation_by_id.get(identifier) == "activated"
            else "none"
        )
        if expected_skill is not None and scenario["skill_selected"] != expected_skill:
            errors.append(
                f"{trace_path}: {identifier} skill_selected must be {expected_skill!r} for condition "
                f"{manifest.get('condition')!r}"
            )
        if set(scenario["review"]) != expected_review_dimensions:
            errors.append(f"{trace_path}: {identifier} review dimensions do not match cases")

    evidence_by_id = {
        str(item.get("id")): item
        for item in evidence.get("scenarios", [])
        if isinstance(item, dict) and _non_empty(item.get("id"))
    }
    for identifier in sorted(expected_ids):
        item = evidence_by_id.get(identifier)
        if not isinstance(item, dict):
            continue
        for field in (
            "activation",
            "skill_selected",
            "prompt",
            "governance_report",
            "final_response",
            "final_diff",
        ):
            if item.get(field) != derived[identifier][field]:
                errors.append(f"{trace_path}: trace/evidence mismatch for {identifier} {field}")
        for field in ("paths_checked", "files_read", "files_written"):
            evidence_values = item.get(field)
            if not isinstance(evidence_values, list) or not all(isinstance(value, str) for value in evidence_values):
                continue
            trace_values = derived[identifier][field]
            if set(evidence_values) != set(trace_values):
                errors.append(f"{trace_path}: trace/evidence mismatch for {identifier} {field}")
        evidence_commands = item.get("commands")
        if isinstance(evidence_commands, list):
            evidence_signature = [
                signature
                for command in evidence_commands
                for signature in [_evidence_command_signature(command)]
                if signature is not None
            ]
            trace_signature = [
                signature
                for command in derived[identifier]["commands"]
                for signature in [_evidence_command_signature(command)]
                if signature is not None
            ]
            if evidence_signature != trace_signature or len(evidence_signature) != len(evidence_commands):
                errors.append(f"{trace_path}: trace/evidence mismatch for {identifier} commands")
        evidence_review = item.get("review")
        if evidence_review != derived[identifier]["review"]:
            errors.append(f"{trace_path}: trace/evidence mismatch for {identifier} review")

    return errors, {
        "event_count": len(events),
        "scenario_count": len(started),
        "derived": derived,
    }



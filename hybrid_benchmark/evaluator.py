from __future__ import annotations

import math
import re
from typing import Any

from evaluation.scoring.json_utils import assert_finite_json, strict_json_loads
from evaluation.scoring.schema_validator import validate_output_schema


_NUMBER_RE = re.compile(
    r"[+-]?(?:\d+(?:,\d{3})+|\d+)(?:\.\d*)?(?:[eE][+-]?\d+)?%?"
    r"|[+-]?\.\d+(?:[eE][+-]?\d+)?%?"
)
_WHOLE_NUMBER_RE = re.compile(r"[+-]?(?:\d+(?:,\d{3})+|\d+)(?:\.\d*)?%?|[+-]?\.\d+%?")
_FINAL_ANSWER_PREFIX_RE = re.compile(
    r"(?im)^\s*[*_`~]*\s*final answer\s*[*_`~]*\s*:\s*[*_`~]*"
)


def _first_number(text: str) -> float | None:
    match = _NUMBER_RE.search(text)
    return _parse_number(match.group(0)) if match else None


def _parse_number(value: Any, *, normalize_percentage: bool = False) -> float | None:
    text = str(value).strip().replace(",", "")
    is_percent = text.endswith("%")
    if text.endswith("%"):
        text = text[:-1]
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if is_percent and normalize_percentage:
        return number / 100.0
    return number


def _gold_value(gold_answer: Any) -> Any:
    if isinstance(gold_answer, dict) and "value" in gold_answer:
        return gold_answer["value"]
    return gold_answer


def _top_expected_item(gold_answer: Any) -> Any:
    expected = _gold_value(gold_answer)
    if isinstance(expected, (list, tuple)):
        return expected[0] if expected else None
    return expected


def _final_answer_payload(stdout: str) -> str:
    matches = list(_FINAL_ANSWER_PREFIX_RE.finditer(stdout))
    if not matches:
        return stdout.strip()
    return stdout[matches[-1].end() :].strip()


def _answer_text(result: dict[str, Any]) -> str:
    final_answer = result.get("final_answer")
    if isinstance(final_answer, str) and final_answer.strip():
        return final_answer.strip()
    return _final_answer_payload(str(result.get("stdout", "")).strip())


_MISSING = object()


def _path_value(value: Any, path: str) -> Any:
    current = value
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
            continue
        if isinstance(current, list) and part.isdigit():
            index = int(part)
            if index < len(current):
                current = current[index]
                continue
        return _MISSING
    return current


def _as_float(value: Any, *, normalize_percentage: bool = False) -> float | None:
    return _parse_number(value, normalize_percentage=normalize_percentage)


def _window_bounds(value: Any) -> tuple[str, str] | None:
    if isinstance(value, dict):
        start = value.get("start")
        end = value.get("end")
        if start is not None and end is not None:
            return str(start), str(end)
    if isinstance(value, list) and len(value) >= 2:
        return str(value[0]), str(value[1])
    return None


def _numeric_tolerance(expected_number: float, spec: dict[str, Any]) -> float | None:
    relative_tolerance = _as_float(spec.get("relative_tolerance", 0.0))
    absolute_tolerance = _as_float(spec.get("absolute_tolerance", 0.0))
    if (
        relative_tolerance is None
        or absolute_tolerance is None
        or relative_tolerance < 0
        or absolute_tolerance < 0
    ):
        return None
    tolerance = max(
        abs(expected_number) * relative_tolerance,
        absolute_tolerance,
        1e-9,
    )
    return tolerance if math.isfinite(tolerance) else None


def _exact_specs(task: dict[str, Any]) -> list[dict[str, Any]]:
    gold_answer = task.get("gold_answer")
    if not isinstance(gold_answer, dict):
        return []
    return [spec for spec in gold_answer.get("exact_answers") or [] if isinstance(spec, dict)]


def _type_sensitive_equal(observed: Any, expected: Any) -> bool:
    if type(observed) is not type(expected):
        return False
    if isinstance(expected, dict):
        return observed.keys() == expected.keys() and all(
            _type_sensitive_equal(observed[key], value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return len(observed) == len(expected) and all(
            _type_sensitive_equal(left, right) for left, right in zip(observed, expected)
        )
    return observed == expected


def _exact_failures(parsed: Any, specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    failures: list[dict[str, Any]] = []
    for spec in specs:
        path = str(spec.get("path") or "")
        if "expected" not in spec:
            failures.append(
                _raw_json_issue(
                    "selection",
                    status="fail",
                    failure_type="invalid_gold",
                    path=path,
                    reason=f"exact gold expected missing: {path}",
                )
            )
            continue
        expected = spec["expected"]
        try:
            assert_finite_json(expected)
        except ValueError:
            failures.append(
                _raw_json_issue(
                    "selection",
                    status="fail",
                    failure_type="invalid_gold",
                    path=path,
                    reason=f"invalid exact gold expected: {path}",
                )
            )
            continue
        observed = _path_value(parsed, path)
        if observed is _MISSING:
            reason = f"selection path missing: {path}"
        elif not _type_sensitive_equal(observed, expected):
            reason = (
                f"selection mismatch at {path}: "
                f"expected {expected!r}, observed {observed!r}"
            )
        else:
            continue
        failures.append(
            _raw_json_issue(
                "selection",
                status="fail",
                failure_type="selection_mismatch",
                path=path,
                reason=reason,
            )
        )
    return failures


def _configured_alias_paths(task: dict[str, Any], spec: dict[str, Any]) -> list[str]:
    aliases: list[str] = []
    raw_aliases = spec.get("aliases")
    if isinstance(raw_aliases, str):
        aliases.append(raw_aliases)
    elif isinstance(raw_aliases, list):
        aliases.extend(str(item) for item in raw_aliases if str(item).strip())

    validation = task.get("validation") or {}
    alias_map = validation.get("semantic_aliases") if isinstance(validation, dict) else None
    if isinstance(alias_map, dict):
        for key in (str(spec.get("path") or ""), str(spec.get("name") or "")):
            raw = alias_map.get(key)
            if isinstance(raw, str):
                aliases.append(raw)
            elif isinstance(raw, list):
                aliases.extend(str(item) for item in raw if str(item).strip())
    return sorted({path for path in aliases if path})


def _semantic_alias_review_issue(
    task: dict[str, Any],
    parsed: Any,
    spec: dict[str, Any],
    *,
    expected_number: float | None,
    normalize_percentage: bool,
) -> dict[str, Any] | None:
    validation = task.get("validation") or {}
    if not isinstance(validation, dict) or not validation.get("semantic_alias_review"):
        return None
    if expected_number is None:
        return None
    tolerance = _numeric_tolerance(expected_number, spec)
    if tolerance is None:
        return None
    for alias_path in _configured_alias_paths(task, spec):
        observed = _path_value(parsed, alias_path)
        if observed is _MISSING:
            continue
        observed_number = _as_float(observed, normalize_percentage=normalize_percentage)
        if observed_number is None:
            continue
        if abs(observed_number - expected_number) <= tolerance:
            path = str(spec.get("path") or "")
            return _raw_json_issue(
                "numeric",
                status="needs_review",
                failure_type="semantic_alias_review",
                path=path,
                reason=(
                    "semantic alias candidate: "
                    f"{alias_path} matches expected value for missing strict path {path}"
                ),
            )
    return None


def _failure_score(
    task: dict[str, Any],
    *,
    reason: str,
    failure_type: str,
    failure_types: list[str] | None = None,
) -> dict[str, Any]:
    score = {
        "task_id": task.get("task_id"),
        "status": "fail",
        "reason": reason,
        "failure_type": failure_type,
    }
    if failure_types is not None:
        score["failure_types"] = failure_types
    return score


def _raw_json_issue(
    component: str,
    *,
    status: str,
    failure_type: str,
    reason: str,
    path: str = "$",
) -> dict[str, Any]:
    return {
        "component": component,
        "failure_type": failure_type,
        "path": path,
        "reason": reason,
        "status": status,
    }


def _numeric_specs(task: dict[str, Any]) -> list[dict[str, Any]]:
    gold_answer = task.get("gold_answer")
    if not isinstance(gold_answer, dict):
        return []
    return [spec for spec in gold_answer.get("numeric_answers") or [] if isinstance(spec, dict)]


def _numeric_failures(
    task: dict[str, Any],
    parsed: Any,
    specs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    failures: list[dict[str, Any]] = []

    for spec in specs:
        path = str(spec.get("path") or "")
        observed = _path_value(parsed, path)
        normalize_percentage = bool(spec.get("normalize_percentage"))
        expected_number = _as_float(spec.get("expected"), normalize_percentage=normalize_percentage)
        if expected_number is None:
            failures.append(
                _raw_json_issue(
                    "numeric",
                    status="fail",
                    failure_type="invalid_gold",
                    path=path,
                    reason=f"invalid numeric gold expected: {path}",
                )
            )
            continue
        tolerance = _numeric_tolerance(expected_number, spec)
        if tolerance is None:
            failures.append(
                _raw_json_issue(
                    "numeric",
                    status="fail",
                    failure_type="invalid_gold",
                    path=path,
                    reason=f"invalid numeric gold tolerance: {path}",
                )
            )
            continue
        if observed is _MISSING:
            alias_issue = _semantic_alias_review_issue(
                task,
                parsed,
                spec,
                expected_number=expected_number,
                normalize_percentage=normalize_percentage,
            )
            if alias_issue is not None:
                failures.append(alias_issue)
                continue
            failures.append(
                _raw_json_issue(
                    "numeric",
                    status="fail",
                    failure_type="numeric_mismatch",
                    path=path,
                    reason=f"numeric path missing: {path}",
                )
            )
            continue
        observed_number = _as_float(observed, normalize_percentage=normalize_percentage)
        if observed_number is None:
            failures.append(
                _raw_json_issue(
                    "numeric",
                    status="fail",
                    failure_type="numeric_mismatch",
                    path=path,
                    reason=f"numeric value not parseable: {path}",
                )
            )
            continue
        if abs(observed_number - expected_number) > tolerance:
            failures.append(
                _raw_json_issue(
                    "numeric",
                    status="fail",
                    failure_type="numeric_mismatch",
                    path=path,
                    reason=(
                        f"numeric mismatch at {path}: "
                        f"expected {expected_number}, observed {observed_number}"
                    ),
                )
            )

    return failures


def _temporal_specs(task: dict[str, Any]) -> list[dict[str, Any]]:
    gold_answer = task.get("gold_answer")
    if not isinstance(gold_answer, dict):
        return []
    temporal = gold_answer.get("temporal")
    window_specs = temporal.get("windows") if isinstance(temporal, dict) else []
    return [spec for spec in window_specs or [] if isinstance(spec, dict)]


def _temporal_failures(parsed: Any, specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    failures: list[dict[str, Any]] = []
    for spec in specs:
        path = str(spec.get("path") or "")
        observed = _path_value(parsed, path)
        bounds = None if observed is _MISSING else _window_bounds(observed)
        expected = (str(spec.get("expected_start")), str(spec.get("expected_end")))
        if bounds != expected:
            failures.append(
                _raw_json_issue(
                    "temporal",
                    status="fail",
                    failure_type="temporal_window_mismatch",
                    path=path,
                    reason=(
                        f"temporal mismatch at {path}: "
                        f"expected {expected[0]}..{expected[1]}"
                    ),
                )
            )

    return failures


def _flatten_text(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, dict):
        terms: list[str] = []
        for key, item in value.items():
            terms.append(str(key))
            terms.extend(_flatten_text(item))
        return terms
    if isinstance(value, (list, tuple, set)):
        terms = []
        for item in value:
            terms.extend(_flatten_text(item))
        return terms
    return [str(value)]


def _evidence_requirements(task: dict[str, Any]) -> tuple[list[str], list[str]]:
    tables: list[str] = []
    columns: list[str] = []
    candidates: list[Any] = []
    gold_answer = task.get("gold_answer")
    if isinstance(gold_answer, dict):
        candidates.append(gold_answer.get("evidence"))
    candidates.extend(task.get("gold_evidence") or [])
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        for value in candidate.get("required_tables") or []:
            tables.append(str(value))
        for value in candidate.get("required_columns") or []:
            columns.append(str(value))
    return sorted(set(tables)), sorted(set(columns))


def _contains_evidence_term(haystack: str, term: str) -> bool:
    normalized = term.strip().lower()
    if not normalized:
        return True
    if re.fullmatch(r"[a-z0-9_]+", normalized):
        return re.search(rf"(?<![a-z0-9_]){re.escape(normalized)}(?![a-z0-9_])", haystack) is not None
    return normalized in haystack


def _structured_evidence_text(evidence: Any, keys: tuple[str, ...]) -> str | None:
    if not isinstance(evidence, list):
        return None
    values: list[str] = []
    found_structured_key = False
    for item in evidence:
        if not isinstance(item, dict):
            continue
        for key in keys:
            if key not in item:
                continue
            found_structured_key = True
            values.extend(_flatten_text(item[key]))
    if not found_structured_key:
        return None
    return "\n".join(values).lower()


def _evidence_failures(
    parsed: Any,
    required_tables: list[str],
    required_columns: list[str],
) -> list[dict[str, Any]]:
    evidence = parsed.get("evidence") if isinstance(parsed, dict) else None
    legacy_haystack = "\n".join(_flatten_text(evidence)).lower()
    table_haystack = _structured_evidence_text(evidence, ("table", "tables"))
    column_haystack = _structured_evidence_text(evidence, ("column", "columns"))
    missing_tables = [
        term
        for term in required_tables
        if not _contains_evidence_term(
            legacy_haystack if table_haystack is None else table_haystack,
            term,
        )
    ]
    missing_columns = [
        term
        for term in required_columns
        if not _contains_evidence_term(
            legacy_haystack if column_haystack is None else column_haystack,
            term,
        )
    ]
    if not missing_tables and not missing_columns:
        return []
    details = []
    if missing_tables:
        details.append(f"tables: {', '.join(missing_tables)}")
    if missing_columns:
        details.append(f"columns: {', '.join(missing_columns)}")
    reason = f"evidence missing required terms: {'; '.join(details)}"
    failures = []
    if missing_tables:
        failures.append(
            _raw_json_issue(
                "evidence",
                status="fail",
                failure_type="evidence_table_mismatch",
                path="evidence",
                reason=reason,
            )
        )
    if missing_columns:
        failures.append(
            _raw_json_issue(
                "evidence",
                status="fail",
                failure_type="evidence_column_mismatch",
                path="evidence",
                reason=reason,
            )
        )
    return failures


def _expected_output_schema(task: dict[str, Any]) -> dict[str, Any] | None:
    schema = task.get("expected_output_schema")
    if isinstance(schema, dict):
        return schema
    input_context = task.get("input_context") or {}
    schema = input_context.get("expected_output_schema") if isinstance(input_context, dict) else None
    return schema if isinstance(schema, dict) else None


def _schema_failures(answer_text: str, schema: dict[str, Any]) -> list[dict[str, Any]]:
    result = validate_output_schema(answer_text, schema, output_mode="raw_json")
    if result.get("schema_pass"):
        return []

    failures: list[dict[str, Any]] = []
    for result_key, label in (
        ("missing_required_keys", "missing required"),
        ("wrong_type_fields", "wrong type"),
        ("extra_fields", "extra field"),
    ):
        for path in result.get(result_key) or []:
            failures.append(
                _raw_json_issue(
                    "schema",
                    status="fail",
                    failure_type="schema_mismatch",
                    path=str(path),
                    reason=f"schema validation failed: {label}: {path}",
                )
            )
    for error in result.get("other_errors") or []:
        failures.append(
            _raw_json_issue(
                "schema",
                status="fail",
                failure_type="schema_mismatch",
                reason=f"schema validation failed: {error}",
            )
        )
    if result.get("parse_error"):
        failures.append(
            _raw_json_issue(
                "schema",
                status="fail",
                failure_type="schema_mismatch",
                reason=f"schema validation failed: {result['parse_error']}",
            )
        )
    if not failures:
        failures.append(
            _raw_json_issue(
                "schema",
                status="fail",
                failure_type="schema_mismatch",
                reason="schema validation failed",
            )
        )
    return failures


def _component_status(failures: list[dict[str, Any]]) -> str:
    statuses = {failure["status"] for failure in failures}
    if "fail" in statuses:
        return "fail"
    if "needs_review" in statuses:
        return "needs_review"
    return "pass"


def _finalize_raw_json_score(
    task: dict[str, Any],
    *,
    components: dict[str, dict[str, str]],
    failures: list[dict[str, Any]],
    pass_reason: str,
) -> dict[str, Any]:
    component_statuses = [component["status"] for component in components.values()]
    if "fail" in component_statuses:
        status = "fail"
    elif "needs_review" in component_statuses:
        status = "needs_review"
    else:
        status = "pass"

    failure_types = list(dict.fromkeys(failure["failure_type"] for failure in failures))
    score: dict[str, Any] = {
        "task_id": task.get("task_id"),
        "status": status,
        "failure_types": failure_types,
        "failures": failures,
        "components": components,
    }
    if status == "pass":
        score["reason"] = pass_reason
        return score

    primary = next(failure for failure in failures if failure["status"] == status)
    score["failure_type"] = primary["failure_type"]
    score["reason"] = primary["reason"]
    return score


def _evaluate_raw_json_components(task: dict[str, Any], answer_text: str) -> dict[str, Any]:
    components: dict[str, dict[str, str]] = {}
    try:
        parsed = strict_json_loads(answer_text)
    except ValueError:
        failure = _raw_json_issue(
            "parse",
            status="fail",
            failure_type="parse_mismatch",
            reason="final answer is not raw JSON",
        )
        components["parse"] = {"status": "fail"}
        for component in ("schema", "selection", "numeric", "temporal", "evidence"):
            components[component] = {"status": "not_evaluated"}
        return _finalize_raw_json_score(
            task,
            components=components,
            failures=[failure],
            pass_reason="raw JSON parsed",
        )

    components["parse"] = {"status": "pass"}
    failures: list[dict[str, Any]] = []

    schema = _expected_output_schema(task)
    if not schema:
        components["schema"] = {"status": "not_applicable"}
    else:
        schema_failures = _schema_failures(answer_text, schema)
        failures.extend(schema_failures)
        components["schema"] = {"status": _component_status(schema_failures)}

    exact_specs = _exact_specs(task)
    if exact_specs:
        exact_failures = _exact_failures(parsed, exact_specs)
        failures.extend(exact_failures)
        components["selection"] = {"status": _component_status(exact_failures)}
    else:
        components["selection"] = {"status": "not_applicable"}

    numeric_specs = _numeric_specs(task)
    if numeric_specs:
        numeric_failures = _numeric_failures(task, parsed, numeric_specs)
        failures.extend(numeric_failures)
        components["numeric"] = {"status": _component_status(numeric_failures)}
    else:
        components["numeric"] = {"status": "not_applicable"}

    temporal_specs = _temporal_specs(task)
    if temporal_specs:
        temporal_failures = _temporal_failures(parsed, temporal_specs)
        failures.extend(temporal_failures)
        components["temporal"] = {"status": _component_status(temporal_failures)}
    else:
        components["temporal"] = {"status": "not_applicable"}

    required_tables, required_columns = _evidence_requirements(task)
    if required_tables or required_columns:
        evidence_failures = _evidence_failures(parsed, required_tables, required_columns)
        failures.extend(evidence_failures)
        components["evidence"] = {"status": _component_status(evidence_failures)}
    else:
        components["evidence"] = {"status": "not_applicable"}

    has_structured_specs = bool(
        exact_specs or numeric_specs or temporal_specs or required_tables or required_columns
    )
    return _finalize_raw_json_score(
        task,
        components=components,
        failures=failures,
        pass_reason=(
            "raw JSON structured specs matched" if has_structured_specs else "raw JSON parsed"
        ),
    )


def _normalize_option_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value).strip().lower())


def _matched_multiple_choice_option(text: str, options: list[Any]) -> str | None:
    normalized_text = _normalize_option_text(text).strip("`*_ \n\t.。:：")
    matches = [
        _normalize_option_text(option)
        for option in options
        if _normalize_option_text(option) == normalized_text
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def _question_type(task: dict[str, Any]) -> str:
    return _normalize_option_text((task.get("input_context") or {}).get("question_type"))


def _score_multiple_choice_free_form(task: dict[str, Any], answer_text: str) -> dict[str, Any] | None:
    input_context = task.get("input_context") or {}
    options = input_context.get("options") or []
    if _question_type(task) not in {"binary", "multiple-choice", "multiple_choice"} or not isinstance(options, list):
        return None

    observed = _matched_multiple_choice_option(answer_text, options)
    expected = _normalize_option_text(_gold_value(task.get("gold_answer")))
    if observed is None or not expected:
        return None
    if observed == expected:
        return {
            "task_id": task.get("task_id"),
            "status": "pass",
            "reason": "multiple-choice option matched",
        }
    return {
        "task_id": task.get("task_id"),
        "status": "fail",
        "reason": "multiple-choice option mismatch",
    }


_NUMBER_WORDS = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}


def _leading_yes_no(value: Any) -> str | None:
    text = _normalize_option_text(value).strip("`*_ \n\t.。:：")
    if re.match(r"^yes\b", text):
        return "yes"
    if re.match(r"^no\b", text):
        return "no"
    return None


def _score_yes_no_free_form(task: dict[str, Any], answer_text: str) -> dict[str, Any] | None:
    expected = _leading_yes_no(_gold_value(task.get("gold_answer")))
    observed = _leading_yes_no(answer_text)
    if expected is None or observed is None:
        return None
    return {
        "task_id": task.get("task_id"),
        "status": "pass" if observed == expected else "fail",
        "reason": "yes-no label matched" if observed == expected else "yes-no label mismatch",
    }


def _count_from_text(value: Any) -> int | None:
    text = _normalize_option_text(value)
    patterns = [
        r"\b(?:there (?:were|are|was|is)|there'?s)\s+(?P<count>\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten)\b",
        r"^\s*(?P<count>\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten)\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        raw = match.group("count")
        if raw.isdigit():
            return int(raw)
        return _NUMBER_WORDS.get(raw)
    return None


def _score_count_free_form(task: dict[str, Any], answer_text: str) -> dict[str, Any] | None:
    if "how many" not in _normalize_option_text(task.get("question")):
        return None
    expected = _count_from_text(_gold_value(task.get("gold_answer")))
    observed = _count_from_text(answer_text)
    if expected is None or observed is None:
        return None
    return {
        "task_id": task.get("task_id"),
        "status": "pass" if observed == expected else "fail",
        "reason": "count answer matched" if observed == expected else "count answer mismatch",
    }


def _score_scalar_answer(task: dict[str, Any], answer_text: str) -> dict[str, Any] | None:
    expected = _gold_value(task.get("gold_answer"))
    if expected is None or isinstance(expected, (dict, list, tuple)):
        return None
    normalized_expected = _normalize_option_text(expected)
    normalized_answer = _normalize_option_text(answer_text).strip(" .。:：")
    if not normalized_expected or not normalized_answer:
        return None
    expected_number = _parse_number(expected)
    observed_number_match = _WHOLE_NUMBER_RE.fullmatch(normalized_answer)
    if expected_number is not None and observed_number_match is not None:
        observed_number = _parse_number(normalized_answer)
        if observed_number is None:
            return None
        tolerance = float(
            task.get("validation", {}).get(
                "numeric_tolerance",
                max(abs(expected_number) * 0.01, 1e-6),
            )
        )
        if abs(observed_number - expected_number) <= tolerance:
            return {"task_id": task.get("task_id"), "status": "pass", "reason": "scalar numeric matched"}
        return {"task_id": task.get("task_id"), "status": "fail", "reason": "scalar numeric mismatch"}
    if normalized_answer == normalized_expected:
        return {"task_id": task.get("task_id"), "status": "pass", "reason": "scalar answer matched"}
    return None


def _flatten_interval_values(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, dict):
        terms: list[str] = []
        for item in value.values():
            terms.extend(_flatten_interval_values(item))
        return terms
    if isinstance(value, (list, tuple)):
        terms = []
        for item in value:
            terms.extend(_flatten_interval_values(item))
        return terms
    text = str(value).strip()
    return [text] if text else []


def _interval_terms(task: dict[str, Any]) -> list[str]:
    gold_answer = task.get("gold_answer")
    if isinstance(gold_answer, dict):
        terms = []
        for key, value in gold_answer.items():
            if "window" in str(key).lower() or "interval" in str(key).lower():
                terms.extend(_flatten_interval_values(value))
    else:
        terms = _flatten_interval_values(gold_answer)
    for evidence in task.get("gold_evidence") or []:
        if isinstance(evidence, dict):
            terms.extend(_flatten_interval_values(evidence.get("value")))
        else:
            terms.extend(_flatten_interval_values(evidence))
    return sorted({term for term in terms if term})


def _normalize_sql(value: Any) -> str:
    if isinstance(value, list):
        value = " ".join(str(item) for item in value)
    return re.sub(r"\s+", " ", str(value).strip().rstrip(";").lower())


def _gold_sql_candidates(task: dict[str, Any]) -> list[str]:
    candidates: list[str] = []
    for key in ("gold_answer", "gold_program"):
        value = task.get(key)
        if not value:
            continue
        if isinstance(value, list):
            candidates.extend(str(item) for item in value if str(item).strip())
        else:
            candidates.append(str(value))
    return [_normalize_sql(candidate) for candidate in candidates if _normalize_sql(candidate)]


def evaluate_one(task: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    contract = task.get("answer_contract", "unknown")
    answer_text = _answer_text(result)
    task_id = task.get("task_id")
    run_status = result.get("run_status")
    if run_status and run_status != "ok":
        run_error = str(result.get("run_error") or run_status)
        return {
            "task_id": task_id,
            "status": "fail",
            "reason": f"runner failed: {run_error}",
        }

    if contract == "numeric":
        observed = _first_number(answer_text)
        expected_raw = _gold_value(task.get("gold_answer"))
        expected = _as_float(expected_raw)
        tolerance = _as_float(task.get("validation", {}).get("numeric_tolerance", 0.0))
        if expected is None or tolerance is None:
            return _failure_score(
                task,
                reason="gold_answer or numeric_tolerance is not finite numeric",
                failure_type="invalid_gold",
            )
        if observed is not None and abs(observed - expected) <= tolerance:
            return {
                "task_id": task_id,
                "status": "pass",
                "reason": "numeric within tolerance",
            }
        return _failure_score(
            task,
            reason="numeric outside tolerance",
            failure_type="numeric_mismatch",
        )

    if contract == "raw_json":
        return _evaluate_raw_json_components(task, answer_text)

    if contract == "ranked_list":
        expected = _top_expected_item(task.get("gold_answer"))
        if expected is not None and str(expected).lower() in answer_text.lower():
            return {
                "task_id": task_id,
                "status": "pass",
                "reason": "top expected item found",
            }
        return {
            "task_id": task_id,
            "status": "fail",
            "reason": "top expected item missing",
        }

    if contract == "interval":
        terms = [term.lower() for term in _interval_terms(task)]
        if terms and all(term in answer_text.lower() for term in terms):
            return {
                "task_id": task_id,
                "status": "pass",
                "reason": "interval evidence matched",
            }
        return {
            "task_id": task_id,
            "status": "needs_review",
            "reason": "interval evidence not fully matched",
        }

    if contract == "sql":
        observed_sql = _normalize_sql(answer_text)
        candidates = _gold_sql_candidates(task)
        if candidates and observed_sql in candidates:
            return {"task_id": task_id, "status": "pass", "reason": "sql normalized exact match"}
        return {
            "task_id": task_id,
            "status": "needs_review",
            "reason": "sql execution evaluator not wired",
        }

    if contract == "free_form":
        multiple_choice_score = _score_multiple_choice_free_form(task, answer_text)
        if multiple_choice_score is not None:
            return multiple_choice_score
        yes_no_score = _score_yes_no_free_form(task, answer_text)
        if yes_no_score is not None:
            return yes_no_score
        count_score = _score_count_free_form(task, answer_text)
        if count_score is not None:
            return count_score
        scalar_score = _score_scalar_answer(task, answer_text)
        if scalar_score is not None:
            return scalar_score

    return {
        "task_id": task_id,
        "status": "needs_review",
        "reason": "free-form heuristic review",
    }

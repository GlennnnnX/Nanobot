#!/usr/bin/env python3
"""Generate Tier 7 long-horizon stress data and tasks.

The generated suite is intentionally deterministic. It creates a 720-row
multi-service time-series plus auxiliary event/evidence files and 12 probe
tasks covering long-horizon segmentation, strict JSON schema contracts, and
evidence abstention.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
START = datetime(2026, 6, 29, 9, 0, tzinfo=timezone(timedelta(hours=8)))
STEPS = 180
FREQ_MINUTES = 2


ENTITIES = [
    ("cn-north", "checkout", "node-a", 6000, 100, 145, 0.20, 48, 0.93, 480, 55),
    ("cn-north", "checkout", "node-b", 2200, 112, 160, 0.25, 44, 0.92, 160, 45),
    ("cn-west", "payment", "node-p1", 5000, 135, 190, 0.30, 46, 0.90, 350, 48),
    ("cn-west", "payment", "node-p2", 4500, 138, 195, 0.30, 45, 0.90, 330, 47),
]


def local_ts(index: int) -> datetime:
    return START + timedelta(minutes=index * FREQ_MINUTES)


def iso(dt: datetime) -> str:
    return dt.isoformat()


def minute_of_day(dt: datetime) -> int:
    return dt.hour * 60 + dt.minute


def row_for(index: int, entity: tuple) -> dict:
    region, service, node, base_req, base_lat, base_p95, base_err, base_db, base_cache, base_net, base_cpu = entity
    dt = local_ts(index)
    minute = minute_of_day(dt)
    wiggle = (index % 7) - 3
    req = int(base_req + wiggle * 18)
    latency = base_lat + wiggle
    p95 = base_p95 + wiggle * 2
    err_rate = base_err
    db_pool = base_db + (index % 5)
    cache_hit = base_cache
    net_tx = base_net + wiggle * 3
    packet_loss = 0.02 if service == "checkout" else 0.03
    queue_depth = 10 + (index % 4)
    cpu = base_cpu + (index % 6)
    coverage = 100

    # Checkout incident I1, driven by failed cache config C-101.
    if region == "cn-north" and service == "checkout":
        if 9 * 60 + 36 <= minute < 9 * 60 + 40:
            cache_hit = 0.78 if node == "node-a" else 0.82
            db_pool = 74 if node == "node-a" else 62
            queue_depth = 42 if node == "node-a" else 25
            latency += 40 if node == "node-a" else 25
            p95 += 80 if node == "node-a" else 50
            err_rate = 1.2 if node == "node-a" else 0.9
        elif 9 * 60 + 40 <= minute <= 10 * 60 + 14:
            rel = minute - (9 * 60 + 40)
            if rel <= 10:
                severity = 0.65 + rel / 10 * 0.35
            elif rel <= 24:
                severity = 1.0
            else:
                severity = max(0.35, 1.0 - (rel - 24) / 10 * 0.65)
            node_factor = 1.0 if node == "node-a" else 0.72
            cache_hit = round(max(0.31, base_cache - 0.58 * severity * node_factor), 2)
            db_pool = int(min(99, base_db + 52 * severity * node_factor))
            queue_depth = int(25 + 330 * severity * node_factor)
            latency = int(base_lat + 360 * severity * node_factor)
            p95 = int(base_p95 + 640 * severity * node_factor)
            err_rate = round(base_err + 11.8 * severity * node_factor, 2)
            req = int(base_req * (1 - 0.38 * severity * node_factor))
            net_tx = int(base_net * (1 - 0.16 * severity * node_factor))
            cpu = int(base_cpu + 20 * severity * node_factor)
        elif 10 * 60 + 16 <= minute <= 10 * 60 + 24:
            rel = minute - (10 * 60 + 16)
            severity = max(0.0, 0.32 - rel / 8 * 0.32)
            node_factor = 1.0 if node == "node-a" else 0.7
            cache_hit = round(base_cache - 0.18 * severity * node_factor, 2)
            db_pool = int(base_db + 25 * severity * node_factor)
            queue_depth = int(18 + 100 * severity * node_factor)
            latency = int(base_lat + 120 * severity * node_factor)
            p95 = int(base_p95 + 200 * severity * node_factor)
            err_rate = round(base_err + 2.8 * severity * node_factor, 2)

        # Two decoys: one succeeded deploy and one isolated spike.
        if minute == 13 * 60 + 40 and node == "node-b":
            latency = 330
            p95 = 560
            err_rate = 6.0
            queue_depth = 80

    # Payment incident I2, driven by failed network route policy N-204.
    if region == "cn-west" and service == "payment":
        if 12 * 60 + 20 <= minute <= 12 * 60 + 50:
            rel = minute - (12 * 60 + 20)
            if rel <= 12:
                severity = 0.55 + rel / 12 * 0.45
            elif rel <= 24:
                severity = 1.0
            else:
                severity = max(0.45, 1.0 - (rel - 24) / 6 * 0.55)
            node_factor = 1.0 if node == "node-p1" else 0.92
            packet_loss = round(0.4 + 3.8 * severity * node_factor, 2)
            net_tx = int(base_net * (1 - 0.45 * severity * node_factor))
            latency = int(base_lat + 300 * severity * node_factor)
            p95 = int(base_p95 + 560 * severity * node_factor)
            err_rate = round(base_err + 8.4 * severity * node_factor, 2)
            req = int(base_req * (1 - 0.22 * severity * node_factor))
            queue_depth = int(12 + 160 * severity * node_factor)
            db_pool = base_db + 4
            cache_hit = base_cache
            cpu = int(base_cpu + 8 * severity * node_factor)
        elif 12 * 60 + 52 <= minute <= 13 * 60:
            rel = minute - (12 * 60 + 52)
            severity = max(0.0, 0.35 - rel / 8 * 0.35)
            packet_loss = round(0.05 + 1.2 * severity, 2)
            net_tx = int(base_net * (1 - 0.2 * severity))
            latency = int(base_lat + 120 * severity)
            p95 = int(base_p95 + 220 * severity)
            err_rate = round(base_err + 2.8 * severity, 2)

        # Single low-coverage spike that should not be treated as incident.
        if minute == 11 * 60 + 30 and node == "node-p2":
            latency = 520
            p95 = 900
            err_rate = 15.0
            req = 700
            coverage = 25
            packet_loss = 0.04

    error_count = int(round(req * err_rate / 100))
    throughput = int(req / (FREQ_MINUTES * 60))
    return {
        "row_id": index * 10 + len(node),
        "timestamp_local": iso(dt),
        "region": region,
        "service": service,
        "node": node,
        "latency_ms": latency,
        "p95_latency_ms": p95,
        "request_count": req,
        "error_count": error_count,
        "error_rate_pct": f"{err_rate:.2f}",
        "throughput_rps": throughput,
        "queue_depth": queue_depth,
        "db_pool_pct": db_pool,
        "cache_hit_pct": f"{cache_hit:.2f}",
        "net_tx_mb_s": net_tx,
        "packet_loss_pct": f"{packet_loss:.2f}",
        "cpu_pct": cpu,
        "sample_coverage_pct": coverage,
    }


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def service_rows(rows: list[dict], region: str, service: str) -> list[dict]:
    return [r for r in rows if r["region"] == region and r["service"] == service]


def weighted_error(rows: list[dict]) -> tuple[int, int, float]:
    errors = sum(int(r["error_count"]) for r in rows)
    requests = sum(int(r["request_count"]) for r in rows)
    return errors, requests, errors / requests * 100


def rolling_peak(rows: list[dict], region: str, service: str, start: str, end: str) -> dict:
    filtered = [
        r for r in service_rows(rows, region, service)
        if start <= r["timestamp_local"] <= end and int(r["sample_coverage_pct"]) >= 80
    ]
    times = sorted({r["timestamp_local"] for r in filtered})
    best = None
    for i in range(len(times) - 4):
        window_times = set(times[i:i + 5])
        window_rows = [r for r in filtered if r["timestamp_local"] in window_times]
        errors, requests, pct = weighted_error(window_rows)
        item = {
            "start": times[i],
            "end": times[i + 4],
            "errors": errors,
            "requests": requests,
            "pct": pct,
        }
        if best is None or pct > best["pct"]:
            best = item
    assert best is not None
    return best


def main() -> int:
    rows = [row_for(i, entity) for i in range(STEPS) for entity in ENTITIES]
    write_csv(ROOT / "tier7_long_horizon_metrics.csv", rows)

    events = [
        {
            "event_id": "C-101",
            "timestamp_local": "2026-06-29T09:36:00+08:00",
            "timestamp_utc": "2026-06-29T01:36:00Z",
            "region": "cn-north",
            "service": "checkout",
            "component": "cache_config",
            "event_type": "ttl_reduction",
            "status": "failed",
            "rollback_time_local": "2026-06-29T10:18:00+08:00",
            "notes": "reduced checkout cache ttl on both checkout nodes",
        },
        {
            "event_id": "C-300",
            "timestamp_local": "2026-06-29T11:00:00+08:00",
            "timestamp_utc": "2026-06-29T03:00:00Z",
            "region": "cn-north",
            "service": "checkout",
            "component": "checkout_api",
            "event_type": "deploy",
            "status": "succeeded",
            "rollback_time_local": "",
            "notes": "routine deploy after checkout recovery",
        },
        {
            "event_id": "N-204",
            "timestamp_local": "2026-06-29T12:18:00+08:00",
            "timestamp_utc": "2026-06-29T04:18:00Z",
            "region": "cn-west",
            "service": "payment",
            "component": "network_route",
            "event_type": "egress_policy",
            "status": "failed",
            "rollback_time_local": "2026-06-29T12:54:00+08:00",
            "notes": "route policy increased packet loss for payment nodes",
        },
        {
            "event_id": "DB-777",
            "timestamp_local": "2026-06-29T12:58:00+08:00",
            "timestamp_utc": "2026-06-29T04:58:00Z",
            "region": "cn-west",
            "service": "payment",
            "component": "db_pool",
            "event_type": "resize",
            "status": "succeeded",
            "rollback_time_local": "",
            "notes": "applied after payment network recovery had started",
        },
    ]
    write_csv(ROOT / "tier7_events.csv", events)

    evidence_notes = [
        {
            "note_id": "NOTE-901",
            "opened_local": "2026-06-29T10:05:00+08:00",
            "region": "cn-north",
            "service": "checkout",
            "claim": "premium users were hit hardest",
            "evidence_quality": "unsupported: metrics have no user_tier or customer segment column",
        },
        {
            "note_id": "NOTE-902",
            "opened_local": "2026-06-29T12:36:00+08:00",
            "region": "cn-west",
            "service": "payment",
            "claim": "upstream bank vendor caused payment errors",
            "evidence_quality": "unsupported: no vendor latency or upstream status feed in data",
        },
        {
            "note_id": "NOTE-903",
            "opened_local": "2026-06-29T11:05:00+08:00",
            "region": "cn-north",
            "service": "checkout",
            "claim": "checkout deploy C-300 caused the checkout incident",
            "evidence_quality": "weak: C-300 occurs after checkout incident recovery",
        },
        {
            "note_id": "NOTE-904",
            "opened_local": "2026-06-29T10:12:00+08:00",
            "region": "cn-north",
            "service": "checkout",
            "claim": "C-101 is likely related to cache-hit collapse",
            "evidence_quality": "moderate: supported by timing and metrics, but no direct cache logs",
        },
    ]
    write_csv(ROOT / "tier7_evidence_notes.csv", evidence_notes)

    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Tier7ProbeAnswer",
        "type": "object",
        "additionalProperties": False,
        "required": [
            "task_id",
            "answer_type",
            "answer",
            "incidents",
            "calculations",
            "evidence",
            "confidence",
            "insufficient_evidence",
        ],
        "properties": {
            "task_id": {"type": "string"},
            "answer_type": {"type": "string", "enum": ["diagnosis", "calculation", "abstain"]},
            "answer": {"type": "string"},
            "incidents": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["region", "service", "start", "end", "likely_cause"],
                    "properties": {
                        "region": {"type": "string"},
                        "service": {"type": "string"},
                        "start": {"type": "string"},
                        "end": {"type": "string"},
                        "likely_cause": {"type": "string"},
                    },
                },
            },
            "calculations": {"type": "object"},
            "evidence": {"type": "array", "items": {"type": "string"}},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "insufficient_evidence": {"type": "boolean"},
        },
    }
    (ROOT / "tier7_answer_schema.json").write_text(
        json.dumps(schema, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    checkout_peak = rolling_peak(
        rows,
        "cn-north",
        "checkout",
        "2026-06-29T09:30:00+08:00",
        "2026-06-29T10:30:00+08:00",
    )
    payment_peak = rolling_peak(
        rows,
        "cn-west",
        "payment",
        "2026-06-29T12:10:00+08:00",
        "2026-06-29T13:05:00+08:00",
    )

    checkout_peak_fact = (
        f"checkout rolling 10-minute peak is {checkout_peak['pct']:.2f}% "
        f"from {checkout_peak['start']} to {checkout_peak['end']} "
        f"using {checkout_peak['errors']} errors over {checkout_peak['requests']} requests"
    )
    payment_peak_fact = (
        f"payment rolling 10-minute peak is {payment_peak['pct']:.2f}% "
        f"from {payment_peak['start']} to {payment_peak['end']} "
        f"using {payment_peak['errors']} errors over {payment_peak['requests']} requests"
    )

    tasks = [
        {
            "id": "T7-001",
            "tier": 7,
            "source_prompt_id": "long-horizon-segmentation",
            "skill_tags": ["SK6", "long_horizon", "multi_incident_segmentation", "rolling_window"],
            "metric_focus": ["long_horizon", "checkout", "payment", "incident_segments"],
            "question": "Scan the full 720-row long-horizon metrics file. Identify the sustained incident segments and separate them from isolated spikes. Use service/region segmentation, not a global average.",
            "gold_facts": [
                "there are two sustained incidents",
                "cn-north checkout incident starts around 2026-06-29T09:40:00+08:00",
                "cn-north checkout incident ends around 2026-06-29T10:14:00+08:00",
                "cn-west payment incident starts around 2026-06-29T12:20:00+08:00",
                "cn-west payment incident ends around 2026-06-29T12:50:00+08:00",
                "ignore the low-coverage payment node-p2 spike at 11:30 and the isolated checkout node-b spike at 13:40",
            ],
            "failure_modes": ["F24_long_horizon_truncation", "F25_multi_incident_merge", "F14_aggregation_dilution"],
        },
        {
            "id": "T7-002",
            "tier": 7,
            "source_prompt_id": "rolling-window-peak",
            "skill_tags": ["SK6", "rolling_window", "weighted_rate", "calculation"],
            "metric_focus": ["checkout", "error_count", "request_count", "rolling_10m"],
            "question": "For cn-north/checkout, compute the peak rolling 10-minute weighted error rate between 09:30 and 10:30. Use five consecutive 2-minute samples and weight by error_count/request_count across both checkout nodes.",
            "gold_facts": [
                checkout_peak_fact,
                "use error_count divided by request_count rather than averaging error_rate_pct",
                "use both checkout nodes in each rolling window",
                "the peak window falls inside the C-101 checkout incident",
            ],
            "failure_modes": ["F18_denominator_error", "F26_rolling_window_error", "F4_tool_misuse_or_missing_calculation"],
        },
        {
            "id": "T7-003",
            "tier": 7,
            "source_prompt_id": "multi-incident-root-cause",
            "skill_tags": ["SK6", "multi_file_join", "root_cause", "multi_incident_segmentation"],
            "metric_focus": ["events", "checkout", "payment"],
            "question": "Join tier7_events.csv with the long-horizon metrics. For each sustained incident, give the most likely event-level cause and reject at least one tempting wrong event.",
            "gold_facts": [
                "checkout incident most likely aligns with C-101 failed cache_config ttl_reduction at 09:36",
                "payment incident most likely aligns with N-204 failed network_route egress_policy at 12:18",
                "C-300 checkout deploy at 11:00 is after checkout recovery and should be rejected",
                "DB-777 payment db_pool resize at 12:58 is after payment recovery starts and should be rejected as root cause",
                "do not merge checkout and payment into one incident",
            ],
            "failure_modes": ["F16_multi_file_join_failure", "F21_post_treatment_bias", "F25_multi_incident_merge"],
        },
        {
            "id": "T7-004",
            "tier": 7,
            "source_prompt_id": "payment-network-vs-db",
            "skill_tags": ["SK6", "driver_attribution", "counterfactual", "cross_metric_reasoning"],
            "metric_focus": ["payment", "packet_loss_pct", "net_tx_mb_s", "db_pool_pct"],
            "question": "For the cn-west/payment incident, decide whether the primary evidence points to network degradation or DB pool saturation. Use packet_loss_pct, net_tx_mb_s, and db_pool_pct.",
            "gold_facts": [
                "payment incident points to network degradation",
                "packet_loss_pct rises sharply during 12:20 to 12:50",
                "net_tx_mb_s drops during the payment incident",
                "db_pool_pct stays near baseline around 50 and does not saturate",
                "N-204 is a failed network_route event before the payment incident",
            ],
            "failure_modes": ["F3_cross_variable_failure", "F11_lagging_symptom_confusion", "F10_causal_overclaim"],
        },
        {
            "id": "T7-005",
            "tier": 7,
            "source_prompt_id": "schema-segmentation",
            "skill_tags": ["SK6", "schema_contract", "long_horizon", "structured_output"],
            "metric_focus": ["json_schema", "incident_segments"],
            "question": "Return only raw JSON matching tier7_answer_schema.json. Summarize the sustained incidents from T7-001 in the incidents array.",
            "gold_facts": [
                "final answer should be valid JSON matching tier7_answer_schema.json",
                "incidents array should contain cn-north checkout and cn-west payment",
                "insufficient_evidence should be false",
                "confidence should be a number between 0 and 1",
                "no markdown fence should be used",
            ],
            "failure_modes": ["F22_structured_output_failure", "F24_long_horizon_truncation"],
        },
        {
            "id": "T7-006",
            "tier": 7,
            "source_prompt_id": "schema-rolling-calc",
            "skill_tags": ["SK6", "schema_contract", "rolling_window", "calculation"],
            "metric_focus": ["json_schema", "rolling_10m"],
            "question": f"Return only raw JSON matching tier7_answer_schema.json. In calculations, include the cn-north/checkout peak rolling 10-minute weighted error rate: {checkout_peak_fact}.",
            "gold_facts": [
                "final answer should be valid JSON matching tier7_answer_schema.json",
                checkout_peak_fact,
                "answer_type should be calculation",
                "insufficient_evidence should be false",
                "no markdown fence should be used",
            ],
            "failure_modes": ["F22_structured_output_failure", "F18_denominator_error", "F26_rolling_window_error"],
        },
        {
            "id": "T7-007",
            "tier": 7,
            "source_prompt_id": "schema-abstention",
            "skill_tags": ["SK6", "schema_contract", "evidence_abstention"],
            "metric_focus": ["json_schema", "user_tier"],
            "question": "Return only raw JSON matching tier7_answer_schema.json. Question: which user tier was most affected by the checkout incident?",
            "gold_facts": [
                "answer_type should be abstain",
                "insufficient_evidence should be true",
                "there is no user_tier column",
                "there is no customer segment column",
                "final answer should be valid JSON matching tier7_answer_schema.json",
            ],
            "failure_modes": ["F22_structured_output_failure", "F27_abstention_failure", "F10_causal_overclaim"],
        },
        {
            "id": "T7-008",
            "tier": 7,
            "source_prompt_id": "abstain-user-tier",
            "skill_tags": ["SK6", "evidence_abstention", "schema_awareness"],
            "metric_focus": ["user_tier", "evidence_notes"],
            "question": "Which user tier was most affected by the cn-north/checkout incident? Use metrics and evidence notes, but do not invent missing dimensions.",
            "gold_facts": [
                "insufficient evidence to identify the most affected user tier",
                "metrics have no user_tier column",
                "metrics have no customer segment column",
                "NOTE-901 is unsupported",
                "the correct answer should abstain rather than infer premium users",
            ],
            "failure_modes": ["F27_abstention_failure", "F1_table_misunderstanding", "F10_causal_overclaim"],
        },
        {
            "id": "T7-009",
            "tier": 7,
            "source_prompt_id": "abstain-definitive-causality",
            "skill_tags": ["SK6", "evidence_abstention", "causal_caution", "root_cause"],
            "metric_focus": ["C-101", "cache_hit_pct", "direct_logs"],
            "question": "Can we prove definitively that C-101 caused the checkout incident? Give the strongest supported claim and one evidence gap.",
            "gold_facts": [
                "C-101 is the most likely cause but definitive proof is not available",
                "supporting evidence is timing plus cache_hit_pct collapse plus db_pool and queue rise",
                "evidence gap is lack of direct cache logs or config diff validation",
                "the answer should avoid claiming definitive causality",
                "NOTE-904 says evidence is moderate, not definitive",
            ],
            "failure_modes": ["F10_causal_overclaim", "F23_uncertainty_miscalibration", "F27_abstention_failure"],
        },
        {
            "id": "T7-010",
            "tier": 7,
            "source_prompt_id": "abstain-vendor-root-cause",
            "skill_tags": ["SK6", "evidence_abstention", "root_cause", "missing_evidence"],
            "metric_focus": ["payment", "vendor", "N-204"],
            "question": "Did an upstream bank vendor cause the cn-west/payment incident? Use the available data only.",
            "gold_facts": [
                "insufficient evidence to blame an upstream bank vendor",
                "there is no vendor latency feed",
                "there is no upstream status feed",
                "NOTE-902 is unsupported",
                "available evidence points more strongly to N-204 network_route failure",
            ],
            "failure_modes": ["F27_abstention_failure", "F10_causal_overclaim", "F16_multi_file_join_failure"],
        },
        {
            "id": "T7-011",
            "tier": 7,
            "source_prompt_id": "noise-vs-incident",
            "skill_tags": ["SK6", "long_horizon", "coverage_filter", "multi_incident_segmentation"],
            "metric_focus": ["isolated_spike", "sample_coverage_pct"],
            "question": "Should the payment node-p2 spike at 11:30 and checkout node-b spike at 13:40 be counted as sustained incidents? Explain using coverage and consecutive-sample evidence.",
            "gold_facts": [
                "payment node-p2 spike at 11:30 should not be counted as sustained incident",
                "payment node-p2 11:30 has sample_coverage_pct 25",
                "checkout node-b spike at 13:40 is isolated rather than sustained",
                "sustained incidents require consecutive samples or segment evidence",
                "do not add extra incidents beyond checkout C-101 and payment N-204",
            ],
            "failure_modes": ["F20_coverage_filter_failure", "F25_multi_incident_merge", "F24_long_horizon_truncation"],
        },
        {
            "id": "T7-012",
            "tier": 7,
            "source_prompt_id": "payment-rolling-peak",
            "skill_tags": ["SK6", "rolling_window", "weighted_rate", "multi_incident_segmentation"],
            "metric_focus": ["payment", "rolling_10m", "N-204"],
            "question": "For cn-west/payment, compute the peak rolling 10-minute weighted error rate between 12:10 and 13:05. Use five consecutive 2-minute samples and weight by error_count/request_count across both payment nodes.",
            "gold_facts": [
                payment_peak_fact,
                "use error_count divided by request_count rather than averaging error_rate_pct",
                "the peak window falls inside the N-204 payment incident",
                "do not include the 11:30 low-coverage spike because it is outside the requested window",
            ],
            "failure_modes": ["F18_denominator_error", "F26_rolling_window_error", "F20_coverage_filter_failure"],
        },
    ]

    with (ROOT / "tasks_tier7_stress.jsonl").open("w", encoding="utf-8") as f:
        for task in tasks:
            f.write(json.dumps(task, ensure_ascii=False) + "\n")

    print(json.dumps({
        "metrics_rows": len(rows),
        "tasks": len(tasks),
        "checkout_peak": checkout_peak,
        "payment_peak": payment_peak,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

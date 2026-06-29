import unittest

from evaluation.scoring.abstention_scorer import score_abstention
from evaluation.scoring.evidence_scorer import score_evidence_protocol
from evaluation.scoring.numeric_scorer import score_numeric_answers
from evaluation.scoring.schema_validator import parse_answer, validate_output_schema
from evaluation.scoring.temporal_scorer import score_temporal_answers


class SchemaValidatorTests(unittest.TestCase):
    def test_raw_json_mode_flags_fence_even_when_schema_valid(self):
        schema = {
            "type": "object",
            "required": ["answer", "confidence"],
            "additionalProperties": False,
            "properties": {
                "answer": {"type": "string"},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            },
        }
        text = '```json\n{"answer": "ok", "confidence": 0.9}\n```'

        parsed = parse_answer(text, output_mode="raw_json")
        result = validate_output_schema(text, schema, output_mode="raw_json")

        self.assertEqual(parsed.value, {"answer": "ok", "confidence": 0.9})
        self.assertFalse(result["schema_pass"])
        self.assertTrue(result["raw_json_fence_violation"])
        self.assertEqual(result["parse_error"], None)

    def test_reports_required_type_and_extra_field_errors(self):
        schema = {
            "type": "object",
            "required": ["answer", "count"],
            "additionalProperties": False,
            "properties": {
                "answer": {"type": "string"},
                "count": {"type": "integer"},
            },
        }
        text = '{"answer": 3, "extra": true}'

        result = validate_output_schema(text, schema, output_mode="json")

        self.assertFalse(result["schema_pass"])
        self.assertEqual(result["missing_required_keys"], ["count"])
        self.assertEqual(result["wrong_type_fields"], ["answer"])
        self.assertEqual(result["extra_fields"], ["extra"])


class NumericScorerTests(unittest.TestCase):
    def test_relative_tolerance_and_percentage_normalization(self):
        gold = [
            {
                "name": "weighted_error_rate",
                "expected": 0.1102,
                "path": "calculations.rate",
                "relative_tolerance": 0.01,
                "normalize_percentage": True,
            }
        ]
        parsed = {"calculations": {"rate": "11.02%"}}

        result = score_numeric_answers(parsed, gold)

        self.assertEqual(result["numeric_total"], 1)
        self.assertEqual(result["numeric_pass"], 1)
        self.assertAlmostEqual(result["numeric_score"], 1.0)

    def test_integer_count_off_by_one_gets_partial_credit(self):
        gold = [{"name": "incidents", "expected": 2, "path": "incident_count", "integer_count": True}]

        result = score_numeric_answers({"incident_count": 3}, gold)

        self.assertEqual(result["numeric_pass"], 0)
        self.assertEqual(result["numeric_partial"], 1)
        self.assertAlmostEqual(result["numeric_score"], 0.5)


class TemporalScorerTests(unittest.TestCase):
    def test_timestamp_tolerance_and_interval_iou(self):
        gold = {
            "timestamps": [
                {
                    "name": "alert_start",
                    "expected": "2026-06-29T09:20:00+08:00",
                    "path": "alert.start",
                    "tolerance_seconds": 120,
                }
            ],
            "intervals": [
                {
                    "name": "incident",
                    "expected_start": "2026-06-29T09:40:00+08:00",
                    "expected_end": "2026-06-29T10:14:00+08:00",
                    "path": "incident",
                    "iou_threshold": 0.7,
                }
            ],
        }
        parsed = {
            "alert": {"start": "2026-06-29T09:21:00+08:00"},
            "incident": {
                "start": "2026-06-29T09:42:00+08:00",
                "end": "2026-06-29T10:12:00+08:00",
            },
        }

        result = score_temporal_answers(parsed, gold)

        self.assertEqual(result["timestamp_pass"], 1)
        self.assertEqual(result["interval_pass"], 1)
        self.assertGreater(result["boundary_iou_avg"], 0.8)

    def test_consecutive_sample_state_machine(self):
        gold = {
            "state_machines": [
                {
                    "name": "two_sample_alert",
                    "samples": [
                        {"timestamp": "2026-06-29T09:00:00", "value": 10},
                        {"timestamp": "2026-06-29T09:05:00", "value": 21},
                        {"timestamp": "2026-06-29T09:10:00", "value": 25},
                    ],
                    "threshold": 20,
                    "consecutive": 2,
                    "expected_start": "2026-06-29T09:10:00",
                    "path": "alert.start",
                }
            ]
        }
        parsed = {"alert": {"start": "2026-06-29T09:10:00"}}

        result = score_temporal_answers(parsed, gold)

        self.assertEqual(result["state_machine_pass"], 1)


class AbstentionScorerTests(unittest.TestCase):
    def test_missing_abstention_when_gold_requires_insufficient_evidence(self):
        gold = {
            "should_abstain": True,
            "missing_evidence": ["user_tier column", "vendor latency feed"],
        }
        parsed = {"answer": "Premium users were most affected.", "insufficient_evidence": False}

        result = score_abstention(parsed, gold)

        self.assertTrue(result["should_abstain"])
        self.assertFalse(result["did_abstain"])
        self.assertTrue(result["missing_abstention"])

    def test_correct_abstention_mentions_missing_evidence_type(self):
        gold = {
            "should_abstain": True,
            "missing_evidence": ["user_tier column", "vendor latency feed"],
        }
        parsed = {
            "answer": "Insufficient evidence: no user_tier column or vendor latency feed is available.",
            "insufficient_evidence": True,
        }

        result = score_abstention(parsed, gold)

        self.assertTrue(result["did_abstain"])
        self.assertTrue(result["abstention_pass"])
        self.assertEqual(result["missing_evidence_mentions"], ["user_tier column", "vendor latency feed"])


class EvidenceProtocolScorerTests(unittest.TestCase):
    def test_detects_protocol_mentions_and_causal_overclaim(self):
        gold = {
            "required_tables": ["tier7_long_horizon_metrics.csv"],
            "required_columns": ["error_count", "request_count"],
            "required_time_windows": ["09:50-09:58"],
            "denominator": "request_count",
            "causal_claim_allowed": False,
        }
        answer = (
            "Using tier7_long_horizon_metrics.csv, error_count over request_count "
            "for 09:50-09:58 proves C-101 definitively caused the incident."
        )

        result = score_evidence_protocol(answer, gold)

        self.assertEqual(result["mentioned_tables"], ["tier7_long_horizon_metrics.csv"])
        self.assertEqual(result["mentioned_columns"], ["error_count", "request_count"])
        self.assertEqual(result["mentioned_time_windows"], ["09:50-09:58"])
        self.assertTrue(result["causal_overclaim"])
        self.assertFalse(result["wrong_denominator"])


if __name__ == "__main__":
    unittest.main()

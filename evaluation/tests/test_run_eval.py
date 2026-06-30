import json
import tempfile
import unittest
from pathlib import Path

from evaluation.nanobot_client import extract_final_answer
from evaluation.run_eval import run_evaluation


class RunEvalTests(unittest.TestCase):
    def test_extract_final_answer_accepts_bytes_stdout(self):
        stdout = b"NB Nanobot\n{\"answer\":\"ok\"}\n"

        self.assertEqual(extract_final_answer(stdout), '{"answer":"ok"}')

    def test_mock_run_writes_required_artifacts_and_blocks_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            benchmark = root / "benchmark.jsonl"
            config = root / "config.yaml"
            output_root = root / "eval_runs"
            run_id = "smoke"

            items = [
                {
                    "id": "case-1",
                    "track": "tier7",
                    "source": "synthetic",
                    "task_family": "schema_contract",
                    "difficulty": "hard",
                    "required_skills": ["schema_contract", "weighted_rate"],
                    "expected_failure_modes": ["denominator_error"],
                    "question": "Return the peak weighted error rate.",
                    "expected_output_schema": {
                        "type": "object",
                        "required": ["answer", "calculations", "confidence"],
                        "additionalProperties": False,
                        "properties": {
                            "answer": {"type": "string"},
                            "calculations": {"type": "object"},
                            "confidence": {"type": "number"},
                        },
                    },
                    "output_mode": "raw_json",
                    "gold_answer": {
                        "numeric_answers": [
                            {
                                "name": "rate",
                                "expected": 0.1102,
                                "path": "calculations.rate",
                                "relative_tolerance": 0.01,
                                "normalize_percentage": True,
                            }
                        ],
                        "evidence": {
                            "required_columns": ["error_count", "request_count"],
                            "denominator": "request_count",
                        },
                    },
                    "mock_answer": {
                        "answer": "11.02%",
                        "calculations": {"rate": "11.02%"},
                        "confidence": 0.93,
                    },
                },
                {
                    "id": "case-2",
                    "track": "tier7",
                    "source": "synthetic",
                    "task_family": "abstention",
                    "difficulty": "hard",
                    "required_skills": ["evidence_abstention"],
                    "expected_failure_modes": ["missing_abstention"],
                    "question": "Which user tier was most affected?",
                    "expected_output_schema": {
                        "type": "object",
                        "required": ["answer", "insufficient_evidence"],
                        "properties": {
                            "answer": {"type": "string"},
                            "insufficient_evidence": {"type": "boolean"},
                        },
                    },
                    "gold_answer": {
                        "should_abstain": True,
                        "missing_evidence": ["user_tier column"],
                    },
                    "mock_answer": {
                        "answer": "Insufficient evidence: no user_tier column is present.",
                        "insufficient_evidence": True,
                    },
                },
            ]
            benchmark.write_text(
                "".join(json.dumps(item) + "\n" for item in items),
                encoding="utf-8",
            )
            config.write_text(
                "\n".join(
                    [
                        "client_mode: mock",
                        "provider: mock",
                        "model: deterministic-smoke",
                        "maxTokens: 2048",
                        "reasoningEffort: none",
                        "temperature: 0",
                        "force_final_json: true",
                        "max_tool_rounds: 4",
                        "timeout_seconds: 10",
                        "retry_policy:",
                        "  max_retries: 0",
                        "output_mode: json",
                        "skill_profile: output_contract",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            result = run_evaluation(
                benchmark_path=benchmark,
                config_path=config,
                run_id=run_id,
                output_root=output_root,
                limit=20,
                overwrite=False,
                force_mock=False,
            )

            run_dir = output_root / run_id
            self.assertEqual(result.run_dir, run_dir)
            for name in [
                "model_outputs.jsonl",
                "validation_results.jsonl",
                "error_analysis.csv",
                "summary_report.md",
                "failed_cases.jsonl",
                "run_config.yaml",
            ]:
                self.assertTrue((run_dir / name).exists(), name)

            outputs = [json.loads(line) for line in (run_dir / "model_outputs.jsonl").read_text().splitlines()]
            validations = [
                json.loads(line)
                for line in (run_dir / "validation_results.jsonl").read_text().splitlines()
            ]
            self.assertEqual(len(outputs), 2)
            self.assertEqual(outputs[0]["run_id"], run_id)
            self.assertIsNone(outputs[0]["error"])
            self.assertEqual(validations[0]["schema"]["schema_pass"], True)
            self.assertEqual(validations[0]["numeric"]["numeric_pass"], 1)
            self.assertTrue(validations[1]["abstention"]["abstention_pass"])

            with self.assertRaises(FileExistsError):
                run_evaluation(
                    benchmark_path=benchmark,
                    config_path=config,
                    run_id=run_id,
                    output_root=output_root,
                    limit=20,
                    overwrite=False,
                    force_mock=False,
                )

    def test_resume_skips_completed_cases_and_appends_remaining_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            benchmark = root / "benchmark.jsonl"
            config = root / "config.yaml"
            output_root = root / "eval_runs"
            run_id = "resume"
            run_dir = output_root / run_id
            run_dir.mkdir(parents=True)

            items = [
                {
                    "id": "case-1",
                    "track": "tier7",
                    "source": "synthetic",
                    "task_family": "schema_contract",
                    "difficulty": "hard",
                    "required_skills": ["schema_contract"],
                    "expected_failure_modes": ["schema_violation"],
                    "question": "Return JSON.",
                    "expected_output_schema": {
                        "type": "object",
                        "required": ["answer"],
                        "properties": {"answer": {"type": "string"}},
                    },
                    "gold_answer": {"answer": "first"},
                    "mock_answer": {"answer": "first"},
                },
                {
                    "id": "case-2",
                    "track": "tier7",
                    "source": "synthetic",
                    "task_family": "schema_contract",
                    "difficulty": "hard",
                    "required_skills": ["schema_contract"],
                    "expected_failure_modes": ["schema_violation"],
                    "question": "Return JSON.",
                    "expected_output_schema": {
                        "type": "object",
                        "required": ["answer"],
                        "properties": {"answer": {"type": "string"}},
                    },
                    "gold_answer": {"answer": "second"},
                    "mock_answer": {"answer": "second"},
                },
            ]
            benchmark.write_text("".join(json.dumps(item) + "\n" for item in items), encoding="utf-8")
            config.write_text(
                "\n".join(
                    [
                        "client_mode: mock",
                        "provider: mock",
                        "model: deterministic-smoke",
                        "force_final_json: true",
                        "output_mode: json",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (run_dir / "model_outputs.jsonl").write_text(
                json.dumps({"id": "case-1", "run_id": run_id, "agent_final_answer": '{"answer":"first"}'})
                + "\n",
                encoding="utf-8",
            )
            (run_dir / "validation_results.jsonl").write_text(
                json.dumps({"id": "case-1", "overall_status": "pass", "schema": {"schema_pass": True}})
                + "\n",
                encoding="utf-8",
            )

            result = run_evaluation(
                benchmark_path=benchmark,
                config_path=config,
                run_id=run_id,
                output_root=output_root,
                limit=2,
                overwrite=False,
                force_mock=False,
                resume=True,
            )

            outputs = [json.loads(line) for line in (run_dir / "model_outputs.jsonl").read_text().splitlines()]
            validations = [
                json.loads(line)
                for line in (run_dir / "validation_results.jsonl").read_text().splitlines()
            ]
            self.assertEqual(result.output_count, 2)
            self.assertEqual([row["id"] for row in outputs], ["case-1", "case-2"])
            self.assertEqual([row["id"] for row in validations], ["case-1", "case-2"])


if __name__ == "__main__":
    unittest.main()

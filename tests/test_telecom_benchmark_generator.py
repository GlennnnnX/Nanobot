from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd


class TelecomBenchmarkDslTest(unittest.TestCase):
    def test_time_series_operations_compute_monthly_deltas_and_growth_contribution(self):
        from telecom_benchmark_generator.dsl import (
            contribution_to_growth,
            coverage_guard,
            cumulative_to_monthly,
            yoy,
        )

        frame = pd.DataFrame(
            [
                {"period": "2025-01", "province": "A", "revenue_ytd": 100.0, "coverage": 0.96},
                {"period": "2025-02", "province": "A", "revenue_ytd": 230.0, "coverage": 0.94},
                {"period": "2025-01", "province": "B", "revenue_ytd": 80.0, "coverage": 0.98},
                {"period": "2025-02", "province": "B", "revenue_ytd": 172.0, "coverage": 0.97},
            ]
        )

        monthly = cumulative_to_monthly(
            frame,
            value_col="revenue_ytd",
            time_col="period",
            group_cols=["province"],
            output_col="revenue_monthly",
        )
        row = monthly[(monthly["province"] == "A") & (monthly["period"] == "2025-02")].iloc[0]
        self.assertEqual(row["revenue_monthly"], 130.0)

        filtered = coverage_guard(monthly, coverage_col="coverage", threshold=0.95)
        self.assertEqual(set(filtered["province"]), {"A", "B"})
        self.assertNotIn("2025-02", set(filtered[filtered["province"] == "A"]["period"]))

        self.assertAlmostEqual(yoy(130.0, 100.0), 0.3)
        contributions = contribution_to_growth(
            current_by_group={"A": 130.0, "B": 92.0},
            previous_by_group={"A": 100.0, "B": 80.0},
        )
        self.assertEqual(contributions[0]["group"], "A")
        self.assertAlmostEqual(contributions[0]["contribution_rate"], 30.0 / 42.0)


class TelecomBenchmarkGenerationTest(unittest.TestCase):
    def test_slo_windows_use_inferred_value_column(self):
        from telecom_benchmark_generator.program_executor import _consecutive_windows

        frame = pd.DataFrame(
            [
                {"period": "2026-01", "指标值": 0.91, "_below_threshold": True},
                {"period": "2026-02", "指标值": 0.89, "_below_threshold": True},
                {"period": "2026-03", "指标值": 0.97, "_below_threshold": False},
            ]
        )

        windows = _consecutive_windows(
            frame,
            period_col="period",
            condition_col="_below_threshold",
            min_len=2,
            value_col="指标值",
        )

        self.assertEqual(
            windows,
            [{"start_period": "2026-01", "end_period": "2026-02", "length": 2, "min_value": 0.89}],
        )

    def test_synthetic_smoke_generation_writes_valid_program_first_benchmark(self):
        from telecom_benchmark_generator.generate_questions import run_generation
        from telecom_benchmark_generator.synthetic_data import write_synthetic_telecom_fixture
        from telecom_profiler.profile_tables import run_profile

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_root = root / "tables"
            profile_dir = root / "profile"
            output_dir = root / "benchmark"

            write_synthetic_telecom_fixture(data_root)
            run_profile(data_root=data_root, output_dir=profile_dir, sample_rows=5, scan_rows=10000)
            summary = run_generation(
                profile_dir=profile_dir,
                data_root=data_root,
                output_dir=output_dir,
                num_questions=24,
                seed=7,
                mode="explicit_tables",
            )

            benchmark_path = output_dir / "private_telecom_benchmark.jsonl"
            report_path = output_dir / "generation_report.md"
            rejected_path = output_dir / "rejected_candidates.jsonl"
            logs_path = output_dir / "gold_execution_logs.jsonl"
            for path in [benchmark_path, report_path, rejected_path, logs_path]:
                self.assertTrue(path.exists(), path)

            rows = [
                json.loads(line)
                for line in benchmark_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertGreaterEqual(len(rows), 20)
            self.assertEqual(summary["accepted"], len(rows))
            self.assertLessEqual(len(rows), 24)

            families = {row["task_family"] for row in rows}
            self.assertEqual(
                families,
                {
                    "A_yoy_contribution_decomposition",
                    "B_hierarchical_reversal",
                    "C_cumulative_to_monthly_definition_switch",
                    "D_multi_table_reconciliation",
                    "E_coverage_rule_scope",
                    "F_abstention_insufficient_evidence",
                    "G_primary_driver_ranking_with_hedge",
                    "H_boundary_sustained_incident",
                },
            )

            abstentions = [row for row in rows if row["metadata"]["requires_abstention"]]
            self.assertTrue(abstentions)
            self.assertTrue(all(row["gold_evidence"]["abstention_reason"] for row in abstentions))

            for row in rows:
                self.assertEqual(row["source"], "private_telecom")
                self.assertEqual(row["track"], "private_telecom")
                self.assertTrue(row["question"])
                self.assertTrue(row["data_files"])
                self.assertTrue(row["required_skills"])
                self.assertTrue(row["expected_failure_modes"])
                self.assertIn(row["difficulty"], {"medium", "hard", "stress"})
                self.assertIn("operations", row["gold_program"])
                self.assertTrue(row["gold_evidence"]["tables"])
                self.assertTrue(row["gold_evidence"]["columns"])
                self.assertTrue(row["gold_evidence"]["time_windows"])
                self.assertTrue(row["expected_output_schema"]["required"])
                self.assertGreaterEqual(row["metadata"]["num_operations"], 3)

            report = report_path.read_text(encoding="utf-8")
            self.assertIn("# Private Telecom Benchmark Generation Report", report)
            self.assertIn("Family A", report)
            self.assertIn("10 Sample Questions", report)

    def test_large_generation_balances_families_and_adds_schema_stress_cases(self):
        from collections import Counter

        from telecom_benchmark_generator.generate_questions import run_generation
        from telecom_benchmark_generator.program_sampler import FAMILIES
        from telecom_benchmark_generator.synthetic_data import write_synthetic_telecom_fixture
        from telecom_profiler.profile_tables import run_profile

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_root = root / "tables"
            profile_dir = root / "profile"
            output_dir = root / "benchmark"

            write_synthetic_telecom_fixture(data_root)
            run_profile(data_root=data_root, output_dir=profile_dir, sample_rows=5, scan_rows=10000)
            summary = run_generation(
                profile_dir=profile_dir,
                data_root=data_root,
                output_dir=output_dir,
                num_questions=150,
                seed=11,
                mode="explicit_tables",
            )

            rows = [
                json.loads(line)
                for line in (output_dir / "private_telecom_benchmark.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            family_counts = Counter(row["task_family"] for row in rows)
            failure_counts = Counter(mode for row in rows for mode in row["expected_failure_modes"])
            schema_stress = [row for row in rows if row["task_family"] == "schema_contract_stress"]

            self.assertGreaterEqual(len(rows), 150)
            self.assertEqual(summary["accepted"], len(rows))
            for family in FAMILIES:
                self.assertGreaterEqual(family_counts[family], 10, family)
            self.assertGreaterEqual(len(schema_stress), 30)

            for row in schema_stress:
                self.assertEqual(row["output_mode"], "raw_json")
                schema = row["expected_output_schema"]
                self.assertIn("properties", schema)
                self.assertIn("abstention", schema["properties"])
                self.assertIn("evidence", schema["properties"])
                self.assertEqual(schema["properties"]["evidence"]["type"], "array")
                self.assertIn("schema_violation", row["expected_failure_modes"])

            self.assertGreaterEqual(failure_counts["wrong_denominator"], 10)
            self.assertGreaterEqual(failure_counts["boundary_inflation"], 10)
            self.assertGreaterEqual(failure_counts["missing_abstention"], 10)

            report = (output_dir / "generation_report.md").read_text(encoding="utf-8")
            self.assertIn("## Expected Failure Mode Coverage", report)
            self.assertIn("schema_contract_stress", report)
            self.assertIn("WARNING", report)


if __name__ == "__main__":
    unittest.main()

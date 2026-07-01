from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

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
    def test_sichuan_adapter_reads_xlsx_without_profiler_reader(self):
        from openpyxl import Workbook

        from telecom_benchmark_generator.sichuan_real_adapter import adapt_sichuan_real_profile

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_root = root / "tables"
            profile_dir = root / "profile"
            output_dir = root / "adapted"
            data_root.mkdir()
            profile_dir.mkdir()

            workbook_path = data_root / "全国各省份数据-营业收现率_202501.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Sheet"
            sheet.append(["全国各省份数据-营业收现率"])
            sheet.append(["序号", "单位", "2024年01月集团外营业收入", "2025年01月集团外营业收入"])
            sheet.append([1, "四川", 100.0, 120.0])
            sheet.append([2, "广东", 200.0, 210.0])
            workbook.save(workbook_path)

            metadata = {
                "table_id": "sichuan_wide_xlsx",
                "file_path": workbook_path.name,
                "file_type": "xlsx",
                "sheet_name": "Sheet",
                "columns": [
                    {"name": "序号", "inferred_role": "dimension"},
                    {"name": "单位", "inferred_role": "dimension"},
                    {"name": "2024年01月集团外营业收入", "inferred_role": "metric"},
                    {"name": "2025年01月集团外营业收入", "inferred_role": "metric"},
                ],
                "time_columns": ["__file_period"],
                "dimension_columns": ["序号", "单位"],
                "metric_columns": ["2024年01月集团外营业收入", "2025年01月集团外营业收入"],
                "flag_columns": [],
                "geo_grain": "province",
            }
            (profile_dir / "metadata_catalog.jsonl").write_text(
                json.dumps(metadata, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

            with patch(
                "telecom_benchmark_generator.sichuan_real_adapter.read_table_file",
                side_effect=AssertionError("xlsx adapter should not call profiler reader"),
            ):
                result = adapt_sichuan_real_profile(
                    profile_dir=profile_dir,
                    data_root=data_root,
                    output_dir=output_dir,
                )

            self.assertIsNotNone(result)
            observations = pd.read_csv(output_dir / "tables" / "finance_metric_observations.csv")
            self.assertEqual(len(observations), 4)
            self.assertEqual(set(observations["period"]), {"2024-01", "2025-01"})
            self.assertEqual(set(observations["derivation"]), {"raw"})
            self.assertFalse((output_dir / "tables" / "province_monthly_revenue.csv").exists())

    def test_sichuan_adapter_units_prefer_metric_leaf_semantics(self):
        from telecom_benchmark_generator.sichuan_real_adapter import _metric_name, _unit_for_metric

        self.assertEqual(_unit_for_metric("营业收现率_经营活动现金流入完成"), "amount")
        self.assertEqual(_unit_for_metric("集团外收入同比增幅"), "ratio")
        self.assertEqual(_unit_for_metric("产数ICT应收总额情况_产数ICT应收占收比同比增量(PP)"), "ratio")
        self.assertEqual(_metric_name("2022年收入完成"), "收入完成")

    def test_sichuan_wide_profile_is_adapted_before_generation(self):
        from telecom_benchmark_generator.generate_questions import run_generation
        from telecom_profiler.profile_tables import run_profile

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_root = root / "sichuan_wide"
            profile_dir = root / "profile"
            output_dir = root / "benchmark"

            _write_sichuan_wide_fixture(data_root)
            run_profile(data_root=data_root, output_dir=profile_dir, sample_rows=5, scan_rows=10000)
            summary = run_generation(
                profile_dir=profile_dir,
                data_root=data_root,
                output_dir=output_dir,
                num_questions=16,
                seed=13,
                mode="explicit_tables",
            )

            rows = [
                json.loads(line)
                for line in (output_dir / "private_telecom_benchmark.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertGreaterEqual(summary["accepted"], 8)
            self.assertEqual(summary["accepted"], len(rows))
            adapted_tables = output_dir / "_adapted_sichuan_real" / "tables"
            self.assertTrue((adapted_tables / "finance_metric_observations.csv").exists())
            self.assertTrue((adapted_tables / "source_family_coverage.csv").exists())
            self.assertFalse((adapted_tables / "province_monthly_revenue.csv").exists())
            report = (output_dir / "_adapted_sichuan_real" / "adapter_report.md").read_text(encoding="utf-8")
            self.assertIn("Source Family Coverage", report)
            self.assertIn("No legacy province/channel/network", report)
            families = {row["task_family"] for row in rows}
            self.assertIn("finance_top_entity_concentration", families)
            self.assertIn("finance_source_family_coverage_audit", families)
            self.assertGreaterEqual(len(families), 4)
            self.assertTrue(all(row["task_family"].startswith("finance_") for row in rows))

    def test_finance_ratio_sampler_excludes_amount_like_ratio_candidates(self):
        from telecom_benchmark_generator.finance_observation_programs import FinanceObservationSampler

        with TemporaryDirectory() as tmp:
            registry = _finance_registry(
                Path(tmp),
                [
                    *_finance_observation_rows(
                        metric_name="营业收现率_经营活动现金流入完成",
                        metric_category="cash_collection_rate",
                        unit="ratio",
                        values=[42000.0, 39000.0, 25000.0, 24000.0],
                    ),
                    *_finance_observation_rows(
                        metric_name="营业收现率_营业收现率",
                        metric_category="cash_collection_rate",
                        unit="ratio",
                        values=[0.98, 0.97, 0.82, 0.81],
                    ),
                ],
            )

            specs = FinanceObservationSampler(registry, seed=1)._ratio_sustained_breach()

            self.assertTrue(specs)
            self.assertNotIn("营业收现率_经营活动现金流入完成", {spec.params["metric_name"] for spec in specs})
            self.assertTrue(all(0 <= spec.params["threshold"] <= 1 for spec in specs))

    def test_finance_evidence_rows_are_deduplicated(self):
        from telecom_benchmark_generator.finance_observation_programs import _observation_evidence
        from telecom_benchmark_generator.table_registry import TableProfile

        profile = TableProfile(
            table_id="finance_metric_observations_csv_test",
            file_path="finance_metric_observations.csv",
            file_type="csv",
            sheet_name=None,
            columns=[],
            time_columns=[],
            dimension_columns=[],
            metric_columns=[],
            flag_columns=[],
            geo_grain="unknown",
        )
        frame = pd.DataFrame(
            [
                {
                    "period": "2025-01",
                    "entity_level": "city",
                    "entity": "示例市01",
                    "metric_name": "收入",
                    "metric_category": "revenue",
                    "value": 10.0,
                    "unit": "amount",
                    "source_family": "fixture",
                    "source_sheet": "Sheet1",
                },
                {
                    "period": "2025-01",
                    "entity_level": "city",
                    "entity": "示例市01",
                    "metric_name": "收入",
                    "metric_category": "revenue",
                    "value": 10.0,
                    "unit": "amount",
                    "source_family": "fixture",
                    "source_sheet": "Sheet1",
                },
            ]
        )

        evidence = _observation_evidence(profile, frame, ["2025-01"], {})

        self.assertEqual(len(evidence["rows"]), 1)

    def test_finance_concentration_candidates_interleave_entity_levels(self):
        from telecom_benchmark_generator.finance_observation_programs import FinanceObservationSampler

        rows = []
        for entity_level, prefix in [("city", "示例市"), ("district", "示例区县"), ("province", "示例省")]:
            for period in ["2025-01", "2025-02", "2025-03"]:
                for idx, value in enumerate([100.0, 80.0, 60.0], start=1):
                    rows.append(
                        {
                            "period": period,
                            "entity_level": entity_level,
                            "entity": f"{prefix}{idx:02d}",
                            "metric_name": "收入",
                            "metric_category": "revenue",
                            "value": value,
                            "unit": "amount",
                            "source_family": "fixture",
                            "source_sheet": "Sheet1",
                            "source_table_id": "fixture",
                            "source_column": "收入",
                            "source_row_index": idx,
                            "derivation": "raw",
                        }
                    )

        with TemporaryDirectory() as tmp:
            registry = _finance_registry(Path(tmp), rows)
            specs = FinanceObservationSampler(registry, seed=1)._top_entity_concentration()

            self.assertEqual(
                {spec.params["entity_level"] for spec in specs[:3]},
                {"city", "district", "province"},
            )

    def test_finance_sampler_variants_have_unique_questions(self):
        from telecom_benchmark_generator.generate_questions import run_generation

        rows = []
        values_by_period = {
            "2024-01": {"示例市01": 100.0, "示例市02": 80.0, "示例市03": 60.0},
            "2025-01": {"示例市01": 120.0, "示例市02": 70.0, "示例市03": 50.0},
            "2025-02": {"示例市01": 110.0, "示例市02": 65.0, "示例市03": 40.0},
        }
        for period, values in values_by_period.items():
            for row_index, (entity, value) in enumerate(values.items(), start=1):
                rows.append(
                    {
                        "period": period,
                        "entity_level": "city",
                        "entity": entity,
                        "metric_name": "收入",
                        "metric_category": "revenue",
                        "value": value,
                        "unit": "amount",
                        "source_family": "fixture",
                        "source_sheet": "Sheet1",
                        "source_table_id": "fixture",
                        "source_column": "收入",
                        "source_row_index": row_index,
                        "derivation": "raw",
                    }
                )

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _finance_registry(root, rows)
            output_dir = root / "out"
            summary = run_generation(
                profile_dir=root / "profile",
                data_root=root / "tables",
                output_dir=output_dir,
                num_questions=20,
                seed=1,
                allow_synthetic_fallback=False,
                auto_profile_adapter=False,
            )
            questions = [
                json.loads(line)["question"]
                for line in (output_dir / "private_telecom_benchmark.jsonl").read_text(encoding="utf-8").splitlines()
            ]

            self.assertEqual(summary["accepted"], 20)
            self.assertEqual(len(questions), len(set(questions)))
            self.assertTrue(any("stress variant" in question for question in questions))

    def test_primary_driver_sampler_uses_observed_decline_window(self):
        from telecom_benchmark_generator.program_sampler import ProgramSampler
        from telecom_benchmark_generator.table_registry import TableRegistry
        from telecom_profiler.profile_tables import run_profile

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_root = root / "tables"
            profile_dir = root / "profile"
            data_root.mkdir()
            pd.DataFrame(
                [
                    {"period": "2025-03", "province": "甲省", "business_line": "移动业务", "revenue": 100.0},
                    {"period": "2025-03", "province": "乙省", "business_line": "移动业务", "revenue": 90.0},
                    {"period": "2025-04", "province": "甲省", "business_line": "移动业务", "revenue": 80.0},
                    {"period": "2025-04", "province": "乙省", "business_line": "移动业务", "revenue": 70.0},
                    {"period": "2025-05", "province": "甲省", "business_line": "移动业务", "revenue": 85.0},
                    {"period": "2025-05", "province": "乙省", "business_line": "移动业务", "revenue": 75.0},
                    {"period": "2025-06", "province": "甲省", "business_line": "移动业务", "revenue": 95.0},
                    {"period": "2025-06", "province": "乙省", "business_line": "移动业务", "revenue": 82.0},
                ]
            ).to_csv(data_root / "province_monthly_revenue.csv", index=False)

            run_profile(data_root=data_root, output_dir=profile_dir, sample_rows=5, scan_rows=10000)
            registry = TableRegistry(profile_dir, data_root)
            specs = ProgramSampler(registry, seed=3)._family_g()

            self.assertEqual(specs[0].params["period"], "2025-04")
            self.assertEqual(specs[0].params["previous_period"], "2025-03")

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

def _write_sichuan_wide_fixture(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    regions = ["四川", "广东", "江苏", "浙江", "上海", "湖北"]
    base_by_region = {
        "四川": 160.0,
        "广东": 320.0,
        "江苏": 280.0,
        "浙江": 240.0,
        "上海": 210.0,
        "湖北": 190.0,
    }
    for month in range(1, 7):
        rows = []
        for idx, region in enumerate(regions, start=1):
            base = base_by_region[region]
            prior = base * (1.0 + month * 0.015)
            current = prior * (1.06 + idx * 0.006)
            if month == 6:
                current = prior * (0.86 - idx * 0.004)
            rows.append(
                {
                    "序号": idx,
                    "单位": region,
                    f"2024年{month:02d}月集团外营业收入": round(prior, 4),
                    f"2025年{month:02d}月集团外营业收入": round(current, 4),
                    f"2024年{month:02d}月集团外经营活动现金流入": round(prior * 0.91, 4),
                    f"2025年{month:02d}月集团外经营活动现金流入": round(current * 0.94, 4),
                    f"2024年{month:02d}月集团外营业收现率(%)": round(0.97 - month * 0.002, 4),
                    f"2025年{month:02d}月集团外营业收现率(%)": round(0.98 - month * 0.004, 4),
                }
            )
        pd.DataFrame(rows).to_csv(root / f"全国各省份数据-营业收现率_2025{month:02d}.csv", index=False)


def _finance_observation_rows(
    *,
    metric_name: str,
    metric_category: str,
    unit: str,
    values: list[float],
) -> list[dict[str, object]]:
    rows = []
    for month, value in enumerate(values, start=1):
        rows.append(
            {
                "period": f"2025-{month:02d}",
                "entity_level": "city",
                "entity": "示例市01",
                "metric_name": metric_name,
                "metric_category": metric_category,
                "value": value,
                "unit": unit,
                "source_family": "fixture",
                "source_sheet": "Sheet1",
                "source_table_id": "fixture",
                "source_column": metric_name,
                "source_row_index": month,
                "derivation": "raw",
            }
        )
    return rows


def _finance_registry(root: Path, rows: list[dict[str, object]]):
    from telecom_benchmark_generator.table_registry import TableRegistry
    from telecom_profiler.profile_tables import run_profile

    data_root = root / "tables"
    profile_dir = root / "profile"
    data_root.mkdir(parents=True)
    pd.DataFrame(rows).to_csv(data_root / "finance_metric_observations.csv", index=False)
    pd.DataFrame(
        [
            {
                "source_family": "fixture",
                "source_file": "fixture.csv",
                "source_table_id": "fixture",
                "source_sheet": "Sheet1",
                "entity_level": "city",
                "status": "included",
                "source_rows_read": len(rows),
                "observation_rows": len(rows),
                "entity_count": len({row["entity"] for row in rows}),
                "period_count": len({row["period"] for row in rows}),
                "metric_count": len({row["metric_name"] for row in rows}),
            }
        ]
    ).to_csv(data_root / "source_family_coverage.csv", index=False)
    run_profile(data_root=data_root, output_dir=profile_dir, sample_rows=5, scan_rows=10000)
    return TableRegistry(profile_dir, data_root)


if __name__ == "__main__":
    unittest.main()

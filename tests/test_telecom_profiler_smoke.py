import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


class TelecomProfilerSmokeTest(unittest.TestCase):
    def test_profiler_summarizes_multi_root_discovery_and_skips_noise(self):
        from telecom_profiler.profile_tables import run_profile

        with TemporaryDirectory() as tmp:
            root_a = Path(tmp) / "root_a"
            root_b = Path(tmp) / "root_b"
            out = Path(tmp) / "profile"
            root_a.mkdir()
            root_b.mkdir()

            (root_a / "shared.csv").write_text(
                "\n".join(
                    [
                        "period,province,city,revenue",
                        "2024-01,LeakProvinceAlpha,LeakCityAlpha,7777.77",
                    ]
                ),
                encoding="utf-8",
            )
            (root_b / "shared.csv").write_text(
                "\n".join(
                    [
                        "period,province,city,users",
                        "2024-02,LeakProvinceBeta,LeakCityBeta,8888",
                    ]
                ),
                encoding="utf-8",
            )
            (root_b / "events.jsonl").write_text(
                json.dumps(
                    {
                        "period": "2024-03",
                        "province": "LeakProvinceGamma",
                        "product": "LeakProductGamma",
                        "net_add_users": 1234,
                    }
                ),
                encoding="utf-8",
            )
            (root_a / "notes.txt").write_text("not a table", encoding="utf-8")
            (root_a / ".DS_Store").write_text("mac metadata", encoding="utf-8")
            (root_b / "~$temp.xlsx").write_text("office lock", encoding="utf-8")
            (root_b / ".hidden.csv").write_text("period,revenue\n2024-01,1", encoding="utf-8")

            summary = run_profile(
                data_root=[root_a, root_b],
                output_dir=out,
                sample_rows=2,
                max_files=20,
                scan_rows=100,
            )

            self.assertEqual(summary["file_count"], 3)
            self.assertEqual(summary["table_count"], 3)
            self.assertIn("scan_summary", summary)

            scan_summary_path = out / "scan_summary.json"
            self.assertTrue(scan_summary_path.exists())
            scan_summary = json.loads(scan_summary_path.read_text(encoding="utf-8"))
            self.assertEqual(len(scan_summary["input_roots"]), 2)
            self.assertEqual(scan_summary["total_files_seen"], 7)
            self.assertEqual(scan_summary["supported_files_scanned"], 3)
            self.assertEqual(scan_summary["skipped_files"], 4)
            self.assertEqual(scan_summary["skipped_by_reason"]["unsupported_suffix"], 1)
            self.assertEqual(scan_summary["skipped_by_reason"]["system_file"], 1)
            self.assertEqual(scan_summary["skipped_by_reason"]["office_lock_file"], 1)
            self.assertEqual(scan_summary["skipped_by_reason"]["hidden_file"], 1)
            self.assertEqual(scan_summary["skipped_by_suffix"][".txt"], 1)
            self.assertEqual(scan_summary["skipped_by_suffix"][".xlsx"], 1)
            self.assertFalse(scan_summary["max_files_truncated"])
            self.assertEqual(scan_summary["max_files"], 20)

            catalog = [
                json.loads(line)
                for line in (out / "metadata_catalog.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            shared_tables = [item for item in catalog if item["file_path"].endswith("shared.csv")]
            self.assertEqual(len(shared_tables), 2)
            self.assertEqual(len({item["table_id"] for item in shared_tables}), 2)
            self.assertEqual(len({item["file_path"] for item in shared_tables}), 2)

            for name in [
                "metadata_catalog.jsonl",
                "metric_index.json",
                "join_graph.json",
                "hierarchy_index.json",
                "profile_report.md",
                "warnings.json",
                "scan_summary.json",
            ]:
                self.assertTrue((out / name).exists(), name)

            report = (out / "profile_report.md").read_text(encoding="utf-8")
            self.assertIn("total_files_seen", report)
            self.assertIn("supported_files_scanned", report)
            self.assertIn("skipped_files", report)

            serialized_catalog = json.dumps(catalog, ensure_ascii=False)
            for raw_value in [
                "LeakProvinceAlpha",
                "LeakCityAlpha",
                "LeakProvinceBeta",
                "LeakCityBeta",
                "LeakProductGamma",
                "7777.77",
            ]:
                self.assertNotIn(raw_value, serialized_catalog)
                self.assertNotIn(raw_value, report)

    def test_profiler_generates_catalog_indexes_graph_and_safe_report(self):
        from telecom_profiler.profile_tables import run_profile

        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "tables"
            out = Path(tmp) / "profile"
            root.mkdir()

            (root / "province_monthly_revenue.csv").write_text(
                "\n".join(
                    [
                        "月份,省份,业务线,收入_万元,ARPU,用户数,同比增长率,累计收入,覆盖率",
                        "2024-01,四川省,移动业务,1200.5,52.1,230000,0.08,1200.5,0.98",
                        "2024-02,四川省,移动业务,1221.0,52.5,231200,0.09,2421.5,0.98",
                        "2024-01,云南省,宽带业务,820.0,45.0,160000,0.05,820.0,0.96",
                    ]
                ),
                encoding="utf-8",
            )
            (root / "city_channel_users.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "period": "2024-01",
                                "province": "四川省",
                                "city": "成都市",
                                "channel": "线上",
                                "product": "5G套餐",
                                "users": 100000,
                                "mom_rate": 0.02,
                                "valid_flag": True,
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "period": "2024-02",
                                "province": "四川省",
                                "city": "成都市",
                                "channel": "线上",
                                "product": "5G套餐",
                                "users": 101800,
                                "mom_rate": 0.018,
                                "valid_flag": True,
                            },
                            ensure_ascii=False,
                        ),
                    ]
                ),
                encoding="utf-8",
            )
            (root / "product_catalog.csv").write_text(
                "\n".join(
                    [
                        "业务线,产品,套餐,渠道",
                        "移动业务,5G套餐,畅享129,线上",
                        "宽带业务,千兆宽带,融合199,营业厅",
                    ]
                ),
                encoding="utf-8",
            )
            (root / "notes.txt").write_text("not a table", encoding="utf-8")

            summary = run_profile(
                data_root=root,
                output_dir=out,
                sample_rows=3,
                max_files=20,
                scan_rows=100,
            )

            self.assertEqual(summary["table_count"], 3)
            for name in [
                "metadata_catalog.jsonl",
                "metric_index.json",
                "join_graph.json",
                "hierarchy_index.json",
                "profile_report.md",
                "warnings.json",
                "scan_summary.json",
            ]:
                self.assertTrue((out / name).exists(), name)

            scan_summary = json.loads((out / "scan_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(scan_summary["skipped_by_reason"]["unsupported_suffix"], 1)
            self.assertEqual(scan_summary["skipped_examples"][0]["file_path"], "notes.txt")
            self.assertFalse(Path(scan_summary["skipped_examples"][0]["file_path"]).is_absolute())

            catalog = [
                json.loads(line)
                for line in (out / "metadata_catalog.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(len(catalog), 3)
            revenue_table = next(item for item in catalog if "province_monthly" in item["table_id"])
            self.assertIn("月份", revenue_table["time_columns"])
            self.assertIn("收入_万元", revenue_table["metric_columns"])
            self.assertEqual(revenue_table["geo_grain"], "province")

            serialized_catalog = json.dumps(catalog, ensure_ascii=False)
            self.assertNotIn("四川省", serialized_catalog)
            self.assertNotIn("1200.5", serialized_catalog)
            self.assertIn("<number>", serialized_catalog)

            metric_index = json.loads((out / "metric_index.json").read_text(encoding="utf-8"))
            self.assertIn("revenue", metric_index)
            self.assertIn("users", metric_index)
            self.assertTrue(metric_index["revenue"]["tables"][0]["is_cumulative_candidate"] in [True, False])

            join_graph = json.loads((out / "join_graph.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(join_graph["edges"]), 1)
            self.assertTrue(
                any("province" in edge["join_key_candidates"] for edge in join_graph["edges"])
            )

            hierarchy_index = json.loads((out / "hierarchy_index.json").read_text(encoding="utf-8"))
            self.assertIn("geo", hierarchy_index)
            self.assertIn("business", hierarchy_index)

            warnings = json.loads((out / "warnings.json").read_text(encoding="utf-8"))
            self.assertTrue(any(item["category"] == "missing_time_column" for item in warnings))

            report = (out / "profile_report.md").read_text(encoding="utf-8")
            self.assertIn("# Telecom Table Profile Report", report)
            self.assertIn("高风险 warning", report)
            self.assertNotIn("1200.5", report)
            self.assertNotIn("成都市", report)


class ColumnInferenceTest(unittest.TestCase):
    def test_chinese_and_english_columns_are_classified(self):
        from telecom_profiler.column_inference import infer_column_profile

        month = infer_column_profile("统计月", ["2024-01", "2024-02"], sample_rows=2)
        revenue = infer_column_profile("revenue_ytd", [1200, 2500], sample_rows=2)
        city = infer_column_profile("city", ["成都", "绵阳"], sample_rows=2)
        flag = infer_column_profile("coverage_complete", [True, False], sample_rows=2)

        self.assertEqual(month["inferred_role"], "time")
        self.assertEqual(revenue["inferred_role"], "metric")
        self.assertTrue(revenue["is_amount_candidate"])
        self.assertTrue(revenue["is_cumulative_candidate"])
        self.assertEqual(city["inferred_role"], "dimension")
        self.assertEqual(flag["inferred_role"], "flag")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    unittest.main()

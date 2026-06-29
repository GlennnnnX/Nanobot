import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


class TelecomProfilerSmokeTest(unittest.TestCase):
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
            ]:
                self.assertTrue((out / name).exists(), name)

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

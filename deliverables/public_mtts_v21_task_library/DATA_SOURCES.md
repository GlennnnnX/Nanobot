# Runtime data source 与 redistribution boundary

Runtime bundle 只包含每题实际暴露给 Agent 的 bounded source-shaped tables，不包含上游完整 raw dataset。即便如此，materialized rows 仍继承上游规则。

| Dataset | Frozen source | 当前处理方式 |
| --- | --- | --- |
| BDG2 | `claytonmiller/buildingdatagenomeproject2`，CC BY-SA 4.0 | 可以在满足 attribution/share-alike 后分发；本 PR 不为此单独引入大文件 |
| Rel-stack | `https://relbench.stanford.edu/download/rel-stack/db.zip`，CC BY-SA 4.0 | 可以在满足 attribution/share-alike 后分发；本 PR 不为此单独引入大文件 |
| Recruit | Kaggle competition `recruit-restaurant-visitor-forecasting` | `do_not_commit_raw_or_materialized_rows_until_rules_review`；每位运行者应自行接受 competition rules |
| Walmart | Kaggle competition `walmart-recruiting-store-sales-forecasting` | `internal_only_do_not_commit_raw_or_materialized_rows`；`rules_capture` 尚未完成 |
| Favorita | Kaggle competition `favorita-grocery-sales-forecasting` | user-provided competition data；不随 repo redistribution |

因此 PR 只提交 tasks、gold、scorer、runner、input hashes 和 bootstrap。完整 runtime data archive 通过 approved internal channel 单独传递；接收后必须先运行 `run.sh --verify-only`。

不要把以下内容加入 Git：

- `task_data/`；
- `public_mtts_v21_runtime_data*`；
- Kaggle archives 或解压后的 raw CSV；
- provider keys、`.env`、Nanobot workspace/session outputs。

from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

import pandas as pd
import pytest

from relbench_sidecar.catalog import get_task_definition
from relbench_sidecar.prepare import (
    SnapshotProvider,
    make_label_masked_view,
    write_agent_bundle,
)


class FakeRelTable:
    def __init__(
        self,
        frame,
        *,
        time_col=None,
        pkey_col=None,
        foreign_keys=None,
    ):
        self.df = frame
        self.time_col = time_col
        self.pkey_col = pkey_col
        self.fkey_col_to_pkey_table = foreign_keys or {}


def test_snapshot_provider_excludes_future_rows_and_keeps_static_rows() -> None:
    provider = SnapshotProvider(
        tables={
            "events": pd.DataFrame(
                {
                    "date": pd.to_datetime(["2020-01-01", "2020-02-01"]),
                    "value": [1, 999],
                }
            ),
            "drivers": pd.DataFrame({"driverId": [1, 2]}),
        },
        time_columns={"events": "date", "drivers": None},
    )

    snapshot = provider.at(pd.Timestamp("2020-01-15"))

    assert snapshot["events"]["value"].tolist() == [1]
    assert snapshot["drivers"]["driverId"].tolist() == [1, 2]


def test_bounded_snapshot_provider_rejects_post_training_seed() -> None:
    provider = SnapshotProvider(
        tables={
            "events": pd.DataFrame(
                {
                    "date": pd.to_datetime(["2019-01-01", "2020-01-01"]),
                    "value": [1, 999],
                }
            )
        },
        time_columns={"events": "date"},
    )
    training_seed = pd.Timestamp("2019-01-01")

    bounded = provider.bounded(training_seed)

    assert bounded.max_seed_time == training_seed
    assert bounded.at(training_seed)["events"]["value"].tolist() == [1]
    with pytest.raises(ValueError, match="max_seed_time"):
        bounded.at(pd.Timestamp("2020-01-01"))
    assert provider.max_seed_time is None
    assert provider.at(pd.Timestamp("2020-01-01"))["events"]["value"].tolist() == [
        1,
        999,
    ]


def test_label_masked_view_keeps_only_time_and_entity_columns() -> None:
    definition = get_task_definition("driver-dnf")
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(["2020-01-01"]),
            "driverId": [7],
            "did_not_finish": [1],
        }
    )

    masked = make_label_masked_view(frame, definition)

    assert list(masked.columns) == ["date", "driverId"]
    assert "did_not_finish" not in masked


def test_agent_bundle_never_writes_validation_labels(tmp_path: Path) -> None:
    definition = get_task_definition("driver-position")
    train = pd.DataFrame(
        {
            "date": [pd.Timestamp("2019-01-01")],
            "driverId": [1],
            "position": [4.0],
        }
    )
    val_input = pd.DataFrame({"date": [pd.Timestamp("2020-01-01")], "driverId": [1]})
    provider = SnapshotProvider(
        tables={"drivers": pd.DataFrame({"driverId": [1]})},
        time_columns={"drivers": None},
    )

    write_agent_bundle(
        definition=definition,
        provider=provider,
        train_table=train,
        validation_input=val_input,
        schema={"drivers": {"time_col": None}},
        validation_cutoff=pd.Timestamp("2020-01-01"),
        workspace=tmp_path,
    )

    assert (tmp_path / "train_table.parquet").exists()
    assert (tmp_path / "validation_queries.parquet").exists()
    written = pd.read_parquet(tmp_path / "validation_queries.parquet")
    assert "position" not in written
    assert not any("gold" in path.name.lower() for path in tmp_path.rglob("*"))


def test_load_prepared_task_uses_masked_validation_view(monkeypatch, tmp_path) -> None:
    from relbench_sidecar.catalog import get_task_definition
    from relbench_sidecar.prepare import load_prepared_task

    results = FakeRelTable(
        pd.DataFrame(
            {
                "date": pd.to_datetime(["2019-01-01", "2020-01-01"]),
                "driverId": [1, 1],
            }
        ),
        time_col="date",
        foreign_keys={"driverId": "drivers"},
    )
    drivers = FakeRelTable(
        pd.DataFrame({"driverId": [1]}),
        pkey_col="driverId",
    )
    database = SimpleNamespace(table_dict={"results": results, "drivers": drivers})
    train = FakeRelTable(
        pd.DataFrame(
            {
                "date": pd.to_datetime(["2019-01-01"]),
                "driverId": [1],
                "position": [4.0],
            }
        )
    )
    validation = FakeRelTable(
        pd.DataFrame(
            {
                "date": pd.to_datetime(["2020-01-01", "2020-03-01"]),
                "driverId": [1, 1],
                "position": [3.0, 5.0],
            }
        )
    )
    dataset = SimpleNamespace(
        val_timestamp=pd.Timestamp("2020-01-01"),
        get_db=lambda: database,
    )
    task = SimpleNamespace(
        dataset=dataset,
        get_table=lambda split, mask_input_cols=False: (
            train if split == "train" else validation
        ),
    )
    relbench_module = ModuleType("relbench")
    tasks_module = ModuleType("relbench.tasks")
    tasks_module.get_task = lambda dataset_name, task_name, download: task
    monkeypatch.setitem(sys.modules, "relbench", relbench_module)
    monkeypatch.setitem(sys.modules, "relbench.tasks", tasks_module)

    prepared = load_prepared_task(
        get_task_definition("driver-position"),
        tmp_path / "cache",
        download=False,
    )

    assert prepared.definition.task_name == "driver-position"
    assert prepared.validation_input.columns.tolist() == ["date", "driverId"]
    assert prepared.row_order.tolist() == list(range(len(prepared.validation_input)))
    assert prepared.validation_target_table.df["position"].tolist() == [3.0, 5.0]

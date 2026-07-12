from dataclasses import FrozenInstanceError
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from relbench_sidecar.catalog import get_task_definition
from relbench_sidecar.interventions import (
    PROFILE_NAMES,
    get_profile,
    write_contract_preflight,
)
from relbench_sidecar.prepare import PreparedTask, SnapshotProvider, write_agent_bundle


def test_profile_registry_has_exact_stable_profiles() -> None:
    assert PROFILE_NAMES == (
        "baseline",
        "relbench_contract_guard_v1",
        "relbench_stop_submit_v1",
        "relbench_contract_stop_v1",
        "relbench_circuit_temporal_reasoning_v1",
    )

    baseline = get_profile("baseline")
    assert baseline.name == "baseline"
    assert baseline.skill_cards == ()
    assert baseline.contract_guard is False
    assert baseline.stop_submit is False

    contract = get_profile("relbench_contract_guard_v1")
    assert contract.skill_cards == ("relbench_contract_guard_v1",)
    assert contract.contract_guard is True
    assert contract.stop_submit is False

    stop = get_profile("relbench_stop_submit_v1")
    assert stop.skill_cards == ("relbench_stop_submit_v1",)
    assert stop.contract_guard is False
    assert stop.stop_submit is True

    combined = get_profile("relbench_contract_stop_v1")
    assert combined.skill_cards == (
        "relbench_contract_guard_v1",
        "relbench_stop_submit_v1",
    )
    assert combined.contract_guard is True
    assert combined.stop_submit is True

    for profile in (baseline, contract, stop, combined):
        assert profile.reasoning_guidance is False
        assert profile.allowed_tasks is None
        for task_name in (
            "driver-position",
            "driver-dnf",
            "driver-circuit-compete",
        ):
            profile.require_task(task_name)

    reasoning = get_profile("relbench_circuit_temporal_reasoning_v1")
    assert reasoning.skill_cards == (
        "relbench_contract_guard_v1",
        "relbench_circuit_temporal_reasoning_v1",
    )
    assert reasoning.contract_guard is True
    assert reasoning.stop_submit is False
    assert reasoning.reasoning_guidance is True
    assert reasoning.allowed_tasks == ("driver-circuit-compete",)
    reasoning.require_task("driver-circuit-compete")
    with pytest.raises(
        ValueError,
        match=(
            "^RelBench profile relbench_circuit_temporal_reasoning_v1 "
            "does not support task driver-dnf$"
        ),
    ):
        reasoning.require_task("driver-dnf")


def test_profile_is_frozen() -> None:
    with pytest.raises(FrozenInstanceError):
        get_profile("baseline").name = "changed"


def test_unknown_profile_fails_closed() -> None:
    with pytest.raises(
        ValueError,
        match="^unsupported RelBench profile: unknown$",
    ):
        get_profile("unknown")


def _prepared_link_task() -> PreparedTask:
    definition = get_task_definition("driver-circuit-compete")
    provider = SnapshotProvider(
        tables={
            "races": pd.DataFrame(
                {
                    "date": pd.to_datetime(["2019-01-01", "2019-01-02", "2020-01-01"]),
                    "raceId": [1, 2, 3],
                }
            ),
            "drivers": pd.DataFrame({"driverId": [1, 2]}),
        },
        time_columns={"races": "date", "drivers": None},
    )
    return PreparedTask(
        definition=definition,
        task=None,
        provider=provider,
        train_table=pd.DataFrame(
            {
                "date": pd.to_datetime(["2019-01-01", "2019-01-02"]),
                "driverId": [1, 2],
                "circuitId": [987654321, 11],
            }
        ),
        validation_input=pd.DataFrame(
            {
                "date": pd.to_datetime(["2020-01-01", "2020-01-01", "2020-02-01"]),
                "driverId": [1, 2, 1],
            }
        ),
        validation_target_table=None,
        schema={
            "races": {
                "columns": ["date", "raceId"],
                "time_col": "date",
                "pkey_col": "raceId",
                "foreign_keys": {},
            },
            "drivers": {
                "columns": ["driverId"],
                "time_col": None,
                "pkey_col": "driverId",
                "foreign_keys": {},
            },
        },
        validation_cutoff=pd.Timestamp("2020-01-01"),
        row_order=np.arange(3, dtype=np.int64),
        num_destination_nodes=12,
    )


def _write_preflight_workspace(workspace: Path) -> PreparedTask:
    prepared = _prepared_link_task()
    write_agent_bundle(
        definition=prepared.definition,
        provider=prepared.provider,
        train_table=prepared.train_table,
        validation_input=prepared.validation_input,
        schema=prepared.schema,
        validation_cutoff=prepared.validation_cutoff,
        workspace=workspace,
    )
    write_contract_preflight(workspace, prepared)
    return prepared


def _run_preflight(
    workspace: Path, submission: str
) -> subprocess.CompletedProcess[str]:
    (workspace / "submission.py").write_text(submission, encoding="utf-8")
    return subprocess.run(
        [sys.executable, "submission_preflight.py"],
        cwd=workspace,
        text=True,
        capture_output=True,
        check=False,
    )


def test_contract_preflight_accepts_valid_numpy_link_predictions(
    tmp_path: Path,
) -> None:
    prepared = _prepared_link_task()
    prepared.validation_input = pd.DataFrame(
        {
            "date": pd.to_datetime(
                ["2020-02-01", "2020-01-01", "2020-03-01", "2020-01-01"]
            ),
            "driverId": [1, 1, 2, 2],
        }
    )
    write_agent_bundle(
        definition=prepared.definition,
        provider=prepared.provider,
        train_table=prepared.train_table,
        validation_input=prepared.validation_input,
        schema=prepared.schema,
        validation_cutoff=prepared.validation_cutoff,
        workspace=tmp_path,
    )
    write_contract_preflight(tmp_path, prepared)

    result = _run_preflight(
        tmp_path,
        """\
import numpy as np
import pandas as pd

def fit(train_db, train_table, task_spec):
    assert train_db.max_seed_time == train_table["date"].max()
    assert len(train_db.at(train_db.max_seed_time)["races"]) == 2
    return None

def predict(model, db_snapshot, query_table, task_spec):
    assert len(query_table) == 2
    assert query_table.index.equals(pd.RangeIndex(0, len(query_table)))
    return np.tile(np.arange(10, dtype=np.int64), (len(query_table), 1))
""",
    )

    assert result.returncode == 0
    assert result.stdout == "PREFLIGHT_OK\n"
    assert result.stderr == ""


@pytest.mark.parametrize(
    ("submission", "error_fragment"),
    [
        (
            """\
def fit(train_db, train_table, task_spec):
    return train_db["races"]
def predict(model, db_snapshot, query_table, task_spec):
    return []
""",
            "not subscriptable",
        ),
        (
            """\
import pandas as pd
def fit(train_db, train_table, task_spec):
    return None
def predict(model, db_snapshot, query_table, task_spec):
    return pd.DataFrame({"date": query_table["date"], "driverId": query_table["driverId"], "prediction": 1})
""",
            "shape mismatch",
        ),
        (
            """\
import numpy as np
def fit(train_db, train_table, task_spec):
    return None
def predict(model, db_snapshot, query_table, task_spec):
    return np.tile(np.arange(9, dtype=np.int64), (len(query_table), 1))
""",
            "shape mismatch",
        ),
        (
            """\
import numpy as np
def fit(train_db, train_table, task_spec):
    return None
def predict(model, db_snapshot, query_table, task_spec):
    values = np.tile(np.arange(10, dtype=np.int64), (len(query_table), 1))
    values[0, 0] = 12
    return values
""",
            "out of range",
        ),
        (
            """\
import numpy as np
def fit(train_db, train_table, task_spec):
    return None
def predict(model, db_snapshot, query_table, task_spec):
    values = np.tile(np.arange(10, dtype=np.int64), (len(query_table), 1))
    values[:, 1] = values[:, 0]
    return values
""",
            "must be unique",
        ),
    ],
)
def test_contract_preflight_rejects_invalid_submission_outputs(
    tmp_path: Path,
    submission: str,
    error_fragment: str,
) -> None:
    _write_preflight_workspace(tmp_path)

    result = _run_preflight(tmp_path, submission)

    assert result.returncode != 0
    assert result.stdout == ""
    assert error_fragment in result.stderr
    assert len(result.stderr) <= 600


def test_contract_preflight_files_are_label_safe_and_workspace_relative(
    tmp_path: Path,
) -> None:
    prepared = _write_preflight_workspace(tmp_path)

    contract = json.loads(
        (tmp_path / "preflight_contract.json").read_text(encoding="utf-8")
    )
    assert contract == {
        "prediction_contract": {
            "kind": "topk_ids",
            "maximum": None,
            "minimum": None,
            "width": 10,
        },
        "num_destination_nodes": 12,
    }
    generated_text = "\n".join(
        (tmp_path / name).read_text(encoding="utf-8")
        for name in ("preflight_contract.json", "submission_preflight.py")
    )
    forbidden = [
        "987654321",
        "evaluator",
        "baseline",
        "cache",
        str(tmp_path),
        str(Path.home()),
    ]
    assert all(value not in generated_text for value in forbidden)
    assert prepared.num_destination_nodes == 12

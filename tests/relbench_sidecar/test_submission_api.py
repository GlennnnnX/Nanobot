import site
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from relbench_sidecar.catalog import get_task_definition
from relbench_sidecar.prepare import SnapshotProvider
from relbench_sidecar.submission_api import (
    SubmissionExecutionInput,
    execute_submission,
    validate_prediction_batch,
)


VALID_SUBMISSION = """
import os
from datetime import timedelta
from pathlib import Path

for name in (
    "VOLCENGINE_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "DASHSCOPE_API_KEY",
    "AZURE_OPENAI_API_KEY",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "UNRELATED_SECRET",
):
    assert name not in os.environ
assert os.environ["LANG"] == "C"
assert os.environ["LC_ALL"] == "C"
assert os.environ["TZ"] == "UTC"
assert Path(os.environ["TMPDIR"]).name == "runtime_tmp"
assert Path(os.environ["TMP"]).name == "runtime_tmp"
assert Path(os.environ["TEMP"]).name == "runtime_tmp"
assert os.environ["PATH"]
assert Path(os.environ["HOME"]).name == "execution_home"
assert Path(os.environ["RELBENCH_CACHE_DIR"]).name == "agent_cache"
assert os.environ["PYTHONNOUSERSITE"] == "1"
assert os.environ["PIP_NO_INDEX"] == "1"
assert os.environ["UV_OFFLINE"] == "1"

def fit(train_db, train_table, task_spec):
    assert Path(os.environ["RELBENCH_CACHE_DIR"]).name == "agent_cache"
    assert list(Path(os.environ["RELBENCH_CACHE_DIR"]).iterdir()) == []
    assert not isinstance(train_db, dict)
    assert train_db.table_names == ("events",)
    training_seed = train_table[task_spec["time_col"]].max()
    assert train_db.max_seed_time == training_seed
    training_snapshot = train_db.at(training_seed)
    assert isinstance(training_snapshot, dict)
    assert training_snapshot["events"].empty
    try:
        train_db.at(training_seed + timedelta(days=1))
    except ValueError as exc:
        assert "max_seed_time" in str(exc)
    else:
        raise AssertionError("post-training SnapshotProvider access must fail closed")
    return None

def predict(model, db_snapshot, query_table, task_spec):
    assert isinstance(db_snapshot, dict)
    assert set(db_snapshot) == {"events"}
    assert (db_snapshot["events"]["date"] <= query_table["date"].iloc[0]).all()
    return query_table["driverId"].astype(float).tolist()
"""

MINIMAL_SUBMISSION = """
def fit(train_db, train_table, task_spec):
    return None

def predict(model, db_snapshot, query_table, task_spec):
    return query_table[task_spec["entity_col"]].astype(float).tolist()
"""


def execution_input(tmp_path: Path) -> SubmissionExecutionInput:
    return SubmissionExecutionInput(
        definition=get_task_definition("driver-position"),
        provider=SnapshotProvider(
            tables={
                "events": pd.DataFrame(
                    {
                        "date": pd.to_datetime(["2020-01-01", "2020-02-01"]),
                        "driverId": [1, 2],
                    }
                )
            },
            time_columns={"events": "date"},
        ),
        train_table=pd.DataFrame(
            {
                "date": [pd.Timestamp("2019-01-01")],
                "driverId": [1],
                "position": [4.0],
            }
        ),
        validation_input=pd.DataFrame(
            {
                "date": pd.to_datetime(["2020-02-01", "2020-01-01"]),
                "driverId": [2, 1],
            }
        ),
        num_destination_nodes=None,
        agent_cache_dir=tmp_path / "agent_cache",
    )


def test_regression_requires_finite_vector() -> None:
    definition = get_task_definition("driver-position")
    assert validate_prediction_batch(
        np.array([3.5, 4.0]),
        definition,
        rows=2,
        num_destination_nodes=None,
    ).tolist() == [3.5, 4.0]
    with pytest.raises(ValueError, match="finite"):
        validate_prediction_batch(
            np.array([3.5, np.nan]),
            definition,
            rows=2,
            num_destination_nodes=None,
        )


def test_regression_requires_one_dimensional_vector() -> None:
    definition = get_task_definition("driver-position")
    with pytest.raises(ValueError, match="one-dimensional"):
        validate_prediction_batch(
            np.array([[3.5], [4.0]]),
            definition,
            rows=2,
            num_destination_nodes=None,
        )


def test_binary_requires_probabilities() -> None:
    definition = get_task_definition("driver-dnf")
    with pytest.raises(ValueError, match=r"\[0, 1\]"):
        validate_prediction_batch(
            np.array([0.2, 1.1]),
            definition,
            rows=2,
            num_destination_nodes=None,
        )


def test_link_requires_unique_in_range_top_ten() -> None:
    definition = get_task_definition("driver-circuit-compete")
    valid = np.vstack([np.arange(10), np.arange(10, 20)])
    assert validate_prediction_batch(
        valid,
        definition,
        rows=2,
        num_destination_nodes=20,
    ).shape == (2, 10)
    duplicate = valid.copy()
    duplicate[0, 1] = duplicate[0, 0]
    with pytest.raises(ValueError, match="unique"):
        validate_prediction_batch(
            duplicate,
            definition,
            rows=2,
            num_destination_nodes=20,
        )


def test_execute_submission_restores_original_row_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_names = (
        "VOLCENGINE_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "DASHSCOPE_API_KEY",
        "AZURE_OPENAI_API_KEY",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "UNRELATED_SECRET",
    )
    for name in secret_names:
        monkeypatch.setenv(name, "must-not-reach-submission")
    runtime_tmp = tmp_path / "runtime_tmp"
    runtime_tmp.mkdir()
    for name, value in {
        "LANG": "C",
        "LC_ALL": "C",
        "TZ": "UTC",
        "TMPDIR": str(runtime_tmp),
        "TMP": str(runtime_tmp),
        "TEMP": str(runtime_tmp),
    }.items():
        monkeypatch.setenv(name, value)
    submission = tmp_path / "submission.py"
    submission.write_text(VALID_SUBMISSION, encoding="utf-8")
    predictions = tmp_path / "predictions.npy"

    result = execute_submission(
        submission,
        execution_input(tmp_path),
        timeout_s=5,
        predictions_path=predictions,
    )

    assert result.status == "prediction_ready"
    assert np.load(predictions).tolist() == [2.0, 1.0]


def test_non_empty_agent_cache_is_rejected_before_submission_import(
    tmp_path: Path,
) -> None:
    execution = execution_input(tmp_path)
    execution.agent_cache_dir.mkdir()
    (execution.agent_cache_dir / "stale.txt").write_text("stale", encoding="utf-8")
    import_marker = tmp_path / "submission_imported.txt"
    submission = tmp_path / "submission.py"
    submission.write_text(
        "from pathlib import Path\n"
        f"Path({str(import_marker)!r}).write_text('imported', encoding='utf-8')\n"
        "def fit(*args): return None\n"
        "def predict(model, db_snapshot, query_table, task_spec):\n"
        "    return query_table['driverId'].astype(float).tolist()\n",
        encoding="utf-8",
    )

    result = execute_submission(
        submission,
        execution,
        timeout_s=5,
        predictions_path=tmp_path / "predictions.npy",
    )

    assert result.status == "prediction_contract_error"
    assert result.error == "agent cache directory must be empty"
    assert not import_marker.exists()


@pytest.mark.parametrize("local_name", ["agent_cache", "execution_home"])
def test_execution_directories_reject_external_symlinks_before_import(
    tmp_path: Path,
    local_name: str,
) -> None:
    external_target = tmp_path / "external" / local_name
    external_target.mkdir(parents=True)
    (tmp_path / local_name).symlink_to(external_target, target_is_directory=True)
    import_marker = tmp_path / "submission_imported.txt"
    submission = tmp_path / "submission.py"
    submission.write_text(
        "from pathlib import Path\n"
        f"Path({str(import_marker)!r}).write_text('imported', encoding='utf-8')\n"
        + MINIMAL_SUBMISSION,
        encoding="utf-8",
    )

    result = execute_submission(
        submission,
        execution_input(tmp_path),
        timeout_s=5,
        predictions_path=tmp_path / "predictions.npy",
    )

    assert result.status == "prediction_contract_error"
    assert "symlink" in result.error
    assert not import_marker.exists()


def test_submission_cannot_import_inherited_user_site(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_base = tmp_path / "user_base"
    monkeypatch.setenv("PYTHONUSERBASE", str(user_base))
    monkeypatch.delenv("PYTHONNOUSERSITE", raising=False)
    monkeypatch.setattr(site, "USER_BASE", None)
    monkeypatch.setattr(site, "USER_SITE", None)
    user_site = Path(site.getusersitepackages())
    user_site.mkdir(parents=True)
    (user_site / "inherited_user_module.py").write_text(
        "VISIBLE = True\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(user_site))
    submission = tmp_path / "submission.py"
    submission.write_text(
        "try:\n"
        "    import inherited_user_module\n"
        "except ModuleNotFoundError:\n"
        "    pass\n"
        "else:\n"
        "    raise RuntimeError('inherited user site is visible')\n"
        + MINIMAL_SUBMISSION,
        encoding="utf-8",
    )

    result = execute_submission(
        submission,
        execution_input(tmp_path),
        timeout_s=5,
        predictions_path=tmp_path / "predictions.npy",
    )

    assert result.status == "prediction_ready"
    assert str(user_site) in sys.path


def test_missing_predict_is_import_error(tmp_path: Path) -> None:
    submission = tmp_path / "submission.py"
    submission.write_text("def fit(*args): return None\n", encoding="utf-8")
    result = execute_submission(
        submission,
        execution_input(tmp_path),
        timeout_s=5,
        predictions_path=tmp_path / "predictions.npy",
    )
    assert result.status == "submission_import_error"


def test_predict_timeout_is_classified(tmp_path: Path) -> None:
    submission = tmp_path / "submission.py"
    submission.write_text(
        "def fit(*args): return None\n"
        "def predict(*args):\n"
        "    import time\n"
        "    time.sleep(5)\n",
        encoding="utf-8",
    )
    result = execute_submission(
        submission,
        execution_input(tmp_path),
        timeout_s=0.1,
        predictions_path=tmp_path / "predictions.npy",
    )
    assert result.status == "prediction_timeout"

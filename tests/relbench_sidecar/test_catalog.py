from relbench_sidecar.catalog import TASKS, get_task_definition


def test_catalog_contains_only_approved_rel_f1_tasks() -> None:
    assert set(TASKS) == {
        "driver-position",
        "driver-dnf",
        "driver-circuit-compete",
    }


def test_catalog_pins_official_prediction_contracts() -> None:
    regression = get_task_definition("driver-position")
    binary = get_task_definition("driver-dnf")
    link = get_task_definition("driver-circuit-compete")

    assert regression.task_type == "regression"
    assert regression.primary_metric == "r2"
    assert regression.contract.kind == "float_vector"
    assert binary.primary_metric == "roc_auc"
    assert binary.contract.minimum == 0.0
    assert binary.contract.maximum == 1.0
    assert link.primary_metric == "link_prediction_map"
    assert link.contract.kind == "topk_ids"
    assert link.contract.width == 10


def test_unknown_task_is_rejected() -> None:
    try:
        get_task_definition("driver-top3")
    except ValueError as exc:
        assert str(exc) == "unsupported rel-f1 task: driver-top3"
    else:
        raise AssertionError("expected ValueError")

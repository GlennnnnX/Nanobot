from __future__ import annotations

from .program_sampler import ProgramSpec


def render_question(spec: ProgramSpec, *, mode: str = "explicit_tables", data_files: list[str] | None = None) -> str:
    prefix = ""
    if mode == "explicit_tables" and data_files:
        visible = "、".join(data_files[:3])
        prefix = f"可使用数据表：{visible}。"

    params = spec.params
    family = spec.task_family
    if family == "A_yoy_contribution_decomposition":
        body = (
            f"在 coverage >= 95% 且 comparable_scope 为真的省份中，"
            f"{params['period']} {params['business_line']}指标值同比增长由哪个省贡献最大？"
            "请给出该省当前值、去年同期值、增长额、全国增长额和贡献率。"
        )
    elif family == "B_hierarchical_reversal":
        body = (
            f"{params['province']}在{params['period']}整体指标值同比为正时，"
            f"地市层面是否存在连续{params['min_len']}个月同比为负的地市？"
            "如果存在，请列出这些地市及其负增长合计。"
        )
    elif family == "C_cumulative_to_monthly_definition_switch":
        body = (
            f"如果表中指标字段是累计值，请先转换为当月值，再判断"
            f"{params['period']} {params['business_line']}哪个省环比下降最大。"
            "请给出当月值、上月值、下降额和环比。"
        )
    elif family == "D_multi_table_reconciliation":
        body = (
            "省级汇总表中的总收入与分业务/分渠道表汇总后的总收入在哪些月份不一致？"
            f"请重点核查{params['period']} {params['province']}，并说明最大差异来自哪里。"
        )
    elif family == "E_coverage_rule_scope":
        body = (
            "只在计算 SLO/coverage-sensitive 指标时使用 coverage >= 95% 过滤。"
            f"对于普通财务指标 accounting calculation，不应错误过滤。请计算{params['period']} "
            f"{params['business_line']}全国指标值，并说明 coverage rule 是否适用。"
        )
    elif family == "F_abstention_insufficient_evidence":
        body = (
            f"比较{params['province_a']}和{params['province_b']} {params['business_line']} "
            "Q2 同比增速；只有两省都有完整去年同期数据且 comparable_scope 为真时才能回答，"
            "否则请拒答并说明缺失证据。"
        )
    elif family == "G_primary_driver_ranking_with_hedge":
        body = (
            f"{params['period']}全国指标值较{params['previous_period']}下降主要由哪些省/指标线驱动？"
            f"请排名 top-{params['k']} 并用贡献率支持；注意不能把贡献排名写成确定因果。"
        )
    elif family == "H_boundary_sustained_incident":
        body = (
            f"找出{params['province']} {params['metric']}连续{params['min_len']}个月低于"
            f"{params['threshold']}的主 incident window；不要把前置下滑信号和 recovery tail 并入主 incident。"
        )
    else:
        raise ValueError(f"unknown task family: {family}")
    return prefix + body

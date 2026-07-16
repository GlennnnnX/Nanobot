from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping

from .fingerprints import instantiated_program_fingerprint
from .models import TaskProgramIR
from .semantic_render import (
    CompactRenderError,
    PublicSemanticPlan,
    _assert_no_internal_leakage,
    _literal,
    compile_public_semantic_plan,
)


RENDER_CONTRACT = "business_contract_experiment_one_v1"


@dataclass(frozen=True)
class _BusinessContract:
    objective: str
    metric_contract: str
    decision_target: str


def _hpg_episode_air_visit(plan: PublicSemanticPlan) -> _BusinessContract:
    genre = _literal(plan.context["genre"])
    return _BusinessContract(
        objective=(
            "Identify the mapped Air/HPG store pair whose sustained HPG booking "
            "activity is followed by the strongest Air-booking and realized-visit response."
        ),
        metric_contract=(
            f"Eligible HPG activity dates have at least 2 HPG reservation records and "
            f"map to an Air store in genre {genre}. For each mapped Air/HPG pair, "
            "consecutive distinct eligible dates form an episode with inclusive start "
            "and end and length equal to its number of dates. The Air response is that "
            "store's earliest Air reservation date strictly after the episode end. The "
            "visit response is the earliest visit for the same Air store on or after the "
            "calendar day one day after the Air response. Episodes without both responses "
            "or the required calendar date are ineligible."
        ),
        decision_target=(
            "Choose the episode by visit-response visitors descending, calendar holiday "
            "flag descending, Air-response reserved visitors descending, and episode "
            "length descending; then break ties by Air store ID, HPG store ID, episode "
            "start, episode end, episode ordinal, Air-response date, calendar date, and "
            "visit-response date ascending, with NULL last."
        ),
    )


def _holiday_segment_delayed_response(plan: PublicSemanticPlan) -> _BusinessContract:
    genre = _literal(plan.context["genre"])
    return _BusinessContract(
        objective=(
            "Find the strongest delayed realized-demand response associated with the "
            "dominant holiday booking episode."
        ),
        metric_contract=(
            f"A holiday booking date is an Air reservation date for a genre {genre} "
            "store whose calendar holiday flag is 1. Consecutive distinct holiday "
            "booking dates for a store form an episode; start and end are inclusive and "
            "length is the number of dates. Episodes shorter than 2 dates are ineligible. "
            "Define the focal episode as the longest eligible episode, breaking ties by "
            "episode end, episode start, and Air store ID ascending. Its booking baseline "
            "is the earliest genre-matching Air reservation on or after the episode start. "
            "Its delayed response is the earliest visit for the same store on or after 7 "
            "calendar days past the episode end. The response ratio is response visitors "
            "divided by baseline reserved visitors; a missing or zero denominator makes "
            "the case ineligible."
        ),
        decision_target=(
            "Choose by response ratio descending, then response date, Air store ID, and "
            "episode start ascending, with NULL last."
        ),
    )


def _cross_platform_disagreement(plan: PublicSemanticPlan) -> _BusinessContract:
    genre = _literal(plan.context["genre"])
    return _BusinessContract(
        objective=(
            "Find the same-day cross-platform booking disagreement followed by the "
            "largest acceleration in realized visits."
        ),
        metric_contract=(
            f"A candidate is a same-date Air/HPG reservation pair for a mapped Air store "
            f"in genre {genre}, with at least 2 HPG reservation records. Lead-time gap is "
            "HPG mean lead days minus Air mean lead days. Booking-volume ratio is HPG "
            "reserved visitors divided by Air reserved visitors; a missing or zero Air "
            "total makes the case ineligible. The response dates are the first two visit "
            "dates for that Air store strictly after the shared booking date. Response "
            "change is visitors on the second response date minus visitors on the first; "
            "cases without both dates are ineligible."
        ),
        decision_target=(
            "Choose by response change, lead-time gap, and booking-volume ratio descending; "
            "then break ties by second response date, Air store ID, HPG store ID, and "
            "shared booking date ascending, with NULL last."
        ),
    )


def _shifted_booking_two_visit(plan: PublicSemanticPlan) -> _BusinessContract:
    genre = _literal(plan.context["genre"])
    return _BusinessContract(
        objective=(
            "Find the booking whose two-visit response after a short calendar delay has "
            "the strongest holiday-adjusted growth."
        ),
        metric_contract=(
            f"A candidate is an Air reservation for a genre {genre} store with at least "
            "2 reservation records. Its response dates are the first visit for the same "
            "store strictly after 2 calendar days past the booking date and the next visit "
            "strictly after that first response. Response change is second-response "
            "visitors minus first-response visitors. The second response date must have a "
            "calendar row; cases without both responses are ineligible."
        ),
        decision_target=(
            "Choose by the second response date's holiday flag descending, response change "
            "descending, and Air mean reservation lead days descending; then break ties by "
            "second response date, Air store ID, and booking date ascending, with NULL last."
        ),
    )


def _shifted_friday_hpg_episode(plan: PublicSemanticPlan) -> _BusinessContract:
    genre = _literal(plan.context["genre"])
    return _BusinessContract(
        objective=(
            "Find the cross-platform response episode associated with Friday-shifted Air "
            "bookings and the largest later realized visit."
        ),
        metric_contract=(
            f"A qualifying Air booking belongs to a genre {genre} store and lands on a "
            "Friday after shifting its booking date forward by 2 calendar days. For each "
            "qualifying booking, its HPG response date is the earliest HPG reservation date "
            "on or after that shifted date for an HPG store mapped to the same Air store. "
            "For each mapped Air/HPG pair, consecutive distinct HPG response dates form an "
            "episode with inclusive start and end and length equal to its number of dates. "
            "The realized response is the earliest visit for the Air store strictly after "
            "the episode end. Cases without the HPG or visit response are ineligible."
        ),
        decision_target=(
            "Choose by realized-response visitors descending and episode length descending; "
            "then break ties by Air store ID, HPG store ID, episode start, episode end, "
            "episode ordinal, and realized-response date ascending, with NULL last."
        ),
    )


def _holiday_booking_episode(plan: PublicSemanticPlan) -> _BusinessContract:
    genre = _literal(plan.context["genre"])
    return _BusinessContract(
        objective=(
            "Find the holiday booking episode followed by the largest increase across the "
            "next two realized visit dates."
        ),
        metric_contract=(
            f"A holiday booking date is an Air reservation date for a genre {genre} store "
            "whose calendar holiday flag is 1. Consecutive distinct holiday booking dates "
            "for a store form an episode with inclusive start and end and length equal to "
            "its number of dates. The response dates are the first two visit dates for the "
            "same store strictly after the episode end. Response change is visitors on the "
            "second response date minus visitors on the first; episodes without both "
            "responses are ineligible."
        ),
        decision_target=(
            "Choose by response change descending and episode length descending; then break "
            "ties by episode start, first response date, second response date, Air store ID, "
            "and episode ordinal ascending, with NULL last."
        ),
    )


def _business_output_description(description: str) -> str:
    replacements = (
        (
            "realized visitor count at temporal successor 2",
            "realized visitor count on the second response date",
        ),
        (
            "realized visitor count at temporal successor 1",
            "realized visitor count on the first response date",
        ),
        (
            "Air reserved-visitor total at temporal successor 1",
            "Air reserved-visitor total at the booking baseline",
        ),
        (
            "HPG store identifier at temporal successor 1",
            "HPG store identifier associated with the HPG response episode",
        ),
        ("date of temporal successor 1", "first response date"),
        ("date of temporal successor 2", "second response date"),
    )
    rendered = description
    for source, target in replacements:
        rendered = rendered.replace(source, target)
    return rendered


_PROGRAM_CONTRACTS: dict[str, Callable[[PublicSemanticPlan], _BusinessContract]] = {
    "ef5f228f8a4d281d1562e6dcfb747cd3b54597093a62927746a7f190fb9fa5ca": (
        _hpg_episode_air_visit
    ),
    "e7e3f7b66563eecb38fded36ab162002862a0ff7f034499ea6ce460c8b2f8342": (
        _holiday_segment_delayed_response
    ),
    "7e6aaca838668eccabb72dbfb1171d2795a97ab6de1ec0b42f3f2863be8d5b6c": (
        _cross_platform_disagreement
    ),
    "aef4590c665bff4718cf6fc8eae78ddbef336f23e253d7066da0289b2a5bc94d": (
        _shifted_booking_two_visit
    ),
    "8a8af571e4a31a5e326b831acec4c53f4433362cb415427ddc7fd07be99010df": (
        _shifted_friday_hpg_episode
    ),
    "65340c05ed6435807dfa51dd1df2e24b7df218e879986e92e9a5007e832b5514": (
        _holiday_booking_episode
    ),
}


def render_business_contract(
    program: TaskProgramIR,
    context: Mapping[str, Any],
) -> str:
    """Render the six frozen experiment-one programs as business contracts."""

    program_sha256 = instantiated_program_fingerprint(program)
    try:
        contract_builder = _PROGRAM_CONTRACTS[program_sha256]
    except KeyError as exc:
        raise CompactRenderError(
            "business_contract_unsupported_program", program_sha256
        ) from exc

    plan = compile_public_semantic_plan(program, context)
    contract = contract_builder(plan)
    answer_names = [output.name for output in plan.outputs]
    lines = [
        "Analyze the supplied Recruit Restaurant logical tables.",
        (
            f"Use window `{plan.context['window_start']}` (inclusive) through "
            f"`{plan.context['window_end']}` (exclusive). Missing observations are not "
            "zeros; rows missing a required key or metric are ineligible."
        ),
        "",
        f"Business goal: {contract.objective}",
        "",
        "Data catalog:",
        *plan.source_lines,
        plan.window_line,
        "",
        f"Metric contract: {contract.metric_contract}",
        "",
        f"Decision target: {contract.decision_target}",
        "",
        "Return fields from the selected business case:",
        *[
            f"- `{output.name}` ({output.value_type}): "
            f"{_business_output_description(output.description)}."
            for output in plan.outputs
        ],
        "",
        (
            "Return exactly one raw JSON object and no Markdown or prose. It must contain "
            f"only these fields: {', '.join(answer_names)}. Do not round intermediate "
            "calculations; finite number fields must be accurate within 1e-6, integer "
            "fields must be JSON integers, and dates must use YYYY-MM-DD."
        ),
    ]
    text = "\n".join(lines)
    _assert_no_internal_leakage(program, text)
    return text


def business_objective(
    program: TaskProgramIR,
    context: Mapping[str, Any],
) -> str:
    """Return only the frozen program's natural business objective."""

    program_sha256 = instantiated_program_fingerprint(program)
    try:
        contract_builder = _PROGRAM_CONTRACTS[program_sha256]
    except KeyError as exc:
        raise CompactRenderError(
            "business_contract_unsupported_program", program_sha256
        ) from exc
    return contract_builder(compile_public_semantic_plan(program, context)).objective


__all__ = ["RENDER_CONTRACT", "business_objective", "render_business_contract"]

"""Studio requests that read and write a course's grading policy."""

from typing import Any

from sparkth.lib.enums import Method
from sparkth.lib.exceptions import LMSRequestError
from sparkth.plugins.openedx.client import OpenEdxClient
from sparkth.plugins.openedx.exceptions import GradingPolicyNotBuilt

GRADING_ENDPOINT = "api/contentstore/v1/course_grading/{course_id}"

# The fields Studio reads back from the policy it is sent, and fails without.
_REQUIRED_POLICY_FIELDS = ("graders", "grade_cutoffs", "grace_period", "minimum_grade_credit")
_GRADER_FIELDS = ("type", "min_count", "drop_count", "weight")
_MAX_WEIGHT = 100


async def get_grading_policy(client: OpenEdxClient, course_id: str) -> dict[str, Any]:
    """Return the course's grading policy as Studio holds it.

    The policy holds the graders, the grade cutoffs, the grace period and the minimum grade for credit.

    Args:
        client: The client that sends the request to Studio.
        course_id: The course whose policy is read, such as ``course-v1:Org+N+R``.

    Returns:
        Studio's description of the policy.

    Raises:
        LMSRequestError: When Studio refuses the read, cannot be reached, or replies without a policy.
    """
    policy, _ = await _get_policy_and_credit_flag(client, course_id)
    return policy


async def _get_policy_and_credit_flag(client: OpenEdxClient, course_id: str) -> tuple[dict[str, Any], bool]:
    """Read the course's grading policy, and whether the course is a credit course."""
    endpoint = GRADING_ENDPOINT.format(course_id=course_id)
    reply = await client.get(client.studio_url, endpoint)
    policy = reply.get("course_details")
    if not isinstance(policy, dict) or not policy:
        raise LMSRequestError(Method.GET, endpoint, 502, f"Studio's reply for course {course_id} has no grading policy")
    return policy, reply.get("is_credit_course") is True


async def update_grading_policy(
    client: OpenEdxClient,
    course_id: str,
    graders: list[dict[str, Any]],
    grade_cutoffs: dict[str, float],
) -> dict[str, Any]:
    """Replace the course's graders and grade cutoffs, keeping every other field of its policy.

    Studio takes the whole policy in one write, so the current policy is read first and written back
    with only the graders and cutoffs replaced; a partial body would fail or reset the other fields.

    Args:
        client: The client that sends the requests to Studio.
        course_id: The course whose policy is written, such as ``course-v1:Org+N+R``.
        graders: Each as ``type``, ``min_count``, ``drop_count``, ``short_label`` and ``weight``, in percent.
        grade_cutoffs: Each grade label mapped to the fraction of the total, from 0 to 1, that earns it.

    Returns:
        Studio's description of the saved policy.

    Raises:
        GradingPolicyNotBuilt: When a grader or cutoff holds a value Studio cannot use, or a credit
            course's minimum grade for credit would sit below the lowest cutoff.
        LMSRequestError: When Studio refuses a request, cannot be reached, or the current policy lacks
            a field Studio needs back.
    """
    _check_policy(graders, grade_cutoffs)
    endpoint = GRADING_ENDPOINT.format(course_id=course_id)
    policy, is_credit_course = await _get_policy_and_credit_flag(client, course_id)
    policy.update(graders=graders, grade_cutoffs=grade_cutoffs)
    missing = [field for field in _REQUIRED_POLICY_FIELDS if field not in policy]
    if missing:
        raise LMSRequestError(Method.POST, endpoint, 502, f"Studio's grading policy has no {', '.join(missing)}")
    _check_credit_minimum(policy, is_credit_course)
    return await client.post(client.studio_url, endpoint, policy)


def _check_credit_minimum(policy: dict[str, Any], is_credit_course: bool) -> None:
    """Raise when a credit course's minimum grade for credit is below its lowest cutoff, as Studio's page does."""
    minimum = policy["minimum_grade_credit"]
    lowest = min(policy["grade_cutoffs"].values())
    if is_credit_course and isinstance(minimum, int | float) and minimum < lowest:
        raise GradingPolicyNotBuilt(
            f"The minimum grade for credit ({minimum}) is below the lowest cutoff ({lowest}); "
            "the course's minimum grade for credit would have to change first"
        )


def _is_whole(value: object) -> bool:
    """Report whether ``value`` is a whole number; a boolean is not."""
    return isinstance(value, int) and not isinstance(value, bool)


def _check_policy(graders: list[dict[str, Any]], grade_cutoffs: dict[str, float]) -> None:
    """Raise unless the graders and cutoffs follow the rules Studio's own grading page enforces."""
    if not grade_cutoffs:
        raise GradingPolicyNotBuilt("A grading policy needs at least one grade cutoff")
    types: set[str] = set()
    for grader in graders:
        absent = [field for field in _GRADER_FIELDS if field not in grader]
        if absent:
            raise GradingPolicyNotBuilt(f"A grader has no {', '.join(absent)}")
        name = grader["type"]
        if not isinstance(name, str) or not name.strip():
            raise GradingPolicyNotBuilt("A grader needs a name")
        if name in types:
            raise GradingPolicyNotBuilt(f"Two graders are named {name!r}; each needs its own name")
        types.add(name)
        _check_grader_numbers(name, grader)
    for label, cutoff in grade_cutoffs.items():
        if not label.strip():
            raise GradingPolicyNotBuilt("A grade cutoff needs a label")
        if isinstance(cutoff, bool) or not 0 <= cutoff <= 1:
            raise GradingPolicyNotBuilt(f"The cutoff of {label!r} must be a fraction from 0 to 1, not {cutoff}")


def _check_grader_numbers(name: str, grader: dict[str, Any]) -> None:
    """Raise unless the weight and counts of one grader are whole numbers in Studio's ranges."""
    weight, min_count, drop_count = grader["weight"], grader["min_count"], grader["drop_count"]
    if not _is_whole(weight) or not 0 <= weight <= _MAX_WEIGHT:
        raise GradingPolicyNotBuilt(f"The weight of {name!r} must be a whole percent from 0 to {_MAX_WEIGHT}")
    if not _is_whole(min_count) or min_count < 1:
        raise GradingPolicyNotBuilt(f"The count of {name!r} must be a whole number above 0")
    if not _is_whole(drop_count) or not 0 <= drop_count < min_count:
        raise GradingPolicyNotBuilt(f"The dropped count of {name!r} must be a whole number below its count")

"""Studio requests that read and write a course's grading policy."""

import json
import math
from typing import Any

import pytest

from sparkth.lib.exceptions import LMSRequestError
from sparkth.lib.testing import FakeRedis
from sparkth.plugins.openedx.exceptions import GradingPolicyNotBuilt
from sparkth.plugins.openedx.studio.grading import get_grading_policy, update_grading_policy
from sparkth.plugins.openedx.tests.conftest import (
    COURSE_ID,
    STUDIO_URL,
    TOKEN,
    create_studio_client,
    http_response,
    http_session,
)

ENDPOINT = f"api/contentstore/v1/course_grading/{COURSE_ID}"
ENDPOINT_URL = f"{STUDIO_URL}/{ENDPOINT}"
OLD_GRADERS = [{"id": 0, "type": "Homework", "min_count": 1, "drop_count": 0, "short_label": "HW", "weight": 100}]
NEW_GRADERS = [
    {"type": "Quiz", "min_count": 4, "drop_count": 1, "short_label": "Q", "weight": 40},
    {"type": "Exam", "min_count": 1, "drop_count": 0, "short_label": "E", "weight": 60},
]
POLICY = {
    "graders": OLD_GRADERS,
    "grade_cutoffs": {"Pass": 0.5},
    "grace_period": {"hours": 2, "minutes": 0},
    "minimum_grade_credit": 0.8,
}


def create_grading_reply(policy: dict[str, Any] = POLICY, is_credit_course: bool = False) -> str:
    """Create the body Studio answers a read with: the policy nested in the page's grading context."""
    return json.dumps(
        {
            "course_details": policy,
            "course_assignment_lists": {},
            "default_grade_designations": ["A", "B", "C", "D"],
            "is_credit_course": is_credit_course,
            "show_credit_eligibility": False,
        }
    )


async def update(session: Any, graders: list[dict[str, Any]], cutoffs: dict[str, float]) -> dict[str, Any]:
    """Update the policy through a client that talks to ``session``."""
    async with create_studio_client(session) as client:
        return await update_grading_policy(client, COURSE_ID, graders, cutoffs)


async def test_the_grading_policy_is_read_from_studio(fake_redis: FakeRedis) -> None:
    session = http_session(TOKEN, http_response(200, create_grading_reply()))

    async with create_studio_client(session) as client:
        policy = await get_grading_policy(client, COURSE_ID)

    assert policy == POLICY
    get = session.request.call_args
    assert (get.args[0], get.args[1]) == ("GET", ENDPOINT_URL)


@pytest.mark.parametrize("body", ["{}", json.dumps({"course_details": []}), json.dumps({"course_details": {}})])
async def test_a_reply_without_the_policy_is_refused(fake_redis: FakeRedis, body: str) -> None:
    session = http_session(TOKEN, http_response(200, body))

    async with create_studio_client(session) as client:
        with pytest.raises(LMSRequestError) as exc:
            await get_grading_policy(client, COURSE_ID)

    assert exc.value.url == ENDPOINT


async def test_updating_grading_replaces_graders_and_cutoffs_and_keeps_the_rest(fake_redis: FakeRedis) -> None:
    updated = {**POLICY, "graders": NEW_GRADERS, "grade_cutoffs": {"Pass": 0.7}}
    session = http_session(TOKEN, http_response(200, create_grading_reply()), http_response(200, json.dumps(updated)))

    reply = await update(session, NEW_GRADERS, {"Pass": 0.7})

    assert reply == updated
    post = session.request.call_args_list[1]
    assert (post.args[0], post.args[1]) == ("POST", ENDPOINT_URL)
    assert post.kwargs["json"] == {
        "graders": NEW_GRADERS,
        "grade_cutoffs": {"Pass": 0.7},
        "grace_period": {"hours": 2, "minutes": 0},
        "minimum_grade_credit": 0.8,
    }


@pytest.mark.parametrize("missing", ["grace_period", "minimum_grade_credit"])
async def test_a_policy_missing_a_field_studio_needs_back_is_refused(fake_redis: FakeRedis, missing: str) -> None:
    policy = {key: value for key, value in POLICY.items() if key != missing}
    session = http_session(TOKEN, http_response(200, create_grading_reply(policy)))

    with pytest.raises(LMSRequestError):
        await update(session, NEW_GRADERS, {"Pass": 0.7})

    assert session.request.call_count == 1


def create_graders(**changes: Any) -> list[dict[str, Any]]:
    """Create the new graders with ``changes`` applied to the first."""
    return [{**NEW_GRADERS[0], **changes}, NEW_GRADERS[1]]


def create_graders_without(field: str) -> list[dict[str, Any]]:
    """Create the new graders with ``field`` missing from the first."""
    return [{key: value for key, value in NEW_GRADERS[0].items() if key != field}, NEW_GRADERS[1]]


@pytest.mark.parametrize(
    ("graders", "cutoffs"),
    [
        (create_graders(weight=101), {"Pass": 0.7}),
        (create_graders(weight=-1), {"Pass": 0.7}),
        (create_graders(weight=33.5), {"Pass": 0.7}),
        (create_graders(weight=True), {"Pass": 0.7}),
        (create_graders(type=" "), {"Pass": 0.7}),
        (create_graders(type="Exam"), {"Pass": 0.7}),
        (create_graders(min_count=0), {"Pass": 0.7}),
        (create_graders(min_count=2.5), {"Pass": 0.7}),
        (create_graders(drop_count=-1), {"Pass": 0.7}),
        (create_graders(drop_count=4), {"Pass": 0.7}),
        (create_graders(drop_count=5), {"Pass": 0.7}),
        (create_graders_without("type"), {"Pass": 0.7}),
        (create_graders_without("min_count"), {"Pass": 0.7}),
        (create_graders_without("drop_count"), {"Pass": 0.7}),
        (create_graders_without("weight"), {"Pass": 0.7}),
        (NEW_GRADERS, {"Pass": 1.5}),
        (NEW_GRADERS, {"Pass": -0.1}),
        (NEW_GRADERS, {"Pass": math.nan}),
        (NEW_GRADERS, {" ": 0.5}),
        (NEW_GRADERS, {"Pass": True}),
        (NEW_GRADERS, {}),
    ],
)
async def test_a_policy_studio_cannot_use_is_refused_before_anything_is_sent(
    fake_redis: FakeRedis, graders: list[dict[str, Any]], cutoffs: dict[str, float]
) -> None:
    session = http_session(TOKEN, http_response(200, create_grading_reply()))

    with pytest.raises(GradingPolicyNotBuilt):
        await update(session, graders, cutoffs)

    assert session.request.call_count == 0


@pytest.mark.parametrize(
    ("graders", "cutoffs"),
    [
        (NEW_GRADERS, {"Pass": 1.0}),
        (NEW_GRADERS, {"A": 0.9, "B": 0.0}),
        (create_graders(weight=0), {"Pass": 0.7}),
        (create_graders(weight=100), {"Pass": 0.7}),
        (create_graders(min_count=1, drop_count=0), {"Pass": 0.7}),
        (create_graders(drop_count=3), {"Pass": 0.7}),
        (create_graders(short_label=""), {"Pass": 0.7}),
        (create_graders_without("short_label"), {"Pass": 0.7}),
        ([], {"Pass": 0.7}),
    ],
)
async def test_the_edges_of_what_studio_can_use_are_accepted(
    fake_redis: FakeRedis, graders: list[dict[str, Any]], cutoffs: dict[str, float]
) -> None:
    session = http_session(TOKEN, http_response(200, create_grading_reply()), http_response(200, "{}"))

    await update(session, graders, cutoffs)

    assert session.request.call_count == 2


async def test_a_grader_that_expects_no_assignments_is_refused_for_its_count(fake_redis: FakeRedis) -> None:
    session = http_session(TOKEN, http_response(200, create_grading_reply()))

    with pytest.raises(GradingPolicyNotBuilt, match="count of 'Quiz' must be a whole number above 0"):
        await update(session, create_graders(min_count=0, drop_count=0), {"Pass": 0.7})


@pytest.mark.parametrize(
    ("is_credit_course", "cutoffs", "accepted"),
    [
        (True, {"Pass": 0.9}, False),
        (True, {"A": 0.95, "Pass": 0.81}, False),
        (True, {"Pass": 0.8}, True),
        (True, {"Pass": 0.5}, True),
        (False, {"Pass": 0.9}, True),
    ],
)
async def test_a_credit_course_keeps_its_minimum_credit_grade_at_or_above_its_lowest_cutoff(
    fake_redis: FakeRedis, is_credit_course: bool, cutoffs: dict[str, float], accepted: bool
) -> None:
    reply = create_grading_reply(is_credit_course=is_credit_course)
    session = http_session(TOKEN, http_response(200, reply), http_response(200, "{}"))

    if accepted:
        await update(session, NEW_GRADERS, cutoffs)
        assert session.request.call_count == 2
    else:
        with pytest.raises(GradingPolicyNotBuilt, match="minimum grade for credit"):
            await update(session, NEW_GRADERS, cutoffs)
        assert session.request.call_count == 1


async def test_the_policy_read_does_not_carry_the_credit_flag(fake_redis: FakeRedis) -> None:
    session = http_session(TOKEN, http_response(200, create_grading_reply(is_credit_course=True)))

    async with create_studio_client(session) as client:
        assert await get_grading_policy(client, COURSE_ID) == POLICY

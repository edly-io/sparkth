from zoneinfo import ZoneInfo

import pytest

from sparkth.lib.time_zone import bind_user_time_zone, get_time_zone_or_none, get_user_time_zone_or_none


def test_a_known_time_zone_name_gives_that_zone() -> None:
    assert get_time_zone_or_none("Asia/Karachi") == ZoneInfo("Asia/Karachi")


@pytest.mark.parametrize("name", ["UTC", "Europe/London", "America/Argentina/Buenos_Aires"])
def test_a_canonical_time_zone_name_is_known(name: str) -> None:
    assert get_time_zone_or_none(name) == ZoneInfo(name)


@pytest.mark.parametrize(
    "name",
    [
        None,
        "",
        "Mars/Olympus",
        "America",
        "../etc/passwd",
        "Asia/Karachi\x00",
        "a" * 500,
        "a" * 65,
        "asia/karachi",
        "posixrules",
        "Factory",
    ],
)
def test_a_name_that_is_not_a_time_zone_is_treated_as_absent(name: str | None) -> None:
    assert get_time_zone_or_none(name) is None


async def test_a_bound_time_zone_is_read_back_in_the_same_context() -> None:
    assert get_user_time_zone_or_none() is None

    bind_user_time_zone("Asia/Karachi")

    assert get_user_time_zone_or_none() == ZoneInfo("Asia/Karachi")


async def test_binding_an_unknown_time_zone_leaves_the_context_without_one() -> None:
    bind_user_time_zone("Asia/Karachi")
    assert get_user_time_zone_or_none() is not None  # positive control

    bind_user_time_zone("Mars/Olympus")

    assert get_user_time_zone_or_none() is None


async def test_binding_no_time_zone_leaves_the_context_without_one() -> None:
    bind_user_time_zone("Asia/Karachi")

    bind_user_time_zone(None)

    assert get_user_time_zone_or_none() is None

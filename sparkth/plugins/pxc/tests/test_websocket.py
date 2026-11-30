"""The activity socket: who may open one, and how it refuses.

Synchronous: ``TestClient.websocket_connect`` drives its own event loop, so an async test blocks.
"""

import sys
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette.websockets import WebSocketDisconnect

from sparkth.lib.models import User
from sparkth.lib.testing import AuditEventsFetcher
from sparkth.plugins.pxc.constants import (
    PXC_ACTION_FAILED,
    PXC_ACTION_REJECTED,
    PXC_CLOSE_ACTIVITY_NOT_FOUND,
    PXC_CLOSE_INVALID_TOKEN,
    PXC_CLOSE_NOT_PERMITTED,
    PXC_LMS_USERNAME,
    PXC_PREVIEW_ACTIVITY_INSTANCE,
    PXC_PREVIEW_COURSE_ID,
    PXC_PREVIEW_USER_PREFIX,
)
from sparkth.plugins.pxc.enums import PxcFailureKind
from sparkth.plugins.pxc.event_bus import EVENT_BUS
from sparkth.plugins.pxc.exceptions import PxcActivityNotFound, PxcActivityNotPermitted
from sparkth.plugins.pxc.models import PxcActionFailure, PxcActivity
from sparkth.plugins.pxc.revisions import publish_revision
from sparkth.plugins.pxc.tests.conftest import inline_config, staged_activity
from sparkth.plugins.pxc.tokens import LaunchClaims, mint_launch_token, pin_launch_token
from sparkth.plugins.pxc.websocket import get_socket_refusal_code


def test_a_socket_without_a_token_is_refused(ws_client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as refusal:
        with ws_client.websocket_connect("/api/v1/pxc/ws"):
            pass

    assert refusal.value.code == status.WS_1008_POLICY_VIOLATION


def test_a_socket_with_a_bad_token_is_accepted_then_closed_as_invalid_token(ws_client: TestClient) -> None:
    # Accepted first: a browser sees the close code only after a completed handshake.
    with pytest.raises(WebSocketDisconnect) as refusal:
        with ws_client.websocket_connect("/api/v1/pxc/ws?token=not-a-token") as socket:
            socket.receive_text()

    assert refusal.value.code == PXC_CLOSE_INVALID_TOKEN


def test_a_socket_for_an_unbundled_activity_is_closed_as_not_found(
    ws_client: TestClient, configured_secret: str
) -> None:
    token = mint_launch_token("no-such-activity", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with pytest.raises(WebSocketDisconnect) as refusal:
        with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
            socket.receive_text()

    assert refusal.value.code == PXC_CLOSE_ACTIVITY_NOT_FOUND


def test_a_socket_with_a_valid_token_is_accepted(
    ws_client: TestClient, configured_secret: str, lms_account: User
) -> None:
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
        assert socket is not None


def test_a_closed_socket_leaves_no_subscriber_behind(
    ws_client: TestClient, configured_secret: str, lms_account: User
) -> None:
    """The finally clause must unsubscribe; the inner assertion pins the subscription key (L16)."""
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}"):
        assert len(EVENT_BUS._subscribers["mcq"]) == 1

    assert EVENT_BUS._subscribers.get("mcq", []) == []


@pytest.mark.wasm
def test_an_action_sent_over_the_socket_comes_back_as_an_event(
    ws_client: TestClient, configured_secret: str, lms_account: User
) -> None:
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
        socket.send_json({"action": "answer.submit", "value": [0], "permission": "play"})
        event = socket.receive_json()

    assert event["name"] == "answer.result"


@pytest.mark.wasm
def test_two_learners_on_one_activity_instance_both_receive_one_learners_event(
    ws_client: TestClient,
    configured_secret: str,
    lms_account: User,
) -> None:
    """An action's events reach every learner on the activity instance, not just the actor."""
    acting = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)
    watching = mint_launch_token("mcq", "instance-1", "course-1", "learner-8", "play", configured_secret, 300)

    with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={watching}") as watcher:
        with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={acting}") as actor:
            actor.send_json({"action": "answer.submit", "value": [0], "permission": "play"})

            assert actor.receive_json()["name"] == "answer.result"
            assert watcher.receive_json()["name"] == "answer.result"


@pytest.mark.wasm
def test_a_frame_cannot_escalate_its_own_permission(
    ws_client: TestClient, configured_secret: str, lms_account: User
) -> None:
    """Asserted on the effect, not an error: the sandbox ignores a play-mode save silently."""
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)
    saved = {"question": "Owned?", "answers": ["yes"], "correct_answers": [0]}

    with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
        socket.send_json({"action": "config.save", "value": saved, "permission": "edit"})
        socket.send_json({"action": "answer.submit", "value": [0], "permission": "play"})
        # Two assertions in one read. A play-mode config.save is ignored and emits nothing, so
        # the first event to arrive must be the submit's. Had the frame's "edit" been honoured,
        # the save would have emitted fields.change.question first and this would fail — and
        # arriving at all proves the loop processed the save rather than merely not reaching it.
        assert socket.receive_json()["name"] == "answer.result"

    embed_response = ws_client.get("/api/v1/pxc/embed", params={"token": token})

    # Status before parsing. read_state re-raises a sandbox failure as PxcSandboxFailure, which
    # plugin.py registers to 422, so the body would hold no inline configuration and parsing it
    # would raise an opaque IndexError instead of naming the real cause.
    assert embed_response.status_code == status.HTTP_200_OK
    assert inline_config(embed_response.text).state.get("question") != "Owned?"


def test_a_frame_that_is_not_json_closes_the_socket(
    ws_client: TestClient, configured_secret: str, lms_account: User
) -> None:
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with pytest.raises(WebSocketDisconnect) as refusal:
        with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
            socket.send_text("not-json")
            socket.receive_json()

    assert refusal.value.code == status.WS_1003_UNSUPPORTED_DATA


def test_a_binary_frame_closes_the_socket(ws_client: TestClient, configured_secret: str, lms_account: User) -> None:
    """A binary frame reaches the loop as ``KeyError``, not as ``JSONDecodeError``."""
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with pytest.raises(WebSocketDisconnect) as refusal:
        with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
            socket.send_bytes(b"\x01\x02\x03")
            socket.receive_json()

    assert refusal.value.code == status.WS_1003_UNSUPPORTED_DATA


def test_a_deeply_nested_frame_closes_the_socket(
    ws_client: TestClient, configured_secret: str, lms_account: User
) -> None:
    """A frame nested past the parser's recursion limit raises ``RecursionError``, not a decode error.

    200_000 is measured: ``RecursionError`` from ~150_000 up, and 195 KiB stays under the 1 MiB cap.
    """
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with pytest.raises(WebSocketDisconnect) as refusal:
        with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
            socket.send_text("[" * 200_000)
            socket.receive_json()

    assert refusal.value.code == status.WS_1003_UNSUPPORTED_DATA


def test_a_frame_with_an_over_long_integer_closes_the_socket(
    ws_client: TestClient, configured_secret: str, lms_account: User
) -> None:
    """An integer literal past CPython's int-from-string limit raises a bare ``ValueError``.

    The digit count is read from the live limit, which is an interpreter setting, not hardcoded.
    """
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)
    over_long_integer = "1" * (sys.get_int_max_str_digits() + 1)

    with pytest.raises(WebSocketDisconnect) as refusal:
        with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
            socket.send_text('{"action": "answer.submit", "value": ' + over_long_integer + "}")
            socket.receive_json()

    assert refusal.value.code == status.WS_1003_UNSUPPORTED_DATA


def test_a_frame_with_no_action_closes_the_socket(
    ws_client: TestClient, configured_secret: str, lms_account: User
) -> None:
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with pytest.raises(WebSocketDisconnect) as refusal:
        with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
            socket.send_json({"value": [0]})
            socket.receive_json()

    assert refusal.value.code == status.WS_1003_UNSUPPORTED_DATA


def test_an_action_after_the_token_lapses_closes_the_socket(
    ws_client: TestClient,
    configured_secret: str,
    monkeypatch: pytest.MonkeyPatch,
    lms_account: User,
) -> None:
    """A socket verified only at its handshake would accept an action an hour later."""
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with pytest.raises(WebSocketDisconnect) as refusal:
        with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
            # Expiry is checked by PyJWT against its own clock, so the token is lapsed by moving
            # that one. Advancing this plugin's `time` would only affect minting.
            an_hour_later = SimpleNamespace(now=lambda tz=None: datetime.now(tz) + timedelta(hours=1))
            monkeypatch.setattr("jwt.api_jwt.datetime", an_hour_later)
            socket.send_json({"action": "answer.submit", "value": [0], "permission": "play"})
            socket.receive_json()

    assert refusal.value.code == PXC_CLOSE_INVALID_TOKEN


@pytest.mark.wasm
def test_an_action_the_manifest_rejects_leaves_the_socket_open(
    ws_client: TestClient, configured_secret: str, lms_account: User
) -> None:
    """Survival is asserted by a valid action afterwards; an absent disconnect would not surface."""
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
        socket.send_json({"action": "no.such.action", "value": [], "permission": "play"})
        socket.send_json({"action": "answer.submit", "value": [0], "permission": "play"})

        assert socket.receive_json() == {"error": PXC_ACTION_REJECTED, "action": "no.such.action"}
        assert socket.receive_json()["name"] == "answer.result"


# A frame with no action: the server closes the socket on it, so a test never waits on a frame that is not coming.
CLOSE: dict[str, list[int]] = {"value": []}


def test_an_action_whose_sandbox_fails_gets_an_error_frame_and_the_socket_stays_open(
    ws_client: TestClient,
    configured_secret: str,
    throwing_sandbox: None,
    lms_account: User,
) -> None:
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
        socket.send_json({"action": "answer.submit", "value": [0], "permission": "play"})
        socket.send_json({"action": "answer.submit", "value": [1], "permission": "play"})
        socket.send_json(CLOSE)
        first = socket.receive_json()
        second = socket.receive_json()

    assert first == {"error": PXC_ACTION_FAILED, "action": "answer.submit"}
    assert second == first


def test_an_action_the_manifest_refuses_gets_an_error_frame(
    ws_client: TestClient, configured_secret: str, lms_account: User
) -> None:
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
        socket.send_json({"action": "no.such.action", "value": [], "permission": "play"})
        socket.send_json(CLOSE)

        assert socket.receive_json() == {"error": PXC_ACTION_REJECTED, "action": "no.such.action"}


def test_an_action_named_by_a_number_is_refused_by_its_name_as_text(
    ws_client: TestClient,
    configured_secret: str,
    lms_account: User,
) -> None:
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
        socket.send_json({"action": 7, "value": [], "permission": "play"})
        socket.send_json(CLOSE)

        assert socket.receive_json() == {"error": PXC_ACTION_REJECTED, "action": "7"}


@pytest.mark.wasm
def test_the_http_action_route_publishes_to_the_socket(
    ws_client: TestClient, configured_secret: str, lms_account: User
) -> None:
    """``_flushQueue`` routes any payload over 512 KiB through HTTP, and its events must still land."""
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
        response = ws_client.post("/api/v1/pxc/actions/answer.submit", params={"token": token}, json=[0])

        assert response.status_code == 204
        assert socket.receive_json()["name"] == "answer.result"


# Failures the socket test's stand-in for insert_action_failure received.
RECORDED: list[PxcActionFailure] = []


async def _record(session: AsyncSession, failure: PxcActionFailure, keep: int) -> None:
    """Stand in for ``insert_action_failure``, keeping the failure in ``RECORDED``."""
    RECORDED.append(failure)


@pytest.mark.usefixtures("default_user_roles")
def test_a_preview_socket_action_that_fails_is_recorded_with_its_revision(
    ws_client: TestClient,
    configured_secret: str,
    throwing_sandbox: None,
    monkeypatch: pytest.MonkeyPatch,
    authors: tuple[User, User],
    authored_activity: PxcActivity,
) -> None:
    RECORDED.clear()
    monkeypatch.setattr("sparkth.plugins.pxc.actions.insert_action_failure", _record)
    owner, _ = authors
    activity_id = str(authored_activity.id)
    revision = publish_revision(staged_activity("q"), activity_id).name
    token = mint_launch_token(
        activity_id,
        PXC_PREVIEW_ACTIVITY_INSTANCE,
        PXC_PREVIEW_COURSE_ID,
        f"{PXC_PREVIEW_USER_PREFIX}{owner.id}",
        "play",
        configured_secret,
        300,
    )
    pinned = pin_launch_token(token, revision)

    with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={pinned}") as socket:
        socket.send_json({"action": "answer.submit", "value": [0], "permission": "play"})
        socket.send_json(CLOSE)
        assert socket.receive_json()["error"] == PXC_ACTION_FAILED

    [failure] = RECORDED
    assert (failure.kind, failure.action, failure.revision) == (PxcFailureKind.FAILED, "answer.submit", revision)


def test_a_socket_the_lms_account_may_not_open_is_closed_as_not_permitted(
    ws_client: TestClient, configured_secret: str
) -> None:
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with pytest.raises(WebSocketDisconnect) as refusal:
        with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
            socket.receive_text()

    assert refusal.value.code == PXC_CLOSE_NOT_PERMITTED


@pytest.fixture
async def empty_lms_account(session: AsyncSession) -> User:
    """The LMS account, holding no permission."""
    account = User(name="PXC LMS", username=PXC_LMS_USERNAME, email="pxc_lms@sparkth.invalid")
    session.add(account)
    await session.commit()
    return account


def test_a_refused_socket_records_the_denial(
    ws_client: TestClient, configured_secret: str, empty_lms_account: User, audit_events: AuditEventsFetcher
) -> None:
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with pytest.raises(WebSocketDisconnect):
        with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
            socket.receive_text()

    assert ws_client.portal is not None
    events = ws_client.portal.call(audit_events)
    assert [(e.category, e.action, e.target_id, e.actor_id, e.actor_label) for e in events] == [
        ("permission", "denied", "pxc.activity.play", str(empty_lms_account.id), PXC_LMS_USERNAME)
    ]
    assert (events[0].request_id, events[0].request_ip) == (None, None)


def test_a_subclass_of_a_refusal_closes_with_its_parents_code() -> None:
    class RevokedGrant(PxcActivityNotPermitted):
        pass

    assert get_socket_refusal_code(RevokedGrant("revoked")) == PXC_CLOSE_NOT_PERMITTED


async def _refuse_launch(claims: LaunchClaims) -> None:
    raise PxcActivityNotPermitted("not permitted")


async def _lose_launch_activity(claims: LaunchClaims) -> None:
    raise PxcActivityNotFound("gone")


def test_an_action_frame_after_the_grant_is_gone_closes_the_socket(
    ws_client: TestClient, configured_secret: str, lms_account: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
        monkeypatch.setattr("sparkth.plugins.pxc.websocket.require_launch_access", _refuse_launch)
        socket.send_json({"action": "answer.submit", "value": [1]})
        with pytest.raises(WebSocketDisconnect) as refusal:
            socket.receive_text()

    assert refusal.value.code == PXC_CLOSE_NOT_PERMITTED


def test_an_action_frame_after_the_activity_is_gone_closes_the_socket(
    ws_client: TestClient, configured_secret: str, lms_account: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    with ws_client.websocket_connect(f"/api/v1/pxc/ws?token={token}") as socket:
        monkeypatch.setattr("sparkth.plugins.pxc.websocket.require_launch_access", _lose_launch_activity)
        socket.send_json({"action": "answer.submit", "value": [1]})
        with pytest.raises(WebSocketDisconnect) as refusal:
            socket.receive_text()

    assert refusal.value.code == PXC_CLOSE_ACTIVITY_NOT_FOUND

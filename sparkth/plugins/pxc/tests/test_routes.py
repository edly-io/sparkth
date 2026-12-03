import shutil
import sys
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlmodel.ext.asyncio.session import AsyncSession
from uuid6 import uuid7

from sparkth.lib.models import User
from sparkth.lib.testing import AddTranslation, AuditEventsFetcher
from sparkth.plugins.pxc import routes as pxc_routes
from sparkth.plugins.pxc.activities import activity_dir
from sparkth.plugins.pxc.config import get_pxc_settings
from sparkth.plugins.pxc.constants import PXC_LMS_USERNAME
from sparkth.plugins.pxc.enums import PreviewLevel
from sparkth.plugins.pxc.exceptions import PxcActivityNotPermitted, PxcSandboxFailure
from sparkth.plugins.pxc.models import PxcActivity
from sparkth.plugins.pxc.revisions import publish_revision
from sparkth.plugins.pxc.store import insert_activity
from sparkth.plugins.pxc.tests.conftest import inline_config, make_lms_account
from sparkth.plugins.pxc.tokens import LaunchClaims, mint_launch_token, mint_preview_token


@pytest.fixture
def token(configured_secret: str, lms_account: User) -> str:
    return mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "play", configured_secret, 300)


def _play_token(secret: str, level: str = "play") -> str:
    return mint_launch_token("mcq", "instance-1", "course-1", "learner-7", level, secret, 300)


def _fail_reading_state(runtime: object) -> dict[str, object]:
    """Stand in for reading the state with a sandbox that fails."""
    raise PxcSandboxFailure("Activity mcq failed to produce its state", "boom")


def _refuse_to_run_the_sandbox(target: object) -> object:
    """Stand in for any step that runs the sandbox, where none may run."""
    raise AssertionError("the embed must not run the sandbox")


async def test_the_embed_shell_without_a_token_is_rejected(client: AsyncClient) -> None:
    response = await client.get("/api/v1/pxc/embed")

    assert response.status_code == 422


async def test_an_action_with_a_bad_token_is_unauthorized(client: AsyncClient) -> None:
    response = await client.post("/api/v1/pxc/actions/answer.submit", params={"token": "not-a-token"}, json=[1])

    assert response.status_code == 401


_INVALID_LINK_MESSAGE = (
    "This activity link is no longer valid. "
    "Reload the page to try again, and tell your instructor if it keeps happening."
)
_INVALID_LINK_MESSAGE_ES = (
    "Este enlace de actividad ya no es válido. "
    "Recarga la página para intentarlo de nuevo y avisa a tu instructor si sigue ocurriendo."
)


class _RevokedGrant(PxcActivityNotPermitted):
    """A refusal the embed's table does not name, only its parent."""


async def _revoke_launch(claims: LaunchClaims) -> None:
    raise _RevokedGrant("revoked")


def _refused_embed_token(case: str, secret: str) -> str:
    """A launch token the embed refuses for ``case``."""
    if case == "bad-token":
        return "not-a-token"
    if case == "unknown-activity":
        return mint_launch_token("nope", "instance-1", "course-1", "learner-7", "play", secret, 300)
    # No LMS account exists, so nothing allows the launch.
    return _play_token(secret)


@pytest.mark.parametrize(
    ("case", "status", "message"),
    [
        pytest.param("bad-token", 401, _INVALID_LINK_MESSAGE, id="401"),
        pytest.param("not-permitted", 403, "You do not have permission to do this.", id="403"),
        pytest.param("unknown-activity", 404, "This activity is no longer available.", id="404"),
    ],
)
async def test_a_refused_embed_is_a_page_a_person_can_read(
    client: AsyncClient, configured_secret: str, case: str, status: int, message: str
) -> None:
    response = await client.get("/api/v1/pxc/embed", params={"token": _refused_embed_token(case, configured_secret)})

    assert response.status_code == status
    assert response.headers["content-type"].startswith("text/html")
    assert message in response.text
    assert "<script" not in response.text
    assert response.headers["content-security-policy"] == "sandbox allow-scripts allow-forms"
    assert response.headers["access-control-allow-origin"] == "*"


async def test_a_subclass_of_a_refusal_gets_its_parents_page(
    client: AsyncClient, configured_secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pxc_routes, "require_launch_access", _revoke_launch)

    response = await client.get("/api/v1/pxc/embed", params={"token": _play_token(configured_secret)})

    assert response.status_code == 403
    assert "You do not have permission to do this." in response.text


async def test_a_refused_embed_logs_which_refusal_it_was(client: AsyncClient, caplog: pytest.LogCaptureFixture) -> None:
    await client.get("/api/v1/pxc/embed", params={"token": "not-a-token"})

    assert any("PxcInvalidLaunchToken" in record.getMessage() for record in caplog.records)


async def test_a_refused_embed_speaks_the_requests_language(
    client: AsyncClient, translation_catalog: AddTranslation
) -> None:
    translation_catalog(_INVALID_LINK_MESSAGE, _INVALID_LINK_MESSAGE_ES)

    response = await client.get("/api/v1/pxc/embed", params={"token": "not-a-token"}, headers={"Accept-Language": "es"})

    assert _INVALID_LINK_MESSAGE_ES in response.text
    assert '<html lang="es">' in response.text


async def test_the_embed_shell_renders_the_activity_element(client: AsyncClient, token: str) -> None:
    response = await client.get("/api/v1/pxc/embed", params={"token": token})

    assert response.status_code == 200
    assert "pxc-activity" in response.text
    assert token in response.text


async def test_the_embed_shell_carries_the_token_as_its_own_attribute(client: AsyncClient, token: str) -> None:
    # pxc.js's _initFromAttrs() reads data-pxc-token into this._pxcToken, which the client then
    # appends itself when it builds action and asset URLs — see the action-URL test below. The
    # "renders the activity element" test only proves the token appears somewhere (it is also
    # inside the inline configuration's URLs), not that this attribute exists.
    response = await client.get("/api/v1/pxc/embed", params={"token": token})

    assert f'data-pxc-token="{token}"' in response.text


async def test_the_client_route_serves_the_bundled_pxc_component(client: AsyncClient) -> None:
    response = await client.get("/api/v1/pxc/client/pxc.js")

    assert response.status_code == 200
    assert "class PXC" in response.text


async def test_the_client_route_refuses_a_name_it_does_not_own(client: AsyncClient) -> None:
    # A name, not a traversal: httpx and Starlette both normalise "../" out of a URL path
    # before the route ever sees it, so a traversal test would pass without proving anything.
    # The allowlist dict is what makes traversal impossible; this asserts the allowlist.
    response = await client.get("/api/v1/pxc/client/constants.py")

    assert response.status_code == 404


async def test_an_undeclared_asset_is_not_served(client: AsyncClient, token: str) -> None:
    response = await client.get("/api/v1/pxc/assets/manifest.json", params={"token": token})

    assert response.status_code == 404


async def test_the_embed_shell_inlines_the_learners_context(client: AsyncClient, token: str) -> None:
    response = await client.get("/api/v1/pxc/embed", params={"token": token})

    assert response.status_code == 200
    config = inline_config(response.text)
    assert config.context.model_dump() == {
        "activity_id": "instance-1",
        "course_id": "course-1",
        "user_id": "learner-7",
    }
    assert config.permission == "play"
    assert config.ui_url.endswith("/api/v1/pxc/assets/ui.js?token=" + token)


async def test_the_embed_shell_reports_the_permission_the_token_asked_for(
    client: AsyncClient, configured_secret: str, lms_account: User
) -> None:
    edit_token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "edit", configured_secret, 300)

    response = await client.get("/api/v1/pxc/embed", params={"token": edit_token})

    assert response.status_code == 200
    assert inline_config(response.text).permission == "edit"


async def test_an_inlined_course_id_cannot_close_the_configuration_script(
    client: AsyncClient, configured_secret: str, lms_account: User
) -> None:
    # The LMS's course id lands in the page verbatim; unescaped, this would end the JSON block.
    course_id = "</script><script>alert(1)</script>"
    token = mint_launch_token("mcq", "instance-1", course_id, "learner-7", "play", configured_secret, 300)

    response = await client.get("/api/v1/pxc/embed", params={"token": token})

    assert inline_config(response.text).context.course_id == course_id


async def test_the_embed_shell_shows_a_spinner_until_the_activity_renders(client: AsyncClient, token: str) -> None:
    response = await client.get("/api/v1/pxc/embed", params={"token": token})

    assert '<div data-pxc-loading role="status" aria-label="Loading activity"></div><pxc-activity' in response.text


async def test_the_embed_spinner_speaks_the_requests_language(
    client: AsyncClient, token: str, translation_catalog: AddTranslation
) -> None:
    translation_catalog("Loading activity", "Cargando actividad")

    response = await client.get("/api/v1/pxc/embed", params={"token": token}, headers={"Accept-Language": "es"})

    assert 'aria-label="Cargando actividad"' in response.text
    assert '<html lang="es">' in response.text


async def test_the_embed_shell_answers_without_running_the_sandbox(
    client: AsyncClient, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pxc_routes, "build_runtime", _refuse_to_run_the_sandbox)
    monkeypatch.setattr(pxc_routes, "read_state", _refuse_to_run_the_sandbox)

    response = await client.get("/api/v1/pxc/embed", params={"token": token})

    assert response.status_code == 200
    assert inline_config(response.text).ui_url.endswith("/api/v1/pxc/assets/ui.js?token=" + token)


@pytest.mark.wasm
async def test_the_state_route_answers_with_the_saved_state(
    client: AsyncClient, token: str, configured_secret: str
) -> None:
    edit_token = mint_launch_token("mcq", "instance-1", "course-1", "learner-7", "edit", configured_secret, 300)
    saved = {"question": "Saved?", "answers": ["yes", "no"], "correct_answers": [0]}
    save = await client.post("/api/v1/pxc/actions/config.save", params={"token": edit_token}, json=saved)
    assert save.status_code == 204

    response = await client.get("/api/v1/pxc/state", params={"token": token})

    assert response.status_code == 200
    assert response.json()["question"] == "Saved?"
    assert response.headers["access-control-allow-origin"] == "*"


async def test_a_state_whose_sandbox_fails_is_unprocessable_and_readable_from_any_origin(
    client: AsyncClient, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pxc_routes, "build_runtime", lambda claims: object())
    monkeypatch.setattr(pxc_routes, "read_state", _fail_reading_state)

    response = await client.get("/api/v1/pxc/state", params={"token": token})

    assert response.status_code == 422
    assert response.headers["access-control-allow-origin"] == "*"


async def test_the_state_route_with_a_bad_token_is_unauthorized(client: AsyncClient) -> None:
    response = await client.get("/api/v1/pxc/state", params={"token": "not-a-token"})

    assert response.status_code == 401


async def test_the_activitys_ui_script_is_served(client: AsyncClient, token: str) -> None:
    # Unmarked deliberately: the asset route resolves the path from the manifest and never
    # constructs a runtime, so nothing here can reach the sandbox.
    response = await client.get("/api/v1/pxc/assets/ui.js", params={"token": token})

    assert response.status_code == 200


async def test_serving_an_asset_does_not_open_the_activitys_state_file(
    client: AsyncClient, token: str, tmp_path: Path
) -> None:
    # An asset URL resolves to a path under the activity directory; whose state it is has no
    # bearing on it. Building a runtime to answer one creates the SQLite file, sets its journal
    # mode and runs the schema — on every asset of every page load. The absent file is the
    # evidence, because nothing else about the response would change.
    response = await client.get("/api/v1/pxc/assets/ui.js", params={"token": token})

    assert response.status_code == 200
    assert not (tmp_path / "mcq.sqlite3").exists()


# Unmarked deliberately: ActivityRuntime.on_action_or_raise validates the action name against the
# manifest and raises ActionValidationError before it ever checks whether a sandbox exists, so
# this never reaches the wasm.
async def test_an_undeclared_action_is_unprocessable(client: AsyncClient, token: str) -> None:
    response = await client.post("/api/v1/pxc/actions/no.such.action", params={"token": token}, json=[])

    assert response.status_code == 422


@pytest.mark.wasm
async def test_the_shells_own_action_url_can_submit_an_answer(client: AsyncClient, token: str) -> None:
    # Every other test in this file injects the token via params={"token": ...} by hand, so none
    # of them consumes the embed shell's own output. That leaves action_base_url unchecked for
    # the token it needs: submit_action declares token as a required query parameter, and
    # nothing else here builds the URL the way the browser does.
    #
    # This test reads action_base_url from the inline configuration and appends
    # "/{action}?token={token}" exactly as sparkth-pxc.js's _postAction() does. The vitest
    # suite pins the client half; this pins the server half.
    embed_response = await client.get("/api/v1/pxc/embed", params={"token": token})
    action_base_url = inline_config(embed_response.text).action_base_url

    action_url = f"{action_base_url}/answer.submit?token={token}"
    response = await client.post(action_url, json=[0])

    assert response.status_code == 204


async def test_a_malformed_action_body_is_unprocessable_not_a_server_error(client: AsyncClient, token: str) -> None:
    # request.json() raises JSONDecodeError on a body that is not valid JSON at all, and this is
    # a public route any browser can reach with nothing but a valid token. The over-long-integer
    # sibling below covers the other ValueError the same call can raise.
    # Unmarked: the bad body is rejected before build_runtime ever touches the sandbox.
    response = await client.post(
        "/api/v1/pxc/actions/answer.submit",
        params={"token": token},
        content=b"not-json",
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422


async def test_an_action_body_with_an_over_long_integer_is_unprocessable(client: AsyncClient, token: str) -> None:
    """An integer literal past CPython's int-from-string limit raises a bare ``ValueError``.

    The digit count is read from the live limit, which is an interpreter setting, not hardcoded.
    """
    over_long_integer = "1" * (sys.get_int_max_str_digits() + 1)

    response = await client.post(
        "/api/v1/pxc/actions/answer.submit",
        params={"token": token},
        content=over_long_integer.encode(),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422


async def test_a_deeply_nested_action_body_is_unprocessable(client: AsyncClient, token: str) -> None:
    """A body nested past the parser's recursion limit raises ``RecursionError``, not a decode error.

    200_000 is measured: ``RecursionError`` from ~60_000 up, at 195 KiB of body.
    """
    response = await client.post(
        "/api/v1/pxc/actions/answer.submit",
        params={"token": token},
        content=b"[" * 200_000,
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422


async def test_the_embed_shell_carries_the_socket_url_for_this_launch(client: AsyncClient, token: str) -> None:
    # The client sets this on pxc.js's this._wsUrl. Without it, _getWebsocketUrl() falls back
    # to the upstream default of /api/activity/{activity_id}/ws, which Sparkth does not serve.
    response = await client.get("/api/v1/pxc/embed", params={"token": token})

    ws_url = inline_config(response.text).ws_url

    assert ws_url.startswith("ws://")
    assert ws_url.endswith(f"/api/v1/pxc/ws?token={token}")


async def test_the_embed_shell_upgrades_a_tls_launch_to_wss(client: AsyncClient, token: str) -> None:
    client.base_url = "https://test"

    response = await client.get("/api/v1/pxc/embed", params={"token": token})

    ws_url = inline_config(response.text).ws_url

    assert ws_url.startswith("wss://")
    assert ws_url.endswith(f"/api/v1/pxc/ws?token={token}")


@pytest.mark.parametrize("path", ["/api/v1/pxc/embed", "/api/v1/pxc/assets/ui.js"])
async def test_a_launch_the_lms_account_may_not_make_is_forbidden(
    client: AsyncClient, configured_secret: str, path: str
) -> None:
    response = await client.get(path, params={"token": _play_token(configured_secret)})

    assert response.status_code == 403
    assert response.headers["access-control-allow-origin"] == "*"


async def test_an_action_the_lms_account_may_not_make_is_forbidden(client: AsyncClient, configured_secret: str) -> None:
    response = await client.post(
        "/api/v1/pxc/actions/answer.submit", params={"token": _play_token(configured_secret)}, json=[1]
    )

    assert response.status_code == 403
    assert response.headers["access-control-allow-origin"] == "*"


async def test_a_refused_embed_is_recorded_once_with_the_checked_account_as_actor(
    client: AsyncClient, session: AsyncSession, configured_secret: str, audit_events: AuditEventsFetcher
) -> None:
    account = User(name="PXC LMS", username=PXC_LMS_USERNAME, email="pxc_lms@sparkth.invalid")
    session.add(account)
    await session.commit()
    params = {"token": _play_token(configured_secret)}

    await client.get("/api/v1/pxc/embed", params=params)
    await client.get("/api/v1/pxc/embed", params=params)

    denials = [event for event in await audit_events() if event.action == "denied"]
    assert [(event.target_id, event.actor_id, event.actor_label) for event in denials] == [
        ("pxc.activity.play", str(account.id), "pxc_lms")
    ]


async def test_the_studio_editor_is_refused_once_edit_is_taken_from_the_lms_account(
    client: AsyncClient, session: AsyncSession, configured_secret: str
) -> None:
    await make_lms_account(session, ["pxc.activity.play"], None)

    edit = await client.get("/api/v1/pxc/assets/ui.js", params={"token": _play_token(configured_secret, "edit")})
    play = await client.get("/api/v1/pxc/assets/ui.js", params={"token": _play_token(configured_secret, "play")})

    assert (edit.status_code, play.status_code) == (403, 200)


async def test_a_preview_token_is_checked_for_its_user(
    client: AsyncClient, authors: tuple[User, User], authored_activity: PxcActivity, configured_secret: str
) -> None:
    # The assets route stands in for the embed: its answer is the same check, and a 200 needs no compiled sandbox.
    owner, other = authors
    assert owner.id is not None and other.id is not None
    path = "/api/v1/pxc/assets/ui.js"

    refused = await client.get(
        path, params={"token": mint_preview_token(authored_activity.id, other.id, PreviewLevel.PLAY)}
    )
    allowed = await client.get(
        path, params={"token": mint_preview_token(authored_activity.id, owner.id, PreviewLevel.PLAY)}
    )

    assert (refused.status_code, allowed.status_code) == (403, 200)


@pytest.mark.wasm
async def test_an_action_returns_no_content(client: AsyncClient, token: str) -> None:
    # The events go to the socket, so there is no body to return. pxc.js's _postAction
    # reads only response.ok.
    response = await client.post("/api/v1/pxc/actions/answer.submit", params={"token": token}, json=[0])

    assert response.status_code == 204
    assert response.content == b""


async def test_a_client_script_allows_any_origin(client: AsyncClient) -> None:
    # The embed page's origin is opaque, so loading its module scripts is a cross-origin fetch.
    response = await client.get("/api/v1/pxc/client/sparkth-pxc.js")

    assert response.headers["access-control-allow-origin"] == "*"


@pytest.mark.parametrize("file_name", ["pxc.js", "sparkth-pxc.js"])
async def test_a_browser_revalidates_a_client_script_before_reusing_it(client: AsyncClient, file_name: str) -> None:
    # A cached copy older than the embed page it runs on would read a page shape it does not know.
    response = await client.get(f"/api/v1/pxc/client/{file_name}")

    assert response.headers["cache-control"] == "no-cache"


async def test_an_activity_asset_allows_any_origin(client: AsyncClient, token: str) -> None:
    response = await client.get("/api/v1/pxc/assets/ui.js", params={"token": token})

    assert response.headers["access-control-allow-origin"] == "*"


async def test_an_action_preflight_is_answered_without_a_token(client: AsyncClient) -> None:
    # A browser sends the preflight before the POST, and without the POST's query credentials.
    response = await client.options(
        "/api/v1/pxc/actions/answer.submit",
        headers={
            "Origin": "null",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 204
    assert response.headers["access-control-allow-origin"] == "*"
    assert response.headers["access-control-allow-methods"] == "POST"
    assert response.headers["access-control-allow-headers"] == "Content-Type"
    assert response.headers["access-control-max-age"] == "86400"


@pytest.mark.wasm
async def test_an_action_allows_any_origin(client: AsyncClient, token: str) -> None:
    response = await client.post("/api/v1/pxc/actions/answer.submit", params={"token": token}, json=[0])

    assert response.status_code == 204
    assert response.headers["access-control-allow-origin"] == "*"


async def test_an_action_refused_for_its_token_is_readable_from_any_origin(client: AsyncClient) -> None:
    # Without the header the browser hides the 401 and reports a network failure.
    response = await client.post("/api/v1/pxc/actions/answer.submit", params={"token": "not-a-token"}, json=[0])

    assert response.status_code == 401
    assert response.headers["access-control-allow-origin"] == "*"


async def test_a_missing_asset_is_readable_from_any_origin(client: AsyncClient, token: str) -> None:
    response = await client.get("/api/v1/pxc/assets/no-such-file.js", params={"token": token})

    assert response.status_code == 404
    assert response.headers["access-control-allow-origin"] == "*"


async def test_an_activity_asset_opens_in_a_sandbox(client: AsyncClient, token: str) -> None:
    # Opened directly, an asset would otherwise run with Sparkth's origin and reach its storage.
    response = await client.get("/api/v1/pxc/assets/ui.js", params={"token": token})

    assert response.headers["content-security-policy"] == "sandbox allow-scripts allow-forms"


async def test_the_embed_shell_opens_in_a_sandbox(client: AsyncClient, token: str) -> None:
    # The header, not the iframe attribute, is what holds for a direct link or any embedding page.
    response = await client.get("/api/v1/pxc/embed", params={"token": token})

    assert response.headers["content-security-policy"] == "sandbox allow-scripts allow-forms"


def _publish_mcq_copy(activity_id: str, ui_js: str) -> Path:
    """Publish a revision of ``activity_id`` that copies the bundled mcq activity, with ``ui_js`` as its UI script."""
    staged = get_pxc_settings().data_dir / "builds" / str(uuid7())
    shutil.copytree(activity_dir("mcq"), staged)
    (staged / "ui.js").write_text(ui_js)
    return publish_revision(staged, activity_id)


async def test_an_open_page_keeps_its_revisions_ui_script_after_an_update(
    client: AsyncClient, session: AsyncSession, authors: tuple[User, User], configured_secret: str
) -> None:
    owner, _ = authors
    assert owner.id is not None
    await make_lms_account(session, ["pxc.activity.play"], None)
    activity = PxcActivity(owner_user_id=owner.id, title="Copy", description="A copy of the sample")
    await insert_activity(session, activity)
    activity_id = str(activity.id)
    _publish_mcq_copy(activity_id, "first")
    token = mint_launch_token(activity_id, "instance-1", "course-1", "learner-7", "play", configured_secret, 300)
    config = inline_config((await client.get("/api/v1/pxc/embed", params={"token": token})).text)
    _publish_mcq_copy(activity_id, "second")

    response = await client.get(config.ui_url)

    assert response.text == "first"


async def test_the_state_url_carries_the_pinned_launch_token(
    client: AsyncClient, session: AsyncSession, authors: tuple[User, User], configured_secret: str
) -> None:
    owner, _ = authors
    assert owner.id is not None
    await make_lms_account(session, ["pxc.activity.play"], None)
    activity = PxcActivity(owner_user_id=owner.id, title="Copy", description="A copy of the sample")
    await insert_activity(session, activity)
    activity_id = str(activity.id)
    _publish_mcq_copy(activity_id, "first")
    token = mint_launch_token(activity_id, "instance-1", "course-1", "learner-7", "play", configured_secret, 300)

    config = inline_config((await client.get("/api/v1/pxc/embed", params={"token": token})).text)

    state_route, state_token = config.state_url.split("?token=")
    assert state_route.endswith("/api/v1/pxc/state")
    assert state_token == config.ui_url.split("?token=")[1]
    assert state_token != token


async def test_an_action_whose_sandbox_fails_is_unprocessable_and_hides_the_error(
    client: AsyncClient, token: str, throwing_sandbox: None
) -> None:
    response = await client.post("/api/v1/pxc/actions/answer.submit", params={"token": token}, json=[0])

    assert response.status_code == 422
    assert response.json() == {"detail": "Activity mcq failed to run answer.submit"}

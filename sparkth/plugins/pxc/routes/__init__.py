"""The learner-facing surface, mounted at ``/api/v1/pxc``.

These requests carry no Sparkth session; the launch token in the query string authenticates them,
and the account the token is checked for must hold a permission that allows the launch.
The author's own session-authenticated routes live in ``routes.activities``.

Every call into the PXC runtime is dispatched to a worker thread. The sandbox executes
WebAssembly synchronously on the calling thread, so running it inline would block the event
loop for every other request in the process.
"""

import asyncio
import html
from dataclasses import replace
from pathlib import Path

import pxc.lib
from fastapi import APIRouter, Depends, Query, Request, Response, WebSocket, status
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.websockets import WebSocketDisconnect

from sparkth.lib.i18n import _, get_locale
from sparkth.lib.log import get_logger
from sparkth.plugins.pxc.actions import perform_action
from sparkth.plugins.pxc.activities import asset_path, get_manifest
from sparkth.plugins.pxc.constants import (
    PXC_CLIENT_SCRIPT_HEADERS,
    PXC_CORS_HEADERS,
    PXC_EMBED_PAGE_STYLE,
    PXC_EMBED_REFUSALS,
    PXC_EXCEPTION_STATUSES,
    PXC_PREFLIGHT_HEADERS,
    PXC_REFUSAL_PAGE_STYLE,
    PXC_SANDBOX_HEADERS,
)
from sparkth.plugins.pxc.event_bus import EVENT_BUS, subscribe_socket
from sparkth.plugins.pxc.exceptions import (
    PxcActionRejected,
    PxcActivityNotFound,
    PxcActivityNotPermitted,
    PxcAssetNotFound,
    PxcInvalidLaunchToken,
)
from sparkth.plugins.pxc.launch_access import require_launch_access
from sparkth.plugins.pxc.revisions import live_revision
from sparkth.plugins.pxc.runtime import build_runtime, launch_dir, read_state
from sparkth.plugins.pxc.schemas import ActivityConfig, LaunchContext
from sparkth.plugins.pxc.tokens import LaunchClaims, pin_launch_token, read_launch_token
from sparkth.plugins.pxc.websocket import get_socket_refusal_code, run_action_frames

logger = get_logger(__name__)

# Every route authenticates by launch token, except the public client scripts and the preflight.
router = APIRouter()


async def get_launch_claims(token: str = Query()) -> LaunchClaims:
    """The claims of a verified launch token, for a launch its account may make.

    Raises:
        PxcInvalidLaunchToken: if the token is malformed, wrongly signed or expired.
        PxcActivityNotFound: if the token names no activity.
        PxcActivityNotPermitted: if the token's account holds no permission that allows the launch.
    """
    claims = read_launch_token(token)
    await require_launch_access(claims)
    return claims


# Allowlist of the client scripts the activity page loads.
_CLIENT_FILES = {
    "pxc.js": Path(pxc.lib.__file__).parent / "static" / "js" / "pxc.js",
    "sparkth-pxc.js": Path(__file__).parent.parent / "static" / "sparkth-pxc.js",
}


@router.get("/embed", response_class=HTMLResponse)
async def embed_activity(request: Request, token: str = Query()) -> HTMLResponse:
    """The document an LMS iframes to show one activity to one learner.

    The activity's configuration is inlined as a JSON script element. It leaves out the state,
    which the client fetches from the state route, so the page answers without running the sandbox.

    A refused launch (a bad token, a launch the account may not make, a missing activity) gets a
    short page saying so in the request's language, with the refusal's status, rather than the JSON
    body the other learner routes answer with: a person reads this document, not a script.

    Served under a sandbox CSP, so the document has an opaque origin however it is opened, and
    activity code in it cannot reach Sparkth's own storage.
    """
    try:
        claims = await get_launch_claims(token)
        return _build_embed_page(claims, token, request)
    except tuple(PXC_EMBED_REFUSALS) as err:
        logger.warning("Refused a PXC embed with %s: %s", type(err).__name__, err)
        return _build_refusal_page(err)


def _build_embed_page(claims: LaunchClaims, token: str, request: Request) -> HTMLResponse:
    """The page that renders the activity for this launch.

    Raises:
        PxcActivityNotFound: if the activity, or the revision the launch reads, is not on disk.
    """
    # Every request this page makes reads the revision live now, so an update cannot mix two revisions.
    revision = live_revision(claims.activity)
    if revision is not None:
        token = pin_launch_token(token, revision)
        claims = replace(claims, revision=revision)
    config_json = _build_activity_config(claims, token, request).model_dump_json().replace("<", "\\u003c")
    client_url = request.url_for("client_script", file_name="sparkth-pxc.js")
    # The client takes the loading indicator down once the activity has rendered.
    loading_label = html.escape(_("Loading activity"))
    return HTMLResponse(
        "<!DOCTYPE html>"
        f'<html lang="{get_locale()}"><head><meta charset="utf-8"><style>{PXC_EMBED_PAGE_STYLE}</style></head>'
        "<body>"
        f'<div data-pxc-loading role="status" aria-label="{loading_label}"></div>'
        f'<pxc-activity data-pxc-token="{token}">'
        f'<script type="application/json">{config_json}</script></pxc-activity>'
        f'<script type="module" src="{client_url}"></script>'
        "</body></html>",
        headers=PXC_SANDBOX_HEADERS,
    )


def _build_refusal_page(err: Exception) -> HTMLResponse:
    """A short page telling a person why the embed refused them, with the refusal's status.

    A subclass of a mapped refusal gets the page of the class it extends.
    """
    refusal_type = next(refusal_type for refusal_type in PXC_EMBED_REFUSALS if isinstance(err, refusal_type))
    message = PXC_EMBED_REFUSALS[refusal_type]
    return HTMLResponse(
        "<!DOCTYPE html>"
        f'<html lang="{get_locale()}"><head><meta charset="utf-8"><style>{PXC_REFUSAL_PAGE_STYLE}</style></head>'
        f'<body><p role="alert">{html.escape(str(message))}</p></body></html>',
        PXC_EXCEPTION_STATUSES[refusal_type],
        PXC_SANDBOX_HEADERS | PXC_CORS_HEADERS,
    )


def _build_activity_config(claims: LaunchClaims, token: str, request: Request) -> ActivityConfig:
    """This activity's context and URLs for the launching learner, read from its manifest without the sandbox.

    Takes the raw token as well as the claims, because the URLs it hands back carry it.

    Raises:
        PxcActivityNotFound: if the activity, or the revision the launch reads, is not on disk.
    """
    ui_path = get_manifest(launch_dir(claims)).ui
    base = str(request.url_for("embed_activity")).rsplit("/embed", 1)[0]
    # ui_url, state_url and ws_url carry the token; the two base URLs do not, because the client
    # appends the page's data-pxc-token itself in SparkthPXC's methods.
    return ActivityConfig(
        activity=claims.activity,
        context=LaunchContext(activity_id=claims.activity_instance, course_id=claims.course_id, user_id=claims.user_id),
        permission=claims.permission.value,
        ui_url=f"{base}/assets/{ui_path}?token={token}",
        state_url=f"{request.url_for('get_activity_state')}?token={token}",
        asset_base_url=f"{base}/assets",
        action_base_url=f"{base}/actions",
        ws_url=f"{request.url_for('activity_socket')}?token={token}",
    )


@router.get("/state")
async def get_activity_state(claims: LaunchClaims = Depends(get_launch_claims)) -> JSONResponse:
    """Answer the activity state for the launching learner, which the embed page fetches before it runs the activity.

    Raises:
        PxcSandboxFailure: if the activity's sandbox fails to produce the state.
    """
    runtime = await asyncio.to_thread(build_runtime, claims)
    state = await asyncio.to_thread(read_state, runtime)
    return JSONResponse(state, headers=PXC_CORS_HEADERS)


@router.get("/client/{file_name}")
async def client_script(file_name: str) -> FileResponse:
    """Serve one of the client scripts the activity page loads.

    A browser revalidates its cached copy before reusing it, so a script always matches the embed page it runs on.

    Raises:
        PxcAssetNotFound: if ``file_name`` is not one of them.
    """
    path = _CLIENT_FILES.get(file_name)
    if path is None:
        raise PxcAssetNotFound(f"Unknown client script: {file_name}")
    return FileResponse(path, media_type="text/javascript", headers=PXC_CLIENT_SCRIPT_HEADERS)


@router.get("/assets/{file_path:path}")
async def activity_asset(file_path: str, claims: LaunchClaims = Depends(get_launch_claims)) -> FileResponse:
    """Serve the activity's UI script or one of its declared assets.

    Resolved from the manifest, not from a runtime. Which learner is asking does not change
    where a file lives, and building a runtime to answer would create the activity's state file
    and run its schema on every asset of every page load.

    Raises:
        PxcAssetNotFound: if the manifest does not declare the file, or it is missing.
    """
    return FileResponse(asset_path(launch_dir(claims), file_path), headers=PXC_CORS_HEADERS | PXC_SANDBOX_HEADERS)


@router.post("/actions/{action_name}", status_code=status.HTTP_204_NO_CONTENT)
async def submit_action(
    action_name: str, request: Request, claims: LaunchClaims = Depends(get_launch_claims)
) -> Response:
    """Run one action through the activity's sandbox, for a payload too large for the socket.

    The events it produces are published to the bus, not returned; the client reads only the status.
    A failure in a preview inside Sparkth is recorded for the agents that work on the activity.

    Raises:
        PxcActionRejected: if the body is not JSON the parser will read.
        PxcSandboxFailure: if the sandbox failed (422).
    """
    try:
        action_value = await request.json()
    except (ValueError, RecursionError) as err:
        # Logged with %r so the exception type says which cause arrived.
        logger.warning(
            "Refusing a PXC action body the parser cannot read for %s of activity %s: %r",
            action_name,
            claims.activity,
            err,
        )
        raise PxcActionRejected("Request body is not JSON this server can read") from err
    runtime = await asyncio.to_thread(build_runtime, claims)
    await perform_action(runtime, claims, action_name, action_value)
    return Response(status_code=status.HTTP_204_NO_CONTENT, headers=PXC_CORS_HEADERS)


@router.options("/actions/{action_name}", include_in_schema=False)
async def preflight_action() -> Response:
    """Answer the preflight a browser sends before a cross-origin action POST with a JSON body."""
    return Response(status_code=status.HTTP_204_NO_CONTENT, headers=PXC_PREFLIGHT_HEADERS)


@router.websocket("/ws")
async def activity_socket(websocket: WebSocket, token: str = Query()) -> None:
    """The socket an activity's client keeps open, to send actions and to receive events.

    A socket whose token does not verify, whose activity is gone, or whose account may not make the
    launch is accepted and then closed with the code for that refusal.
    """
    try:
        claims = read_launch_token(token)
        await require_launch_access(claims)
        runtime = await asyncio.to_thread(build_runtime, claims)
    except (PxcInvalidLaunchToken, PxcActivityNotFound, PxcActivityNotPermitted) as err:
        logger.warning("Refused a PXC activity socket: %s", err)
        # Accepted first: a browser sees the close code only after a completed handshake.
        await websocket.accept()
        await websocket.close(code=get_socket_refusal_code(err))
        return

    await websocket.accept()
    subscriber = subscribe_socket(claims.activity, websocket, claims)
    try:
        await run_action_frames(websocket, runtime, token)
    except WebSocketDisconnect:
        # The ordinary way a socket ends: the learner navigated away or closed the tab.
        pass
    finally:
        # Refusal paths close the socket before reaching here, so a publish can still hit a
        # closed socket. _SubscriberSocket absorbs the resulting RuntimeError.
        EVENT_BUS.unsubscribe(claims.activity, subscriber)

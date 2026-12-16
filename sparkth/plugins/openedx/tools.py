import html
import re
from dataclasses import asdict
from typing import Any

import aiohttp

from sparkth.lib.auth import current_user_id
from sparkth.lib.content.exceptions import (
    ContentBuildError,
    ContentContributorNotPermittedError,
    ContentContributorUnavailableError,
    ContentPlacementError,
    UnknownContentContributorError,
)
from sparkth.lib.content.hooks import (
    ContentBlock,
    ContentContributor,
    enabled_content_contributor,
    enabled_content_contributors,
)
from sparkth.lib.enums import Method
from sparkth.lib.exceptions import AuthenticationError, LMSRequestError
from sparkth.lib.log import get_logger
from sparkth.lib.mcp.hooks import Tool
from sparkth.lib.plugins import load_plugin_config
from sparkth.plugins.compose.lib.enums import ChangeAction
from sparkth.plugins.compose.lib.studio import BlockChange, get_block_type, get_studio_turn_or_none
from sparkth.plugins.openedx.client import OpenEdxApiClient, OpenEdxClient, get_xblock_endpoint
from sparkth.plugins.openedx.config import OpenEdxConfig
from sparkth.plugins.openedx.constants import OPENEDX_PLUGIN_NAME
from sparkth.plugins.openedx.enums import Component
from sparkth.plugins.openedx.exceptions import StudioToolRefused
from sparkth.plugins.openedx.schemas import (
    AddPluginContentArgs,
    BlockContentArgs,
    CourseTreeRequest,
    CreateCourseArgs,
    ListCourseRunsArgs,
    ProblemOrHtmlArgs,
    PublishContentArgs,
    ReorderOutlineArgs,
    ReorderUnitArgs,
    UpdateXBlockPayload,
    XBlockPayload,
)
from sparkth.plugins.openedx.studio.edits import get_portable_data, remember_before_change, remember_change
from sparkth.plugins.openedx.studio.policy import (
    COURSE_CATEGORY,
    REORDERED_CATEGORIES,
    SECTION_CATEGORY,
    SUBSECTION_CATEGORY,
    UNIT_CATEGORY,
    CourseAction,
    CourseCall,
    get_problem_root_attributes,
)
from sparkth.plugins.openedx.studio.reading import get_children, get_draft_outline, get_unit_components
from sparkth.plugins.openedx.studio.session import get_studio_site_id_or_none
from sparkth.plugins.openedx.studio.tool_calls import ANOTHER_COURSE, NO_COURSE_IN_SCOPE, open_studio_client

logger = get_logger(__name__)

# A real tag anywhere in a component's html, such as "<p>" or "</div>".
HTML_TAG = re.compile(r"<\s*/?\s*[a-zA-Z!][^<>]*>")

# Html that is entity-escaped markup from its first tag to its last, such as "&lt;p&gt;Hi&lt;/p&gt;".
ESCAPED_HTML_DOCUMENT = re.compile(r"\s*&lt;\s*[a-zA-Z!].*&gt;\s*", re.DOTALL)

# What an agent reads when Studio's answer to a creation names no block, in a turn sent from Studio.
UNLISTED_BLOCK = (
    "Studio did not say which block it created, so it could not be listed among this reply's changes. "
    "Tell the author to check the course in Studio for a block they did not expect."
)

# What an agent reads when a new order of a unit's components is not the unit's components.
REORDER_MISMATCH = (
    "The new order must list each {child} the {parent} holds now exactly once, and nothing else. Nothing was changed."
)

# What each block whose children Compose reorders is called, and what its children are called.
REORDERED_BLOCKS = {
    COURSE_CATEGORY: ("course", "section"),
    SECTION_CATEGORY: ("section", "subsection"),
    SUBSECTION_CATEGORY: ("subsection", "unit"),
    UNIT_CATEGORY: ("unit", "component"),
}
NOT_A_UNIT = (
    "openedx_reorder_unit_components puts the components of a unit in a new order. Use "
    "openedx_reorder_outline_children for the sections of the course, the subsections of a section or the units "
    "of a subsection. Nothing was changed."
)
NOT_AN_OUTLINE_PARENT = (
    "openedx_reorder_outline_children puts the sections of the course, the subsections of a section or the units "
    "of a subsection in a new order. Use openedx_reorder_unit_components for the components of a unit. Nothing "
    "was changed."
)

# What an agent reads with the draft outline of a Studio session, which stops at units.
DRAFT_OUTLINE_NOTE = (
    "This is the course as the author sees it in Studio, drafts included, down to its units. A unit lists no "
    "components here: read the unit with openedx_get_block_contentstore to see them."
)

# What an agent reads when it is asked to publish in a Studio session.
STUDIO_NEVER_PUBLISHES = (
    "Compose never publishes. Everything it writes stays a draft, and the author publishes it with "
    "Studio's own Publish button. Nothing was published."
)


def _lms_error(
    err: LMSRequestError | AuthenticationError,
    *,
    method: str | None = None,
    endpoint: str | None = None,
    prefix: str | None = None,
    locator: str | None = None,
) -> dict[str, Any]:
    message = f"{prefix}: {err.message}" if prefix else err.message
    error: dict[str, Any] = {"status_code": err.status_code, "message": message}
    if method is not None:
        error["method"] = method
    if endpoint is not None:
        error["endpoint"] = endpoint
    if locator:
        error["locator"] = locator
    return {"error": error}


async def _open_client(call: CourseCall | None = None) -> OpenEdxApiClient:
    """Build a client for the calling user.

    The one place the tools read the caller. Outside a Studio session the client is built from the
    caller's stored Open edX settings, and ``call`` is not looked at. In a Studio session it acts
    as the author with the token their session cached, never with stored settings, and ``call``
    is checked first: it must stay inside the course the turn was sent from, and within what the
    page it was sent from and the course's settings let Compose write.

    Args:
        call: What the tool is about to do in a course, or ``None`` for a tool that works in no course.

    Returns:
        The client. The caller closes it.

    Raises:
        StudioToolRefused: In a Studio session, the call is one the session may not make.
        StudioSessionExpired: In a Studio session, no author token is cached.
    """
    site_id = get_studio_site_id_or_none()
    if site_id is None:
        config = await load_plugin_config(OPENEDX_PLUGIN_NAME, OpenEdxConfig)
        return OpenEdxClient(config, current_user_id())
    return await open_studio_client(site_id, current_user_id(), call)


def _refuse_in_studio_session(reason: str) -> None:
    """Refuse a tool that a Studio session never runs. Does nothing outside a Studio session.

    Args:
        reason: What the agent reads and passes on to the author.

    Raises:
        StudioToolRefused: The running request is a Studio session.
    """
    if get_studio_site_id_or_none() is not None:
        logger.info("Refused a tool a Studio session never runs")
        raise StudioToolRefused(reason)


def _get_course_in_scope_refusal() -> str:
    """Return what an agent reads when it asks a Studio session to work outside the open course."""
    turn = get_studio_turn_or_none()
    return ANOTHER_COURSE.format(course=turn.context.course_key) if turn is not None else NO_COURSE_IN_SCOPE


def _get_created_locator_or_none(created: object) -> str | None:
    """Return the usage key of the block Studio just created, from its answer, or ``None`` when it names none."""
    answer = created[0] if isinstance(created, list) and created else created
    if not isinstance(answer, dict):
        return None
    locator = answer.get("locator") or answer.get("usage_key") or answer.get("id")
    return locator if isinstance(locator, str) else None


def _record_created_block(course_id: str, locator: str, category: str, display_name: str, parent: str) -> None:
    """List a block the running Studio turn created among the turn's changes.

    Does nothing outside a turn sent from Studio.
    """
    turn = get_studio_turn_or_none()
    if turn is None:
        return
    turn.changes.append(
        BlockChange(
            action=ChangeAction.CREATED,
            locator=locator,
            block_type=category,
            display_name=display_name,
            parent_locator=parent,
            course_key=course_id,
        )
    )


def _record_updated_block(locator: str, metadata: dict[str, Any] | None) -> None:
    """Give a block the running Studio turn created the new title an update set on it.

    An update to a block the same turn created is part of creating it, so no second change is
    listed. A change to a block that existed before the turn is listed where it is kept. Does
    nothing outside a turn sent from Studio.
    """
    turn = get_studio_turn_or_none()
    display_name = (metadata or {}).get("display_name")
    if turn is None or not isinstance(display_name, str):
        return
    listed = next((change for change in turn.changes if change.locator == locator), None)
    if listed is not None and listed.action == ChangeAction.CREATED:
        listed.display_name = display_name


async def create_basic_component(
    client: OpenEdxApiClient,
    course_id: str,
    unit_locator: str,
    kind: str,
    display_name: str,
) -> str:
    """Create an empty component in a unit and return its usage key.

    In a turn sent from Studio, the new block is listed among the turn's changes.

    Raises:
        LMSRequestError: Studio refuses the request, or its answer names no block.
    """
    create_url = f"api/contentstore/v0/xblock/{course_id}"

    payload = {
        "category": kind,
        "parent_locator": unit_locator,
        "display_name": display_name,
    }

    try:
        created = await client.post(client.studio_url, create_url, payload)
    except AuthenticationError as e:
        raise LMSRequestError(Method.POST, create_url, e.status_code, e.message) from e

    locator = _get_created_locator_or_none(created)
    if locator is None:
        raise LMSRequestError(Method.POST, create_url, 500, "Invalid response format: missing locator")
    _record_created_block(course_id, locator, kind, display_name, unit_locator)
    return locator


def _get_html_markup(content: str) -> str:
    """Return an html component's content, with its markup restored when all of it arrived entity-escaped.

    A model sometimes sends a whole document escaped, and Studio would store it as written, so the
    author would read the tags as text. Such content is unescaped once. Content that holds a real
    tag, or that is not escaped markup from its first tag to its last, is returned as it is: an
    escaped tag inside real html or plain text is meant to be read as text.

    Args:
        content: The html the component is about to be written with.

    Returns:
        The content to write.
    """
    if HTML_TAG.search(content) or not ESCAPED_HTML_DOCUMENT.fullmatch(content):
        return content
    logger.info("Restored the markup of html content that arrived entity-escaped")
    return html.unescape(content)


async def update_xblock_content(
    client: OpenEdxApiClient,
    course_id: str,
    locator: str,
    data: str | None,
    metadata: dict[str, Any] | None,
    publish: str | None = None,
) -> dict[str, Any]:
    """Send a content change, a publish directive, or both for one XBlock to Studio.

    ``publish`` is Open edX's own directive on this endpoint: ``make_public`` releases the block
    and everything under it to learners. It is the one change that carries no ``data`` or
    ``metadata``, which is why the guard below accepts a body holding nothing else.

    In a turn sent from Studio, a content change is listed among the turn's changes.
    """
    endpoint = get_xblock_endpoint(course_id, locator)

    if data is None and metadata is None and publish is None:
        raise LMSRequestError(Method.PATCH, endpoint, 400, "Nothing to update: provide `data` and/or `metadata`")

    body: dict[str, Any] = {}
    if data is not None:
        body["data"] = data
    if metadata is not None:
        body["metadata"] = metadata
    if publish is not None:
        body["publish"] = publish

    try:
        response = await client.patch(client.studio_url, endpoint, body)
    except AuthenticationError as err:
        raise LMSRequestError(
            Method.PATCH,
            endpoint,
            err.status_code,
            f"Updating XBlock {locator} for course ({course_id}) failed: {err.message}",
        ) from err

    if data is not None or metadata is not None:
        _record_updated_block(locator, metadata)
    return response


async def openedx_check_settings() -> dict[str, Any]:
    """
    Check that the user's stored Open edX settings work, and return the Open edX account they sign in as.

    Call this to learn whether Open edX is set up for the user. Never ask the user for their Open edX
    credentials, and never accept them in the chat.

    Returns:
        dict[str, Any]:
            A dictionary with one of the following shapes:

            Successful response:
            {
                "response": <user_info_dict>
            }

            Error response:
            {
                "error": {
                    "status_code": int,
                    "message": str,
                }
            }
    """
    async with await _open_client() as client:
        try:
            res = await client.authenticate()
            return {"response": res}

        except (LMSRequestError, AuthenticationError) as err:
            return _lms_error(err)
        except ValueError as err:
            return {"error": {"message": str(err)}}


async def set_course_language(course_id: str, language: str, client: OpenEdxApiClient) -> None:
    """Set ``language`` as an existing course's Open edX language.

    The course-run creation endpoint has no language field, so this is a second call. The
    course-details endpoint is a ``PUT`` rather than a ``PATCH``, so the current details are
    read first and written back with only ``language`` replaced — sending a partial body
    would clear every other detail field.

    Runs on the caller's open ``client`` instead of opening its own, because it is called
    from inside the course-creation session against the same host and token — a second
    client would only mean a second connection pool. The verb methods take a base URL per
    call, so the client's ``studio_url`` sends these calls to Studio.

    ``language`` is a BCP 47 tag; Open edX language codes are lowercase, so ``pt-BR`` is
    sent as ``pt-br``. Raises on a failed request: the caller decides whether a missing
    metadata tag is worth failing over.
    """
    endpoint = f"api/contentstore/v1/course_details/{course_id}"
    details = await client.get(client.studio_url, endpoint)
    details["language"] = language.lower()
    await client.put(client.studio_url, endpoint, details)


async def _apply_course_language(payload: CreateCourseArgs, created: dict[str, Any], client: OpenEdxApiClient) -> None:
    """Best-effort language tagging for a course that has just been created.

    Only called with a truthy ``payload.language`` (the caller gates on it).

    Swallows request failures deliberately, including transport failures (connection,
    timeout, malformed payload) and not just non-2xx responses: the course exists, and
    `course_language` is discovery and filtering metadata on the destination rather than
    behaviour, so a failed tag — whatever its cause — must not turn a successful creation
    into an error for the caller. The warning is the record.
    """
    course_id = created.get("id")
    if not course_id:
        logger.warning("Cannot set course language: created course has no id in %r", created)
        return
    assert payload.language
    try:
        await set_course_language(str(course_id), payload.language, client)
    except (LMSRequestError, AuthenticationError, ValueError, aiohttp.ClientError, TimeoutError) as err:
        logger.warning(
            "Course %s created but language %r not set (request or transport failure): %s",
            course_id,
            payload.language,
            err,
        )


def _course_block_locator(course_id: str) -> str:
    """Return the usage key of the course's own block, the root the rest of a course hangs from."""
    return f"block-v1:{course_id.removeprefix('course-v1:')}+type@course+block@course"


async def _hide_course_from_learners(created: dict[str, Any], client: OpenEdxApiClient) -> bool:
    """Staff-lock a newly created course, and report whether the lock is on.

    Sections and subsections are published the moment they are created, so without this gate the
    outline of a course still being written is already visible to its learners. The lock covers
    the whole course and comes off when the author publishes it.

    A failure is not raised: the course exists either way, and deciding it failed to be created
    would leave the author with a course they were never told about. The caller reports the
    state instead, so an author is never left assuming their draft is private.

    Runs on the caller's open ``client`` for the same reason the language write does: the call
    goes to the same host with the same token, so a second client would only mean a second
    connection pool.
    """
    course_id = created.get("id")
    if not course_id:
        logger.error("Cannot hide course from learners: created course has no id in %r", created)
        return False
    endpoint = get_xblock_endpoint(str(course_id), _course_block_locator(str(course_id)))
    try:
        await client.patch(client.studio_url, endpoint, {"metadata": {"visible_to_staff_only": True}})
    except (LMSRequestError, AuthenticationError, ValueError, aiohttp.ClientError, TimeoutError) as err:
        logger.error("Course %s created but not hidden from learners: %s", course_id, err)
        return False
    return True


async def openedx_create_course_run(payload: CreateCourseArgs) -> dict[str, Any]:
    """
    Create a new course run in an Open edX Studio instance.

    Args:
        payload (CreateCourseArgs):
            An object containing:
                - org (str): Organization identifier.
                - number (str): Course number.
                - run (str): Course run identifier.
                - title (str): Course title.
                - pacing_type (str): Course pacing type (e.g., "self_paced" or "instructor_paced").
                - language (str | None): BCP 47 tag naming the language the course content is
                  written in, e.g. "en", "es", "pt-BR". Set it to the language the course was
                  generated in. Applied to the course's Open edX language setting after the run
                  is created; if omitted, the destination's default is left in place.

    A new course is hidden from learners as it is created, because Open edX publishes sections
    and subsections the moment they exist. It stays hidden until the author publishes the course
    with the publish tool. Tell the author which state their course is in: ``hidden_from_learners``
    false means the course was created but is already visible, and only publishing or a change in
    Studio can settle that.

    Returns:
        dict[str, Any]:
            A dictionary with one of the following shapes:

            Successful response:
            {
                "response": <course_run_response_dict>,
                "hidden_from_learners": bool,
            }

            Error response:
            {
                "error": {
                    "method": "POST",
                    "endpoint": "api/v1/course_runs/",
                    "status_code": int,
                    "message": str,
                }
            }
    """
    _refuse_in_studio_session(_get_course_in_scope_refusal())
    course_data = {
        "org": payload.org,
        "number": payload.number,
        "run": payload.run,
        "title": payload.title,
        "pacing_type": payload.pacing_type,
    }
    endpoint = "api/v1/course_runs/"

    async with await _open_client() as client:
        try:
            res = await client.post(client.studio_url, endpoint, course_data)
            if payload.language:
                await _apply_course_language(payload, res, client)
            return {
                "response": res,
                "hidden_from_learners": await _hide_course_from_learners(res, client),
            }
        except (LMSRequestError, AuthenticationError) as err:
            return _lms_error(err, method="POST", endpoint=endpoint, prefix="Course runs creation failed")
        except ValueError as err:
            return {"error": {"message": str(err)}}


async def openedx_list_course_runs(payload: ListCourseRunsArgs) -> dict[str, Any]:
    """
    Retrieve a paginated list of course runs from an Open edX Studio instance.

    Args:
        payload (ListCourseRunsArgs):
            An object containing:
                - page (int, optional): Page number for pagination. Defaults to 1.
                - page_size (int, optional): Number of results per page. Defaults to 20.

    Returns:
        dict[str, Any]:
            A dictionary with one of the following shapes:

            Successful response:
            {
                "courses": <list_or_paginated_result_dict>
            }

            Error response:
            {
                "error": {
                    "method": "GET",
                    "endpoint": str,
                    "status_code": int,
                    "message": str,
                }
            }
    """
    _refuse_in_studio_session(_get_course_in_scope_refusal())
    page = payload.page or 1
    page_size = payload.page_size or 20
    endpoint = f"api/v1/course_runs/?page={page}&page_size={page_size}"

    async with await _open_client() as client:
        try:
            res = await client.get(client.studio_url, endpoint)
            return {"courses": res}

        except (LMSRequestError, AuthenticationError) as err:
            return _lms_error(err, method="GET", endpoint=endpoint, prefix="List course runs failed")
        except ValueError as err:
            return {"error": {"message": str(err)}}


async def openedx_create_xblock(payload: XBlockPayload) -> dict[str, Any]:
    """
    Create a new XBlock within an Open edX course.

    Args:
        payload (XBlockPayload):
            An object containing:
                - course_id (str): The course identifier where the XBlock should be created.
                - parent_locator (str): The parent XBlock locator.
                - category (str): The XBlock category/type.
                - display_name (str): The display name for the XBlock.

    Returns:
        dict[str, Any]:
            A dictionary with one of the following shapes:

            Successful response:
            {
                "response": <xblock_creation_response_dict>
            }

            Error response:
            {
                "error": {
                    "method": "POST",
                    "endpoint": str,
                    "status_code": int,
                    "message": str,
                }
            }
    """
    xblock_data = {
        "parent_locator": payload.parent_locator,
        "category": payload.category,
        "display_name": payload.display_name,
    }
    endpoint = f"api/contentstore/v0/xblock/{payload.course_id}"
    call = CourseCall(payload.course_id, CourseAction.CREATE, payload.parent_locator, payload.category)

    async with await _open_client(call) as client:
        try:
            res = await client.post(client.studio_url, endpoint, xblock_data)
            locator = _get_created_locator_or_none(res)
            if locator is not None:
                _record_created_block(
                    payload.course_id, locator, payload.category, payload.display_name, payload.parent_locator
                )
            elif get_studio_turn_or_none() is not None:
                # A block may exist that the turn cannot list, so the call must not pass for a success.
                logger.error("Studio's answer to a block creation in course %s names no block", payload.course_id)
                raise LMSRequestError(Method.POST, endpoint, 500, UNLISTED_BLOCK)

            return {"response": res}

        except (LMSRequestError, AuthenticationError) as err:
            return _lms_error(err, method="POST", endpoint=endpoint, prefix="XBlock creation failed")
        except ValueError as err:
            return {"error": {"message": str(err)}}


async def openedx_create_problem_or_html(payload: ProblemOrHtmlArgs) -> dict[str, Any]:
    """
    Create either a Problem or HTML XBlock component, then update the XBlock
    using the `update` tool.

    This function supports creating two types of components:
    - **problem**: An OLX problem component. (Default)
    - **html**: An HTML content component.

    Behavior:
        • The HTML component is created in the same unit.
        • The Problem component is created in a separate unit.
        • After creation, the XBlock is automatically updated via the update tool.

    Parameters:
        payload (ProblemOrHtmlArgs): Consists of:
            course_id (str): The course identifier.
            unit_locator (str): The unit locator where the component should be created.
            kind (str, optional):
                The type of component to create. Accepts "problem" or "html".
                Defaults to "problem".

            data (str, optional):
                Raw OLX (for problems) or HTML (for HTML components).
                If provided, this content fully defines the component.

            mcq_boilerplate (bool, optional):
                When True and no custom `data` is supplied, generates a minimal
                multiple-choice problem template. Only valid if `kind="problem"`.
                Default template used:

                <problem>
                    <p>Your question here</p>
                    <multiplechoiceresponse>
                        <choicegroup type="MultipleChoice" shuffle="true">
                        <choice correct="true">Correct</choice>
                        <choice correct="false">Incorrect</choice>
                        </choicegroup>
                    </multiplechoiceresponse>
                </problem>

            metadata (dict, optional):
                Optional component metadata, such as:
                - display_name
                - weight
                - max_attempts
                - any other supported XBlock fields.
                Content is never sent here. In Open edX Studio, release dates, visibility, access and
                grading settings are refused, and so is any setting other than display_name and these
                on a problem's <problem> element: max_attempts, showanswer, rerandomize, show_reset_button.

    Returns:
        dict[str, Any]: A dictionary containing the XBlock creation result:
            `{
                "response": {
                    "locator": <str>,
                    "result": <Any>
                }
            }`

    """
    component = payload.kind or Component.PROBLEM
    settings = frozenset(payload.metadata or {})
    call = CourseCall(
        payload.course_id,
        CourseAction.CREATE,
        payload.unit_locator,
        component.value,
        fields=frozenset({"display_name", "data"}) | settings,
        setting_keys=settings,
        root_attributes=get_problem_root_attributes(payload.data) if component == Component.PROBLEM else frozenset(),
    )

    async with await _open_client(call) as client:
        if payload.display_name:
            name = payload.display_name
        else:
            name = "New Problem" if component == Component.PROBLEM else "New HTML"

        try:
            locator = await create_basic_component(client, payload.course_id, payload.unit_locator, component, name)
        except LMSRequestError as err:
            return _lms_error(err, method=err.method, endpoint=err.url)
        except ValueError as err:
            return {"error": {"message": str(err)}}

        if payload.data is not None:
            final_data = payload.data
        elif component == Component.PROBLEM and payload.mcq_boilerplate:
            final_data = """<problem>
                    <p>Your question here</p>
                    <multiplechoiceresponse>
                        <choicegroup type="MultipleChoice" shuffle="true">
                        <choice correct="true">Correct</choice>
                        <choice correct="false">Incorrect</choice>
                        </choicegroup>
                    </multiplechoiceresponse>
                </problem>"""
        else:
            final_data = None
        if component == Component.HTML and final_data is not None:
            final_data = _get_html_markup(final_data)

        if final_data is not None or payload.metadata is not None:
            try:
                updated = await update_xblock_content(
                    client,
                    payload.course_id,
                    locator,
                    final_data,
                    payload.metadata,
                )
            except LMSRequestError as err:
                return _lms_error(err, method=err.method, endpoint=err.url)
            except ValueError as err:
                return {"error": {"message": str(err)}}

            result_value = updated

        else:
            result_value = {"detail": "Component created; no content/metadata to update"}

        out = {"locator": locator, "result": result_value}

        return {"response": out}


async def openedx_update_xblock(payload: UpdateXBlockPayload) -> dict[str, Any]:
    """
    Update an XBlock (chapter/section, sequential/subsection, or vertical/unit)
    in an Open edX course.

    This updates either the component's raw content (`data`) or its metadata
    fields (`metadata`). At least one must be provided.

    Expected locator format:
        block-v1:ORG+COURSE+RUN+type@course+block@course

    Parameters
    ----------
    payload : UpdateXBlockPayload
        A Pydantic model containing:
            course_id (str):
                The course key (e.g., "course-v1:ORG+COURSE+RUN").
            locator (str):
                The usage key of the XBlock to update.
            data (str, optional):
                OLX or HTML markup to replace the XBlock body.
            metadata (dict, optional):
                Metadata fields to update (e.g., display_name, weight, max_attempts).
                Content is never sent here. In Open edX Studio, release dates, visibility, access and
                grading settings are refused on every block. A block created in this reply takes any
                other setting. A block that existed before takes its title, its content, and a
                problem's max_attempts, showanswer, rerandomize and show_reset_button. Children are
                never sent here: an order is changed with the reorder tools.

    Returns
    -------
    dict[str, Any]: A dictionary containing the XBlock update result

    """
    settings = frozenset(payload.metadata or {})
    block_type = get_block_type(payload.locator)
    call = CourseCall(
        payload.course_id,
        CourseAction.UPDATE,
        payload.locator,
        fields=(frozenset({"data"}) if payload.data is not None else frozenset()) | settings,
        setting_keys=settings,
        root_attributes=get_problem_root_attributes(payload.data) if block_type == Component.PROBLEM else frozenset(),
    )
    data = payload.data
    if data is not None and block_type == Component.HTML:
        data = _get_html_markup(data)

    async with await _open_client(call) as client:
        try:
            turn = get_studio_turn_or_none()
            metadata = payload.metadata
            if turn is not None:
                data, metadata = _get_studio_update(payload.course_id, payload.locator, data, metadata)
                await remember_before_change(client, payload.course_id, payload.locator, turn, None)
            response = await update_xblock_content(client, payload.course_id, payload.locator, data, metadata)
            if turn is not None:
                await remember_change(client, payload.course_id, payload.locator, set(call.fields), turn)
            return {"response": response}

        except (LMSRequestError, AuthenticationError) as err:
            return _lms_error(err)
        except ValueError as err:
            return {"error": {"message": str(err)}}


def _get_studio_update(
    course_id: str, locator: str, data: str | None, metadata: dict[str, Any] | None
) -> tuple[str | None, dict[str, Any] | None]:
    """Return the content and settings of an update in a Studio turn, as Studio's own editors write them.

    Asset links are written as ``/static/`` links. A problem whose OLX changes loses its markdown,
    as when the author saves it from Studio's advanced editor, so the editor shows the new OLX.

    Args:
        course_id: The course key.
        locator: The usage key of the block to update.
        data: The content to write, or ``None`` when the update sets none.
        metadata: The settings to write, or ``None``.

    Returns:
        The content and the settings to send to Studio.
    """
    if data is None:
        return None, metadata
    if get_block_type(locator) == Component.PROBLEM:
        metadata = {**(metadata or {}), "markdown": None, "markdown_edited": False}
    return get_portable_data(data, course_id), metadata


async def openedx_reorder_unit_components(payload: ReorderUnitArgs) -> dict[str, Any]:
    """
    Put the components of an Open edX unit in a new order.

    `children` lists the usage key of every component the unit holds now, each once, in the order
    they should appear. Nothing is added or removed: an order that leaves out a component, adds one
    or lists one twice is refused. Read the unit first to get its components.

    Returns:
        dict[str, Any]: `{"response": {"locator": <str>, "children": [<str>, ...]}}`, or `{"error": {...}}`.
    """
    if get_block_type(payload.unit_locator) != UNIT_CATEGORY:
        return {"error": {"message": NOT_A_UNIT}}
    return await _reorder_children(payload.course_id, payload.unit_locator, payload.children)


async def openedx_reorder_outline_children(payload: ReorderOutlineArgs) -> dict[str, Any]:
    """
    Put the sections of an Open edX course, the subsections of a section or the units of a subsection in a new order.

    `parent_locator` is the course block, a section or a subsection. `children` lists the usage key of
    every block it holds now, each once, in the order they should appear. Nothing is added, removed
    or moved to another parent: an order that leaves out a block, adds one or lists one twice is
    refused. Read the course outline first to get the blocks.

    Open edX makes the order of sections, subsections and units live for learners at once, as when
    the author drags a block in Studio's outline. Change it only when the author asks for a new
    order or a place, such as "at the start" or "after Week 1". To place a new block, create it,
    then put it in place with this tool. A unit's components are put in order with the unit tool.

    Returns:
        dict[str, Any]: `{"response": {"locator": <str>, "children": [<str>, ...]}}`, or `{"error": {...}}`.
    """
    if get_block_type(payload.parent_locator) not in REORDERED_CATEGORIES - {UNIT_CATEGORY}:
        return {"error": {"message": NOT_AN_OUTLINE_PARENT}}
    return await _reorder_children(payload.course_id, payload.parent_locator, payload.children)


async def _reorder_children(course_id: str, parent: str, children: list[str]) -> dict[str, Any]:
    """Put the blocks a block holds in a new order, keeping the block as it was in a Studio turn.

    The order must hold the same blocks the parent holds now, each once, so no block is added,
    dropped or moved from another parent.
    """
    call = CourseCall(course_id, CourseAction.UPDATE, parent, fields=frozenset({"children"}))
    parent_name, child_name = REORDERED_BLOCKS[get_block_type(parent)]
    async with await _open_client(call) as client:
        try:
            current = [child.locator for child in await get_children(client, parent)]
            if len(children) != len(current) or set(children) != set(current):
                return {"error": {"message": REORDER_MISMATCH.format(child=child_name, parent=parent_name)}}
            turn = get_studio_turn_or_none()
            if turn is not None:
                await remember_before_change(client, course_id, parent, turn, None)
            await client.patch(client.studio_url, get_xblock_endpoint(course_id, parent), {"children": children})
            if turn is not None:
                await remember_change(client, course_id, parent, {"children"}, turn)
            return {"response": {"locator": parent, "children": children}}

        except (LMSRequestError, AuthenticationError) as err:
            return _lms_error(err, prefix=f"Reordering the {parent_name} failed")
        except ValueError as err:
            return {"error": {"message": str(err)}}


async def openedx_publish_content(payload: PublishContentArgs) -> dict[str, Any]:
    """
    Publish a part of an Open edX course so that learners can see it.

    Open edX keeps every course in two states at once: the draft that authors edit in Studio,
    and the published version that learners see. Creating or updating content writes only the
    draft. This tool performs the separate step that releases that draft to learners.

    Call it only when the author asks to publish in that same turn. Never call it as a
    follow-up to creating or updating content, and never infer it from a request to create or
    set up a course — when and whether learners see the work is the author's decision.

    Publishing a block also publishes everything unpublished inside it, which may include
    changes the author has not reviewed. Tell the author what will become visible, and publish
    once they confirm.

    A course created through these tools is hidden from learners until the course block itself
    is published, so that is the call that opens a course. Publishing a section, subsection or
    unit of a course that has never been published releases that part but leaves the course
    closed, and learners still see nothing.

    Args:
        payload (PublishContentArgs):
            An object containing:
                - course_id (str): Course key (e.g. "course-v1:ORG+COURSE+RUN").
                - locator (str): Usage key of the block to publish. The course block
                  ("block-v1:ORG+COURSE+RUN+type@course+block@course") opens the course and
                  releases everything in it; a section, subsection or unit locator releases only
                  that part of an already-open course.

    Returns:
        dict[str, Any]:
            A dictionary with one of the following shapes:

            Successful response:
            {
                "response": {
                    "locator": str,
                    "message": str,
                }
            }

            Error response — including when the account may author but not publish:
            {
                "error": {
                    "status_code": int,
                    "message": str,
                    "locator": str,
                }
            }
    """
    _refuse_in_studio_session(STUDIO_NEVER_PUBLISHES)
    async with await _open_client() as client:
        releases_the_course = payload.locator == _course_block_locator(payload.course_id)
        # Lifting the gate and releasing the drafts travel in one request, so learners never meet a
        # course that is open but empty.
        gate = {"visible_to_staff_only": False} if releases_the_course else None
        try:
            await update_xblock_content(client, payload.course_id, payload.locator, None, gate, "make_public")
        except (LMSRequestError, AuthenticationError) as err:
            return _lms_error(err, prefix="Publishing failed", locator=payload.locator)
        except ValueError as err:
            return {"error": {"message": str(err), "locator": payload.locator}}

        if releases_the_course:
            message = (
                "Published: the course and everything inside it are now open to learners. "
                "The learner view can take a moment to catch up."
            )
        else:
            message = (
                "Published: this block and everything inside it are released. Learners see it if the "
                "course itself has already been published; the learner view can take a moment to catch up."
            )
        return {"response": {"locator": payload.locator, "message": message}}


async def openedx_get_course_tree_raw(payload: CourseTreeRequest) -> dict[str, Any]:
    """
    Fetch the full block graph ("course tree") for a course using the
    Open edX Course Blocks API.

    This returns raw block metadata including display names, block types,
    children lists, scheduling fields, URLs, and other structural information.

    API endpoint:
        GET /api/courses/v1/blocks/

    Parameters
    ----------
    payload : CourseTreeRequest
        A Pydantic model containing:
            course_id (str):
                Course key (e.g. "course-v1:ORG+COURSE+RUN").

    Returns
    -------
    dict[str, Any]
        A dictionary with one of the following shapes:
            {"response": <parsed API response>}
        or on error:
            {"error": "<message>"}
    """
    params = {
        "course_id": payload.course_id,
        "depth": "all",
        "all_blocks": "true",
        "requested_fields": ("children,display_name,type,graded,student_view_url,block_id,due,start,format"),
    }

    async with await _open_client(CourseCall(payload.course_id, CourseAction.READ)) as client:
        try:
            if get_studio_site_id_or_none() is not None:
                # The LMS serves the published course only, and a Studio author works on drafts.
                outline = await get_draft_outline(client, payload.course_id)
                return {"response": {"outline": outline, "note": DRAFT_OUTLINE_NOTE}}
            response = await client.get(client.base_url, "api/courses/v1/blocks/", params)

            return {"response": response}

        except (LMSRequestError, AuthenticationError) as err:
            return _lms_error(err, method="GET", endpoint="api/courses/v1/blocks/", prefix="Failed to get course tree")
        except ValueError as err:
            return {"error": {"message": str(err)}}


async def openedx_get_block_contentstore(payload: BlockContentArgs) -> dict[str, Any]:
    """
    Read the content of a specific XBlock directly from the **Studio ContentStore**.

    This is the API to use when a user requests reading (and then updating)
    the raw content of components—especially:
        • HTML blocks
        • MCQ / OLX-based problems
        • Any block whose OLX content must be patched or rewritten

    This endpoint REQUIRES a valid XBlock locator.

    Endpoint format:
        GET /api/contentstore/v0/xblock/{course_id}/{encoded_locator}

    Parameters
    ----------
    payload : BlockContentArgs
        A Pydantic model containing:
            course_id (str):
                Course key (e.g., "course-v1:ORG+COURSE+RUN").
            locator (str):
                Usage key of the XBlock to fetch (must be non-empty).

    Returns
    -------
    dict[str, Any]
        A dictionary containing:
            {"response": <normalized contentstore response>}
        OR
            {"error": "<details>"} when an LMS error occurs.
    """
    endpoint = get_xblock_endpoint(payload.course_id, payload.locator)
    call = CourseCall(payload.course_id, CourseAction.READ, payload.locator)

    async with await _open_client(call) as client:
        try:
            response = await client.get(client.studio_url, endpoint)
            if get_studio_site_id_or_none() is not None and response.get("has_children"):
                # Studio's answer for a block leaves its children out, so a unit would read as empty. A
                # unit's components come with their content, so one read is enough to work from it.
                if get_block_type(payload.locator) == "vertical":
                    response["children"] = await get_unit_components(client, payload.course_id, payload.locator)
                else:
                    response["children"] = [asdict(child) for child in await get_children(client, payload.locator)]

            return {"response": response}

        except (LMSRequestError, AuthenticationError) as err:
            return _lms_error(err, method="GET", endpoint=endpoint)
        except ValueError as err:
            return {"error": {"message": str(err)}}


async def openedx_list_content_contributors() -> dict[str, dict[str, list[dict[str, object]]]]:
    """
    List the plugin content contributors available to publish into an Open edX course.

    A contributor is a named producer of one course content block, contributed by another
    plugin. Only contributors that build a block for Open edX are listed; one targeting
    another LMS is not offered here, and neither is one whose plugin is switched off for the
    caller or that the caller may not use. Pass a name from this list as the `contributor` argument of
    `openedx_add_plugin_content`.

    A contributor that offers choices lists them as `options`, for example the activities the
    author may place. Pass the `id` of the option the author named as `option_id`. When the
    author named none, ask which one to place, and place nothing if they decline.

    Returns:
        `{"response": {"contributors": [{"name": <str>, "description": <str>,
        "options": [{"id": <str>, "label": <str>}]}]}}`. `options` is present only for a
        contributor that offers choices.
    """
    contributors: list[dict[str, object]] = []
    for contributor in (await enabled_content_contributors()).values():
        if OPENEDX_PLUGIN_NAME not in contributor.builders:
            continue
        entry: dict[str, object] = {"name": contributor.name, "description": contributor.description}
        if contributor.list_options is not None:
            entry["options"] = [asdict(option) for option in await contributor.list_options()]
        contributors.append(entry)
    return {"response": {"contributors": contributors}}


def _refuse_misused_option(payload: AddPluginContentArgs, contributor: ContentContributor) -> dict[str, Any] | None:
    """Return the tool's error dict when ``option_id`` does not fit the contributor's options, else None."""
    if payload.option_id is not None and contributor.list_options is None:
        return {"error": {"message": f"Content contributor {payload.contributor!r} offers no options"}}

    if payload.option_id is None and contributor.list_options is not None:
        logger.info("Refused content contributor %r with no option chosen", payload.contributor)
        return {
            "error": {
                "message": (
                    f"Content contributor {payload.contributor!r} needs an option_id: ask the author "
                    "which of its options to place, and place nothing if they decline"
                )
            }
        }
    return None


async def openedx_add_plugin_content(payload: AddPluginContentArgs) -> dict[str, Any]:
    """
    Publish a plugin-contributed content block into an Open edX unit.

    Resolves `contributor` in the content contributor hook, awaits the Open edX builder it
    registered, and creates the block that builder returns in the given unit. The block's
    `kind` is the XBlock category and its `attributes` are the XBlock metadata patched onto
    the created block. The contributor owns the block's data; the course holds only the
    reference.

    A contributor with no Open edX builder is refused: it targets some other LMS, so the
    block it would build is not one Studio can create.

    The block's category must be listed in the course's Advanced Module List, and the XBlock
    providing it must be installed in the Open edX instance. Publishing to an instance without
    it fails.

    `option_id` picks one of the contributor's options, from `openedx_list_content_contributors`.
    It is handed to the builder. A contributor that offers options requires one, since nothing
    is placed by default: ask the author which option to place, and do not call this tool if
    they decline. A contributor that offers no options refuses any `option_id`.

    Parameters:
        payload (AddPluginContentArgs): Consists of:
            course_id (str): The course identifier.
            unit_locator (str): The unit the block is created in.
            contributor (str): The contributor's name, from `openedx_list_content_contributors`.
            option_id (str | None): The chosen option's id. Required when the contributor offers options.

    Returns:
        dict[str, Any]: `{"response": {"locator": <str>, "category": <str>}}`, or
            `{"error": {...}}` when the contributor is unknown, is unavailable because its plugin is
            switched off for the caller or the caller may not use it, does not target Open edX, is given an
            `option_id` it offers no options for, is given none when it offers options, or fails
            to build its block, or Studio rejects the request. An error carries `locator` when
            the block was created and only the attribute patch failed: that block exists, is
            missing its attributes, and is the caller's to patch again or delete. It also carries
            `locator` when the contributor could not record the placement: that block has no
            attributes and is the caller's to delete before placing the content again.
    """
    call = CourseCall(payload.course_id, CourseAction.CREATE, payload.unit_locator, is_activity=True)

    async with await _open_client(call) as client:
        try:
            contributor = await enabled_content_contributor(payload.contributor)
        except UnknownContentContributorError as err:
            return {"error": {"message": str(err)}}
        except (ContentContributorUnavailableError, ContentContributorNotPermittedError) as err:
            logger.info("Refused content contributor %r: %s", payload.contributor, type(err).__name__)
            return {"error": {"message": str(err)}}

        builder = contributor.builders.get(OPENEDX_PLUGIN_NAME)
        if builder is None:
            return {"error": {"message": f"Content contributor {payload.contributor!r} does not target Open edX"}}

        if (refusal := _refuse_misused_option(payload, contributor)) is not None:
            return refusal

        try:
            block = await builder(payload.course_id, payload.option_id)
        except ContentBuildError as err:
            logger.error("Content contributor %r failed to build its block: %s", payload.contributor, err)
            return {
                "error": {"message": f"Content contributor {payload.contributor!r} failed to build its block: {err}"}
            }

        return await _create_contributed_block(payload, contributor, block, client)


async def _create_contributed_block(
    payload: AddPluginContentArgs, contributor: ContentContributor, block: ContentBlock, client: OpenEdxApiClient
) -> dict[str, Any]:
    """Create ``block`` in the payload's unit, record its placement, then write its attributes.

    Returns the tool's response, or its error. An error carries ``locator`` once the block exists.
    """
    locator = ""
    try:
        locator = await create_basic_component(client, payload.course_id, payload.unit_locator, block.kind, block.title)
        if contributor.callback is not None:
            await contributor.callback(payload.option_id)
        if block.attributes:
            await update_xblock_content(client, payload.course_id, locator, None, block.attributes)
    except ContentPlacementError as err:
        logger.error("Content contributor %r could not record placing block %s: %s", contributor.name, locator, err)
        message = (
            f"Created block {locator}, but content contributor {contributor.name!r} could not record its "
            f"placement, so its attributes were not written. Delete the block and place it again: {err}"
        )
        return {"error": {"message": message, "locator": locator}}
    except LMSRequestError as err:
        return _lms_error(err, method=err.method, endpoint=err.url, locator=locator)
    except ValueError as err:
        error: dict[str, Any] = {"message": str(err)}
        if locator:
            error["locator"] = locator
        return {"error": error}

    return {"response": {"locator": locator, "category": block.kind}}


# The plugin's MCP tools, in the order they are offered.
OPENEDX_TOOLS = [
    Tool(openedx_check_settings, category="openedx-settings"),
    Tool(openedx_create_course_run, category="openedx-course"),
    Tool(openedx_list_course_runs, category="openedx-course"),
    Tool(openedx_create_xblock, category="openedx-course"),
    Tool(openedx_create_problem_or_html, category="openedx-course"),
    Tool(openedx_update_xblock, category="openedx-course"),
    Tool(openedx_reorder_unit_components, category="openedx-course"),
    Tool(openedx_reorder_outline_children, category="openedx-course"),
    Tool(openedx_publish_content, category="openedx-course"),
    Tool(openedx_get_course_tree_raw, category="openedx-course-tree"),
    Tool(openedx_get_block_contentstore, category="openedx-content-store"),
    Tool(openedx_add_plugin_content, category="openedx-content"),
    Tool(openedx_list_content_contributors, category="openedx-content"),
]

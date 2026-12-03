from http import HTTPStatus
from pathlib import Path

from pxc.lib.permission import Permission

from sparkth.lib.assets import read_asset
from sparkth.lib.i18n import LazyString, lazy_gettext
from sparkth.plugins.compose.lib.enums import OptionsFence
from sparkth.plugins.pxc.exceptions import (
    PxcActionRejected,
    PxcActivityNotFound,
    PxcActivityNotPermitted,
    PxcAssetNotFound,
    PxcDuplicateActivityName,
    PxcInvalidLaunchToken,
    PxcLaunchNotConfigured,
    PxcSandboxFailure,
)

# The name the plugin registers under.
PXC_PLUGIN_NAME = "pxc"

# Bundled activity sources, one directory per activity type.
PXC_ACTIVITY_ROOT = Path(__file__).parent / "activities"

# The block type an LMS integration renders a PXC activity under, so it is not configurable.
PXC_BLOCK_CATEGORY = "pxc"

# Any origin is allowed: the embed page's origin is opaque, and learner routes use launch tokens.
PXC_CORS_HEADERS = {"Access-Control-Allow-Origin": "*"}

# Client scripts are revalidated before reuse, so a cached copy never runs on an embed page newer than it.
PXC_CLIENT_SCRIPT_HEADERS = {**PXC_CORS_HEADERS, "Cache-Control": "no-cache"}

# Gives the embed page and its assets an opaque origin, so activities cannot read Sparkth storage.
PXC_SANDBOX_HEADERS = {"Content-Security-Policy": "sandbox allow-scripts allow-forms"}

# Socket close codes for a refusal: 4000 plus the matching HTTP status.
PXC_CLOSE_INVALID_TOKEN = 4401
PXC_CLOSE_NOT_PERMITTED = 4403
PXC_CLOSE_ACTIVITY_NOT_FOUND = 4404

# The close code a refused socket gets, by the refusal.
PXC_SOCKET_REFUSAL_CODES: dict[type[Exception], int] = {
    PxcInvalidLaunchToken: PXC_CLOSE_INVALID_TOKEN,
    PxcActivityNotPermitted: PXC_CLOSE_NOT_PERMITTED,
    PxcActivityNotFound: PXC_CLOSE_ACTIVITY_NOT_FOUND,
}

# The HTTP status of each PXC exception, for the JSON routes and the embed's refusal page alike.
# A bad launch token is 401: the token is the learner's only credential here, and the caller
# can get a fresh one by reloading the page. A missing permission is 403: the request is
# understood and refused. A duplicate activity name is 500 — it is a broken deployment, not a
# bad request. An unconfigured launch secret is 503: the author's request is fine and the
# deployment is not. A sandbox failure is 422, like a refused action: the request was fine but
# the activity could not process it, and unlike a 5xx a proxy never sends it, so the embed page
# can drop that action without dropping one a redeploy refused.
PXC_EXCEPTION_STATUSES: dict[type[Exception], HTTPStatus] = {
    PxcActivityNotFound: HTTPStatus.NOT_FOUND,
    PxcActivityNotPermitted: HTTPStatus.FORBIDDEN,
    PxcAssetNotFound: HTTPStatus.NOT_FOUND,
    PxcInvalidLaunchToken: HTTPStatus.UNAUTHORIZED,
    PxcActionRejected: HTTPStatus.UNPROCESSABLE_CONTENT,
    PxcLaunchNotConfigured: HTTPStatus.SERVICE_UNAVAILABLE,
    PxcSandboxFailure: HTTPStatus.UNPROCESSABLE_CONTENT,
    PxcDuplicateActivityName: HTTPStatus.INTERNAL_SERVER_ERROR,
}

# The PXC exceptions only author routes raise, so their errors need no CORS headers.
PXC_AUTHOR_ONLY_EXCEPTIONS = (PxcLaunchNotConfigured, PxcDuplicateActivityName)

# The message of the page the embed answers a refusal with, by the refusal.
PXC_EMBED_REFUSALS: dict[type[Exception], LazyString] = {
    PxcInvalidLaunchToken: lazy_gettext(
        "This activity link is no longer valid. "
        "Reload the page to try again, and tell your instructor if it keeps happening."
    ),
    PxcActivityNotPermitted: lazy_gettext("You do not have permission to do this."),
    PxcActivityNotFound: lazy_gettext("This activity is no longer available."),
}

# The embed page's look: a small spinning ring while the activity loads.
PXC_EMBED_PAGE_STYLE = (
    "body{margin:0}"
    "[data-pxc-loading]{width:2rem;height:2rem;margin:2rem auto;border:3px solid #e5e7eb;"
    "border-top-color:#6b7280;border-radius:50%;animation:pxc-spin 0.8s linear infinite}"
    "@keyframes pxc-spin{to{transform:rotate(360deg)}}"
)

# The refusal page's look, matching the notices the embed script shows.
PXC_REFUSAL_PAGE_STYLE = (
    "body{margin:0;font-family:sans-serif}"
    "p{margin:0;padding:0.75em 1em;background:#fdecea;color:#611a15;border-bottom:1px solid #f5c6cb}"
)

# The refusal text for a permission the caller lacks; the placeholder is the permission's name.
PXC_NOT_PERMITTED_MESSAGE = "You are not allowed to do this; it needs the {} permission."

# The error a socket frame carries for an action the sandbox failed or the manifest refused.
PXC_ACTION_FAILED = "action_failed"
PXC_ACTION_REJECTED = "action_rejected"

# Preflight response for the cross-origin action POST, cached by the browser for a day.
PXC_PREFLIGHT_HEADERS = {
    **PXC_CORS_HEADERS,
    "Access-Control-Allow-Methods": "POST",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
}

# The course and activity instance every author preview launches into. Fixed, so an author's Student
# and Author views share one activity instance and what one saves shows in the other.
PXC_PREVIEW_COURSE_ID = "sparkth-preview"
PXC_PREVIEW_ACTIVITY_INSTANCE = "preview"

# Prefixed onto a Sparkth user id in a preview token, so it never equals an LMS learner id.
PXC_PREVIEW_USER_PREFIX = "sparkth-"

# The built-in account that stands for the connected LMS, and holds the launch permissions it may use.
PXC_LMS_USERNAME = "pxc_lms"

# How long a launch check's answer is reused before the permissions are read again.
PXC_LAUNCH_ANSWER_TTL_SECONDS = 60

# The start of every shared-cache key that holds a launch check's answer.
PXC_LAUNCH_ANSWER_CACHE_PREFIX = "pxc_launch_answer"

# The largest Sparkth user id a preview token can name: the id column is a signed 32-bit integer.
PXC_MAX_USER_ID = 2**31 - 1

# Ends a recorded failure's value or error that was cut at the build error limit.
PXC_TRUNCATED_MARKER = "…(truncated)"

# The course, activity instance and learner a throwaway run of an activity acts as.
PXC_SCRATCH_CONTEXT_ID = "smoke"

# The permissions a throwaway run reads getState under, and runs each learner action as.
PXC_SCRATCH_PERMISSIONS = (Permission.play, Permission.edit)

# The start of the stdout line a throwaway run writes to name the step it is about to run. A build
# timeout quotes only such a line, never other output.
PXC_STEP_PREFIX = "pxc-step: "

# The action the contract names for saving an activity's configuration.
PXC_CONFIG_SAVE_ACTION = "config.save"

# The simplest value of each scalar schema type, which the smoke test sends an action.
PXC_SAMPLE_VALUES: dict[str, int | str | bool] = {"integer": 0, "number": 0, "string": "", "boolean": False}

# The most characters of an action's value a smoke failure line shows, so a large value cannot crowd out its error.
PXC_SMOKE_VALUE_LIMIT = 200

# Ends a smoke failure report cut at the build error limit, so the agent knows there are more failures.
PXC_SMOKE_CUT_NOTICE = "\n... more failures were cut. Fix these and build again to see the rest."

# The WIT world every sandbox compiles against. It imports only pxc:sandbox/state, so a sandbox
# can call nothing else on the host.
PXC_SANDBOX_WIT = Path(__file__).parent / "builder" / "toolchain" / "pxc.wit"

# The exit status of the toolchain's compile.mjs when its packages are not installed.
PXC_COMPILE_TOOLCHAIN_MISSING = 2

# The error text of a sandbox failure that left no message of its own.
PXC_SANDBOX_SILENT_FAILURE = "The sandbox stopped without an error message."

# The runtime's own line in a sandbox's stderr when a call aborts; it says nothing about the cause.
PXC_SANDBOX_ABORT_NOTICE = "Redirecting call to abort()"

# The most of what sandbox.js printed that an error text keeps, in characters: the end, where a
# throw's message is. Not a setting: the build's child process never sees the deployment's settings.
PXC_SANDBOX_OUTPUT_LIMIT = 2000

# The MCP category every pxc tool registers under.
PXC_TOOL_CATEGORY = "pxc"

# The heading its section is rendered under in Compose's system prompt.
PXC_ACTIVITY_BUILDER_TITLE = "Interactive PXC activities"

# What Compose's planner reads to decide a message is the activity builder's.
PXC_ACTIVITY_BUILDER_DESCRIPTION = read_asset(__file__, "pxc_activity_building_description.txt")

# The activity builder's section of Compose's system prompt, with the tag of its block of choices filled in.
PXC_ACTIVITY_BUILDER_PROMPT = read_asset(__file__, "pxc_activity_builder_prompt.txt").format(
    single_options_tag=OptionsFence.SINGLE
)

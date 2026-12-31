"""Constants for the audit subsystem.

Internal to :mod:`sparkth.core.audit`; nothing here is re-exported through the
:mod:`sparkth.lib.audit` public surface.
"""

from sparkth.core.audit.types import AnonymousActor

REDACTED = "[REDACTED]"

# Containers nested deeper than this are replaced with REDACTED wholesale.
# Payloads are attacker-influenceable (LLM/plugin-generated tool args), and an
# unbounded recursive walk would hit the interpreter recursion limit around
# depth ~500, far below what json.loads accepts. Real payloads are a few
# levels deep; replacing (rather than raising) guarantees nothing unscanned
# is ever persisted while keeping the audited action alive.
MAX_DEPTH = 64

# Keys whose value is replaced wholesale, matched case-insensitively at any depth.
# "auth" covers the credential sub-objects plugins nest into tool args.
SECRET_KEYS = frozenset(
    {
        "auth",
        "authorization",
        "password",
        "passwd",
        "secret",
        "client_secret",
        "token",
        "api_token",
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "private_key",
    }
)

# Upper bound on the persisted error_detail string. Exception messages can
# embed arbitrarily large echoed inputs (a Pydantic error over a megabyte
# payload); the audit row needs the failure's shape, not the full payload.
MAX_ERROR_DETAIL_LENGTH = 1000

# Pydantic error types whose message repeats a value the caller sent: a tag that matched no variant, and the
# message of a validator that raised. A validation summary names where they happened and leaves their message out.
VALUE_BEARING_ERROR_TYPES = frozenset({"union_tag_invalid", "value_error", "assertion_error"})

# Upper bound on in-flight tool runs tracked by the LangChain callback
# handler. A run cancelled between callbacks (client disconnect, agent
# timeout) never gets a terminal callback, so without a bound orphaned
# entries would accumulate for the process lifetime. The bound sits far above
# any real tool-run concurrency, so an evicted entry is almost certainly an
# orphan; if a live run is ever evicted, its outcome event is simply never
# written, which is the same abnormal-termination signal a crash leaves.
MAX_TRACKED_TOOL_RUNS = 1024

# Default actor recorded when neither the event nor the context names one.
ANONYMOUS_ACTOR = AnonymousActor()

# Target type carried by the tool.invoked / tool.completed / tool.failed pair.
# Both events of one execution share a generated target id, so an invocation
# whose process crashed mid-execution is detectable as an invoked event with
# no matching outcome event.
TOOL_INVOCATION_TARGET_TYPE = "tool_invocation"

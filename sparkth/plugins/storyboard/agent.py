"""The storyboard agent: builds a course in the author's LMS from the storyboards attached to a chat."""

from collections.abc import Sequence

from sparkth.lib.assets import read_asset
from sparkth.lib.i18n import gettext_noop
from sparkth.plugins.compose.lib.hooks import Agent, AgentStructuredReply
from sparkth.plugins.storyboard.lib.schemas import FailedNode, StoryboardResult
from sparkth.plugins.storyboard.tools import STORYBOARD_TOOLS

# The most characters the description of a result may have, so the planner reads it whole.
RESULT_TEXT_LIMIT = 600

# The characters a key list keeps free for each list after it, so the later lists show at least their first key.
LIST_RESERVE = 20

# The most characters of a problem sentence that a result's text keeps.
PROBLEM_TEXT_LIMIT = 400

# The prompt files, in the order the agent's prompt joins them.
PROMPT_FILES = ("prompt.md", "activities.md", "reference.md")


def _join_within(items: Sequence[str], limit: int) -> str:
    """Join items with commas, leaving out the last ones, and saying how many, when they would not fit.

    Args:
        items: The items to join.
        limit: The most characters the joined text may have.

    Returns:
        The items, or the first ones that fit followed by how many more there are.
    """
    full = ", ".join(items)
    if len(full) <= limit:
        return full
    shown: list[str] = []
    for item in items:
        remaining = len(items) - len(shown) - 1
        if len(", ".join([*shown, item])) + len(f" and {remaining} more") > limit:
            break
        shown.append(item)
    hidden = len(items) - len(shown)
    return f"{', '.join(shown)} and {hidden} more" if shown else f"{hidden} items"


def _get_list_texts(lists: Sequence[Sequence[str]], budget: int) -> list[str]:
    """Join each list of keys within a shared budget, each list getting what the earlier ones left unused.

    - A list that does not fit shows its first keys and how many more there are.
    - Each later list keeps a small reserve, so an earlier list cannot crowd it out.

    Args:
        lists: The key lists, in order.
        budget: The most characters all the joined lists may have together.

    Returns:
        The joined text of each list.
    """
    texts: list[str] = []
    for position, items in enumerate(lists):
        reserve = LIST_RESERVE * (len(lists) - position - 1)
        texts.append(_join_within(items, max(budget - reserve, 0)))
        budget -= len(texts[-1])
    return texts


def _join_with_reasons(nodes: Sequence[FailedNode], budget: int) -> str:
    """Join failed nodes, each followed by its reason while the reasons fit in the space left.

    Args:
        nodes: The failed nodes.
        budget: How many characters the reasons may add to the keys.

    Returns:
        The keys, with the reasons that fit; a reason that does not fit is left out.
    """
    parts: list[str] = []
    for node in nodes:
        part = node.key
        if node.reason and len(node.reason) + 2 <= budget:
            part = f"{node.key}: {node.reason}"
            budget -= len(node.reason) + 2
        parts.append(part)
    return ", ".join(parts)


def _get_course_text(result: StoryboardResult) -> str:
    """Get the text that tells a course was built, with what was not built, differs or is not verified.

    - Keys come before reasons, and a key is shown whenever it fits.

    Args:
        result: The result of a built course.

    Returns:
        The text, within the limit for a result.
    """
    head = (
        f"Created {result.course_key} as an unpublished, staff-only draft: {result.sections} sections, "
        f"{result.subsections} subsections, {result.units} units, {result.components} components. "
        f"Studio: {result.studio_url}."
    )
    flags = ""
    if result.review_later_count:
        flags = f" {result.review_later_count} items to review later are listed in the course card."
    tail = " The author publishes it in Studio."
    keys = [
        (" Not created: ", [node.key for node in result.not_created]),
        (" Changed by Studio: ", result.differs),
        (" Not verified: ", result.not_verified),
    ]
    keys = [(label, items) for label, items in keys if items]
    budget = RESULT_TEXT_LIMIT - len(head) - len(flags) - len(tail) - sum(len(label) + 1 for label, _ in keys)
    texts = _get_list_texts([items for _, items in keys], budget)
    if result.not_created and texts[0] == ", ".join(node.key for node in result.not_created):
        texts[0] = _join_with_reasons(result.not_created, budget - sum(len(text) for text in texts))
    lists = "".join(f"{label}{text}." for (label, _), text in zip(keys, texts, strict=True))
    return f"{head}{lists}{flags}{tail}"


def _get_questions_text(questions: Sequence[str]) -> str:
    """Get the text that asks the planner to put the questions of the critical flags to the author.

    Args:
        questions: The question of each critical flag.

    Returns:
        The text, with as many numbered questions as fit within the limit for a result and how many more there are.
    """
    head = (
        "The course waits for the author's answers. Ask the author these questions in one message, then hand the "
        "reply back to this agent. The course card lists them too: "
    )
    numbered = [f"{number}. {question}" for number, question in enumerate(questions, start=1)]
    return head + _join_within(numbered, RESULT_TEXT_LIMIT - len(head))


def get_storyboard_result_text(result: StoryboardResult) -> str:
    """Get the short text of a result that the planner reads, which says what to tell the author.

    - The first case that applies decides the text.

    Args:
        result: The agent's structured reply.

    Returns:
        The text, within the limit for a result.
    """
    supported = ", ".join(result.supported_lms)
    if result.needs_attached_storyboards:
        return (
            "No course was created: no storyboard is attached. Ask the author to attach the storyboard links with "
            "Create from storyboard in the attach menu; links pasted in the message are not read."
        )
    if result.update_requested:
        return (
            "No course was changed: updating a course from a storyboard is not available yet and comes in a "
            "later phase. Tell the author."
        )
    if result.requested_lms:
        return (
            f"No course was created: storyboards can't be built in {result.requested_lms} yet. "
            f"They can be built in: {supported or 'no LMS the author can use'}. "
            "Ask the author whether to build it in one of those."
        )
    if result.supported_lms:
        return f"No course yet: ask the author which LMS to build the course in: {supported}."
    if result.missing_course_identity:
        names = {"org": "organisation", "number": "course number", "run": "run"}
        missing = ", ".join(names[part] for part in result.missing_course_identity)
        return f"No course yet: ask the author for the course's {missing}, then hand the request back to this agent."
    if result.critical_questions:
        return _get_questions_text(result.critical_questions)
    if result.problem and result.course_key:
        url = f" Studio: {result.studio_url}." if result.studio_url else ""
        return f"{result.course_key} exists in Studio but was not built: {result.problem[:PROBLEM_TEXT_LIMIT]}{url}"
    if result.problem:
        return f"No course was created: {result.problem[:PROBLEM_TEXT_LIMIT]}"
    if result.course_key:
        return _get_course_text(result)
    return "No course was created."


STORYBOARD_AGENT = Agent(
    "storyboard",
    title="Storyboards",
    description=(
        "Builds a course in the author's LMS from the attached documents listed as storyboards (source "
        "storyboard), copying their text exactly. Give it every request to create a course from storyboards, "
        "including a request that pastes a Google Docs link in the message, with or without attached "
        "storyboards: it asks the author to attach the link with Create from storyboard. Give it every request "
        "to update a course from a storyboard too: it tells the author that updates come in a later phase. "
        "Never use it for documents not listed as storyboards, or to write or change course content itself."
    ),
    prompt="\n\n".join(read_asset(__file__, name) for name in PROMPT_FILES),
    status=gettext_noop("Working on your storyboards…"),
    tools=STORYBOARD_TOOLS,
    structured_reply=AgentStructuredReply(StoryboardResult, describe=get_storyboard_result_text),
)

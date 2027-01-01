import re
from typing import cast

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

import sparkth.plugins.storyboard.agent as storyboard_agent
from sparkth.core.models.plugin import UserPluginPreference
from sparkth.lib.assets import read_asset
from sparkth.lib.auth import bind_current_user_id
from sparkth.lib.plugins import PluginAccess, get_caller_plugin_access
from sparkth.lib.testing import create_plugin, make_user
from sparkth.plugins.compose.lib.hooks import enabled_agents
from sparkth.plugins.storyboard.agent import RESULT_TEXT_LIMIT, STORYBOARD_AGENT, get_storyboard_result_text
from sparkth.plugins.storyboard.constants import STORYBOARD_PLUGIN_NAME
from sparkth.plugins.storyboard.lib.schemas import FailedNode, StoryboardResult
from sparkth.plugins.storyboard.plugin import StoryboardPlugin

pytestmark = pytest.mark.usefixtures("default_user_roles")

COURSE_KEY = "course-v1:Org+N1+2027"


def create_created_result(**fields: object) -> StoryboardResult:
    """Create the result of a course of 2 sections, 4 subsections, 9 units and 20 components."""
    values: dict[str, object] = {
        "course_key": COURSE_KEY,
        "studio_url": f"https://studio.example/course/{COURSE_KEY}",
        "sections": 2,
        "subsections": 4,
        "units": 9,
        "components": 20,
    }
    return StoryboardResult.model_validate(values | fields)


def test_the_plugin_contributes_the_storyboard_agent_once() -> None:
    plugin = StoryboardPlugin()

    assert enabled_agents(PluginAccess(frozenset(), None)).count(STORYBOARD_AGENT) == 1
    assert plugin.name == STORYBOARD_PLUGIN_NAME


async def test_the_agent_is_not_offered_when_the_author_switched_its_plugin_off(session: AsyncSession) -> None:
    plugin = StoryboardPlugin()
    row = await create_plugin(session, STORYBOARD_PLUGIN_NAME)
    user = await make_user(session, "author")
    assert user.id == 1  # the roles fixture grants user 1
    bind_current_user_id(user.id)
    assert STORYBOARD_AGENT in enabled_agents(await get_caller_plugin_access(session))  # positive control

    session.add(UserPluginPreference(user_id=user.id, plugin_id=cast(int, row.id), enabled=False))
    await session.commit()

    assert STORYBOARD_AGENT not in enabled_agents(await get_caller_plugin_access(session))
    assert plugin.name == STORYBOARD_PLUGIN_NAME


def test_the_planner_is_told_the_agent_reads_documents_listed_as_storyboards() -> None:
    assert "documents listed as storyboards" in STORYBOARD_AGENT.description


def test_the_description_claims_a_pasted_link_even_next_to_attached_storyboards() -> None:
    assert "with or without attached storyboards" in STORYBOARD_AGENT.description


def test_a_created_course_is_described_in_a_few_words() -> None:
    text = get_storyboard_result_text(create_created_result())

    assert text.startswith(f"Created {COURSE_KEY} as an unpublished, staff-only draft: 2 sections, 4 subsections")
    assert "9 units, 20 components. Studio: https://studio.example/course/" in text
    assert text.endswith(" The author publishes it in Studio.")
    assert "Not created" not in text


def test_what_was_not_created_changed_or_unverified_is_named() -> None:
    text = get_storyboard_result_text(
        create_created_result(
            not_created=[FailedNode(key="problem-3", reason="The problem problem-3 was not built: no answer.")],
            differs=["unit-2"],
            not_verified=["problem-1", "problem-2"],
            review_later_count=1,
        )
    )

    assert " Not created: problem-3: The problem problem-3 was not built: no answer." in text
    assert " Changed by Studio: unit-2." in text
    assert " Not verified: problem-1, problem-2." in text
    assert " 1 items to review later are listed in the course card." in text


def test_the_description_of_a_result_fits_the_planners_tail() -> None:
    keys = [f"problem-{number}" for number in range(200)]
    failed = [FailedNode(key=key, reason="No answer.") for key in keys]

    text = get_storyboard_result_text(create_created_result(not_created=failed, differs=keys, not_verified=keys))

    assert len(text) <= RESULT_TEXT_LIMIT
    assert "problem-0" in text
    assert " more." in text
    assert text.endswith(" The author publishes it in Studio.")


def test_a_failed_block_is_named_with_its_reason_beside_the_other_lists() -> None:
    reason = "The problem problem-3 was not built: " + "x" * 110
    text = get_storyboard_result_text(
        create_created_result(
            not_created=[FailedNode(key="problem-3", reason=reason)], differs=["unit-2"], not_verified=["problem-1"]
        )
    )

    assert f" Not created: problem-3: {reason}." in text
    assert " Changed by Studio: unit-2. Not verified: problem-1." in text
    assert " items" not in text


def test_a_failed_block_is_named_even_when_its_reason_does_not_fit() -> None:
    long_reason = "y" * 590
    text = get_storyboard_result_text(
        create_created_result(not_created=[FailedNode(key="problem-3", reason=long_reason)], differs=["unit-2"])
    )

    assert " Not created: problem-3." in text
    assert long_reason not in text
    assert len(text) <= RESULT_TEXT_LIMIT


def test_a_long_list_never_hides_every_key_while_one_fits() -> None:
    keys = [f"a-rather-long-block-key-number-{number}" for number in range(200)]

    text = get_storyboard_result_text(create_created_result(not_created=[FailedNode(key=key) for key in keys]))

    assert "a-rather-long-block-key-number-0" in text
    assert " items" not in text


def test_what_one_list_leaves_unused_goes_to_the_next() -> None:
    keys = [f"problem-{number}" for number in range(200)]

    text = get_storyboard_result_text(create_created_result(differs=["unit-2"], not_verified=keys))

    assert " Changed by Studio: unit-2. Not verified: problem-0, problem-1, problem-2" in text
    assert len(text) > RESULT_TEXT_LIMIT - 120


def test_a_missing_course_identity_asks_the_planner_to_ask_the_author() -> None:
    text = get_storyboard_result_text(StoryboardResult(missing_course_identity=["org", "run"]))

    assert "ask the author for the course's organisation, run" in text
    assert "hand the request back to this agent" in text


def test_critical_questions_ask_the_planner_to_ask_the_author_and_name_the_card() -> None:
    text = get_storyboard_result_text(
        StoryboardResult(critical_questions=["Which grading policy applies?", "Is week 3 optional?"])
    )

    assert text == (
        "The course waits for the author's answers. Ask the author these questions in one message, then hand the "
        "reply back to this agent. The course card lists them too: 1. Which grading policy applies?, "
        "2. Is week 3 optional?"
    )


def test_questions_that_do_not_fit_say_how_many_more_are_in_the_card() -> None:
    questions = [f"Which of the {number} options is right, and why does the course wait?" for number in range(40)]

    text = get_storyboard_result_text(StoryboardResult(critical_questions=questions))

    assert len(text) <= RESULT_TEXT_LIMIT
    assert "The course card lists them too: 1. Which of the 0 options is right" in text
    assert re.search(r" and \d+ more$", text)
    assert "40. " not in text


def test_a_built_course_points_to_the_card_for_the_items_to_review() -> None:
    text = get_storyboard_result_text(create_created_result(review_later_count=3))

    assert " 3 items to review later are listed in the course card. The author publishes it in Studio." in text
    assert "review later" not in get_storyboard_result_text(create_created_result())  # positive control


def test_an_lms_without_a_writer_is_refused_naming_the_supported_lms() -> None:
    text = get_storyboard_result_text(StoryboardResult(requested_lms="Moodle", supported_lms=["Open edX"]))

    assert "can't be built in Moodle yet. They can be built in: Open edX." in text


def test_an_lms_without_a_writer_and_none_usable_says_so() -> None:
    text = get_storyboard_result_text(StoryboardResult(requested_lms="Moodle"))

    assert "They can be built in: no LMS the author can use." in text


def test_several_usable_lms_make_the_planner_ask_which_one() -> None:
    assert "which LMS" in get_storyboard_result_text(StoryboardResult(supported_lms=["Open edX", "Canvas"]))


def test_no_attached_storyboard_asks_for_the_links_through_create_from_storyboard() -> None:
    assert "Create from storyboard" in get_storyboard_result_text(StoryboardResult(needs_attached_storyboards=True))


def test_an_update_request_is_told_to_wait_for_a_later_phase() -> None:
    assert "comes in a later phase" in get_storyboard_result_text(StoryboardResult(update_requested=True))


def test_a_problem_the_agent_reports_reaches_the_planner() -> None:
    text = get_storyboard_result_text(StoryboardResult(problem="Google Docs is not connected."))

    assert text == "No course was created: Google Docs is not connected."


def test_an_empty_result_says_no_course_was_created() -> None:
    assert get_storyboard_result_text(StoryboardResult()) == "No course was created."


def test_the_prompt_never_switches_lms_on_its_own() -> None:
    assert "never switch LMS on your own" in STORYBOARD_AGENT.prompt


def test_the_prompt_says_links_in_the_message_are_not_read() -> None:
    assert "links pasted in the chat message are never attached or read" in STORYBOARD_AGENT.prompt


def test_the_prompt_asks_for_the_course_identity_before_reading_anything() -> None:
    steps = STORYBOARD_AGENT.prompt.split("### Steps")[1].split("### Output")[0]
    first_step, second_step = steps.split("\n2. ")[0], steps.split("\n2. ")[1]

    assert "missing_course_identity" in first_step
    assert "Read and write nothing first" in first_step
    assert "storyboard_read_documents" in second_step


def test_the_author_reads_what_each_phase_of_the_work_is() -> None:
    tools = {tool.name: tool for tool in STORYBOARD_AGENT.tools}
    reading = tools["storyboard_read_documents"]

    assert STORYBOARD_AGENT.status == "Working on your storyboards…"
    assert reading.status_after is not None
    assert reading.status_after.startswith("Planning the course from your storyboards…")
    assert "can take several minutes" in reading.status_after
    assert [(tool.name, tool.status, tool.status_after_failure) for tool in STORYBOARD_AGENT.tools] == [
        ("storyboard_read_documents", "Reading your storyboards…", None),
        ("storyboard_plan_course", "Checking the plan against your storyboards…", "Fixing the plan…"),
        ("storyboard_create_course", "Creating the course in your LMS…", None),
        (
            "storyboard_write_course_settings",
            "Checking and writing the course settings…",
            "Fixing the course settings…",
        ),
        ("storyboard_read_module", "Reading the next part of your storyboards…", None),
        (
            "storyboard_write_module",
            "Checking and writing module {module_number} of {module_count}…",
            "Fixing module {module_number} of {module_count}…",
        ),
    ]
    assert [tool.status_after for tool in STORYBOARD_AGENT.tools[1:]] == [
        "Preparing the preview…",
        "Planning the course settings…",
        "Planning the first module…",
        "Planning the next module…",
        "Module {module_number} of {module_count} is checked. Working on what comes next…",
    ]


def test_only_the_create_tool_needs_approval() -> None:
    assert [tool.name for tool in STORYBOARD_AGENT.tools] == [
        "storyboard_read_documents",
        "storyboard_plan_course",
        "storyboard_create_course",
        "storyboard_write_course_settings",
        "storyboard_read_module",
        "storyboard_write_module",
    ]
    assert [tool.name for tool in STORYBOARD_AGENT.tools if tool.approval_required] == ["storyboard_create_course"]


@pytest.mark.parametrize(
    ("winner", "loser"),
    [
        ({"needs_attached_storyboards": True}, {"update_requested": True, "requested_lms": "Moodle"}),
        ({"update_requested": True}, {"requested_lms": "Moodle", "supported_lms": ["Open edX"]}),
        ({"requested_lms": "Moodle", "supported_lms": ["Open edX"]}, {"missing_course_identity": ["org"]}),
        ({"supported_lms": ["Open edX"]}, {"missing_course_identity": ["org"], "problem": "Broken."}),
        ({"missing_course_identity": ["org"]}, {"problem": "Broken."}),
    ],
)
def test_the_first_case_that_applies_decides_the_text(winner: dict[str, object], loser: dict[str, object]) -> None:
    both = get_storyboard_result_text(StoryboardResult.model_validate(winner | loser))

    assert both == get_storyboard_result_text(StoryboardResult.model_validate(winner))
    assert both != get_storyboard_result_text(StoryboardResult.model_validate(loser))


def test_a_course_that_exists_is_never_described_as_not_created() -> None:
    text = get_storyboard_result_text(
        create_created_result(problem="The course is visible to learners, so nothing was written to it.")
    )

    assert text.startswith(f"{COURSE_KEY} exists in Studio but was not built: The course is visible")
    assert "No course was created" not in text
    assert f"Studio: https://studio.example/course/{COURSE_KEY}." in text


def test_the_prompt_never_leaves_out_a_unit() -> None:
    prompt = " ".join(STORYBOARD_AGENT.prompt.split())  # The prompt wraps its lines, so a sentence may span two.

    assert "Never leave a section, subsection or unit out of the course." in prompt
    assert "Flag only what the author must act on." in prompt


def test_the_prompt_holds_the_prompt_activities_reference_and_steps_files_in_order() -> None:
    names = ("prompt.md", "activities.md", "reference.md", "steps.md")
    files = [read_asset(storyboard_agent.__file__, name) for name in names]
    prompt = STORYBOARD_AGENT.prompt

    assert prompt == "\n\n".join(files)
    assert prompt.index("### Steps") > prompt.index("### How to build each kind of activity")


def test_the_prompt_ends_with_its_reference_section() -> None:
    """The system prompt skill puts the reference last, after the rules, the cases, the steps and the output."""
    headings = [line for line in STORYBOARD_AGENT.prompt.splitlines() if line.startswith("### ")]

    assert headings == [
        "### Role",
        "### Rules",
        "### How to build each kind of activity",
        "### Requests you cannot complete",
        "### Steps",
        "### Output",
        "### Storyboard terms",
    ]


def _get_prompt() -> str:
    return " ".join(STORYBOARD_AGENT.prompt.split())  # The prompt wraps its lines, so a sentence may span two.


def test_the_prompt_asks_for_a_flag_on_an_instruction_it_cannot_follow() -> None:
    assert (
        "Flag an instruction you cannot follow, or whose meaning is unclear, with its element in `references`. "
        "List it in the outline's instructions as well."
    ) in _get_prompt()


def test_the_prompt_asks_for_the_course_identity_only_when_neither_the_conversation_nor_the_request_gives_it() -> None:
    """The agent reads the whole conversation, so an identity given in an earlier message is not asked for again."""
    assert (
        "When neither the conversation nor the request gives the course's organisation, course number and run, "
        "end at once with `missing_course_identity`"
    ) in _get_prompt()


def test_the_prompt_asks_for_a_screen_or_slide_title_on_a_text_component() -> None:
    assert (
        "Give a text component the title its screen or slide has in the storyboard, citing that element, "
        "when the title is not placed as content."
    ) in _get_prompt()


def test_the_prompt_allows_a_placeholder_title_when_the_check_says_a_title_cannot_be_stored() -> None:
    assert (
        "Use a placeholder title only when the storyboard gives none, or when the check says a title cannot be "
        "stored, and flag it."
    ) in _get_prompt()


def test_the_prompt_never_asks_for_a_flag_the_check_raises_itself() -> None:
    prompt = _get_prompt()

    assert (
        "Build a problem whose answer the storyboard does not give with no answer marked. Sparkth flags it." in prompt
    )
    assert (
        "Sparkth flags a problem whose kind the writer cannot build and leaves that component out. Its unit stays."
    ) in prompt
    assert "Flag a problem whose kind the writer cannot build" not in prompt
    assert "with no answer marked, and flag it" not in prompt


def test_the_prompt_builds_no_answer_when_the_formatting_does_not_single_one_out() -> None:
    """FC6: the check refuses a guess, and Sparkth flags the unanswered problem, so the prompt asks for no flag."""
    prompt = _get_prompt()

    assert (
        "or the formatting is not consistent, build the problem with no choice marked correct. Build a single select "
        "problem when the question says to choose one. Sparkth flags it. Never guess."
    ) in prompt
    assert "no choice marked correct and flag it" not in prompt


def test_the_prompt_lets_the_question_decide_single_or_multiple_select_and_the_marks_the_answers() -> None:
    """FC5, R31: a stem that says how many to pick decides the kind, even with one choice singled out."""
    prompt = _get_prompt()

    assert (
        'When the question says how many choices to pick, it decides the kind. "Select all that apply" or "choose all '
        'correct" gives a multiple select problem, even when one choice is singled out.'
    ) in prompt
    assert "The singled-out choices are the correct ones." in prompt
    assert "When exactly one choice is singled out, build a single select problem" not in prompt


def test_the_prompt_places_a_ticked_choice_whole_and_says_sparkth_removes_the_tick() -> None:
    """R30: the tick stays in the placed text, and Sparkth takes it out of the built choice and flags it."""
    assert (
        "Place a ticked choice whole, with its tick, and cite the choice's own element. "
        "Sparkth removes the tick from the choice and flags it."
    ) in _get_prompt()


def test_the_prompt_builds_an_open_response_assignment_as_an_open_response_problem() -> None:
    """FC5: an assignment assessed with a rubric is an open_response problem, with its parts cited."""
    assert (
        "Build an open-response assignment, where learners write or upload a response that is assessed with a rubric, "
        "as an `open_response` problem when the writer lists that kind. Its stem is the prompt. Cite the rubric, the "
        "response types, the file types, the assessment steps and the dates. When the storyboard gives no rubric or "
        "no assessment step, place its text as a text component and flag it as review later."
    ) in _get_prompt()


def test_the_prompt_places_a_discussions_prompt_as_text_and_cites_the_request_in_the_units_discussion() -> None:
    """FC7, FC9: a discussion is set only from the element that asks for it, and its prompt is kept as text."""
    assert (
        "Place the prompt of a discussion the storyboard asks for in a unit as text, and cite the element that asks "
        "for the discussion in the unit's `discussion`. List a line that only asks for the discussion as an "
        "instruction."
    ) in _get_prompt()


def test_the_prompt_asks_for_a_short_rubric_label_and_a_flag_when_the_storyboard_has_none() -> None:
    """FC1, R32: the agent can do what the check asks for a rubric label that is too long."""
    prompt = _get_prompt()

    assert (
        "Use a short label the storyboard writes for a criterion or an option, such as a heading or a name, because "
        "ORA accepts only short labels. Place the long text as the criterion's prompt or the option's explanation."
    ) in prompt
    assert (
        "When the storyboard has no short form for a label, flag the open response as missing with its key in "
        "`kept_node_key` and the label's element in `references`. Sparkth cuts the label and keeps the full text."
    ) in prompt


def test_the_prompt_flags_an_open_response_setting_the_outline_cannot_hold_and_a_staff_deadline() -> None:
    """F4, FC7: what the outline leaves out is flagged with its element, and a staff deadline is never set."""
    prompt = _get_prompt()

    assert (
        "Flag a line that asks for an open response setting the outline cannot hold, such as learner training or "
        "peer grading options, as review later with its element in `references`."
    ) in prompt
    assert (
        "Flag a deadline the storyboard gives for staff grading as review later with its element in `references`. "
        "Never set it, because a staff step has no dates."
    ) in prompt


def test_the_prompt_says_how_the_listing_marks_bold() -> None:
    assert "The listing marks bold as `**…**`" in _get_prompt()


def test_the_prompt_never_flags_numbering_the_course_does_not_keep() -> None:
    assert "Never flag a heading or list number that the course does not keep." in _get_prompt()


def test_the_prompt_asks_for_the_date_alone_when_the_storyboard_writes_no_time() -> None:
    assert "Give only the date when the storyboard writes a date with no time." in _get_prompt()


def test_the_prompt_gives_the_order_rule_one_home() -> None:
    prompt = _get_prompt()

    assert prompt.count("Keep the order of the storyboard.") == 1
    assert "An order the check refuses is yours to fix." in prompt
    assert "Keep the storyboard's order" not in prompt


def test_the_prompt_joins_no_clauses_with_a_semicolon() -> None:
    assert ";" not in _get_prompt()


def test_the_prompt_defines_a_review_later_flag_without_saying_the_part_is_built() -> None:
    assert (
        "Flag: something the author must see. A critical flag waits for the author's answer. "
        "A review-later flag is listed for later."
    ) in _get_prompt()


def _get_steps() -> str:
    return _get_prompt().split("### Steps")[1].split("### Output")[0]


def test_the_role_plans_creates_and_writes_module_by_module() -> None:
    assert (
        "You build a course in the author's LMS from the storyboards attached to the conversation. You plan the "
        "course, create it as a draft that learners cannot see, and write it one module at a time, placing the "
        "storyboards' text by reference."
    ) in _get_prompt()


def test_the_steps_plan_the_course_then_write_each_module_after_one_approval() -> None:
    """FC8: one call is approved, and it comes after the plan and before any module is written."""
    steps = _get_steps()
    calls = [
        "storyboard_read_documents",
        "storyboard_plan_course",
        "storyboard_create_course",
        "storyboard_write_course_settings",
        "storyboard_write_module",
    ]

    assert [steps.index(f"`{call}`") for call in calls] == sorted(steps.index(f"`{call}`") for call in calls)
    assert (
        "Call `storyboard_create_course` with the change set's id. The author approves the call first. "
        "It returns the front matter."
    ) in steps
    assert steps.count("approves") == 1
    assert (
        "Call `storyboard_plan_course` with the course plan. Fix every error it returns, and plan again until it "
        "saves a change set."
    ) in steps
    assert "When it says a course is being built from these storyboards, go to step 6." in steps
    assert "the course cannot be planned without them" in steps
    assert "storyboard_check_outline" not in _get_prompt()


def test_the_steps_keep_the_courses_identity_as_the_author_gave_it() -> None:
    """FC9: the rule of the old outline step still holds for the plan."""
    assert "Give the course's identity as the author gave it." in _get_steps()


def test_the_steps_place_only_a_modules_own_elements_and_cite_shared_parts() -> None:
    """FC2, FC6: a module never places a shared part, and cites it for its answers, feedback, hints and explanations."""
    steps = _get_steps()

    assert (
        "Place only the module's own elements. Use a shared part for answers, feedback, hints and explanations, and "
        "cite it, but never place it as content."
    ) in steps
    assert "Name the first element of each shared part, such as an answer key or a grading table" in steps
    assert (
        "Write each module in turn with `storyboard_write_module`, from the elements the last tool returned. "
        "When you go on with a course that is being built, call `storyboard_read_module` first."
    ) in steps
    assert (
        "Fix every error it returns, and write the module again. Sparkth writes a module to the course as soon as it "
        "passes."
    ) in steps


def test_the_steps_ask_for_every_element_of_a_part_and_of_the_shared_parts_to_be_read_before_writing() -> None:
    """FC6, FC9: an answer key at the end of the storyboard is read before a module's problems are written."""
    steps = _get_steps()

    assert (
        "the flags of the front matter. Read every element of the front matter before you write them. "
        "Fix every error it returns, and write them again."
    ) in steps
    assert "- Read every element of the part and of the shared parts before you write it." in steps


def test_the_prompt_puts_the_chosen_writer_in_the_plan() -> None:
    """The writer is chosen in the course plan; no outline the agent writes has a `writer`."""
    prompt = _get_prompt()

    assert "Put the chosen writer's name in the plan's `writer`." in prompt
    assert "the outline's `writer`" not in prompt


def test_the_steps_end_with_critical_questions_when_a_part_waits() -> None:
    """FC9: a critical flag is asked about, and the author's reply hands the request back without that flag."""
    assert (
        "When a tool says a part of the course waits for the author, end with `critical_questions`, which lists the "
        "question of each critical flag. The author's reply hands the request back to you. Write that part again "
        "with the author's answers, without its critical flags."
    ) in _get_steps()


def test_the_steps_end_the_missing_identity_reply_with_a_new_plan() -> None:
    assert (
        "When `storyboard_plan_course` says the outline has no course identity, end with `missing_course_identity`, "
        "which lists the parts the author has not given. The author's reply hands the request back to you, and you "
        "plan the course again with the identity."
    ) in _get_steps()


def test_the_prompt_ends_with_the_course_key_when_the_storyboards_changed_mid_build() -> None:
    """FC8: the modules written stay in the draft, and nothing is tried again."""
    assert "#### When a tool says the storyboards changed while the course was built\n" in STORYBOARD_AGENT.prompt
    assert (
        "End with `problem`, `course_key` and `studio_url`. The modules written so far stay in the draft. "
        "Do not try again."
    ) in _get_prompt()


def test_the_steps_keep_every_outline_rule_of_the_old_step_three() -> None:
    """FC5, FC6, FC2: the five rules of how to place a storyboard are still in the steps, word for word."""
    steps = _get_steps()

    assert (
        "Storyboards come in many forms, such as screens in a table, narration and on-screen text in separate "
        "columns, author notes in the margin and an answer key at the end. Place the columns that a learner sees, in "
        "the order the storyboard gives. A table cell holds its own paragraphs, so cite those elements."
    ) in steps
    assert (
        "Keep the order of the storyboard. Reuse or reorder an element only when an instruction allows it, and cite "
        "the instruction. An order the check refuses is yours to fix."
    ) in steps
    assert (
        "Configure each problem with a kind from the course writer's problem kinds. Cite the element for each "
        "correct answer, the grading value, the date and each setting. Sparkth flags a problem whose kind the writer "
        "cannot build and leaves that component out. Its unit stays."
    ) in steps
    assert (
        "Build an open-response assignment, where learners write or upload a response that is assessed with a "
        "rubric, as an `open_response` problem when the writer lists that kind. Its stem is the prompt. Cite the "
        "rubric, the response types, the file types, the assessment steps and the dates. When the storyboard gives "
        "no rubric or no assessment step, place its text as a text component and flag it as review later."
    ) in steps
    assert (
        "Place the prompt of a discussion the storyboard asks for in a unit as text, and cite the element that asks "
        "for the discussion in the unit's `discussion`. List a line that only asks for the discussion as an "
        "instruction."
    ) in steps


def test_the_output_ends_with_the_result_the_last_module_returns() -> None:
    assert (
        "After the last module, end with the result `storyboard_write_module` returns: the course's key, Studio link "
        "and counts, `review_later_count`, `not_created` with each block's name and its reason, `differs` and "
        "`not_verified`. Name every block that is not verified, so the author checks it in Studio."
    ) in _get_prompt()
    assert "End every request with the structured reply, and never write anything for the author to read." in (
        _get_prompt()
    )


def test_the_storyboard_terms_name_the_change_set_the_module_the_shared_part_and_the_course_map() -> None:
    prompt = _get_prompt()

    assert "Change set: the saved plan of the course, which gains each part as Sparkth writes it." in prompt
    assert "Module: a part of the storyboards that becomes one section of the course." in prompt
    assert (
        "Shared part: a part of the storyboards that several modules cite, such as an answer key. It is listed with "
        "every module."
    ) in prompt
    assert "Course map: the headings and tables of the storyboards, with their ids." in prompt

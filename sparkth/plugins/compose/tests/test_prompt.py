from datetime import datetime

import pytest

from sparkth.plugins.compose.constants import REFUSAL_MESSAGE
from sparkth.plugins.compose.lib.hooks import Agent
from sparkth.plugins.compose.lib.studio import StudioTurnContext
from sparkth.plugins.compose.planner import render_planner_prompt
from sparkth.plugins.compose.prompt import render_studio_course_section, render_system_prompt
from sparkth.plugins.compose.tests.conftest import STUB_AGENT


class TestRenderSystemPrompt:
    def test_todays_date_is_substituted(self) -> None:
        prompt = render_system_prompt(STUB_AGENT)

        assert "{current_datetime}" not in prompt
        assert str(datetime.now().year) in prompt

    def test_the_refusal_sentence_is_included(self) -> None:
        """Locale independence is guarded by test_refusal_language.TestRefusalInTheSystemPrompt."""
        assert REFUSAL_MESSAGE in render_system_prompt(STUB_AGENT)

    def test_only_the_given_agents_section_is_rendered(self) -> None:
        assert "## Other agent" not in render_system_prompt(STUB_AGENT)

    def test_a_section_is_inserted_without_formatting(self) -> None:
        """A section may carry JSON or code examples; its braces reach the model as written."""
        braced = Agent("braced", "Braced", "Scope.", 'Return {"id": 1} and {unknown}.', "Bracing…")

        assert 'Return {"id": 1} and {unknown}.' in render_system_prompt(braced)

    def test_no_skeleton_placeholder_is_left(self) -> None:
        prompt = render_system_prompt(STUB_AGENT)

        for placeholder in ("{refusal_message}", "{work}"):
            assert placeholder not in prompt

    def test_the_agents_section_comes_under_its_work(self) -> None:
        assert f"YOUR WORK\n\n## {STUB_AGENT.title}\n{STUB_AGENT.prompt}" in render_system_prompt(STUB_AGENT)

    def test_an_agent_is_not_told_to_choose_between_kinds_of_work(self) -> None:
        """The planner picks the agent and splits a request across agents; an agent holds only its own work."""
        prompt = render_system_prompt(STUB_AGENT)

        assert "capabilit" not in prompt.lower()


class TestWhatTheAuthorIsNeverShown:
    def test_no_agent_may_show_how_it_works_even_when_the_author_asks(self) -> None:
        prompt = render_system_prompt(STUB_AGENT)

        assert "unless the author asks" not in prompt
        assert "even when the author asks" in prompt

    def test_every_agent_is_told_how_to_speak_of_a_failure(self) -> None:
        assert "Never show or quote an error message" in render_system_prompt(STUB_AGENT)


STUDIO_CONTEXT = StudioTurnContext.model_validate(
    {
        "site_id": "edly-acme",
        "course_key": "course-v1:Acme+BIO101+2027",
        "surface": "unit",
        "block_key": "block-v1:Acme+BIO101+2027+type@vertical+block@unit1",
        "selected_block_keys": [
            "block-v1:Acme+BIO101+2027+type@html+block@a",
            "block-v1:Acme+BIO101+2027+type@problem+block@b",
        ],
    }
)


def get_studio_context(surface: str, block_key: str | None = None) -> StudioTurnContext:
    """A context of the course for a turn sent from the ``surface`` page showing ``block_key``."""
    body = {"site_id": "edly-acme", "course_key": "course-v1:Acme+BIO101+2027", "surface": surface}
    return StudioTurnContext.model_validate({**body, "block_key": block_key})


class TestTheCurrentOpenEdxCourse:
    """A turn sent from Open edX Studio tells the planner and its agents where the author is."""

    def test_the_section_names_the_course_the_page_the_block_and_the_selection(self) -> None:
        section = render_studio_course_section(STUDIO_CONTEXT)

        assert section.startswith("CURRENT OPEN EDX COURSE")
        assert "- Course: course-v1:Acme+BIO101+2027" in section
        assert "- Page: unit" in section
        assert "- Open block: block-v1:Acme+BIO101+2027+type@vertical+block@unit1" in section
        assert (
            "- Selected blocks: block-v1:Acme+BIO101+2027+type@html+block@a, "
            "block-v1:Acme+BIO101+2027+type@problem+block@b"
        ) in section

    def test_the_section_gives_the_rules_of_writing_from_studio(self) -> None:
        section = render_studio_course_section(STUDIO_CONTEXT)

        assert "Write only inside this course" in section
        assert "draft" in section
        assert "Never publish" in section
        assert "Only create components inside the open unit" in section

    def test_a_unit_page_says_what_may_change_there(self) -> None:
        section = render_studio_course_section(STUDIO_CONTEXT)

        assert (
            "change the open unit's title, the order of its components with openedx_reorder_unit_components" in section
        )
        assert "the content, title and these problem settings of the components inside it" in section
        assert "Nothing else in the course can be created or changed from this page" in section

    @pytest.mark.parametrize("surface", ["unit", "outline"])
    def test_the_section_says_what_is_never_changed(self, surface: str) -> None:
        section = render_studio_course_section(get_studio_context(surface))

        assert "Never change release dates, due dates, visibility, access or grading" in section
        assert "never delete a block" in section
        assert "Change only what the author asked for" in section
        assert "not even on a block you created" in section
        assert "takes its other settings, such as a problem's weight" in section

    def test_the_outline_page_may_write_anywhere_in_the_course(self) -> None:
        section = render_studio_course_section(get_studio_context("outline"))

        assert "sections, subsections, units and components anywhere in this course" in section
        assert "change any unit or component of this course" in section
        assert "Sections and subsections that already existed cannot be changed" in section
        assert "Only create components inside the open unit" not in section
        assert "The author pointed at" not in section

    def test_the_outline_page_may_put_the_outline_in_a_new_order_only_when_asked(self) -> None:
        section = render_studio_course_section(get_studio_context("outline"))

        assert "in a new order with openedx_reorder_outline_children" in section
        assert "takes effect for learners at once" in section
        assert "only when the author asks for a new order or a place" in section
        assert "create it, then put it in place: never create it twice" in section

    def test_a_unit_page_never_offers_the_outline_order(self) -> None:
        section = render_studio_course_section(STUDIO_CONTEXT)

        assert "openedx_reorder_outline_children" not in section

    @pytest.mark.parametrize("surface", ["unit", "outline", "settings"])
    def test_a_failed_step_is_never_reported_done_or_worked_around_with_copies(self, surface: str) -> None:
        section = render_studio_course_section(get_studio_context(surface))

        assert "When a tool call fails, the step it was for is not done: never tell the author it is done" in section
        assert "Say plainly what was not done and what is in place now" in section
        assert "Never create again a block this reply already created" in section

    def test_the_outline_page_names_the_block_the_author_pointed_at_as_the_place_to_work(self) -> None:
        subsection = "block-v1:Acme+BIO101+2027+type@sequential+block@sub1"

        section = render_studio_course_section(get_studio_context("outline", subsection))

        assert f"- Open block: {subsection}" in section
        assert "The author pointed at the open block: work there unless the message asks otherwise." in section

    def test_the_settings_page_may_write_nothing(self) -> None:
        section = render_studio_course_section(get_studio_context("settings"))

        assert "Nothing in the course can be created or changed from this page" in section
        assert "anywhere in this course" not in section

    def test_the_section_asks_for_a_display_name_on_every_block_created(self) -> None:
        section = render_studio_course_section(STUDIO_CONTEXT)

        assert "Give every block you create a short display name" in section

    def test_the_section_says_the_course_can_be_read_and_how(self) -> None:
        section = render_studio_course_section(STUDIO_CONTEXT)

        assert "What is already in this course can be read" in section
        assert "Never tell the author the course cannot be read" in section
        assert "Reading a unit returns each of its components with its content" in section
        assert "Read a component on its own only when the unit read left its content out" in section
        assert "To read a section or a subsection, read the block, which lists the blocks inside it" in section

    def test_a_page_without_a_block_or_a_selection_says_so(self) -> None:
        context = StudioTurnContext.model_validate(
            {"site_id": "edly-acme", "course_key": "course-v1:Acme+BIO101+2027", "surface": "outline"}
        )

        section = render_studio_course_section(context)

        assert "- Page: outline" in section
        assert "- Open block: none" in section
        assert "- Selected blocks: none" in section

    def test_an_agent_reads_the_section_after_its_own_work(self) -> None:
        prompt = render_system_prompt(STUB_AGENT, STUDIO_CONTEXT)

        assert prompt.index("STUB SECTION") < prompt.index("CURRENT OPEN EDX COURSE")

    def test_the_planner_reads_the_section(self) -> None:
        prompt = render_planner_prompt([STUB_AGENT], None, STUDIO_CONTEXT)

        assert render_studio_course_section(STUDIO_CONTEXT) in prompt

    def test_a_turn_sent_from_anywhere_else_names_no_course(self) -> None:
        assert "CURRENT OPEN EDX COURSE" not in render_system_prompt(STUB_AGENT)
        assert "CURRENT OPEN EDX COURSE" not in render_planner_prompt([STUB_AGENT], None)

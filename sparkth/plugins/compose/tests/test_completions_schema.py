"""Schema tests for the chat completions request and response."""

import json

import pytest
from pydantic import ValidationError

from sparkth.main import assemble_app
from sparkth.plugins.compose.schemas import ChatCompletionRequest, ChatMessage, StreamStatusEvent

TURN_PATHS = [
    pytest.param("/api/v1/compose/completions", id="first-message"),
    pytest.param("/api/v1/compose/conversations/{conversation_id}/completions", id="follow-up"),
]


@pytest.mark.parametrize("path", TURN_PATHS)
def test_completions_200_response_declares_json_and_sse_union(path: str) -> None:
    """The 200 response must advertise both the JSON and SSE bodies.

    A turn route returns ChatCompletionResponse when stream=false and an SSE
    StreamingResponse when stream=true; the generated frontend types rely on
    the schema describing both shapes.
    """
    schema = assemble_app().openapi()
    content = schema["paths"][path]["post"]["responses"]["200"]["content"]

    assert content["application/json"]["schema"]["$ref"] == "#/components/schemas/ChatCompletionResponse"
    assert "text/event-stream" in content


@pytest.mark.parametrize("path", TURN_PATHS)
def test_the_event_stream_schema_describes_every_status_event_in_full(path: str) -> None:
    """A renamed or added status changes the published schema, which says it covers status events only."""
    schema = assemble_app().openapi()
    content = schema["paths"][path]["post"]["responses"]["200"]["content"]
    stream_schema = content["text/event-stream"]["schema"]
    events = {event["title"]: event for event in stream_schema["anyOf"]}

    assert "status events" in stream_schema["description"]

    assert set(events) == {event.__name__ for event in StreamStatusEvent.__subclasses__()}
    assert "$ref" not in json.dumps(events)
    assert events["DocumentSectionProcessingEvent"]["properties"]["status"]["enum"] == [
        "scanning_section",
        "section_confirmed",
    ]


class TestTheRequestMustCarryAUserTurn:
    """A completion is a reply to something a user sent.

    Downstream code reads the last user message to know what to answer, judge for scope and
    retrieve against. A request with no user turn at all has nothing to answer, and letting it
    through means every one of those readers has to invent behaviour for a turn that does not
    exist — so it is refused at the boundary.
    """

    def test_a_request_with_no_user_message_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="user message"):
            ChatCompletionRequest(
                llm_config_id=1,
                messages=[ChatMessage(role="assistant", content="how can I help?")],
            )

    def test_a_user_message_anywhere_in_the_list_satisfies_it(self) -> None:
        """A system preamble ahead of the user's turn is normal, not malformed."""
        request = ChatCompletionRequest(
            llm_config_id=1,
            messages=[
                ChatMessage(role="system", content="be concise"),
                ChatMessage(role="user", content="Create a course on data privacy"),
            ],
        )

        assert len(request.messages) == 2

    def test_a_user_turn_with_no_text_is_still_a_user_turn(self) -> None:
        """Sending a document with no words is a real request; only the text is absent."""
        request = ChatCompletionRequest(
            llm_config_id=1,
            messages=[
                ChatMessage(
                    role="user",
                    content=[{"type": "document", "source": {"type": "base64", "data": ""}}],
                )
            ],
        )

        assert len(request.messages) == 1

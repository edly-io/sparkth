from typing import Any

from pydantic import BaseModel, Field

from sparkth.plugins.openedx.enums import Component


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str | None = None
    expires_in: int | None = None
    scope: str | None = None


class CourseArgs(BaseModel):
    org: str
    number: str
    run: str
    title: str
    pacing_type: str


class CreateCourseArgs(BaseModel):
    org: str
    number: str
    run: str
    title: str
    pacing_type: str
    language: str | None = Field(
        default=None,
        description=(
            "BCP 47 tag naming the language the course content is written in, e.g. 'en', "
            "'es', 'pt-BR'. Set it to the language you generated the course in. Applied to "
            "the course's Open edX language setting after the run is created; omit it to "
            "leave the destination's default in place."
        ),
    )


class ListCourseRunsArgs(BaseModel):
    page: int | None = None
    page_size: int | None = None


class XBlock(BaseModel):
    parent_locator: str
    category: str
    display_name: str


class XBlockPayload(BaseModel):
    course_id: str
    parent_locator: str
    category: str
    display_name: str


class ProblemOrHtmlArgs(BaseModel):
    course_id: str
    unit_locator: str
    kind: Component | None = None
    display_name: str | None = None
    data: str | None = None
    metadata: dict[str, Any] | None = None
    mcq_boilerplate: bool | None = None


class UpdateXBlockPayload(BaseModel):
    course_id: str
    locator: str
    data: str | None = None
    metadata: dict[str, Any] | None = None


class ReorderUnitArgs(BaseModel):
    course_id: str
    unit_locator: str
    children: list[str] = Field(
        description="The usage keys of every component the unit holds now, each once, in the new order."
    )


class ReorderOutlineArgs(BaseModel):
    course_id: str
    parent_locator: str = Field(description="The usage key of the course block, a section or a subsection.")
    children: list[str] = Field(
        description="The usage keys of every block the parent holds now, each once, in the new order."
    )


class PublishContentArgs(BaseModel):
    course_id: str
    locator: str


class CourseTreeRequest(BaseModel):
    course_id: str


class BlockContentArgs(BaseModel):
    course_id: str
    locator: str


class AddPluginContentArgs(BaseModel):
    course_id: str
    unit_locator: str
    contributor: str = Field(
        description=(
            "Name of the plugin content contributor to publish, as returned by "
            "`openedx_list_content_contributors` — e.g. 'pxc'."
        )
    )
    option_id: str | None = Field(
        default=None,
        description=(
            "Which of the contributor's options to publish: an `id` from that contributor's "
            "`options` in `openedx_list_content_contributors`. Required for a contributor that "
            "offers options: ask the author which one, and publish nothing if they decline. Omit "
            "it for a contributor that offers none."
        ),
    )

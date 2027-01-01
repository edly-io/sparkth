"""The kinds of id an LMS has for a person."""

from enum import StrEnum


class LmsIdentityKind(StrEnum):
    """The way an LMS names a person.

    An LMS can give one person a different id for each kind, so an id means something only together with its kind,
    and one is never looked up as the other.
    - A mapping of the ``lti`` kind is found by its id, and says which Sparkth user the LMS user is.
    - The ``api`` id says which LMS account the tokens belong to.

    Attributes:
        LTI: The id of a person that a request from the LMS carries.
        API: The id the LMS API gives for the account whose tokens a mapping holds.
    """

    LTI = "lti"
    API = "api"

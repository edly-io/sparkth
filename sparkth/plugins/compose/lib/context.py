"""Select sections of the attached documents for the context of the running Compose turn."""

from sparkth.plugins.compose.context import select_sections
from sparkth.plugins.compose.context.documents.schemas import DocumentSections, SectionSelection

__all__ = ["DocumentSections", "SectionSelection", "select_sections"]

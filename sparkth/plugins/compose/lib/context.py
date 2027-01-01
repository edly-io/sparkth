"""Select sections of the attached documents for the context of the running Compose turn."""

from sparkth.lib.rag import DocumentSections, SectionSelection
from sparkth.plugins.compose.context import select_sections

__all__ = ["DocumentSections", "SectionSelection", "select_sections"]

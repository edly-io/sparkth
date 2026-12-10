"""File upload API package.

Exports the router and registers the file upload domain-exception → HTTP status mappings.
"""

from fastapi import status

from sparkth.api.v1.file_upload.exceptions import NoTextInFile, UnsupportedFileType, UploadedFileTooLarge
from sparkth.api.v1.file_upload.routes import router
from sparkth.lib.exceptions.handlers import register_exception_handler

register_exception_handler(UnsupportedFileType, status.HTTP_400_BAD_REQUEST)
register_exception_handler(UploadedFileTooLarge, status.HTTP_413_CONTENT_TOO_LARGE)
register_exception_handler(NoTextInFile, status.HTTP_400_BAD_REQUEST)

__all__ = ["router"]

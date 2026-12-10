"""File upload exceptions."""


class UnsupportedFileType(Exception):
    """Raised when an uploaded file is neither plain text nor a PDF."""


class UploadedFileTooLarge(Exception):
    """Raised when an uploaded file is over the size limit."""


class NoTextInFile(Exception):
    """Raised when no text can be read from an uploaded file."""

"""Limits on the files the upload endpoint reads."""

MAX_FILE_SIZE_BYTES = 100 * 1024
ALLOWED_TYPES = {
    "text/plain",
    "application/pdf",
}

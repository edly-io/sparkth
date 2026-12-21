"""Constants of the core package."""

# A Redis server that stops answering fails a connection or a command after this long.
REDIS_SOCKET_TIMEOUT_SECONDS = 0.5

# Key in the session's `info` dictionary: the after-commit handlers of the session, in registration order.
AFTER_COMMIT_HANDLERS_KEY = "after_commit_handlers"

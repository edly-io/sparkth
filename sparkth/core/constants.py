"""Constants of the core package."""

# A Redis server that stops answering fails a connection or a command after this long.
REDIS_SOCKET_TIMEOUT_SECONDS = 0.5

# Where a database session keeps the functions it runs before each of its commits, in the order they were added.
BEFORE_COMMIT_HANDLERS_KEY = "before_commit_handlers"

# Where a database session keeps the functions it runs after each of its commits, in the order they were added.
AFTER_COMMIT_HANDLERS_KEY = "after_commit_handlers"

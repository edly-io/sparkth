"""Domain exceptions raised by the Open edX plugin."""


class ProblemNotBuilt(Exception):
    """Raised when a problem spec cannot become a valid Open edX problem.

    The spec may be missing what its kind needs (a correct option, an answer), hold markup that
    is not well formed, or be of a kind that has no problem OLX.
    """

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)

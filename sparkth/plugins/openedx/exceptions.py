"""Domain exceptions raised by the Open edX plugin."""


class ProblemNotBuilt(Exception):
    """Raised when a problem spec cannot become a valid Open edX problem.

    The spec may be missing what its kind needs (a correct option, an answer), hold markup that
    is not well formed, or be of a kind that has no problem OLX.
    """

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class GradingPolicyNotBuilt(Exception):
    """Raised when a grading policy holds a value Studio cannot use.

    Studio saves a policy without checking some of its rules and fails only when a learner is graded,
    so a policy that breaks them is refused before it is sent.
    """

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class CourseFileNotUploaded(Exception):
    """Raised when a course file is refused before it is sent to Studio.

    Studio serves an uploaded file from the learner-facing domain with the media type it was sent
    under, so a file whose type could run script there is never sent.
    """

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)

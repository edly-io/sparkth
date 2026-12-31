"""Domain exceptions of the storyboard plugin's change sets and attached storyboards."""


class ChangeSetNotFound(Exception):
    """Raised when a change set does not exist or belongs to another author.

    Both cases look the same, so an author cannot probe for ids that are not theirs.

    Attributes:
        change_set_id: The id that was asked for.
    """

    def __init__(self, change_set_id: int) -> None:
        self.change_set_id = change_set_id
        super().__init__(f"Change set {change_set_id} not found")


class ChangeSetNotApplicable(Exception):
    """Raised when a change set cannot build a course, because it already did or is not a proposed creation.

    Attributes:
        change_set_id: The id of the change set.
    """

    def __init__(self, change_set_id: int) -> None:
        self.change_set_id = change_set_id
        super().__init__(f"Change set {change_set_id} cannot be applied")

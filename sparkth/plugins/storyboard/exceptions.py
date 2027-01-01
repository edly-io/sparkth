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


class ChunkNotWritable(Exception):
    """Raised when a chunk cannot move to the state asked for, because of the state it is in.

    Attributes:
        change_set_id: The id of the change set.
        index: The position of the chunk in the change set.
    """

    def __init__(self, change_set_id: int, index: int) -> None:
        self.change_set_id = change_set_id
        self.index = index
        super().__init__(f"Chunk {index} of change set {change_set_id} cannot be written")


class StoryboardNotAttached(Exception):
    """Raised when a document is not a storyboard the author has attached to the chat.

    The document may not exist, belong to another author, be outside the chat, come from another source, or lack
    its storyboard row; all of them look the same, so ids cannot be probed.

    Attributes:
        document_id: The id of the document that was asked for.
    """

    def __init__(self, document_id: int) -> None:
        self.document_id = document_id
        super().__init__(f"Document {document_id} is not an attached storyboard")


class StoryboardReaderUnavailable(Exception):
    """Raised when the reader of an attached storyboard is not one the author may use.

    Attributes:
        reader_name: The name of the reader.
    """

    def __init__(self, reader_name: str) -> None:
        self.reader_name = reader_name
        super().__init__(f"Storyboard reader '{reader_name}' is not available")

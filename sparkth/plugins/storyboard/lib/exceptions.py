"""Domain exceptions raised by storyboard readers, course writers and their registration."""


class DuplicateStoryboardReader(Exception):
    """Raised when another plugin, or a different reader, already holds a reader's name.

    An equal reader from another construction of the same plugin is accepted.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"Storyboard reader name '{name}' is already taken")


class DuplicateCourseWriter(Exception):
    """Raised when a different course writer is already registered under the writer's name.

    An equal writer from another construction of the same plugin is accepted.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"Course writer '{name}' is already registered")


class CourseWriterNameMismatch(Exception):
    """Raised when a course writer's name is not the name of the plugin that registers it."""

    def __init__(self, name: str, plugin_name: str) -> None:
        self.name = name
        self.plugin_name = plugin_name
        super().__init__(f"Course writer '{name}' must be named after its plugin '{plugin_name}'")


class StoryboardSourceNotConnected(Exception):
    """Raised by a reader when the caller has not connected the source it reads from."""

    def __init__(self, reader_name: str) -> None:
        self.reader_name = reader_name
        super().__init__(f"The source of storyboard reader '{reader_name}' is not connected")


class StoryboardNotReadable(Exception):
    """Raised by a reader when a document or a file in it cannot be fetched: no access, a bad id or no answer."""

    def __init__(self, external_id: str) -> None:
        self.external_id = external_id
        super().__init__(f"Storyboard '{external_id}' cannot be read")


class StoryboardFormatNotSupported(Exception):
    """Raised by a reader when the link opens a file that it cannot read as a storyboard, such as a Word file."""

    def __init__(self, external_id: str) -> None:
        self.external_id = external_id
        super().__init__(f"Storyboard '{external_id}' is not in a format the reader supports")


class CourseNotCreated(Exception):
    """Raised by a course writer when the LMS refuses to create the course."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)

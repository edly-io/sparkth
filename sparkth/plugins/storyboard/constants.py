"""Constants of the storyboard plugin."""

# The plugin's name, also the source of its documents and the id of its frontend attachment source.
STORYBOARD_PLUGIN_NAME = "storyboard"

# The prefix of the src a rendered image carries until a writer swaps in the uploaded file's path.
COURSE_FILE_PLACEHOLDER_PREFIX = "sparkth-file:"

# The text colour Google Docs stores on every link, which marks nothing.
LINK_TEXT_COLOR = "#1155cc"

# The node keys under which the changes of a course's own details and of its grading policy are reported.
COURSE_DETAILS_NODE_KEY = "course_details"
GRADING_POLICY_NODE_KEY = "grading_policy"

# What the outline check says when the outline has no course identity. It is a result, not a failure, so the step
# can end with the question to the author.
MISSING_COURSE_IDENTITY_REPLY = (
    "Nothing was saved: the outline has no course identity. Ask the author for the course's organisation, course "
    "number and run, and end your step with a structured reply that lists the parts the author has not given in "
    "missing_course_identity."
)

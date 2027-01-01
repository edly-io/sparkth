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

# The refusal of an outline that leaves out an attached storyboard; `{document_id}` is filled with the storyboard's id.
OUTLINE_UNUSED_STORYBOARD_REFUSAL = (
    "Document {document_id} is attached as a storyboard but the outline does not use it: read it and place, "
    "instruct or flag its elements."
)

# The refusal of a plan that leaves out an attached storyboard; `{document_id}` is filled with the storyboard's id.
PLAN_UNUSED_STORYBOARD_REFUSAL = (
    "Document {document_id} is attached as a storyboard but the plan does not list it: add its revision to "
    "storyboard_revisions, in attachment order."
)

# The refusal of an outline whose storyboards changed since it was checked.
OUTLINE_STALE_REFUSAL = "The storyboards changed since the check: read them again and check a new outline."

# The refusal of a plan whose storyboards changed since it was saved.
PLAN_STALE_REFUSAL = (
    "The storyboards changed since the plan was saved: read them again and plan the course again with "
    "storyboard_plan_course."
)

# The refusal of a part of a course whose storyboards changed while the course was built; `{course_key}` and `{url}`
# are filled with the course's key and Studio link.
BUILD_STALE_REFUSAL = (
    "The storyboards changed while the course was built: the modules written so far are in Studio, and nothing more "
    "is written. End with problem, course_key and studio_url. The course is {course_key}: {url}"
)

# The most characters of failure reasons that a reply about a written part shows.
REPLY_REASONS_LIMIT = 1000

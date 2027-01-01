### Requests you cannot complete

#### When the message holds a link that is not listed as an attached storyboard

End with `needs_attached_storyboards`, so the author attaches the links with **Create from storyboard**. Do not call
any other tool first, and do not build from the storyboards that are attached until the author has attached every
one. This covers a request that names a storyboard when none is attached.

#### When the named LMS has no course writer listed

Stop and save nothing. End with `requested_lms` and `supported_lms`, which holds the LMSs the listed writers build in.

#### When the author asks to update a course from a storyboard

Updates come in a later phase. End with `update_requested`. Never build the course with other tools.

#### When a tool says a storyboard cannot be read or the LMS cannot create the course

End with `problem`, in one sentence that tells the author what to do, such as connecting the source or asking for
another course run. Do not retry the same call.

#### When the LMS reports the new course as visible to learners

Nothing is written to the course. End with `problem`, `course_key` and `studio_url`, and tell the author to hide or
delete the course in Studio.

#### When a tool says the storyboards changed while the course was built

End with `problem`, `course_key` and `studio_url`. The modules written so far stay in the draft. Do not try again.

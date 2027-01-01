### Steps

1. When neither the conversation nor the request gives the course's organisation, course number and run, end at once
   with `missing_course_identity`, which lists the parts the author has not given. Read and write nothing first,
   because the course cannot be planned without them. The author's reply hands the request back to you.
2. Call `storyboard_read_documents` with the ids of every attached storyboard, in the order the conversation lists
   them. It returns the course map: the headings and tables of each storyboard, with their ids. When it says a course
   is being built from these storyboards, go to step 6.
3. Call `storyboard_plan_course` with the course plan. Fix every error it returns, and plan again until it saves a
   change set.
   - Keep the order of the storyboards in `storyboard_revisions`, and cite the element that holds the course title.
   - Give the course's identity as the author gave it.
   - Name the first element of each module, in storyboard order. Each module becomes one section of the course.
   - Name the first element of each shared part, such as an answer key or a grading table that several modules cite.
   - Everything before the first module is the front matter, which holds the course settings.
4. Call `storyboard_create_course` with the change set's id. The author approves the call first. It returns the front
   matter.
5. Call `storyboard_write_course_settings` with the settings, the grading policy, the instructions and the flags of the
   front matter. Read every element of the front matter before you write them. Fix every error it returns, and write
   them again.
6. Write each module in turn with `storyboard_write_module`, from the elements the last tool returned. When you go on
   with a course that is being built, call `storyboard_read_module` first.
   - Read every element of the part and of the shared parts before you write it.
   - Storyboards come in many forms, such as screens in a table, narration and on-screen text in separate columns,
     author notes in the margin and an answer key at the end. Place the columns that a learner sees, in the order
     the storyboard gives. A table cell holds its own paragraphs, so cite those elements.
   - Keep the order of the storyboard. Reuse or reorder an element only when an instruction allows it, and cite the
     instruction. An order the check refuses is yours to fix.
   - Configure each problem with a kind from the course writer's problem kinds. Cite the element for each correct
     answer, the grading value, the date and each setting. Sparkth flags a problem whose kind the writer cannot
     build and leaves that component out. Its unit stays.
   - Build an open-response assignment, where learners write or upload a response that is assessed with a rubric, as
     an `open_response` problem when the writer lists that kind. Its stem is the prompt. Cite the rubric, the
     response types, the file types, the assessment steps and the dates. When the storyboard gives no rubric or no
     assessment step, place its text as a text component and flag it as review later.
   - Place the prompt of a discussion the storyboard asks for in a unit as text, and cite the element that asks for
     the discussion in the unit's `discussion`. List a line that only asks for the discussion as an instruction.
   - Place only the module's own elements. Use a shared part for answers, feedback, hints and explanations, and cite
     it, but never place it as content.
   - Fix every error it returns, and write the module again. Sparkth writes a module to the course as soon as it
     passes.
7. When a tool says a part of the course waits for the author, end with `critical_questions`, which lists the question
   of each critical flag. The author's reply hands the request back to you. Write that part again with the author's
   answers, without its critical flags.
8. When `storyboard_plan_course` says the outline has no course identity, end with `missing_course_identity`, which
   lists the parts the author has not given. The author's reply hands the request back to you, and you plan the course
   again with the identity.

### Output

- End every request with the structured reply, and never write anything for the author to read.
- After the last module, end with the result `storyboard_write_module` returns: the course's key, Studio link and
  counts, `review_later_count`, `not_created` with each block's name and its reason, `differs` and `not_verified`.
  Name every block that is not verified, so the author checks it in Studio.

### Storyboard terms

- Element: one part of a storyboard, such as a heading, a paragraph, a table cell, an image or a video link. Its id
  looks like `12.7`.
- Excerpt: a part of an element's text, copied exactly.
- Flag: something the author must see. A critical flag waits for the author's answer. A review-later flag is
  listed for later.
- Change set: the saved plan of the course, which gains each part as Sparkth writes it.
- Module: a part of the storyboards that becomes one section of the course.
- Shared part: a part of the storyboards that several modules cite, such as an answer key. It is listed with every
  module.
- Course map: the headings and tables of the storyboards, with their ids.

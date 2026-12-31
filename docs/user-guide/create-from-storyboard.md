# Create a course from a storyboard

A storyboard is a Google Doc that describes a course: its sections, text, problems and settings. Sparkth can build
that course in your LMS with the storyboard's words copied exactly, without rewriting them. You see a preview and
approve it before anything is created. This page covers attaching storyboards, asking for the course, reading the
preview and finding the new course in your LMS.

## Before you start

- Connect Google Drive: see [Resources](resources.md#connect-your-drive). If Sparkth cannot read your Google Docs,
  ask your administrator to check that Sparkth is set up for them.
- Turn on **Storyboards** and your LMS's plugin in [Settings](plugins.md). Open edX is the only LMS that can build
  from a storyboard. Its details are listed in [Publish to your LMS](publish-to-lms.md).
- You need an [AI key](ai-keys.md) selected in Compose, as for any [course made in Compose](create-course.md).

## Attach your storyboards

1. Open **Compose** from the sidebar.
2. Click the paperclip icon next to the message box to open the attach menu.
3. Choose **Create from storyboard**.
4. Paste the links of your storyboard Google Docs in **Storyboard links**, one per line.
5. Click **Attach**.

The links you attach are counted above the message box, and you can attach the storyboards of one course together.
A link Sparkth cannot read stays out, and the picker says why.

<!-- TODO(screenshot): docs/img/user-guide/storyboard-attach.png. Capture the Create from storyboard picker with one
valid link and one link that shows an error (use a test account and test document names). Then replace this comment
with: ![The picker listing a link and an error](../img/user-guide/storyboard-attach.png) -->

!!! note
    Links you paste in the chat message are never read. Attach them with **Create from storyboard**.

## Ask for the course

1. Describe what you want in the message box, and name the LMS: "Create this course in Open edX."
2. Send the message.
3. Answer the questions Compose asks. It asks for the organisation, the course number and the run of the new course
   when you have not given them.

Sparkth builds a course only in the LMS you name. When that LMS cannot build from a storyboard, Compose tells you which
ones can, and builds nothing until you choose one.

## Read the preview

Before it creates anything, Compose shows a **Course preview** card. It builds the course in the LMS you named and
shows what the course will hold:

- **Outline**: the sections, subsections and units with the text of each, the videos, and the problems with their
  answers, hints and feedback.
- **Course settings** and **Grading**: the dates, the pacing and the grades, each followed by the words of your
  storyboard it was read from, so you can check it.
- **Read as instructions to Sparkth**: the parts of your storyboard that Sparkth took as instructions to itself, such
  as "reuse the intro", and did not put in the course.
- **Flags to review**: what you must settle, such as a missing answer, an unclear date or an activity the LMS cannot
  build. Each flag is marked **Missing**, **Ambiguous**, **Unsupported**, **Conflict** or **Destructive**.
- **Left out of the course**: the parts a flag keeps out of the course for now.

<!-- TODO(screenshot): docs/img/user-guide/storyboard-preview.png. Capture the Course preview card for a small sample
storyboard, showing the outline, a problem with its answers, the course settings and at least one flag. Then replace
this comment with: ![The course preview card](../img/user-guide/storyboard-preview.png) -->

## Approve the course

1. Check the preview, including every flag.
2. Click **Confirm** to create the course, or **Cancel** to stop. Nothing is created when you cancel.

Once the course is created, Compose's reply gives you the course's key and its link in Studio, and names the parts that
were not created, were changed in Studio or could not be verified. Open the conversation again, and the preview shows
how each part stands.

If you edit a storyboard after the preview was made, Sparkth does not create the course from the older version, even
after you click **Confirm**. Compose tells you the storyboard changed since the check. Ask it to plan the course again
to see a new preview.

## Finish the course in Studio

Sparkth creates a new course run in Open edX. It is a draft that nothing has published:

- Only staff can see its content.
- It is hidden from the course catalog and from its About page.
- Enrollment is by invitation only.

1. Open the link Compose gives you. It opens the course in Studio, the Open edX place where you edit courses.
2. Settle each flagged item, and add the parts the preview listed under **Left out of the course**.
3. Check every part Compose's reply names. When you open the conversation again, the preview marks them
   **Written, not verified**, **Created, differs from the plan** or **Failed**.
4. Publish the course in Studio when you are ready for learners.

<!-- TODO(screenshot): docs/img/user-guide/storyboard-studio.png. Capture the new course's outline in Studio, showing
the draft course created from the sample storyboard (test account, test course name). Then replace this comment with:
![The new course in Studio](../img/user-guide/storyboard-studio.png) -->

Each request creates a new course. Sparkth cannot update a course from a revised storyboard, and it does not read the
comments in a Google Doc.

## What you see

The statuses of the parts show on the preview when you open the conversation again after the course is created.

| Message or status                                                                                                      | What to do                                                                    |
|------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| "Sparkth cannot read this link. It can read links from: Google Docs."                                                  | Paste a link from one of the sources listed.                                  |
| "Connect Google Docs to attach this link."                                                                             | Connect Google Drive in [Resources](resources.md#connect-your-drive).         |
| "Sparkth cannot read this link from Google Docs. Check that you have access to it."                                    | Open the link in your browser, and ask the owner to share it with you.        |
| "This link is not a Google Docs file, so Sparkth cannot read it. Save a copy as Google Docs, then paste the new link." | Open the file in Google Docs, save a copy as a Google Doc and paste its link. |
| "The preview couldn't be loaded."                                                                                      | Ask Compose to plan the course again.                                         |
| **Created**                                                                                                            | Nothing: the part is in the course as planned.                                |
| **Created, differs from the plan**                                                                                     | Check the part in Studio, and correct it there.                               |
| **Written, not verified**                                                                                              | Check the part in Studio.                                                     |
| **Failed**                                                                                                             | Add the part in Studio.                                                       |

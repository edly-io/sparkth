# Create a course from a storyboard

A storyboard is a Google Doc that describes a course: its sections, text, problems and settings. Sparkth can build
that course in your LMS with the storyboard's words copied exactly, without rewriting them. You check a short summary
of the course and approve it before anything is created. This page covers attaching storyboards, asking for the
course, checking and approving it, answering Sparkth's questions, reviewing the flagged items and finding the new
course in your LMS.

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

## Check the course

Before it creates anything, Compose shows a **Course** card. It shows what you approve:

- The name of the course.
- The LMS that builds it, as "Builds in Open edX".
- The run, as "Run 2027_T1". A run is one offering of the course. The card leaves the run out when you have not given
  one.
- The number of modules. A module is one part of the course, and it becomes one section in Studio.

The card does not list the sections, the text or the problems. Sparkth writes them module by module after you approve
the course, and keeps the storyboard's words exactly.

<!-- TODO(screenshot): docs/img/user-guide/storyboard-course-card.png. Capture the Course card for a small sample
storyboard, showing the course name, the LMS, the run and the number of modules. Then replace this comment with:
![The course card](../img/user-guide/storyboard-course-card.png) -->

## Approve the course

1. Check the course card.
2. Click **Confirm** to create the course, or **Cancel** to stop. Nothing is created when you cancel.

After you click **Confirm**, Sparkth writes the course one module at a time. The card shows how far it has got, for
example "2 of 3 modules written", and updates by itself until the course is built.

Once the course is built, Compose's reply gives you the course's key and its link in Studio, and names the parts that
were not created, were changed in Studio or could not be verified.

If you edit a storyboard after the course card was made, Sparkth does not create the course from the older version,
even after you click **Confirm**. Compose tells you the storyboard changed since the check. Ask it to plan the course
again to see a new card.

## Answer Sparkth's questions

Sparkth stops and waits only for a question whose answer changes what learners get and that it cannot settle itself.
It lists every other doubt for you to review after the course is built.

1. Read the questions under **Sparkth needs your answers to go on** on the course card. Compose asks them in the chat
   too.
2. Answer them in a message in Compose.

Sparkth goes on with the course once you have answered.

## Review the flagged items

When the course is built, or stops because a storyboard changed, the card adds **To review later**. It lists every
item Sparkth built but wants you to check, such as a missing answer or an unclear date. The items are grouped under
**Course settings and front matter** and **Module 1**, **Module 2** and so on, and each item names the unit it is
about.

1. Read each item under **To review later**.
2. Open the course in Studio, and settle each item in the unit it names.

## Finish the course in Studio

Sparkth creates a new course run in Open edX. It is a draft that nothing has published:

- Only staff can see its content.
- It is hidden from the course catalog and from its About page.
- Enrollment is by invitation only.

1. Click **Open in Studio** on the course card. It opens the course in Studio, the Open edX place where you edit
   courses.
2. Settle each item listed under **To review later**.
3. Check every part that the course card, and Compose's reply, name as not created, changed in Studio or not
   verified, and add the parts that were not created.
4. Publish the course in Studio when you are ready for learners.

<!-- TODO(screenshot): docs/img/user-guide/storyboard-studio.png. Capture the new course's outline in Studio, showing
the draft course created from the sample storyboard (test account, test course name). Then replace this comment with:
![The new course in Studio](../img/user-guide/storyboard-studio.png) -->

Each request creates a new course. Sparkth cannot update a course from a revised storyboard, and it does not read the
comments in a Google Doc.

## What you see

| Message or status                                                                                                      | What to do                                                                    |
|------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| "Sparkth cannot read this link. It can read links from: Google Docs."                                                  | Paste a link from one of the sources listed.                                  |
| "Connect Google Docs to attach this link."                                                                             | Connect Google Drive in [Resources](resources.md#connect-your-drive).         |
| "Sparkth cannot read this link from Google Docs. Check that you have access to it."                                    | Open the link in your browser, and ask the owner to share it with you.        |
| "This link is not a Google Docs file, so Sparkth cannot read it. Save a copy as Google Docs, then paste the new link." | Open the file in Google Docs, save a copy as a Google Doc and paste its link. |
| "The course couldn't be loaded."                                                                                       | Ask Compose to plan the course again.                                         |
| "Sparkth needs your answers to go on"                                                                                  | Answer the questions listed under it in Compose.                              |
| "The storyboards changed while the course was built. The modules written so far are in Studio."                        | Read **To review later**, see the modules written in Studio, and plan again.  |

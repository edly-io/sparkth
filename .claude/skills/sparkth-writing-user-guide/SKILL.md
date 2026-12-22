---
name: sparkth-writing-user-guide
description: Use when writing or updating the Sparkth user guide under `docs/user-guide/`. This is a complete guide for writing documentation that shows non-technical users how to perform a task in the Sparkth web app.
---

# User Guide

## i. Intended Audience
The intended audience of the user documentation (also referred to as the User Guide), present at `docs/user-guide/`,
are the end users of Sparkth, instructors and administrators who use the Sparkth web app in the browser.
They are not technical people. They have never seen the code, a terminal or a server.
The intended audience is also referred to as the "Reader" below.

## ii. Goal of the Documentation

1. **Get a task done** - After reading, the reader can complete the task in the web app by following the steps.
2. **Explain what the reader sees** - The reader knows what a page, a status or a message on the screen means, and
   what to do about it.

## iii. What the Documentation is not
The documentation is not a technical explanation. It never mentions code, files, API routes, the database,
environment variables or commands. It does not explain how a feature works inside Sparkth, only how to use it.
A step the reader cannot perform in the browser does not belong in the User Guide. It belongs in the Developer Guide.

## iv. Rules for Every Page
- Write for a person who is comfortable in a browser but has no technical background.
- Speak to the reader as "you", and write each step as an instruction: "Click **Add**."
- Write every button, link, field and page name in bold, spelled exactly as the screen shows it. Check the name
  against the web app before you write it.
- Use the word the screen uses. If the button says **Revoke**, write "revoke", never "delete" or "remove".
- Use the same word for one thing on every page. If the web app calls it a "plugin", never write "extension" or
  "add-on".
- Explain a term the reader may not know the first time it appears, in one sentence, in simple words, e.g 
  "An **AI key** lets Sparkth use your AI provider."
- Mention where to find a feature by how the reader gets there: "Open **AI Keys** from the sidebar", never a URL path.
- Quote a message the web app shows word for word, in double quotes, then say what the reader should do.
- Mention what the reader needs before they start, such as a permission or a feature that must be turned on, and link
  to the page that shows how to get it.
- Stay general where the product is general: "an online drive", with the supported drives listed in one place.
- Do not copy steps another page owns. Link to that page.
- NEVER write code blocks. The only text in backticks is a value the reader types or a permission name an
  administrator has to recognise.
- NEVER write history, e.g "previously", "now", "new", and ticket or PR numbers.
- NEVER refer to a previous implementation.
- NEVER refer to a ticket, a PR or its description, a commit, a migration file, or a document the team wrote for
  research or brainstorming.
- A link to the public documentation of a product the reader uses is fine, e.g how to create an API key on the
  provider's site.
- Keep every line under 120 characters. Wrap prose across lines. Tables and URLs are exempt.

## v. Structure of a Page
One page covers one thing the reader wants to do, such as creating a course or managing AI keys. It has these
sections, in the following order:

- **Opening** - One or two sentences that say what the feature does for the reader and what the page covers.
- **Before you start** - Optional. What the reader needs first, each with a link to the page that covers it.
- **Tasks** - One section per task. The heading names the task with a verb: "Add a key", "Sync a folder".
  Each section has numbered steps, with one action per step.
- **What you see** - Optional. A table that explains each status, icon or message, and what to do about it.
- **Required permissions** - Optional. A table of permissions required to use a feature and what it lets the reader do.

Leave a section out when the feature has nothing to add for that section.

Following is a skeleton of how a page should look:
```markdown
# Name of the Feature or Task

One or two sentences about WHAT THE FEATURE DOES FOR THE READER and what this page covers.

## [Optional] Before you start

- You need [the first thing](other-page.md).

## Do the first task

1. Open **Page Name** from the sidebar.
2. Click **Button Name**.
3. Fill in **Field Name** and click **Save**.

## Do the second task

1. One action per step.

## [Optional] What the status means

| Status       | Meaning                                | What to do                      |
|--------------|----------------------------------------|---------------------------------|
| **Status A** | 1-sentence meaning, in everyday words. | The action to take, or nothing. |

## [Optional] Required permissions

| Permission   | Lets you          |
|--------------|-------------------|
| `foo.read`   | See the foos.     |
| `foo.create` | Add a foo.        |
```

### a. Screenshots
- Add a screenshot only when the reader would struggle to find the place from the steps alone. One per task at
  most.
- Save it in `docs/img/user-guide/` and place it after the steps it shows, with alt text that says what it shows:
  `![The sign-in page](../img/user-guide/login.png)`.
- The text must be enough without the screenshot. Never write "click the button shown below".

### b. Notes
- Use a `!!! note` block only for the one thing a reader is likely to miss and get stuck on. One per page at most.

## vi. Adding or Updating Documentation

### a. Adding Documentation for a new Feature
- Adding documentation for a new feature requires adding a markdown file in the `docs/user-guide/` directory.
- An entry has to be added to the `nav` of `mkdocs.yml`, under **User guide**, for the page to show in the sidebar.
- When the feature adds an entry to the web app's sidebar, add it to the table in `docs/user-guide/index.md`.

### b. Updating Documentation
- ALWAYS update a page in the same commit as the change to the web app that it describes.
- Whenever a button, page, field or message is renamed in the web app, search the Markdown files for the old name
  and fix every page that uses it.
- Whenever the steps of a task change in the web app, follow the written steps in the web app from start to end
  and fix each one that no longer matches. Replace a screenshot that no longer matches the screen.
- After updating the markdown files, run `make docs` and check the built page.

## Examples
### a. Examples of Good Text
1. An opening that says what the feature does for the reader:
```markdown
# AI keys

The agents for Compose and the Slack TA Bot are backed by an AI provider (such as OpenAI).
They use an API key that you add to Sparkth. The API key you add is only limited to your account.
```
2. A task with numbered steps and exact names from the screen:
```markdown
## Add a key

1. Open **AI Keys** from the sidebar.
2. Click **New Config** (or **Create Your First Config** if you have none yet).
3. Give the key a name you will recognise, choose the provider and the model, and paste your API key.
4. Click **Create Config**.
```
3. A message from the screen, quoted word for word, with what to do:
```markdown
| Message                                                             | What to do                                           |
|---------------------------------------------------------------------|------------------------------------------------------|
| "Select your AI key in Compose's configuration to start creating."  | Click **Open plugin settings** and select your key.  |
```

### b. Examples of Bad Text
1. Technical detail the reader cannot see or use:
```markdown
Adding a key sends a POST request to `/api/v1/foos`. The key is encrypted with `ENCRYPTION_KEY` and
stored in the `foo` table.
```
Better:
```markdown
Sparkth stores your key safely. It is never shown again after you save it.
```
2. A step the reader cannot do in the browser:
```markdown
1. Ask your administrator to run `make migrations` and restart the server.
```
3. Several actions in one step, and names that do not match the screen:
```markdown
1. Go to the keys screen, press the create button, enter your details and then save the form.
```
4. A heading that names the feature, not the task, and text that explains instead of instructing:
```markdown
## Key management functionality

The key management system provides users with the ability to perform various operations on keys.
```
5. A vague location, and history:
```markdown
The new sync button, which replaced the old import page, is somewhere in the settings area.
```

---
name: sparkth-writing-tickets
description: Use when creating or editing a Sparkth ticket, or when posting a proposed solution on one. This is a complete guide for writing ticket titles, descriptions, acceptance criteria and proposed solutions.
---

# Tickets
A ticket is a GitHub issue or a Plane work item. A ticket has the same structure on both platforms. Only the way
the platform is accessed differs.

## i. Structure of a Ticket
A ticket has three parts:

1. **Title** - The work that needs to be done.
2. **Description** - The problem, followed by the acceptance criteria.
3. **Proposed solution** - A separate comment on the ticket, never part of the description.

### a. Title
A title states THE WORK THAT NEEDS TO BE DONE, not the problem.

- ALWAYS start the title with a verb, e.g "Add", "Remove", "Generate", "Fix".
- Say what is done and where, in plain words. NEVER name a class, a function or a file in the title.
- NEVER write the title as a problem statement.

| Good title                                                                               | Bad title                                                        |
|------------------------------------------------------------------------------------------|------------------------------------------------------------------|
| `Add progress summary widget to the Course dashboard`                                    | `Course dashboard needs a progress summary widget`               |
| `Generate permission names from the backend instead of re-defining them in the frontend` | `The frontend keeps a hand-written copy of the permission names` |
| `Register the chat routes only once`                                                     | `chat_router is registered twice at /api/v1/chat`                |

### b. Description
- The description states ONLY the problem and its acceptance criteria:
  1. A summary of the problem.
  2. Where it happens, as file paths and symbols.
  3. Why it matters.
  4. How to observe or reproduce it.
  5. The **Acceptance Criteria** checklist.
- NEVER write a proposed solution in the description.
- NEVER reference a pull request in the description, e.g a PR number or "introduced in #123".
- NEVER write process notes in the description, e.g "pick this up once the other ticket is merged".

### c. Acceptance Criteria
Every description MUST end with an `## Acceptance Criteria` checklist. QA follows it to verify the fix or feature on
the QA and PROD environments.

- The first item is ALWAYS `- [ ] Test locally by the developer`, verbatim.
- Every other item is an outcome QA can check in the deployed app, in the UI or the API, based on the kind of ticket:

  | Kind of ticket          | What the items check                                                                             |
  |-------------------------|--------------------------------------------------------------------------------------------------|
  | Bug                     | The reproduction steps no longer reproduce the problem, and the behaviour around it still works. |
  | Enhancement             | Each capability the ticket asks for works as described.                                          |
  | Refactoring             | The affected features behave exactly as before.                                                  |
  | Documentation / tooling | The doc or check reads or behaves as described.                                                  |

- When nothing ships to the deployed app, the first item alone is enough.
- An item states the expected outcome, NEVER an implementation step or a code change.
- NEVER add developer-only checks such as "unit tests pass". The first item covers them.

### d. Proposed Solution
- The proposed solution goes in a separate comment on the ticket, after the ticket is created. This keeps the
  problem statement stable while a solution is discussed, revised or replaced.

### e. Epic
An epic is a ticket that groups the tickets of one area.

- An epic is titled `[EPIC] <name of the area>`, e.g `[EPIC] Permission System`. It is the only title that does not
  start with a verb.
- An epic title names the area only. NEVER sum up its tickets in the title.
- A ticket that belongs to an epic is created as a sub-ticket of the epic. Its title has no prefix.

### f. LLM Notice
A description or comment written with the help of an LLM MUST end with a notice:

```markdown
_This <description|proposed solution|comment> was written with the assistance of an LLM (Claude)._
```

### g. Skeleton of a Ticket
Title:
```markdown
<Verb> <what is done> <where>
```
Description:
```markdown
<problem: summary, where it happens, why it matters, how to reproduce>

## Acceptance Criteria
- [ ] Test locally by the developer
- [ ] <outcome QA verifies on the QA and PROD environments>

_This description was written with the assistance of an LLM (Claude)._
```
Comment:
```markdown
<proposed solution>

_This proposed solution was written with the assistance of an LLM (Claude)._
```

## ii. GitHub
- ALWAYS use the `gh` CLI. NEVER use the web UI or another client for an action `gh` can perform.
- GitHub requires at least one label on every issue. List the labels with `gh label list` and pick from that list.

```bash
# Create the issue
gh issue create --title "<title>" --body-file description.md --label <label>

# Post the proposed solution as a comment
gh issue comment <number> --body-file proposed-solution.md

# Edit the title, the description or the labels
gh issue edit <number> --title "<title>" --body-file description.md --add-label <label>

# Create a sub-ticket of an epic
gh issue create --title "<title>" --body-file description.md --label <label> --parent <epic number>
```

## iii. Plane
- ALWAYS use the Plane MCP tools.
- The Sparkth project's identifier on Plane is `SPARKTH`. A work item is referred to as `SPARKTH-<number>`.
- Plane groups the work items of an epic in a module. The module has the exact same name as the epic, including
  the `[EPIC] ` prefix.

| To do                                      | Tool                                                 |
|--------------------------------------------|------------------------------------------------------|
| Create the work item                       | `create_work_item`                                   |
| Post the proposed solution as a comment    | `create_work_item_comment`                           |
| Edit the title or the description          | `update_work_item`                                   |
| Find a work item by `SPARKTH-<number>`     | `retrieve_work_item_by_identifier`                   |
| Create a sub-ticket of an epic             | `create_work_item` with the epic as the parent       |
| Create the module of an epic               | `create_module`                                      |
| Add a work item to the module of its epic  | `add_work_items_to_module`                           |

## Examples
### a. Example of a Good Ticket
Title:
```markdown
Register the chat routes only once
```
Description:
```markdown
The chat routes are registered twice, once by the app and once by the plugin loader, in `sparkth/main.py`.
Every chat request is matched by two identical routes, and the API docs list each chat route twice.

To reproduce, start the backend and open `/docs`. Each chat route appears two times.

## Acceptance Criteria
- [ ] Test locally by the developer
- [ ] The API docs list each chat route once
- [ ] Sending a message in the chat still returns a reply

_This description was written with the assistance of an LLM (Claude)._
```

---
name: sparkth-writing-developer-guide
description: Use when writing or updating the Sparkth developer guide under `docs/guides/`. This is a complete guide for writing documentation that teaches the reader about Sparkth's terminology and codebase structure.
---

# Developer Guide

## i. Intended Audience
The intended audience of the developer documentation (also referred to as the Developer Guide), present at `docs/guides`, 
are developers that either want to contribute to Sparkth or set it up on a server.  
The intended audience is also referred to as the "Reader" below.

## ii. Goal of the Documentation

1. **Teach Sparkth terminology** - After reading, the reader knows what each Sparkth term in a particular area means.
2. **Show the map** - The reader knows where the code for a particular feature lives, and where to put new code.

## iii. What the Documentation is not
The documentation is not deep technical explanation. It does not walk through an implementation, list function 
signatures or explain why a design was chosen. A reader who wants that depth opens the code, with the page telling them 
which file to open.

## iv. Rules for Every Page
- Write for a developer who knows Python and TypeScript but has never seen Sparkth.
- Explain every Sparkth term the first time it appears, in one sentence, with a concrete example:
  "A **scope** is where a permission applies, such as one course."
- Use the same word for one thing on every page. If the code and the UI call it a "plugin", never write "extension" or 
  "add-on".
- Name places by path, in backticks: `sparkth/plugins/`. Check that every path exists before you write it.
- Point to a directory or a file, never a line number. Name a function when the reader has to call it, name a class when the 
  reader has to extend it.
- Say what a piece of code is for, not how it works, e.g "`sparkth/lib/` is the only surface plugins import from",
  not a description of each module inside it.
- Do not copy a fact another page owns. Link to it:
  - a function, class or setting in detail lives in the generated reference under `docs/reference/`
  - a rule for writing code lives in the development guidelines
- Keep code blocks rare and short. A block can show:
  1. A command the developer (reader) runs
  2. The smallest shape of a thing they add, and runs as written.
- For a made-up code examples, name things `Foo` and `Bar`.
- NEVER write history, e.g "previously", "now", "refactored", and ticket or PR numbers.
- NEVER refer to a previous implementation.
- NEVER refer to a ticket, a PR or its description, a commit, a migration file, or a document the team wrote for
  research or brainstorming.
- A link to the public documentation of a library, a tool or a standard is fine, e.g `next-intl` or an RFC.
- Keep every line under 120 characters. Wrap prose across lines and never break inside inline code. Tables,
  URLs and code blocks are exempt.

## v. Structure of a Page
One page covers one area of Sparkth, such as plugins, permissions etc. It has these sections, in the following order:

- **Opening** - One or two sentences that say what the area is and what the page covers.
- **Terminology** - A table of every term the area uses: the term in bold, and its meaning in one sentence.
- **Where the code lives** - A table of paths, each with one line about what the path holds.
- **Where to add code** - A table for the reader, what they want to add, and the path it goes in. Include
  where its tests go.
- **How it fits together** - Optional. Up to two short paragraphs  on how the pieces relate. Do not add implementation 
   detail.
- **Read next** - Optional. Links to the reference pages and related guide pages.

Leave a section out when the feature has nothing to add for that section. Do not add other sections for depth.

Following is a skeleton of how a page should look:
```markdown
# Name of the Area

One or two sentences about WHAT THE AREA IS and what this page covers.

## Terminology

| Term            | Meaning                                      |
|-----------------|----------------------------------------------|
| **First term**  | 1-sentence meaning, with a concrete example. |
| **Second term** | 1-sentence meaning, with a concrete example. |

## Where the code lives

| Path                | What it holds                          |
|---------------------|----------------------------------------|
| `path/to/first/`    | 1-line description of what lives here. |
| `path/to/second.py` | 1-line description of what lives here. |

## Where to add code

| To add              | Put it in                                                |
|---------------------|----------------------------------------------------------|
| A new foo           | `path/to/foos/`, with its tests in `path/to/foos/tests/` |
| A new bar for a foo | `path/to/foos/<foo>/bars.py`                             |

## [Optional] How it fits together

Up to two short paragraphs on how the pieces relate.

## [Optional] Read next

- [Reference page](../reference/foo.md): the classes and functions in detail.
```

## vi. Adding or Updating Documentation

### a. Adding Documentation for a new Feature
- Adding documentation for a new features requires adding a markdown file in `docs/guides/` directory.
- An entry has to be added to the `nav` of `mkdocs.yml`, under **Developer docs**, for the page to show in the
  sidebar. Put it in the group that matches the page:

| Group                   | What goes in it                                                                                                          |
|-------------------------|--------------------------------------------------------------------------------------------------------------------------|
| **Getting started**     | A page that a new developer reads first, such as the setup guide.                                                        |
| **Guides**, **Core**    | A guide about a part of core, such as permissions.                                                                       |
| **Guides**, **Plugins** | A guide about building any plugin. A guide about one plugin goes in a group with the plugin's name, such as **Compose**. |
| **Reference**           | A page that is generated from the code, such as the public library.                                                      |

### b. Updating Documentation
- ALWAYS update a Markdown file in the same commit as the code change. This covers the guide pages, `CLAUDE.md`,
  `README.md` and the plugin guides, whenever a command, the architecture, the configuration or a behaviour they
  describe changes.
- Whenever a directory is moved or renamed, or a term changes, search the Markdown files for the old path or term and 
  fix every page that uses it.
- Whenever the permission system changes, update `docs/guides/permissions.md` in the same pull request. A change
  to the permission system is any of the following:
  - a permission or a permission scope is declared or removed
  - a role is added or removed
  - the behaviour of scopes, the lookup helpers or assignments changes
- After updating the markdown files, run `make docs` and check the built page.

## vii. Examples
### a. Examples of Good Text
1. A terms table. Each meaning is one plain sentence:
```markdown
| Term                | Meaning                                                                                         |
|---------------------|-------------------------------------------------------------------------------------------------|
| **Plugin**          | A self-contained feature that adds routes, tools or pages to Sparkth, such as the Slack plugin. |
| **Core**            | The internal implementation of Sparkth that every plugin depends on.                            |
| **Public library**  | The set of functions and classes, of a plugin or core, meant to be exported.                    |
```
2. A map of where the code lives. Each line says what the path is for:
```markdown
| Path                | What it holds                                                                         |
|---------------------|---------------------------------------------------------------------------------------|
| `sparkth/core/`     | Shared internals and utilities for plugins. Plugins never directly import from here.  |
| `sparkth/lib/`      | The public library for Sparkth's core. The only surface plugins import from.          |
| `sparkth/plugins/`  | The built-in plugins, one directory per plugin.                                       |
```
3. A table that tells the contributor where their code goes:
```markdown
| To add                        | Put it in                                                                           |
|-------------------------------|-------------------------------------------------------------------------------------|
| A backend plugin              | `sparkth/plugins/<plugin>/`, with its tests in `sparkth/plugins/<plugin>/tests/`    |
| The frontend half of a plugin | `frontend/plugins/<plugin>/`, with its tests in `frontend/plugins/<plugin>/tests/`  |
| A test for sparkth core       | `tests/<module>/`, mirroring `sparkth/<module>/`                                    |
```

### b. Examples of Bad Text
1. Implementation detail the contributor does not need to find their way:
```markdown
`can()` builds a query that joins `role_assignment` to `role_permission`, filters on the scope path with a
`LIKE` prefix match, then unions the result with the group assignments before caching it per request.
```
Better:
```markdown
One function answers every "may this user do this here?" question. It lives in `sparkth/lib/permissions/`.
```
2. A term used before it is explained, and two words for one thing:
```markdown
Each extension declares its scopes at import. A plugin without scopes is global.
```
3. A copy of what the reference already holds:
```markdown
### `create_foo(name: str, bar_ids: list[int], session: AsyncSession) -> Foo`
Creates a foo. `name` is the name of the foo. `bar_ids` are the ids of the bars...
```
4. A location that goes stale, and history:
```markdown
The check is on line 212 of `engine.py`. It used to live in the route before the refactor in #379.
```

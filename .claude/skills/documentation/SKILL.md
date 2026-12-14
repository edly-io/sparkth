---
name: documentation
description: Use when writing or rewriting anything a person reads to understand Sparkth — a Python docstring, a TypeScript `/** */` doc comment, a `#` or `//` code comment, or a Markdown page (a guide or user-guide page under `docs/`, a README, `CLAUDE.md`, a skill). Also when code you changed no longer matches its docs, or when asked to shorten, simplify or humanize existing ones.
---

# Documentation

Write documentation the way you would explain the thing to a teammate sitting next to you. Say what
it is for first, then what the reader needs to use it. Every sentence is plain enough to read once.

Focus on the general picture of what is happening. Do not go into technical details.

This covers Python docstrings, TypeScript doc comments, code comments and Markdown pages. It builds
on the Documentation Hygiene section of [`CLAUDE.md`](../../../CLAUDE.md). Read
[examples.md](examples.md) before you write: it shows each shape below, good text already in the
codebase, and bad text beside its plain rewrite.

## Before you write

1. Read the code, not just the signature or the old text. Describe what it does now.
2. Say what it is for in one sentence, to someone who has never seen it. If you cannot, keep reading.
3. Follow the official convention for what you are writing. The sections below name it. Where the
   text around yours does not follow it, follow the convention, not the text around it.

## Every sentence

These describe how plain text reads. Use them to judge a sentence, not to count its words. A longer
sentence that reads easily is better than two clipped ones.

- Use the word a new teammate would use: "use" not "utilize", "get" not "retrieve", "to" not "in
  order to", "checks" not "performs validation of".
- Drop openers that say nothing: "This function…", "A helper that…", "Note that…", "is responsible for".
- Give a sentence one main idea, with the subject and verb near the front. Prefer the active voice.
- Split a sentence when the reader has to hold several facts to reach its end. A dash, a semicolon
  or a bracket is fine when it reads naturally. A chain of them is a sign to split.
- Say what the code does. "Not only X but also Y" and "rather than X, it Y" make the reader work
  for it.
- Cut a trailing "-ing" clause that only adds a claim ("…, ensuring consistency"). If the fact
  matters, give it its own sentence.
- Cut filler (simply, just, basically, properly) and praise (robust, seamless, comprehensive).
- List what is true. Three adjectives in a row for rhythm tell the reader nothing.
- Avoid invented jargon. Say what happens, or name a concrete example: "a course or a whitelist".
- Say a thing once in each docstring or page. Do not repeat a phrase from line to line, and do not
  close with a line that sums up.
- Leave out history: "previously", "now", "refactored", and issue or PR numbers.

Read it aloud. If you would not say it that way to a teammate, rewrite it.

## Python docstrings

A docstring follows the official conventions: [PEP 257](https://peps.python.org/pep-0257/) for its
form, and the docstring section of the
[Google Python Style Guide](https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings)
for its sections. The generated docs read that style. Where this skill is silent, those two decide.

The summary sits on the same line as the opening quotes. It is one line that
starts with an imperative verb (`Get`, `Return`, `Say whether`, `Record`) and says what the code does,
not how. It does not repeat the function's name.

**Functions and methods** get every section that applies, in this order:

| Section | Include it when | What an entry says |
|---|---|---|
| Description | the summary leaves out something the caller must know | one short paragraph |
| `Args:` | it takes any parameter other than `self` or `cls` | every parameter, and what it means |
| `Returns:` | it returns a value | what comes back, also when nothing is found |
| `Yields:` | it is a generator, or a fixture that yields | what each item is |
| `Raises:` | it raises, or lets through, an error the caller can meet | each exception, and when |

- Only a function with no parameters that returns `None` and raises nothing stops at the summary.
- List every parameter, in signature order, without its type.
- An entry says what the value means: `user_id: The user to answer for.`, not `The user id.`
- An entry starts with a capital and ends with a full stop.
- Do not end several entries with the same phrase. Say a shared fact once above the section.
- Each docstring stands on its own, because a reader sees one at a time. A parameter that many
  functions take, such as `session`, gets its entry in every one of them. Keep that entry to a few
  words and say what this function uses it for: "The database session to read through."

**Modules** open with a docstring that says what the module holds.

**Classes** say what one instance is, then list every public attribute under `Attributes:`. This
covers dataclasses, named tuples, Pydantic models and SQLModel tables. Constructor parameters go in
`Args:` on `__init__`.

When a class, its `__init__` and a factory method take the same values, each still lists them. Word
the entry for a value the same way in all three, so they stay in step. Keep each entry to one short
sentence, and put anything longer once in the class description.

**Other cases:**

- Property: a noun phrase for the value, with no `Returns:`.
- Exception class: when it is raised.
- Module-level constant: a one-line docstring on the line below it.
- Test function: one line that says the behaviour checked. Fixtures are not listed.
- Private helper (`_name`): the same docstring a public function gets, with every section that applies.
- Override: a docstring that says what this version does, as for any method.
- Migration `upgrade` and `downgrade`: one line that says what changes in the database.
- Route function: never write an HTTP status code such as 404 or 409. Say what the route refuses in
  words, and name the exception it raises under `Raises:`. The status for each exception is set in
  one place and can change, so a number in a docstring goes stale.

**Leave out:**

- Other modules, functions and classes. They get renamed and the docstring goes stale. `Raises:`
  naming its exception is the one exception.
- Anything about the callers: who calls it, where it is used or what a caller does with the result.
  This holds when no caller is named too, as in "used by the login page" or "so the frontend can show
  it". Callers change without the code changing, and the docstring goes stale.
- Types, and a walk through the body.
- Why the design is the way it is. That goes in a `#` note beside the line.

## TypeScript doc comments

- An exported function, component, hook, type or constant gets a `/** … */` block, never `//`. The
  block follows [JSDoc](https://jsdoc.app/) syntax.
- A comment lists up to three things, in this order, and nothing else:
  1. **What it is for.** Always, in one line.
  2. **What comes out.** What a function or hook gives back, or what a component shows, and what
     happens when there is nothing to give or show. Add it when the first line does not say it.
  3. **What it does that the types do not show.** It fetches, saves, navigates or throws. Add it
     only when it does one of these.
- Leave out what a component renders, its props, its states and anything about its callers.
- Add an `@param`, `@returns` or `@throws` tag only when one of the three needs more than a sentence.
- Use the word the UI uses. If the button says Revoke, the comment says revoke.

## Code comments

- Write a `#` or `//` comment only when the code cannot say it: why a surprising choice was made, a
  limit of a library, a trap for the next person.
- Do not say what the next line does. A better name usually removes the need.
- Give the reason in one or two short sentences, on its own line above the code.
- No commented-out code.
- When you change code, reread the comments around it. Fix or delete any that no longer hold.

## Markdown pages

Write for the page's reader:

- `docs/user-guide/`: an instructor or administrator in the browser. Steps they follow on screen,
  with no code, files or environment variables.
- `docs/guides/`: a developer doing a task. The commands and the code.
- `docs/reference/`: generated from the docstrings, so fix the docstring.
- `README.md`: someone new to the project. What it is and how to start.

Build the page so it is easy to follow:

- Open with one or two sentences that say what the page covers.
- Name each heading after what the reader wants to do: "Add a key", "Sync a folder".
- Number the steps, one action each. Put what the reader types in a code block that runs as written.
- Write a button or page name in bold, spelled as the screen shows it.
- Link to the page that owns a fact, and do not copy it.
- Stay general where the product is: "an online drive", with the supported drives listed in one place.

When you add or change a page:

- Add a new page to the `nav` of `mkdocs.yml`, and a new guide or skill to the table in `CLAUDE.md`.
- Search the Markdown files for the command, setting or behaviour you changed, and fix every page
  that describes the old one.
- Keep lines under 120 characters, then run `make docs`.

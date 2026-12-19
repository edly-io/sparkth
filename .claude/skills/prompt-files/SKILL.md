---
name: prompt-files
description: Use when writing, changing or restructuring text a Sparkth model reads as instructions — a system prompt, a Compose agent's prompt or description, a planner prompt or fragment, a message framing a step, or any file under an `assets/` folder loaded with read_asset. Also when adding a new agent or plugin that needs a prompt.
---

# Prompt files

The format is in [`docs/guides/prompts.md`](../../../docs/guides/prompts.md). **Read it before
writing a prompt.** Do not work from this file alone.

## The guide wins over the files next to it

Many prompts in the repo are older `.txt` files with capital-letter labels and long paragraphs.
They are waiting to be converted, not examples to follow. Write every new or changed prompt the way
the guide says, even when every neighbouring prompt looks different.

## A new prompt

1. Create `assets/<name>.md` and load it with `read_asset(__file__, "<name>.md")`.
2. Pick the heading level from where the text ends up, using the guide's Format section.
3. Lay the sections out in the guide's section order and leave out the ones you do not need.
4. Put each value filled in at run time in an XML tag named after it, as the last section.
5. If the file is filled with `str.format`, write each literal brace as `{{` or `}}`.

## Restructuring an existing prompt

The job is the layout, not the content. The model must behave as it did before.

1. `git mv` the file from `.txt` to `.md` and point its `read_asset` call at the new name.
2. Turn each capital-letter label into a heading named after what its section holds.
3. Split each paragraph into one rule per bullet, keeping every rule's words.
   Situations become "When …" bullets, not subheadings.
4. Wrap each `{placeholder}` that is filled at run time in its XML tag.
5. Check that no rule was lost by putting the old and new files' sentences side by side.
6. Grep the tests and docs for the old file name and the old labels, such as `"EXISTING PLAN"`, and update them to the
   new name and headings.

## Before you finish

- `uv run pytest tests/lib/test_assets.py` passes. It checks line length, file size, trailing
  whitespace and the final newline.
- The tests of the package that renders the prompt pass, so every placeholder is still filled and every brace still
  escaped.
- Docs that name the file use the new name.

## Red flags

| You are about to… | Instead |
|---|---|
| Keep `.txt` because the other prompts use it | Use `.md`, as the guide says |
| Keep a capital-letter label because a test asserts on it | Rename the heading and update the test |
| Copy the style of the nearest prompt | Follow the guide's templates |
| Leave `{steps}` or `{agents}` bare in the text | Wrap it in `<plan>` or `<agents>` |
| Reword a rule while you split a paragraph | Keep its words and change only where it sits |
| Put each case under its own subheading | Write one "When …" bullet per case |

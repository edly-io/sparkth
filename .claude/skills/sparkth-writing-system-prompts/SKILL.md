---
name: sparkth-writing-system-prompts
description: Use when writing or changing a system prompt file for an agent.
---

# Writing prompts

A prompt is any instruction given to a model. This guide explains how to write prompts so they stay
consistent and easy to read.

## i. Where prompts live

- Save each prompt as a Markdown `.md` file in the `assets/` folder of its package.
- Load a prompt with `read_asset(__file__, "<name>.md")` from `sparkth.lib.assets`.
- If the prompt is filled in with `str.format`, write variable names as `{snake_case}` placeholders.
- If you need a literal brace in a `str.format` prompt, write it as `{{` or `}}`.
- An agent prompt is inserted as written, so its braces need no escaping.

## ii. How to format a prompt

- Start the headings at the level the prompt sits at:

```markdown
# Role                  <- a system prompt or message starts at #
...

## <Agent name>         <- an agent's heading, added by the code that inserts the agent prompt
### Role                <- the agent prompt starts at ###
...

# Existing plan         <- a fragment starts at the level of the prompt it joins
```

- Write one instruction per bullet.
- For instructions that apply only in certain situations, give each case its own subsection, one heading level below
  its section.
- Keep lines to 120 characters. Wrap longer ones with a two-space indent, never inside inline code or a
  `{placeholder}`.
- Put information added at run time in an XML tag named for that information, such as `<agents>`,
  `<work>` or `<plan>`.

## iii. Sections and their order

Use the sections below in this order. If a prompt does not need a section, leave it out.

| Order | Section       | What to include                                                                                      |
|-------|---------------|------------------------------------------------------------------------------------------------------|
| 1     | Role          | In one or two sentences, explain who the model is, what it does and who it helps.                    |
| 2     | Rules         | State the rules and instructions that always apply. Add the reason when it isn't obvious.            |
| 3     | Cases         | Explain what to do in specific situations, with a subsection per case.                               |
| 4     | Steps         | Define the order of work. Use a numbered list when the order matters.                                |
| 5     | Output        | Describe what the response should look like, including language, length and anything to report.      |
| 6     | Examples      | Add one to five short examples inside `<example>` tags.                                              |
| 7     | Reference     | Explain terms, platform structure and other background the rules rely on.                            |
| 8     | Inserted data | Put run-time content in its own XML tag. Keep it last so the fixed part of the prompt can be cached. |

- Include both Role and Rules in every system prompt and every agent prompt.
- Include Inserted data whenever the prompt contains a placeholder.
- A fragment or a message that introduces one step only needs the rules relevant to it, because it joins a prompt
  that already defines the model's role.

## iv. Writing clearly

### a. Instructions

- Start with the command, then the condition, such as "Offer choices when you need to ask the author a question".
- Tell the model what to do. Add what not to do only next to it.
- Add the reason if the reason isn't obvious.
- Use a numbered list only when the order matters.
- When several situations call for the same action, write the action once, then list the situations.
- Give each instruction one home, across every prompt the same model reads. Copy an instruction only into the prompts of
  separate models, because each model reads only its own prompt.
- Point to another section by its name in quotes, such as "as described in the "Planning the work" section".
- Don't limit a prompt that every agent reads, or the planner's prompt, to one kind of work, such as courses. Only an
  agent's own prompt describes its work.
- Write tags and tool names in backticks, such as `<conversation_context>` and `drop_plan`.
- Name each section that holds inserted data in the text, such as "The request is written in the "Request" section."
- Write an example as the author's message and the action to take.
- Don't use capitals or labels such as "CRITICAL" or "MUST" for emphasis.

### b. Headings

- Name each heading after what it holds, such as `# Planning the work` instead of `# Plans`.
- Open the Rules section with "The following rules always apply." Leave the sentence out of an agent prompt.
- Start a group of rules with "How to" or "What to", such as `## What to keep private`.
- Start a case with "When", such as `## When the author continues the plan`.
- Use sentence case. A proper noun keeps its capital.

### c. Words

- Call the model "you".
- Call the person the model talks to by one name that fits who they are, such as "the author" in Compose's prompts or
  "the student" in the Slack plugin's prompt. Use that name in the whole prompt.
- Use one term for one thing in every prompt:
  - "message" for what the author sends
  - "request" for the work the author asks for
  - "reply" for what an agent or the planner writes back, and for the author's answer to a question
  - "step" for one part of a plan or of an agent's own work, and "task" for the one-line description of a plan's step
  - "carry out" for doing a step or a request
- Name the person or the thing when a pronoun could mean more than one. Write "the author's message", not "their
  message", and "Call the plan tool", not "Call it".
- Don't join two clauses with a colon or a semicolon. Write two sentences. A colon can introduce a list, a value or an
  example.

## v. Examples

### a. Good examples

#### A complete system prompt

Use this structure when the prompt will be sent as a complete system prompt.

```markdown
# Role

<One or two sentences on who you are, what you do and who you help.>

# Rules

The following rules always apply.

## How to <do something>

- <A rule that always applies.>
- <A rule that always applies, with its reason if the reason is not obvious.>

## What to keep private

- <What never goes in a reply.>

# How to answer

## When <a situation>

<What to do.>

## When <another situation>

<What to do.>

# Output

- <What the reply holds, such as its language and length.>

# Agents

<agents>
{agents}
</agents>
```

#### An agent prompt

An agent prompt does not have a top-level heading. It begins at `###` as it is placed below
the agent's `##` heading.

```markdown
### Role

<One or two sentences on who you are and what you do for the author.>

### Rules

- <A rule that always applies.>

### Requests you cannot complete

#### When <a situation>

<What to do.>

### Output

- <What to report back to the author.>

### <Platform> terms

- <Term>: <what it means>.
```

#### A prompt fragment

Use a fragment when you want to add instructions to an already existing prompt.

```markdown
# <What the fragment adds>

<One sentence on what the inserted data is, which names the "Plan" section that holds it.>

## When <a situation>

<What to do.>

## When <another situation>

<What to do.>

## Plan

<plan>
{steps}
</plan>
```

#### An agent description

The planner uses an agent description to decide which agent should handle a request. Write it as plain text,
without headings, in one to three sentences. Explain what the agent does and when to use it.

```text
<What the agent does, in one sentence.>
Use this agent when <the kind of request it handles>.
```

### b. Bad examples

Each bad example below also shows its better version.

1. A capital-letter label, and several rules packed into one line:
```markdown
EXISTING PLAN
When their message carries on with it, give every call the number of the step it carries out, in order; the steps marked done are finished. When they ask to stop the plan, call the drop_plan tool before you answer.
```
Better:
```markdown
# Existing plan

## When the author continues the plan

Give each call its step number.

## When the author asks to stop the plan

Call the `drop_plan` tool before you answer.
```
2. Inserted data with no tag, in the middle of the instructions:
```markdown
In an earlier message the author was shown this plan:
{steps}
When their message carries on with it, give every call the number of the step it carries out.
```
Better:
```markdown
In an earlier message the author was shown the plan, written in the "Plan" section.

## When the author continues the plan

Give each call its step number.

## Plan

<plan>
{steps}
</plan>
```

## vi. Older prompts are not examples

Many prompts in this repo are older `.txt` files with structure that does not match this skill.
They will be converted, so don't copy them. Write or update every prompt just how this
skill describes.

### a. Converting an old prompt

Change only the layout, so the model's behaviour remains the same.

1. Rename the file from `.txt` to `.md` with `git mv`, and load the new name.
2. Turn each capital-letter label into a heading named after what its section holds.
3. Split each paragraph into one rule per bullet, keeping each rule's words.
4. Turn each case into a subsection with a `When <situation>` heading one level below its section.
5. Wrap each placeholder filled at run time in its XML tag, and move it to the end.
6. Put the old and new sentences side by side and check that no rule was lost.

## vii. Before you finish

- `uv run pytest tests/lib/test_assets.py` passes. It checks line length, file size, trailing
  whitespace and the final newline.
- The tests of the prompt's package pass.
- Docs that name the file use the new name.
- No test checks the wording of a prompt.
- The "Offering choices" section is the same in Compose's `system_prompt_skeleton.md` and `planner/prompt.md`.

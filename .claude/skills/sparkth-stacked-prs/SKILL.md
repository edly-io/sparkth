---
name: sparkth-stacked-prs
description: Use when splitting work into a stack of pull requests in Sparkth. This is a guide for the Sparkth conventions on when to stack, how to plan the stack and how to describe its pull requests.
---

# Stacked Pull Requests
A stack is an ordered list of branches, each built on the one below it. Every branch has one pull request (PR), whose
base is the branch below it, so a reviewer sees only the change of that branch.

To write the commits, the title and the description of each PR, use the `sparkth-creating-pr` skill. To create, update
or sync a stack, use the `gh-stack` skill.

## 1. When to Stack
A PR changes at most 10 files. Work that changes more is split into a stack.

- ALWAYS count the changed files before opening a PR or adding to it, with `git diff <base> --stat`. Renames and tests
  count.
- A PR whose extra files carry only mechanical changes, e.g an import or a path, can stay whole. Ask the user first.
- Work that is not related to the stack NEVER goes in the stack. It gets its own branch from `main`.

## 2. Planning the Stack
ALWAYS settle the branches, and every name, path and module layout, before writing the first PR.

### i. Order
A branch holds one logical change, and a change goes below every branch that depends on it. The following order
works for most stacks:

| Position | What the PR does                                            |
|----------|-------------------------------------------------------------|
| 1        | A refactor that makes room, with no change in behaviour.    |
| 2        | Adds the new code in its final form, beside the old code.   |
| 3        | Moves every caller to the new code.                         |
| 4        | Deletes the old code.                                       |

Shared code goes in one PR and its use by the plugins in the next.

### ii. Rules
- Every PR MUST pass CI on its own.
- NEVER add a name, a path, a file or a signature that a later PR of the stack renames, moves or deletes. Every PR
  goes straight to the final shape. A later PR only removes code that already exists on `main`.
- Documentation for a change in behaviour goes in the PR that changes the behaviour.
- A docstring describes what the code does on its own branch. NEVER describe behaviour that a later PR adds.
- When a name changes after the PRs are open, rebuild the stack. NEVER add a rename PR on top.

## 3. Describing the PRs
- A description covers only what its own PR changes.
- NEVER write the position of the PR in the stack, e.g "Third of a stack".
- NEVER mention what a later PR does, e.g "The next pull request makes X".
- ONLY the last PR of the stack closes the issue or work item. Every other PR links it with `Part of`, as the
  `sparkth-creating-pr` skill describes.

## 4. Review Comments
- A fix for a review comment goes in the branch the comment is on, and is then carried up the stack.
- When a reviewer asks for a change that is too broad for the PR, add it as a new PR on top of the stack right away.
  NEVER park it in a ticket.

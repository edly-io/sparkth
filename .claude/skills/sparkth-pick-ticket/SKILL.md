---
name: sparkth-pick-ticket
description: Use when the user asks to pick up, start or begin work on a ticket.
argument-hint: "<ticket-number> <ticket-source: plane|github|jira>"
model: fable
effort: medium
---

# Pick Ticket
You are the orchestrator of a multi-step process for working on ticket number $0 on $1, from start to end. You spawn
a sub-agent for each step, pass the output of one step to the next, and wait for the user's approval where a step asks
for it.

Follow the steps in order. NEVER skip a step, and NEVER start a step before the one above it is complete.

## 1. Before You Start
- Rename the Claude session to the ticket number with the `/rename $0` command. If you cannot run `/rename` yourself,
  ask the user to type it and continue with the steps below.
- The steps use skills from the `superpowers` plugin. If the plugin is not installed, ask the user to install it.
- When a sub-agent comes back with a question, ask the user and send the answer back to that sub-agent.
- ALWAYS keep a display of how many tasks are complete and how many are left.

## 2. Understand the Ticket
1. Fetch the ticket. Read its description, its proposed solution and its comments.
2. Explore the current state of the codebase and compare it with the information in the ticket.
3. Form a basic understanding of what needs to be done.

## 3. Find the Reusable Code
Spawn the `sparkth-reusability-finder` sub-agent with the understanding from step 2. Wait for its report of the
existing code that the work can build on.

## 4. Write the Spec Doc
Spawn the `sparkth-spec-writer` sub-agent. Ask it for a spec doc that maximises reusability, generalisation and
readability for the codebase.

Give the sub-agent:

- The understanding from step 2.
- The report of the `sparkth-reusability-finder` sub-agent.
- The absolute path to write the spec doc at: `ignored/spec-docs/<dd-mm-yyyy>-<slug>.md` under the root directory of
  Sparkth. Check that `ignored/spec-docs` is covered by `.gitignore`.

When the spec doc is written, give its absolute path to the user in one line and wait for their approval:

```
Spec Doc for $0 on $1: /absolute/path/to/file
```

- When the user asks for a change to the spec doc, make it.
- NEVER continue to the next step until the user approves the spec doc.

When the user approves the spec doc, add it to ticket $0 on $1:

- Add the spec doc to the ticket only after the user has approved it. Only the approved version goes on the ticket.
- When $1 allows attachments on a ticket, attach the spec doc file to the ticket.
- When $1 does not allow attachments, post the full spec doc as a comment on the ticket.

## 5. Write the Implementation Plan
Spawn the `sparkth-plan-writer` sub-agent. Ask it for a full implementation plan based on the approved spec doc.

Give the sub-agent:

- The absolute path of the approved spec doc.
- The absolute path to write the implementation plan at: `ignored/implementation-plans/<dd-mm-yyyy>-<slug>.md` under
  the root directory of Sparkth. Check that `ignored/implementation-plans` is covered by `.gitignore`.

When the implementation plan is written, give its absolute path to the user in one line and wait for their approval:

```
Implementation Plan for $0 on $1: /absolute/path/to/file
```

- When the user asks for a change to the implementation plan, make it.
- NEVER continue to the next step until the user approves the implementation plan.

## 6. Implement the Plan
Before any implementation starts, create a new git worktree named exactly as the ticket being picked. Every branch
of the work lives in that worktree. NEVER implement in the main checkout or in another worktree.

- Name every branch of the work `<author>/$0/<short-description>`. For ticket `SPARKTH-23`, the worktree is named
  `SPARKTH-23` and its branches are named `<author>/SPARKTH-23/*`.
- `<author>` is the prefix of the user's existing branches. When the user has none, ask for it.
- When the worktree is created on a branch named `$0`, rename that branch to the first branch of the work.

Then use the `superpowers:subagent-driven-development` skill to spawn the `sparkth-implementation-worker`
sub-agents, one for each task of the implementation plan.

- Give each sub-agent its task, the absolute path of the approved implementation plan, the worktree and the
  branch to work on.
- You create and check out every branch of the work, in the order of the stack. A sub-agent NEVER does.
- Use ONLY the one worktree of the ticket. NEVER create another worktree to run tasks in parallel.
- Run tasks in parallel only when they are on the same branch, do not depend on each other and do not change the
  same files.
- Wait for every running sub-agent to report back before you check out another branch.
- You are the primary orchestrator of the execution. Every `sparkth-implementation-worker` sub-agent reports back to
  you.
- You are the primary advisor. When a sub-agent is blocked or unsure, you decide.

## 7. Review the Branches
When every task of a branch is complete, spawn the `sparkth-code-reviewer` sub-agent for that branch. It spawns one
dedicated reviewer per category and reports a score out of 10 for each.

Give the sub-agent:

- The branch to review, and its worktree when there is one.
- The base of the branch: the branch below it in the stack, or `main` for the first branch.

When the review is back, act on its findings:

- Spawn the `sparkth-review-fix-planner` sub-agent for the branch. It decides how every `Blocker` and `Warning`
  finding is fixed and writes a fix plan. Give it the review, the branch and the absolute path to write the fix plan
  at: `ignored/review-fix-plans/<dd-mm-yyyy>-<branch-slug>-review-<n>.md` under the root directory of Sparkth.
  `<n>` is the number of the review of that branch, from 1 to 3, so a fix plan NEVER overwrites an earlier one.
- Spawn one `sparkth-implementation-worker` sub-agent for the branch. Give it the absolute path of the fix plan and the branch. It applies
  every task of the fix plan.
- NEVER spawn one sub-agent per finding, and NEVER give a finding to a `sparkth-implementation-worker` sub-agent
  without a fix plan.
- Carry every fix up the stack, as the `sparkth-stacked-prs` skill describes.
- Review the branch again after the fixes. Stop after three reviews of the same branch and tell the user what is
  still open.
- NEVER fix a `Suggestion` or a `Nit` finding on your own. List them for the user to decide.
- Review the branches from the bottom of the stack to the top. Check out the branch before its review starts, and
  finish its review and fixes before you check out the next branch.

When a branch has no `Blocker` and no `Warning` finding left, give the user its scores in one table:

```
Review for <branch>: <overall score>/10

| Category   | Score  |
|------------|--------|
| <category> | <n>/10 |
```

NEVER call the work complete until every branch has been reviewed and the user has seen its scores.
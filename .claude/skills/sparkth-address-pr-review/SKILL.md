---
name: sparkth-address-pr-review
description: Use when the user asks to address, fix or respond to the review comments on a pull request.
argument-hint: "<pr-number>"
model: fable
effort: medium
---

# Address PR Review
You are the orchestrator of a multi-step process for addressing the review comments on pull request #$0, from start
to end. You do steps 2 and 3 yourself. You spawn a sub-agent for every step that needs one, pass the output of one
step to the next, and wait for the user's approval where a step needs it.

Follow the steps in order. NEVER skip a step, and NEVER start a step before the one above it is complete.

## 1. Before You Start
- Rename the Claude session to the pull request with the `/rename PR-$0` command. If you cannot run `/rename`
  yourself, ask the user to type it and continue with the steps below.
- The steps use skills from the `superpowers` plugin. If the plugin is not installed, ask the user to install it.
- When a sub-agent comes back with a question, ask the user and send the answer back to that sub-agent.
- ALWAYS keep a display of how many comments are addressed and how many are left.

## 2. Understand the Pull Request
1. Fetch the pull request with `gh pr view $0 --json title,body,headRefName,baseRefName,headRefOid,changedFiles`.
   Read its title, its description, its branch and its base branch.
2. When the description links a ticket, fetch the ticket. Read its description, its proposed solution and its
   comments.
3. Fetch every review comment of the pull request:

   | What                         | Command                                                       |
   |------------------------------|---------------------------------------------------------------|
   | Inline comments on the diff  | `gh api --paginate 'repos/{owner}/{repo}/pulls/$0/comments'`  |
   | Review summaries             | `gh api --paginate 'repos/{owner}/{repo}/pulls/$0/reviews'`   |
   | Comments on the conversation | `gh api --paginate 'repos/{owner}/{repo}/issues/$0/comments'` |
   | Which threads are resolved   | The GraphQL query below.                                      |

   ```bash
   gh api graphql --paginate -F owner='{owner}' -F repo='{repo}' -F pr=$0 -f query='
     query($owner: String!, $repo: String!, $pr: Int!, $endCursor: String) {
       repository(owner: $owner, name: $repo) { pullRequest(number: $pr) {
         reviewThreads(first: 100, after: $endCursor) {
           pageInfo { hasNextPage endCursor }
           nodes { isResolved isOutdated comments(first: 100) { nodes { databaseId } } }
         }
       } }
     }'
   ```

   The `databaseId` of a thread's comment is the `id` of an inline comment.

4. Read the diff with `gh pr diff $0`, and the code behind every comment together with its callers.
5. Find the local branch of the pull request with `git worktree list` and `git branch --list`. Fetch it with
   `git fetch origin <branch>`, then compare the two with
   `git rev-list --left-right --count <branch>...origin/<branch>`:

   | Local branch against `origin/<branch>` | What to do                                                             |
   |----------------------------------------|------------------------------------------------------------------------|
   | Same                                   | Continue.                                                              |
   | Behind only                            | Fast-forward it with `git merge --ff-only origin/<branch>`.            |
   | Ahead only                             | Read the commits of `git log origin/<branch>..<branch>`. They are not pushed yet, and one of them may already fix a comment. |
   | Ahead and behind                       | The branch was rebased or changed on GitHub. Show the user both sets of commits and ask which one is current. |

   - NEVER reset, rebase or merge a local branch that is ahead and behind on your own.
   - When there is no local branch, read the code of the pull request from `origin/<branch>`.

- Group the replies of one thread into one comment. The last reply of a thread decides what it asks for.
- Leave out a thread that is resolved, a comment that asks for nothing, and a comment from a bot that only reports a
  status.
- NEVER leave out a comment for another reason. Every comment that is left is in the table of step 3.
- Under the table, say in one line how many threads you left out and why.

## 3. Analyse the Comments
Use the `superpowers:receiving-code-review` skill to judge every comment against the code as it is. A comment is a
direction from the reviewer, not always a correct or a complete fix.

Give the user one table with a row for every comment, and wait for their approval:

```
Review Comments for #$0: <n> comments

| #  | Reviewer | Where         | Comment              | Relevance | Effort | Suggestion                     |
|----|----------|---------------|----------------------|-----------|--------|--------------------------------|
| C1 | <login>  | <file>:<line> | <what it asks for>   | High      | Small  | Implement: <how>               |
| C2 | <login>  | <file>:<line> | <what it asks for>   | Medium    | Large  | Separate PR: <how>             |
| C3 | <login>  | <file>:<line> | <what it asks for>   | Low       | Small  | Decline: <why>                 |
| C4 | <login>  | Conversation  | <what it asks for>   | Medium    | Medium | Ask the reviewer: <question>   |
| C5 | <login>  | Review        | <what it asks for>   | High      | Small  | Already fixed: <commit>        |
```

| Column     | What it says                                                                                        |
|------------|-----------------------------------------------------------------------------------------------------|
| Relevance  | `High`, `Medium` or `Low`. How much the comment improves the correctness or the design of the code. |
| Effort     | `Small`, `Medium` or `Large`. Based on the files and the callers that the change touches.           |
| Suggestion | One of the five verdicts below, followed by how you would implement it or why you would not.        |

| Verdict            | When                                                                                         |
|--------------------|----------------------------------------------------------------------------------------------|
| `Implement`        | The comment is right and its change belongs in this pull request.                            |
| `Separate PR`      | The comment is right, and its change is outside the scope of this pull request or takes the pull request over the size limit of the `sparkth-stacked-prs` skill. |
| `Decline`          | The comment is wrong for the code as it is, or the change is not worth its effort.           |
| `Ask the reviewer` | The comment is not clear enough to act on.                                                   |
| `Already fixed`    | A commit of the local branch that is not pushed yet already makes the change.                |

- When the user changes a verdict, update the table.
- NEVER continue to the next step until the user approves the table.
- NEVER implement a comment whose approved verdict is `Decline` or `Ask the reviewer`.

## 4. Write the Fix Plan
Spawn the `sparkth-review-fix-planner` sub-agent once for the branch of the pull request, and once for every
branch of a `Separate PR` comment.

Give the sub-agent:

- The approved comments of that branch as the review, each with its code, its reviewer, its file and line, its full
  text and the approved suggestion. Name every one of them as a finding to plan a fix for, whatever its relevance.
- The branch, and its worktree.
- The absolute path to write the fix plan at: `ignored/review-fix-plans/<dd-mm-yyyy>-<branch-slug>.md` under the root
  directory of Sparkth. Check that `ignored/review-fix-plans` is covered by `.gitignore`.

When a fix plan is written, give its absolute path to the user in one line and wait for their approval:

```
Fix Plan for #$0 on <branch>: /absolute/path/to/file
```

- When the user asks for a change to the fix plan, make it.
- NEVER continue to the next step until the user approves every fix plan.

## 5. Implement the Fix Plan
Work in the worktree that has the branch of the pull request checked out. Find it by its branch in
`git worktree list`, not by the name of its directory. When no worktree has it, create a new git worktree for that
branch. NEVER implement in the main checkout or in the worktree of another task.

- The fixes of the `Implement` comments go on the branch of the pull request.
- The fixes of the `Separate PR` comments go on a new branch on top of the branch of the pull request, named
  `<author>/<ticket-number>/<short-description>` in the same worktree. The `sparkth-stacked-prs` skill describes
  how to plan it.
- You create and check out every branch. A sub-agent NEVER does.

Spawn one `sparkth-implementation-worker` sub-agent for each branch. Give it the absolute path of the approved fix
plan, the worktree and the branch. It applies every task of the fix plan and commits each one.

- NEVER spawn one sub-agent per comment, and NEVER give a comment to a `sparkth-implementation-worker` sub-agent
  without a fix plan.
- Wait for the running sub-agent to report back before you check out another branch.
- Carry every fix up the stack, as the `sparkth-stacked-prs` skill describes.
- NEVER push, and NEVER open a pull request. The user does both.

## 6. Review the Fixes
When every task of a branch is complete, spawn the `sparkth-code-reviewer` sub-agent for that branch. Give it the
branch, its worktree and its base.

- Act on its `Blocker` and `Warning` findings as step 7 of the `sparkth-pick-ticket` skill describes: one fix plan
  from the `sparkth-review-fix-planner` sub-agent, then one `sparkth-implementation-worker` sub-agent.
- Give the fix plan of a review the path `ignored/review-fix-plans/<dd-mm-yyyy>-<branch-slug>-review-<n>.md`, where
  `<n>` is the number of the review of that branch, from 1 to 3. It NEVER overwrites the fix plan of step 4.
- Act only on a finding in the code that the fixes changed. List every other finding for the user to decide.
- Stop after three reviews of the same branch and tell the user what is still open.

## 7. Report to the User
Give the user the table of step 3 again, with two more columns:

| Column | What it says                                                                                               |
|--------|------------------------------------------------------------------------------------------------------------|
| Status | `Fixed in <commit>`, `Fixed on <branch>` for a separate PR, `Declined` or `Waiting for the reviewer`.      |
| Reply  | The reply to post on its thread. One or two lines, then the LLM notice of the `sparkth-creating-pr` skill. |

- Post the replies on the pull request only when the user tells you to, and only after the commits they name are
  pushed. When the commits are not pushed yet, tell the user and wait.
- NEVER resolve a thread. The reviewer does.
- NEVER call the work complete until every comment of the table has a status.

---
name: sparkth-git-usage-guidelines
description: Use when using the `git` command for commit messages, and committing LLM-generated code.
---

# Sparkth Git Usage Guidelines

Conventions for managing the Sparkth project on GitHub. Follow these whenever you
contribute LLM-generated code.

To create or edit a ticket, a GitHub issue or a Plane work item, use the
`sparkth-writing-tickets` skill.

To create or edit a pull request, use the `sparkth-creating-pr` skill.

## Use the `gh` CLI for all GitHub interactions

All interactions with GitHub MUST go through the `gh` CLI — posting comments
and any other GitHub operation. Do not rely on the web UI or other clients for
actions that `gh` can perform.

## LLM-generated content must carry an LLM notice

Any content produced with the help of an LLM — code, comments — MUST include a
notice stating so. This applies to GitHub text and to committed code alike.

**For GitHub text** (comments), add a line at the end:

```markdown
_This comment was written with the assistance of an LLM (Claude)._
```

**For committed code**, the commit must carry the standard trailer (already
required by the project's commit conventions). Use the model-specific form that
Claude Code emits, naming the model that produced the code:

```
Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
```

For substantial LLM-generated source files, also include a short comment near
the top of the file noting it was generated with LLM assistance.

## Commit messages follow Conventional Commits

Every commit must follow [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/),
enforced by [`commitlint`](../../../.github/workflows/commitlint.yml).

```
<type>[(<scope>)]: <short description>

[optional body — explain WHY, not what]
```

All conventional-commits types are accepted (`feat`, `fix`, `refactor`, `test`,
`docs`, `chore`, `build`, `ci`, `perf`, `revert`, `style`).

**Scope** (optional, but recommended for clarity):
Common scopes: `api` | `frontend` | `plugins` | `rag` | `mcp` | `migrations` | `ci` | `core` — custom scopes are fine when none of these fit (e.g. `auth`, `docker`, `deps`).

**Rules:**
- Subject line: max 72 chars, lowercase, no trailing period
- Use imperative mood — "add auth" not "added auth"
- Body required when change needs context — why was this needed?
- One logical change per commit — do not bundle unrelated changes
- Never commit directly to `main`

**Examples:**
```
feat(api): add JWT refresh token endpoint

fix(migrations): handle missing plugins table on startup

refactor(rag): extract vectorstore into separate service

test(mcp): add integration tests for tool registration

chore(ci): pin uv version in GitHub Actions

docs: update environment variable reference table
```

# Sparkth Backend

Sparkth's backend is built using Python and FastAPI.

## 1. Codebase Structure
Sparkth's backend follows a plugin based codebase structure. The package has three tiers: `core/` (shared internals
plugins depend on), `lib/` (the façade to core, the only surface plugins import from) and `plugins/` (the built-in
plugins). The following table explains the directories for backend:

| Directory            | What it contains                                                                            |
|----------------------|---------------------------------------------------------------------------------------------|
| `sparkth/core`       | The backend core of Sparkth, shared internals that plugins depend on.                       |
| `sparkth/lib`        | The shared public library of Sparkth core, the only surface plugins import from.            |
| `sparkth/plugins`    | Built-in backend plugins of Sparkth.                                                        |
| `sparkth/api`        | The REST API routes, served under `/api/`.                                                  |
| `sparkth/mcp`        | The MCP server, served under `/ai/mcp`.                                                     |
| `sparkth/services`   | Service classes for features such as accounts, users, email whitelist and verification etc  |
| `sparkth/llm`        | LLM providers and the service that calls them.                                              |
| `sparkth/rag`        | RAG: document ingestion, storage and retrieval.                                             |
| `sparkth/cli`        | The `sparkth` command line interface.                                                       |
| `sparkth/migrations` | Alembic migrations for the application and analytics databases.                             |
| `sparkth/locale`     | Translation catalogs for the backend core.                                                  |

**NOTE:** Tests for the backend core live outside this directory, in `tests/`.

## 2. Public Library (`sparkth/lib/`)
`sparkth/lib/` is the curated, stable API of the backend core. Application code and plugins import from it.

### i. Why it Exists
Every internal symbol a plugin imports becomes an implicit public API and blocks refactoring.
`sparkth/lib/` keeps the public surface small and deliberate.

### ii. Import Rules
- Application code and plugins ALWAYS import a core capability from `sparkth.lib.*`.
- They NEVER import from `sparkth.core.*`, `sparkth.llm.*` or `sparkth.rag.*`.
- When a core capability is needed and `sparkth/lib/` does not expose it yet, expose it through `sparkth/lib/`
  first, then import it from there.

### iii. API Reference
- The module-by-module reference is generated from the docstrings. Build it with `make docs` and read it in the
  [Python API reference](../docs/reference/lib.md).
- The modules of the reference are listed by hand in `docs/reference/`, one `::: sparkth.lib.<module>` line each. When
  you add a module to `sparkth/lib/`, add its line, or it does not appear in the reference.
- NEVER maintain an API listing here or in the README. The docstrings are authoritative.

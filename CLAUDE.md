# Sparkth

AI-first, open-source learning platform by Edly. Provides a unified framework for course generation with integrated AI capabilities exposed via a Model Context Protocol (MCP) server.

## 1. Key Directories

The key directories for Sparkth are listed below. To get deeper understanding of any directory, read its `CLAUDE.md`.

| Directory   | What it contains                |
|-------------|---------------------------------|
| `sparkth/`  | The Sparkth backend.            |
| `frontend/` | The Sparkth frontend.           |
| `tests/`    | Tests for Sparkth backend.      |
| `docs/`     | The documentation for Sparkth.  |

## 2. Key API Endpoints

| Endpoint  | What it is                            |
|-----------|---------------------------------------|
| `/api/`   | Sparkth REST API.                     |
| `/ai/mcp` | Sparkth MCP server.                   |
| `/docs`   | Sparkth REST API docs (Swagger UI).   |


## 3. Essential Commands

All commands for Sparkth are defined in the `Makefile` at the root of the repository. Read it to find the command
for a task, or run `make help` for the full list of targets with a description of each.

## 4. Environment Setup

Sparkth reads its environment variables from two files:

| File         | In git | What it contains                                                                    |
|--------------|--------|-------------------------------------------------------------------------------------|
| `.env`       | Yes    | Every variable, with a comment and a working dev default.                           |
| `.env.local` | No     | Sensitive credentials, e.g Google OAuth and Slack, and local overrides.             |

- `.env.local` takes precedence over `.env`. Both the native backend and `docker compose` read it.
- The dev defaults in `.env` are localhost-first. They point at the backing services that `docker-compose.yml`
  publishes.
- The production checklist at the top of `.env` lists the values that must change before deploying.
- CI uses `DATABASE_URL=sqlite+aiosqlite:///./test.db`. Sparkth backend tests always run against SQLite.

### i. Source of Truth
`.env` is ALWAYS the source of truth for the full, current list of variables and their dev defaults. It MUST have
complete, up-to-date information about every variable the application needs.

NEVER duplicate the list of variables in another file. Read it in `.env`.

### ii. Adding a New Environment Variable

| Kind of variable                                         | Where it goes                                           |
|----------------------------------------------------------|---------------------------------------------------------|
| Non-sensitive                                            | `.env`, with an appropriate dev default value.          |
| Sensitive, e.g an API key, an OAuth secret or a password | `.env.local`, with a reference to it in `.env`.         |

##### Important instructions:
- The reference to a sensitive variable goes in the `# !! MUST change in production !!` comment block at the top of
  `.env`, so developers know that it exists and where to set it.
- NEVER add a variable only to `.env.local` without a corresponding reference in `.env`.

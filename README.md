# Sparkth

Sparkth is a free, open source, extensible, science-driven, AI-first learning platform. It is under active development by
[Edly](https://edly.io).

## Public Endpoints

Sparkth is hosted at [https://sparkth.edly.space](https://sparkth.edly.space) with the following endpoints:

| Endpoint | URL |
| -------- | --- |
| MCP Server | https://sparkth.edly.space/ai/mcp |
| REST API | https://sparkth.edly.space/api/ |
| Swagger UI | https://sparkth.edly.space/docs |
| ReDoc | https://sparkth.edly.space/redoc |

## Documentation

The published documentation is at **[edly-io.github.io/sparkth](https://edly-io.github.io/sparkth/)**.
It covers configuration, user management, the backend and frontend plugin guides, the
permissions model, and the Python API reference generated from the code's docstrings.

To build it locally with mkdocs:

```bash
make docs        # build the site to site/
make docs.serve  # live-preview at http://127.0.0.1:8000
```

The REST API is served interactively by the running backend at `/docs` (Swagger) and
`/redoc`.

## Development

To run Sparkth on your machine, follow the [setup guide](docs/guides/setup.md). It covers what to install, how to
start the backend and the frontend, and how to create your first user.

### End-to-end tests

Playwright end-to-end tests live in `frontend/e2e-tests/` (the vitest unit suite is the
separate `frontend/tests/` mirror). They run against their own
ephemeral SQLite database, created fresh and deleted on every run, so they never
touch your dev Postgres data. The run starts and stops a throwaway backend (on
port 7727) and the frontend for you.

Install the browsers once:

    make test.e2e.install

Then, with the backing services up (`make services.up`, for Mailpit and Redis)
and your dev backend stopped (the run owns port 7727):

    make test.e2e            # headless
    make test.e2e.ui         # interactive UI mode

### Local MCP Endpoint

The MCP server is served over HTTP by the running backend. When running the API server
locally, it is available at:

```
http://127.0.0.1:7727/ai/mcp
```

This allows Claude and other MCP-compatible clients to connect to the MCP server via HTTP.

### API Documentation

Once the server is running, you can access the interactive API documentation locally:

* **Swagger UI:** [http://127.0.0.1:7727/docs](http://127.0.0.1:7727/docs)
    * *Best for testing endpoints interactively.*
* **ReDoc:** [http://127.0.0.1:7727/redoc](http://127.0.0.1:7727/redoc)
    * *Best for reading documentation structure.*

### Integrating with Claude Desktop

The Sparkth MCP server is served over HTTP by the running backend at `/ai/mcp`
(e.g. `http://127.0.0.1:7727/ai/mcp`). Start the backend first (`make backend.up.dev`),
then bridge Claude Desktop to it with [`mcp-remote`](https://www.npmjs.com/package/mcp-remote).

Edit the Claude configuration file:

```
# macOS
~/Library/Application\ Support/Claude/claude_desktop_config.json
# Windows
%APPDATA%\Claude\claude_desktop_config.json
# Linux
~/.config/Claude/claude_desktop_config.json
```

Add the Sparkth MCP server configuration:
```json
{
  "mcpServers": {
    "Sparkth": {
      "command": "npx",
      "args": [
        "mcp-remote",
        "http://127.0.0.1:7727/ai/mcp"
      ]
    }
  }
}
```

> Note: You may need to put the full path to the `npx` executable in the command field. You can get this by running `which npx` on macOS/Linux or `where npx` on Windows.

Restart Claude Desktop. Ensure that the "Sparkth" tools appear in the "Search and tools" menu. Then start a new chat and generate a course:

> Use Sparkth to generate a very short course (~1 hour) on the literary merits of Hamlet, by Shakespeare.

Sparkth will generate a prompt that will help Claude generate this course.

## Dev deployment

A self-contained single-host dev deployment lives in
[`docker-compose.dev.yml`](docker-compose.dev.yml): an nginx reverse proxy, the Sparkth
application (with the frontend bundled), TimescaleDB/Postgres (hosting both the app and
analytics databases), and Redis. Every service loads `.env` and then `.env.local` (later entries win);
`.env.local` is mandatory, and compose fails to start without it.

1. Complete the "MUST change in production" checklist at the top of `.env`, placing the
   overrides in `.env.local` (git-ignored). Point the connection URLs at the bundled
   containers, using the same password as `POSTGRES_PASSWORD`:

   ```bash
   DATABASE_URL=postgresql://sparkth:<POSTGRES_PASSWORD>@db:5432/sparkth
   ANALYTICS_DATABASE_URL=postgresql://sparkth:<POSTGRES_PASSWORD>@db:5432/sparkth_analytics
   REDIS_URL=redis://redis:6379
   ```

   The bundled nginx is one proxy hop, so also set `TRUSTED_PROXY_HOPS=1`, and point
   `FRONTEND_BASE_URL` and the `*_REDIRECT_URI` values at the public address nginx serves
   (e.g. `http://<server-ip>` until a domain and certificate exist).

2. Let compose pull `ghcr.io/edly-io/sparkth:main` from GHCR, the image built from the
   `main` branch, or set `SPARKTH_TAG` to a release tag (e.g. `v0.2.0`) to pin a release.
   The `dev` and `qa` tags name the builds the dev and QA VMs run.
   To run a local build instead, build it with `make docker.build`, which tags it `latest`,
   and set `SPARKTH_TAG=latest`.
3. Start the stack:

   ```bash
   docker compose -f docker-compose.dev.yml up -d
   ```

4. Apply database migrations, on first start and after every upgrade. One command
   applies both Alembic lineages (app and analytics) and backfills TimescaleDB
   continuous aggregates (idempotent):

   ```bash
   docker compose -f docker-compose.dev.yml run --rm sparkth python -m sparkth.cli.main migrate
   ```

nginx serves the app on port 80 and forwards everything to the app container, without
buffering, so streamed LLM responses and the MCP endpoint work through it
([`docker/nginx/conf.d/sparkth.conf`](docker/nginx/conf.d/sparkth.conf)). The app's own
port 7727 is bound to `127.0.0.1` so clients cannot bypass the proxy
(`SPARKTH_HTTP_BIND` and `SPARKTH_HTTP_PORT` to change). Port 443 is published but
unused until TLS is set up: once a domain points at the server, follow
[`docker/nginx/sparkth-ssl.conf.example`](docker/nginx/sparkth-ssl.conf.example) to issue a
Let's Encrypt certificate and switch nginx to HTTPS (certificates live in the git-ignored
`docker/nginx/certbot/`). If another load balancer sits in front of nginx, raise
`TRUSTED_PROXY_HOPS` to match. When that load balancer terminates TLS, it must send
`X-Forwarded-Proto` (nginx passes it to the app, which builds its HTTPS URLs from it) and
forward WebSocket upgrades (the `Upgrade` and `Connection` headers over HTTP/1.1), which
PXC activities need. Email is not part of the stack: point `SMTP_*` at a real
provider such as AWS SES. Production runs the same image, published to GHCR by CI, under
Kubernetes.

### Continuous deployment to a dev VM

[`deploy-dev.yml`](.github/workflows/deploy-dev.yml) redeploys a single-host stack every
time the image workflow publishes `ghcr.io/edly-io/sparkth:main`. It runs on a self-hosted
runner on the VM, resets the checkout to the published commit, writes `.env.local` from the
`dev` environment's secrets and variables, dumps the databases to `backups/` (the last seven
are kept), runs `migrate` and restarts the stack with `SPARKTH_TAG=main`. Once the app
answers, it points the `dev` image tag at the deployed image, so `dev` always names the build
that last deployed successfully. It can also be started by hand from the Actions tab.

To set up the VM, starting from a working stack as described above:

1. Create a runner user with Docker access and give it the checkout:

   ```bash
   sudo useradd -m -s /bin/bash gh-runner
   sudo usermod -aG docker gh-runner
   sudo chown -R gh-runner:gh-runner /app/sparkth
   ```

2. Under **Settings → Actions → Runners → New self-hosted runner**, follow the download
   steps as `gh-runner`, then register it with the `sparkth-dev` label and install it as a
   service:

   ```bash
   ./config.sh --url https://github.com/edly-io/sparkth --token <TOKEN> \
     --name sparkth-dev-vm --labels sparkth-dev --unattended
   sudo ./svc.sh install gh-runner && sudo ./svc.sh start
   ```

3. Create a `dev` environment under **Settings → Environments**, limited to `main`. If
   the checkout is not at `/app/sparkth`, set the `DEV_DEPLOY_DIR` repository variable.

4. Add the app's environment variables to the `dev` environment, as secrets or variables,
   each name prefixed with `ENV_` (e.g. `ENV_SECRET_KEY`). The next deploy writes them to
   `.env.local` without the prefix. The VM needs `jq`.

The deploy discards edits made on the VM, to `.env.local` or to tracked files in the
checkout. Only this workflow targets the `sparkth-dev` label; keep it that way, and keep
approval required for outside contributors' workflow runs, because this repository is public.

### Promoting a build to a QA VM

[`deploy-qa.yml`](.github/workflows/deploy-qa.yml) copies a build to a second single-host stack,
so QA can test a build that does not change with every merge. Nothing starts it automatically:
run it from the Actions tab, on `main`. A run started from another branch is skipped.

A run promotes the build the dev VM runs. With a version in its `release` input, e.g. `0.4.0`, it
promotes the build of that [release branch](#release-branches) instead.

A run does this, in order:

1. Points the `qa` image tag at the image to promote: the one the `dev` tag names, or the
   `release-<version>` image of the release branch.
2. On a self-hosted runner on the QA VM, resets the checkout to the commit that image was built
   from.
3. Writes `.env.local` from the `qa` environment's secrets and variables.
4. Dumps the databases to `backups/` (the last seven are kept), runs `migrate` and restarts the
   stack with `SPARKTH_TAG=qa`.

The QA VM runs the `qa` tag, and only this workflow moves that tag. A merge to `main` redeploys
the dev VM and leaves QA as it is. Every run promotes a build, including a run made only to apply
a changed secret or variable: give it the same `release` input as the last run to keep QA on the
same build. Until a dev deploy has created the `dev` tag, a run with no `release` input fails
without changing QA. A run for a release branch fails without changing QA when the branch does
not exist, or when the image of its newest commit is not published yet. When the deploy on the VM
fails after the tag has moved, `qa` names a build the VM does not run yet, and running the
workflow again repairs it.

To set up the VM, start from a working stack as described under [Dev deployment](#dev-deployment),
then follow the [dev VM steps](#continuous-deployment-to-a-dev-vm) with these names:

- The runner name is `sparkth-qa-vm` and its label is `sparkth-qa`.
- The environment is `qa`, limited to `main`. If the checkout is not at `/app/sparkth`, set the
  `QA_DEPLOY_DIR` repository variable.
- The `ENV_` values in the `qa` environment are QA's own: its secrets and keys, its public domain
  in `FRONTEND_BASE_URL` and the `*_REDIRECT_URI` values, and `TRUSTED_PROXY_HOPS` for the proxies
  in front of it.

To recreate the containers by hand on the QA VM, name the tag, or compose falls back to `main`:

```bash
SPARKTH_TAG=qa docker compose -f docker-compose.dev.yml up -d
```

As on the dev VM, a run discards edits made on the VM. Only this workflow's deploy job targets the
`sparkth-qa` label; keep it that way, and keep approval required for outside contributors'
workflow runs.

### Release branches

A release branch, `release/<version>`, holds the code of one release while `main` moves on to the
next one. It lets a bug that QA finds be fixed in the release, without the unfinished work that
`main` has gained since.

1. When the work for a release is complete, merge the version bump to `main` and create
   `release/<version>` at that commit, e.g. `release/0.4.0`. The Claude Code skill
   `/sparkth-release <version>` opens the pull request of the version bump and, once you have
   merged it, creates `release/<version>`.
2. Every push to a release branch publishes its image as `release-<version>`. Run **Deploy qa**
   with the version in its `release` input to deploy it to QA.
3. To fix a bug in the release, merge the fix to `main` first, then cherry-pick it to the release
   branch through a pull request. Run **Deploy qa** again once the image is published.
4. To release, push the tag `v<version>` on the newest commit of the release branch, once the
   image of that commit is published and QA has tested it. The tag reuses the `release-<version>`
   image instead of building a new one, so PROD runs the release branch's image. The run fails, and
   nothing is deployed, when that image is not built from the tagged commit. The tag deploys to
   PROD. The Claude Code skill `/sparkth-deploy-prod <version>` checks the release, pushes the tag
   once you confirm, and follows the deploy.

A bug found after a version is released is fixed on a new release branch. In this procedure,
`<version>` is the next patch version, e.g. `0.4.1` after `0.4.0`. Follow steps 2 to 4 with that
version. Step 3 is what brings the fix in, `main` first. These are the differences:

- Create `release/<version>` from the tag of the released version, not from `main`, e.g.
  `release/0.4.1` from `v0.4.0`. Do not continue on the old release branch, because the branch,
  the image and the tag of a release share one version.
- Bump the version on the new release branch, through a pull request: in `pyproject.toml` and
  `frontend/package.json`, then run `make lock` to update `uv.lock`. Do not bump `main`, because
  it may already hold a higher version.
- Before **Deploy qa** runs, QA's database must not be ahead of the release. If QA has run a newer
  build with migrations that the release does not have, `migrate` fails. Before running
  **Deploy qa**, restore the dump in `backups/` from before that newer build was deployed, or
  recreate the database. Only the last seven dumps are kept.
- The tag deploys to PROD unless PROD already runs a higher version.

A push to a release branch does not deploy to the dev VM or to PROD. Protect `release/**` with
the same rules as `main`, so every fix is reviewed and tested.

## Configuration

Runtime configuration is via environment variables in `.env` (committed dev defaults) and
`.env.local` (git-ignored overrides); restart the backend after changing them. See the
[configuration guide](docs/guides/configuration.md) for how to set and update values, the
[configuration reference](docs/reference/configuration.md) for the variables and feature
flags such as `REGISTRATION_ENABLED`, and the
[user management guide](docs/guides/user-management.md) for creating users and resetting
passwords.

## Permissions

Sparkth authorizes actions with a scoped role-based access control (RBAC) model: roles bundle
permissions and are granted at scopes (platform-wide or per-object), to individual users or to
**groups** — flat, named sets of users whose members all inherit the group's role grants, so
bulk access is one grant instead of one assignment per user. Roles and groups are managed
through the REST API under `/api/v1/permissions`; user-role assignment and group membership
are managed via the CLI. See the [permissions guide](docs/guides/permissions.md).

## Audit Trail

Sparkth keeps an append-only audit trail of security-relevant and AI actions: who did what, when,
from where, and with what effect. The implementation lives in `sparkth/core/audit/` with its public
API in `sparkth/lib/audit/`; unlike analytics (emitted from a background task, so a failure
surfaces as a logged error rather than blocking the request), audit writes are fail-closed, so a
mutating or AI action whose audit record cannot be written does not proceed. Every AI tool
execution, on every surface (the MCP server, chat, RAG), is recorded as a `tool.invoked` event
committed before the handler runs plus a `tool.completed` or `tool.failed` outcome event, with
redacted arguments and the model identity that drove the call. Account and credential lifecycle
events are captured too: registration, Google sign-up and account linking, email verification,
every stored LLM API key operation including each decrypted read (`llm_config.key_read`), and
per-user plugin enablement and configuration changes (recorded by config key name only, never
by value). The authentication dependency binds the caller as the audit actor, so every event a
request records is attributed to the authenticated user.
The table is append-only at the database level too: triggers installed with the table (and by
a migration on existing databases) reject `UPDATE`, `DELETE`, and `TRUNCATE` on
`audit_events`, so corrections are new events and no code path holding the application's database
credentials can rewrite history.

Administrators holding `audit.read` read the trail at `/dashboard/audit` or through
`/api/v1/audit/events` (filtered by time range, actor, category, action, outcome, source and target,
most recently recorded first, a summary per row); `/api/v1/audit/events/{id}` reads one event in full and
`/api/v1/audit/categories` lists the categories to filter by.
`/api/v1/audit/events/export` streams the same filters as CSV or JSON Lines and records an
`audit.exported` event naming them before the first row leaves.

Two maintenance operations are allowed past that guard, each inside its own transaction and each
leaving an audit event of its own behind (`make cli -- audit --help`):

- **Retention** (`audit purge`): deletes events older than their category's window,
  `AUDIT_RETENTION_DAYS` by default and `AUDIT_RETENTION_OVERRIDES` per category (0 keeps a category
  forever). There is no built-in scheduler; run it from cron.
- **Erasure** (`audit erase-user <id>`): honours a GDPR Art. 17 request without deleting anything.
  It blanks the personal-data columns kept outside the sealed canonical bytes (`actor_label`,
  `request_ip`, `user_agent`) on that user's events; the pseudonymous `actor_id` and the sealed
  content stay, so the trail keeps its shape and, once the account is gone, points at nobody.
  Capture sites must therefore never put the actor's own identity (username, email, name, IP) into
  a sealed payload: the actor is `actor_id`, and the label column carries the display name.

## Analytics Event Schemas

Analytics events are validated against **versioned schemas** before they are stored. Each
schema is a self-describing `AnalyticsEventSchema` subclass that declares its own
`event_type` string and integer `version`, and is registered on the **`ANALYTICS_EVENTS`**
hook — the single source of truth the emission gateway resolves against. This mirrors the
permission vocabulary above: declare in code at import time, no separate store and no startup
drain. Import everything from `sparkth.lib.analytics`, never from `sparkth.core.analytics.*` directly.

### Declaring an event schema

Core events are declared in `sparkth.core.analytics`; a plugin declares its own from its
`__init__` with `register_event_schema(self, MyEvent)` — the analytics analog of
`Permission.create()`.

```python
from sparkth.lib.analytics import AnalyticsEventSchema, register_event_schema


class CourseCompleted(AnalyticsEventSchema):
    event_type = "mycourseplugin.course_completed"  # namespaced under the plugin name
    version = 1

    learner_id: str
    course_id: str


# from the plugin's __init__:
register_event_schema(self, CourseCompleted)
```

`register_event_schema` enforces three guards at import time, so a misconfigured plugin fails
fast at startup instead of at first emit:

- **Namespace** — `event_type` must be prefixed with the plugin's name, else
  `EventNamespaceError`. This stops a plugin from squatting a core event name or another
  plugin's namespace.
- **Collision** — any class claiming an already-registered `(event_type, version)` raises
  `DuplicateEventTypeError`. Registration is not idempotent: re-registering the *same* class
  is fatal too.
- **Identity** — a schema missing `event_type`/`version` raises `TypeError`.

> Always declare via `register_event_schema`, not by calling `ANALYTICS_EVENTS.add_item`
> directly — the registration function is what applies the namespace guard. Core events (which
> carry no plugin prefix) are seeded directly in `sparkth.core.analytics`.

### Emitting an event

Producers emit server-side through `emit_event`, which resolves the schema by
`(event_type, version)`, validates the payload against it, and lands one immutable row in the
analytics database. It opens its own analytics session, so callers need no session plumbing:

```python
from sparkth.lib.analytics import emit_event

await emit_event(
    "mycourseplugin.course_completed",
    1,
    {"learner_id": "u1", "course_id": "c1"},
    actor_id=str(user.id),
)
```

`emit_event` catches nothing — `UnknownEventTypeError`, `ValidationError` and
`SQLAlchemyError` all reach the caller, so a broken analytics write is never hidden. Emit
from a FastAPI background task (as the built-in producers do) so the failure surfaces as a
logged unhandled task error after the response has been sent, rather than affecting the
operation being measured.

The lower-level `ingest_event` is the same validate-and-insert step for a caller that
already holds an analytics session.

Resolve a registered schema by identity with `get_event_schema(event_type, version)` (raises
`UnknownEventTypeError` if none is registered).

## Contributing

Contributions are welcome. Open a pull request against `main` and a maintainer will take a look.

### Requesting an automated code review

This repository has an automated code review powered by Claude. To request a review on your pull request, post a comment containing `@claude-review` on the PR. The workflow runs on demand only (it does not run automatically on every push), so use the mention whenever you want a fresh pass, for example after pushing new commits.

## License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.

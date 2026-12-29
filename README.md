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

### Prerequisites

- Python 3.14
- [uv](https://docs.astral.sh/uv/)
- [bun](https://bun.sh/)

### Setup

1. Clone the repository:
   ```bash
   git clone https://github.com/edly-io/sparkth.git
   cd sparkth
   ```

2. Install backend and frontend dependencies:
   ```bash
   make backend.install.dev
   make frontend.install.dev
   ```

3. Install git hooks:
   ```bash
   make backend.install.dev.githooks
   ```

### Running the app

Start dependent services:

    make services.up

Apply migrations:

    make migrations

Start backend service:

    make backend.up.dev

In a separate terminal, start the frontend service (with hot-reload):

    make frontend.up.dev

Access the app at http://localhost:3000.

`.env` is committed with working dev defaults and works out of the box.
For sensitive credentials (Google OAuth, Slack), create a `.env.local` file — see the comments inside `.env` for the variables to add there. `.env.local` takes precedence over `.env`.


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
analytics databases), Redis, and [monitoring](#logs-and-resource-monitoring). The app, the
databases and Grafana load `.env` and then `.env.local` (later entries win); `.env.local` is
mandatory, and compose fails to start without it.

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

### Logs and resource monitoring

The stack includes Grafana, served by nginx at `/grafana/`. It shows the logs of every
container, and the CPU, memory and disk use of the containers and the host. Loki stores the
logs and Prometheus the metrics, both for 30 days. Alloy collects them from Docker and the
host. Logs stay in Loki when a deploy replaces a container. The configuration is in
[`docker/monitoring/`](docker/monitoring).

To set it up on a VM:

1. Check the free memory and disk. Monitoring needs about 1.5 GB of available memory and 15 GB
   of disk, 3.5 GB of it for the images. Each monitoring container is limited to 512 MB of memory:

   ```bash
   free -h
   df -h / /var/lib/docker
   ```

2. Create a password for Grafana's `admin` user, e.g. with `openssl rand -hex 24`. Grafana does
   not start without one; the rest of the stack does.
   - On a VM that GitHub Actions deploys, add it as the `ENV_GF_SECURITY_ADMIN_PASSWORD` secret of
     the `dev` or `qa` environment, then run the deploy workflow.
   - On any other host, set `GF_SECURITY_ADMIN_PASSWORD` in `.env.local`, then run
     `docker compose -f docker-compose.dev.yml up -d`.
3. Open `<FRONTEND_BASE_URL>/grafana/`, with the trailing slash, and log in as `admin`. The
   address comes from `FRONTEND_BASE_URL`, so that must be the public address.
4. Open **Dashboards → Sparkth** and check that every panel shows data. The metrics take about
   two minutes to appear.
5. Add a user for each teammate under **Administration → Users and access → Users**. The logs can
   hold personal data, so give access only to people who need it.
6. An alert fires when a disk is over 85% full. To be notified, set a contact point under
   **Alerting → Contact points** and select it in the default notification policy.

Grafana reads the password from the environment only on its first start. To change it later, update
the secret and run this on the VM:

```bash
docker compose -f docker-compose.dev.yml exec grafana grafana cli admin reset-admin-password <NEW_PASSWORD>
```

`up -d` does not restart a container when only its configuration file changed. After a change in
`docker/monitoring/`, restart the monitoring services:

```bash
docker compose -f docker-compose.dev.yml restart grafana loki alloy
```

Loki and Prometheus have no login, so no port of theirs is published and the app cannot reach
them. Alloy reads the Docker socket, which is root access to the host; do not expose it either.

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

[`deploy-qa.yml`](.github/workflows/deploy-qa.yml) copies the build the dev VM runs to a second
single-host stack, so QA can test a build that does not change with every merge. Nothing starts
it automatically: run it from the Actions tab, on `main`. A run started from another branch is
skipped.

A run does this, in order:

1. Points the `qa` image tag at the image the `dev` tag names.
2. On a self-hosted runner on the QA VM, resets the checkout to the commit that image was built
   from.
3. Writes `.env.local` from the `qa` environment's secrets and variables.
4. Dumps the databases to `backups/` (the last seven are kept), runs `migrate` and restarts the
   stack with `SPARKTH_TAG=qa`.

The QA VM runs the `qa` tag, and only this workflow moves that tag. A merge to `main` redeploys
the dev VM and leaves QA as it is. Every run promotes the build `dev` names, including a run made
only to apply a changed secret or variable. Until a dev deploy has created the `dev` tag, a run
fails without changing QA. When the deploy on the VM fails after the tag has moved, `qa` names a
build the VM does not run yet, and running the workflow again repairs it.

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

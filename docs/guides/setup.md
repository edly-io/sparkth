# Setup guide

This is the setup guide for running Sparkth locally, so that you can start building a plugin. The backend and the
frontend run directly on your machine, and Docker runs the services they connect to.

## Technologies

Sparkth is built on these technologies:

| Part     | Technology                                                     | What Sparkth uses it for                       |
|----------|----------------------------------------------------------------|------------------------------------------------|
| Backend  | [Python](https://www.python.org/)                              | The programming language for the backend.      |
| Backend  | [FastAPI](https://fastapi.tiangolo.com/)                       | The REST API.                                  |
| Backend  | [FastMCP](https://gofastmcp.com/)                              | The MCP server.                                |
| Backend  | [SQLModel](https://sqlmodel.tiangolo.com/)                     | The database models and queries.               |
| Backend  | [Alembic](https://alembic.sqlalchemy.org/)                     | The database migrations.                       |
| Backend  | [LangChain](https://docs.langchain.com/) and LangGraph         | The AI agents, and the calls to the AI models. |
| Frontend | [TypeScript](https://www.typescriptlang.org/)                  | The programming language for the frontend.     |
| Frontend | [Next.js](https://nextjs.org/) and [React](https://react.dev/) | The frameworks for building the frontend.      |
| Frontend | [Tailwind CSS](https://tailwindcss.com/)                       | The styling.                                   |
| Storage  | [PostgreSQL](https://www.postgresql.org/) with TimescaleDB     | The main database, and the analytics data.     |
| Storage  | [Redis](https://redis.io/)                                     | The cache.                                     |
| Storage  | [SQLite](https://www.sqlite.org/)                              | The database that the backend tests run on.    |

## Terminology

| Term                 | Meaning                                                                                           |
|----------------------|---------------------------------------------------------------------------------------------------|
| **Backend**          | The Sparkth server, a FastAPI app in `sparkth/`. It serves the REST API and the MCP server.       |
| **Frontend**         | The Sparkth web app, a Next.js app in `frontend/`.                                                |
| **Backing services** | The services the backend connects to: Postgres, Redis and Mailpit. `docker-compose.yml` has them. |
| **Mailpit**          | A local mailbox that catches every email Sparkth sends, such as an email verification link.       |
| **Migration**        | A change to the database tables. Applying the migrations brings your database up to date.         |

## Prerequisites

Install these before you start:

- Python 3.14
- [uv](https://docs.astral.sh/uv/), which installs the backend's dependencies
- [bun](https://bun.sh/), which installs the frontend's dependencies and runs the frontend
- [Docker](https://docs.docker.com/get-docker/) with Docker Compose, which runs the backing services

## Install Sparkth

Clone the repository and install the dependencies of the backend and the frontend:

```bash
git clone https://github.com/edly-io/sparkth.git
cd sparkth
make backend.install.dev
make frontend.install.dev
```

`make backend.install.dev` also installs the git hooks, which check your code on every commit.

## Run Sparkth

Start the backing services and apply the migrations:

```bash
make services.up
make migrations
```

Start the backend:

```bash
make backend.up.dev
```

In a second terminal, start the frontend:

```bash
make frontend.up.dev
```

Both reload when you change a file. Sparkth is served at these addresses:

| What              | Address                        |
|-------------------|--------------------------------|
| Web app           | `http://localhost:3000`        |
| REST API          | `http://localhost:7727/api/`   |
| REST API docs     | `http://localhost:7727/docs`   |
| MCP server        | `http://localhost:7727/ai/mcp` |
| Mailpit's mailbox | `http://localhost:8025`        |

## Create a user and sign in

Nobody can sign up on a new database, so create your first user with the `create-user` command. It asks for a
password:

```bash
make create-user -- --username jane --email jane@example.com --email-verified
```

Open `http://localhost:3000` and sign in with that username and password. The Compose chat needs an AI key before it
can answer. [AI keys](../user-guide/ai-keys.md) shows how to add one.

### Create an admin

A new user is not an admin. An admin can also manage users' access, the sign-up whitelist and the plugins, and see the
analytics and the audit log. To make a user an admin, create the user as above, then give them the `admin` role:

```bash
make cli -- roles assign-role jane admin
```

[Permissions](permissions.md#roles) explains what each role allows.

## Configuration

Sparkth reads its environment variables from two files, and needs no change to either to run on your machine:

| File         | What it holds                                                                                                                   |
|--------------|---------------------------------------------------------------------------------------------------------------------------------|
| `.env`       | Every variable, with a default that works for local development.                                                                |
| `.env.local` | Your own overrides and sensitive credentials, such as Google OAuth. This file is git-ignored. You have to create this yourself. |

[Configuration](configuration.md) explains how to set a variable.

## Everyday commands

Run `make help` for every command. These are the ones you use most:

| To do this                                      | Run                   |
|-------------------------------------------------|-----------------------|
| Stop the backing services                       | `make services.down`  |
| Stop the backing services and delete their data | `make services.clean` |
| Apply new migrations after pulling changes      | `make migrations`     |
| Run the unit tests, lint and type checks        | `make test`           |
| Run the end-to-end tests                        | `make test.e2e`       |
| Check for lint errors                           | `make lint`           |
| Format the code                                 | `make lint.format`    |

After `make services.clean`, [run Sparkth](#run-sparkth) and [create a user](#create-a-user-and-sign-in) again.

The [README](https://github.com/edly-io/sparkth#end-to-end-tests) explains how to set up the end-to-end tests.

## Read next

- [Backend plugin development](backend-plugins.md): create a plugin and add its routes, tools and settings.
- [Frontend plugin development](frontend-plugins.md): add the plugin's page to the web app.
- [Managing users in Sparkth](user-management.md): the other ways to create a user.

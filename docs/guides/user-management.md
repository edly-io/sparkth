# Managing users in Sparkth

User management covers the accounts people sign in with: how they are created, how a password is reset and which roles
a new user gets. This page explains the terms, and how to manage users with the REST API and the CLI.

## Terminology

| Term                   | Meaning                                                                                        |
|------------------------|------------------------------------------------------------------------------------------------|
| **User**               | A person's account in Sparkth, with a name, a username, an email and a preferred language.     |
| **Sign-up**            | A person creating their own account, with a password or with Google.                           |
| **Whitelist**          | The list of emails and domains that may sign up, such as `jane@example.com` or `@example.com`. |
| **Email verification** | Proof that a user owns their email. A user cannot sign in with a password without it.          |
| **Access token**       | The string a signed-in user sends with every API request to say who they are.                  |
| **Default role**       | A role every new user gets. The two are `sparkth_user` and `plugin_user`.                      |
| **System account**     | An account no person owns, such as `pxc_lms`, which stands for a connected LMS.                |

## How a user is created

There are three ways to create a user:

| Way                       | Who does it                     | Needs a whitelist entry | Email verified                        |
|---------------------------|---------------------------------|-------------------------|---------------------------------------|
| Sign-up with a password   | The person, on the sign-up page | Yes                     | After they open the link sent to them |
| Sign-up with Google       | The person, on the sign-in page | Yes                     | Yes                                   |
| The `create-user` command | An operator, on the server      | No                      | Only with `--email-verified`          |

- The whitelist starts empty, so nobody can sign up until an entry is added.
- `REGISTRATION_ENABLED=false` switches off sign-up with a password only. The whitelist still decides who can sign up
  with Google.
- Signing in with Google as an existing user's email links Google to that user. It does not create a second one.

Every new user gets both default roles, so they can use every plugin and work with their own records.
[Roles](permissions.md#roles) explains what each role allows.

## Manage users with the REST API

These are the main calls. The full list of routes, with their parameters and responses, is in the
[REST API docs](https://sparkth.edly.space/docs).

| To do this                       | Call                                  | Who can call it                     |
|----------------------------------|---------------------------------------|-------------------------------------|
| Sign up                          | `POST /api/v1/auth/register`          | Anyone on the whitelist             |
| Sign in                          | `POST /api/v1/auth/login`             | Any verified user with a password   |
| Email a password reset link      | `POST /api/v1/auth/password-reset`    | Anyone                              |
| Read your own account            | `GET /api/v1/user/me`                 | Any signed-in user                  |
| Change your own name or language | `PATCH /api/v1/user/me`               | Any signed-in user                  |
| Change your own password         | `POST /api/v1/user/me/password`       | Any signed-in user with a password  |
| List or search users             | `GET /api/v1/users`                   | Holders of `user.read`              |
| Read one user                    | `GET /api/v1/users/{user_id}`         | Holders of `user.read`              |
| List the whitelist               | `GET /api/v1/whitelist/`              | Holders of `email.whitelist.read`   |
| Add to the whitelist             | `POST /api/v1/whitelist/`             | Holders of `email.whitelist.create` |
| Remove from the whitelist        | `DELETE /api/v1/whitelist/{entry_id}` | Holders of `email.whitelist.delete` |

The examples below run against a local server.

### Sign in

```bash
curl -X POST http://localhost:7727/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "jane", "password": "<password>"}'
```

The response holds an `access_token`. The next examples use it as `$TOKEN`.

### Let people sign up

Add one email, or a whole domain by starting it with `@`:

```bash
curl -X POST http://localhost:7727/api/v1/whitelist/ \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"value": "@example.com"}'
```

Removing an entry stops new sign-ups only. Users who already signed up keep their account.

### Find a user

Search by a part of the name, username or email. The response holds the user's `id`, which the role and group calls
need:

```bash
curl "http://localhost:7727/api/v1/users?identifier=jane" \
  -H "Authorization: Bearer $TOKEN"
```

## Manage users with the CLI

The CLI creates users and resets passwords. It works when sign-up is switched off, and it is how you create the first
admin on a new server.

### Create a user

```bash
make create-user -- --username john --email john@example.com --name John --email-verified
```

| Option             | Required | What it is                                                                                           |
|--------------------|----------|------------------------------------------------------------------------------------------------------|
| `--username`, `-u` | Yes      | The name the user signs in with.                                                                     |
| `--email`, `-e`    | Yes      | The user's email address.                                                                            |
| `--name`, `-n`     | No       | The name shown in Sparkth. The username is used without it.                                          |
| `--password`, `-p` | No       | The password. The command asks for it when it is left out, which keeps it out of your shell history. |
| `--email-verified` | No       | Marks the email as verified.                                                                         |

!!! warning "Without `--email-verified`, the user cannot sign in yet"
    The command sends no verification email. The user has to ask for one from the sign-in page first, which needs a
    working email server.

`make` splits a value at its spaces. To give a full name, run the command without `make`:

```bash
uv run python -m sparkth.cli.main users create-user --username john --email john@example.com --name "John Doe"
```

### Create an admin

Create the user, then give them the `admin` role. Run `make migrations` first on a new server, because it creates the
built-in roles:

```bash
make create-user -- --username jane --email jane@example.com --email-verified
make cli -- roles assign-role jane admin
```

### Reset a password

Name the user by username or email. The command asks for the new password:

```bash
make reset-password -- john
```

Users can also do this themselves, with the link for a forgotten password on the sign-in page.

!!! warning "Never set a password on `pxc_lms`"
    This system account has no password, so nobody can sign in as it. With one, anybody who knows the password could
    sign in with the permissions of the LMS. Do not rename or delete it either.

## Limit a user to some plugins

Every new user can use every plugin, because they get `plugin_user` at `global`. To limit a user, take that role away
and give it back for each plugin they may use. This leaves John with Compose only:

```bash
make cli -- roles revoke-role john plugin_user
make cli -- roles assign-role john plugin_user --scope plugin --scope-object-id compose
```

The [permissions guide](permissions.md#manage-roles-and-groups-with-the-cli) covers every other way to manage roles
and groups.

## Get the current user in a route

A route that needs a signed-in user depends on `get_current_user`. A request without a valid access token is refused
before the route runs:

```python
from fastapi import APIRouter, Depends

from sparkth.lib.auth import get_current_user
from sparkth.lib.models import User

router = APIRouter()


@router.get("/foos/mine")
async def list_my_foos(current_user: User = Depends(get_current_user)) -> list[str]:
    return [f"A foo of {current_user.username}"]
```

This only checks that the user is signed in. To check what they may do,
[gate the route with a permission](permissions.md#gate-an-api-route).

## Preferred language

Each user can have a preferred language. It sets the language of the text the backend writes, such as error messages. A
user who never chose one has `null` as their `language`.

### Supported languages

| Language | Name in the language | Code |
|----------|----------------------|------|
| English  | English              | `en` |
| Spanish  | Español              | `es` |
| French   | Français             | `fr` |

The code has to match exactly, so `en-US` and `EN` are refused. To get this list and the default language from the API,
which needs no access token:

```bash
curl http://localhost:7727/api/v1/languages
```

The list is `SUPPORTED_LANGUAGES` in `sparkth/core/config.py`. To add a language, follow the
[translations guide](translations.md#adding-a-language).

### Set a preferred language

Users set their own language. This switches the signed-in user to Spanish:

```bash
curl -X PATCH http://localhost:7727/api/v1/user/me \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"language": "es"}'
```

Send `{"language": null}` to clear the choice.

### Which language is used

The backend uses the first of these that is a supported language:

1. The user's preferred language.
2. The language in the request's `Accept-Language` header.
3. `DEFAULT_LANGUAGE`, which is [set for the whole server](../reference/configuration.md#default_language).

The preferred language does not change two things:

- **The labels and buttons of the web app.** The web app reads its language from the `NEXT_LOCALE` cookie, and has no
  language picker that sets it. Without the cookie, it is in English.
- **The language the AI writes in.** Chat replies and course content follow the language the user writes in, and can be
  in a language that is not in the table. The [translations guide](translations.md#two-languages-resolved-separately)
  explains this.

## Where the code lives

| Path                                            | What it holds                                                                                     |
|-------------------------------------------------|---------------------------------------------------------------------------------------------------|
| `sparkth/core/models/user.py`                   | The database model of a user.                                                                     |
| `sparkth/core/users/`                           | User lookups, LMS user mapping functions and identity kinds. Import from `sparkth.lib.users`.     |
| `sparkth/lib/auth.py`                           | The public library for finding out who sent a request.                                            |
| `sparkth/api/v1/auth.py`                        | The routes for sign-up, sign-in, email verification and password reset.                           |
| `sparkth/api/v1/user/`                          | The routes a user calls on their own account.                                                     |
| `sparkth/api/v1/users/`                         | The routes for listing and reading other users.                                                   |
| `sparkth/api/v1/whitelist/`                     | The routes for the whitelist.                                                                     |
| `sparkth/services/`                             | The logic behind those routes, in `account/`, `whitelist/` and `email_verification.py`.           |
| `sparkth/cli/users.py`                          | The `create-user` and `reset-password` commands.                                                  |
| `frontend/core/auth/`                           | The sign-in state and forms of the web app.                                                       |
| `frontend/app/login/`, `frontend/app/register/` | The sign-in and sign-up pages.                                                                    |

## Where to add code

| To add                           | Put it in                                                                                    |
|----------------------------------|----------------------------------------------------------------------------------------------|
| A field on the user              | `sparkth/core/models/user.py`, with a new migration in `sparkth/migrations/app/versions/`    |
| A route for a user's own account | `sparkth/api/v1/user/routes.py`, with its tests in `tests/api/v1/`                           |
| A route for managing other users | `sparkth/api/v1/users/routes.py`, gated with a permission, with its tests in `tests/api/v1/` |
| Logic that a route needs         | `sparkth/services/`, with its tests in `tests/services/`                                     |
| A user lookup                    | `sparkth/core/users/`, with its tests in `tests/core/users/`                                 |
| A user command                   | `sparkth/cli/users.py`, with its tests in `tests/cli/`                                       |

A new way to create a user must also give the user the default roles, with `assign_default_roles()` from
`sparkth.lib.permissions`. Without them the user can sign in but do almost nothing.

## Read next

- [Performing actions in LMSes via Sparkth](lms-user-mapping.md): acting in an LMS as a Sparkth user, and the LMS user
  mapping.
- [Permissions](permissions.md): scopes, roles and groups, and how to assign them.
- [Configuration](../reference/configuration.md#registration_enabled): the setting that switches password sign-up off.
- [Audit events](audit-events.md): how to record an action in the audit log, and how to read an object's history.
- [Signing up and signing in](../user-guide/account.md): the same steps from the user's side.

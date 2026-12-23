# User management

Users are created and managed from the command line. This is the primary path when
frontend registration is disabled (see [`REGISTRATION_ENABLED`](../reference/configuration.md#registration_enabled)).
Users can also be listed, and their roles assigned and revoked, through the API (see
[Assign and revoke roles](#assign-and-revoke-roles)).

Both commands below are audited: creating a user records `auth.registered` and resetting a
password records `auth.password_reset`, each attributed to the CLI (a `system` actor with
source `cli`) and written in the same transaction as the change. Neither record carries the
password or its hash. Changes to the registration allowlist are audited
too, as `whitelist.entry_added` and `whitelist.entry_removed`.

Signed-in users can also change their own password with `POST /api/v1/user/me/password`, which
needs their current password. Every attempt records `auth.password_changed`: a success, a wrong
current password (`failure`), or an account that signs in with Google only (`denied`).

Users who forgot their password reset it themselves from the sign-in page. `POST
/api/v1/auth/password-reset` emails a single-use link (valid for
`PASSWORD_RESET_TOKEN_TTL_MINUTES`) to an account that has a password; it always answers
`202`, so it never reveals whether an email is registered, and allows one request per email
per `PASSWORD_RESET_COOLDOWN_SECONDS`. A request for a known account records
`auth.password_reset_requested`: a sent link (`success`), or an account that signs in with
Google only (`denied`). `POST /api/v1/auth/password-reset/confirm` redeems the link, sets
the new password and marks the email verified, recording `auth.password_reset` with the
`email` method. An unknown, used or expired link records an anonymous `failure`. Neither
record carries the link's token or the password.

## Built-in accounts

Sparkth ships an account that no person owns: `pxc_lms`, which stands for the connected LMS and holds the
`pxc_lms_user` role at `global` and no other role. It has no password and an address under `.invalid`, so it
cannot sign in, and no password-reset link is ever sent for it. Never set a password on it from the command
line: that would let anyone who knows the password sign in with the LMS's permissions. Do not delete or rename
it.

## Create a user

```bash
make create-user -- --username john --email john@example.com --name John
# Using short flags
make create-user -- -u john -e john@example.com -n John
```

If a password is not provided via flag, you'll be prompted to enter it securely.

Create an administrator in two steps: create the user, then grant them the global `admin`
role. Run `make migrations` before the second step so the role is seeded. See the
[permissions guide](permissions.md) for what the `admin` role grants.

```bash
make create-user -- --username jane --email jane@example.com --name Jane
make cli -- roles assign-role jane admin
```

Provide the password directly:

```bash
make create-user -- -u john -e john@example.com -n John --password "SecurePass123"
```

Options:

- `--username, -u`: Username (required)
- `--email, -e`: Email address (required)
- `--name, -n`: Full name (optional, defaults to the username)
- `--password, -p`: Password (optional, will prompt if not provided)
- `--email-verified`: mark the user's email as already verified (optional, default: false)

## Assign and revoke roles

Assign a role with `roles assign-role` and take it away with `roles revoke-role`. Both look the user up by
username or email and take the same arguments and `--scope` / `--scope-object-id` options:

```bash
make cli -- roles assign-role jane admin
make cli -- roles revoke-role jane admin
```

The same can be done through the API. `GET /api/v1/users` lists users and `GET /api/v1/users/{user_id}` reads
one; both need `user.read`, checked at each user, so a caller who holds it for some users lists and reads
only those. Under `/api/v1/permissions/roles/{role_id}/assignments/users`, `GET` lists the users
holding a role (`role.read`), `POST` with `{"user_ids": [7, 9], "scope": "global"}` gives it to up to 100 users
(`role.assign`) and `DELETE` with `{"assignment_ids": [3, 4]}` takes it away by up to 100 assignments
(`role.revoke`), each request all or nothing. The role permissions are checked at that role, so a grant can be
delegated for a single role.

To limit a user to some plugins, revoke `plugin_user` from them and assign it again at the `plugin` scope of each
plugin they may use. See the [permissions guide](permissions.md) for the scopes, the built-in roles, and how to
create roles and manage groups.

## Reset a password

The user is given as a positional username **or** email:

```bash
make reset-password -- john
# Provide the password directly
make reset-password -- john --new-password "NewSecurePass123"
make reset-password -- john -p "NewSecurePass123"
```

Options:

- `identifier`: Username or email of the user (required, positional)
- `--new-password, -p`: New password (optional, will prompt if not provided)

## Preferred language

Each user has a preferred language recorded on their profile: a
[BCP 47](https://datatracker.ietf.org/doc/html/rfc5646) tag, readable and settable
through the API. It selects the language of Sparkth's own interface text — labels,
buttons, and fixed backend messages — from the languages the platform ships
translations for.

### The language of AI-generated text

Chat replies, generated course content, and conversation titles are **not** governed by
this setting. The assistant writes in the language of the user's most recent message and
switches when the user switches, so no configuration is needed and any language the
model handles is available.

The [translations guide](translations.md) explains how the two languages are resolved and
why they are independent.

- **Chat replies** follow the language the user is writing in.
- **Generated course content** — titles, descriptions, lesson text, assessment questions,
  answer options and feedback — follows the same language.
- **Conversation titles** follow the language of the message the conversation opened with.

A user writing in one language may ask for the course itself in another; the assistant
honours that request for the course content and keeps replying in the language the user
is writing in.

A source document keeps its own language. Uploading an English PDF while writing in
Spanish produces a Spanish course generated from English source: the source is read as
written, and only the output follows the conversation.

Quality varies by language. Sparkth places no restriction on which languages it will
generate in, which means output in a language nobody on the team has reviewed is
possible; large language models are measurably stronger in widely spoken languages than
in low-resource ones.

Internal prompts are deliberately excluded — the agent that searches the attached documents
reasons in English, the language current models are strongest in, while handling input in any
language. Nothing it produces is shown to a user.

The **Slack assistant** is a separate case: it answers questions from Slack members, who
are not signed-in Sparkth users, and its prompts carry no language directive at all.

### The language of fixed backend text

API error messages and other fixed backend strings follow the interface language rather
than the conversation, because no model is involved in producing them.

The out-of-scope refusal can reach a user through either path, and which one handles a
given request decides which language rule applies. When the assistant model itself
judges a request out of scope, the refusal is chat-generated text like any other reply,
so it follows the language of the conversation. A faster check can also end the request
before the assistant model is ever invoked; a classification step may run there, but it
only decides whether the request is in scope for the assistant — the backend writes
the refusal sentence itself rather than a model, so that refusal follows the interface
language instead. The refusal reads the same on either path — only the language it arrives in
depends on which path caught the request.

### Language and the MCP server

The MCP server authenticates no user, so `get_course_generation_prompt_tool` has no
conversation to read a language from. It accepts an optional `language` tag instead,
which the calling agent supplies. Any BCP 47 tag is accepted, not only the languages the
interface ships in; an omitted tag, or a value that is not a valid language tag, uses
`DEFAULT_LANGUAGE`. A bad value never fails a generation run.

The tag is the *course's* language and says nothing about the language the agent's own
user speaks — an English speaker may commission a Spanish course, and the agent should
keep asking its clarifying questions in the language of its own conversation.

### Course metadata on a publishing target

A course published to Open edX is tagged with the language the assistant generated it
in: the course-creation tool asks the model for a BCP 47 language tag and applies it to
the course's Open edX language setting once the run exists. Canvas courses are not
tagged — its course `locale` is read-only over the REST API and can only be set through
the Canvas UI, so the content is in the right language while the metadata is absent.

### Supported languages

| Tag | Language |
|---|---|
| `en` | English |
| `es` | Español (Spanish) |
| `fr` | Français (French) |

The list is deliberately short. A language is added only once a full interface
translation for it exists and has been reviewed.
Inclusion is not a claim that the model is equally strong in every listed language:
measured accuracy drops noticeably in less-represented ones.
Matching against the list is an exact, case-sensitive comparison: `en-US` and `EN`
are both rejected as unsupported, not normalised to `en`.

Fetch the current list — and the platform default — from the API. This endpoint needs no
token, so the sign-in and password-reset pages can render in the right language before
anyone has one:

```bash
curl http://localhost:7727/api/v1/languages
```

```json
{
  "languages": [
    {"code": "en", "name": "English", "native_name": "English"},
    {"code": "es", "name": "Spanish", "native_name": "Español"},
    {"code": "fr", "name": "French", "native_name": "Français"}
  ],
  "default": "en"
}
```

### Reading and setting a user's language

`GET /api/v1/user/me` returns `language` as stored: `null` means the user has never
chosen one, which is different from having chosen English. The platform-wide
fallback value is `DEFAULT_LANGUAGE`, configurable and also readable as `default` in
the `GET /api/v1/languages` response (see the
[configuration reference](../reference/configuration.md#default_language)).

Set it with:

```bash
curl -X PATCH http://localhost:7727/api/v1/user/me \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"language": "es"}'
```

An unsupported tag is rejected with a `422`.

Clear a previously chosen language — so the platform default applies again —
by sending an explicit `null` rather than omitting the field:

```bash
curl -X PATCH http://localhost:7727/api/v1/user/me \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"language": null}'
```

The new value is stored immediately and returned by subsequent reads.

If a language is later removed from the supported list, a stored tag that is no
longer in the list stops being a valid choice: the value stays in the column, but
it no longer passes the allowlist check, so PATCH rejects it with a `422` if the
user tries to set it again.

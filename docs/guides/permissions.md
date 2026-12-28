# Permissions

Sparkth authorizes actions with a scoped role-based access control (RBAC) model. This guide
explains the model and how to extend it. For exact signatures and behaviour of the classes
and functions, see the generated [permissions reference](../reference/permissions.md).

## The model

Authorization data lives in six tables:

- **`role`** — a named role (e.g. `admin`).
- **`role_permission`** — the permissions a role grants. A permission is a free-form dotted
  string (e.g. `assignment.grade`); a role grants many.
- **`role_assignment`** — grants a role to a user at a single scope.
- **`user_group`** — a named, flat set of users (see [Groups](#groups)).
- **`group_membership`** — a user's membership in a group.
- **`group_role_assignment`** — grants a role to every member of a group at a single scope.

A user is authorized when they hold, at the relevant scope, a role whose `role_permission`
rows include the permission — either through an active `role_assignment` of their own or
through an active `group_role_assignment` of a group they actively belong to. `can()`
resolves exactly this — it is the single authorization check.

### Caching

A user's **permission grants** are the permissions they hold, each with the scopes it is held at. They are kept in two
layers. The **session permission cache** keeps each user's permission grants on one database session. A session reads
a user's permission grants once and answers every later permission check on that session from them. The checks are
`can()`, `batched_can()` and `get_accessible_scope_role_assignments()`.

The **shared permission cache** keeps each user's permission grants in Redis, so every request and process can use
them. A session that has no permission grants for the user in its own cache asks the shared permission cache before
the database. After a miss, the session reads the database and fills both caches. What is cached is a user's whole set
of permission grants. The answer of one check is never cached.

Every entry of the shared permission cache is stored with the **permission cache token**, a random value kept in
Redis. An entry counts only while its permission cache token is the current one. Replacing the permission cache
token turns every entry into a miss at once.

A session that changes a role assignment, a group membership, a group's role assignment or a role's permissions
reads the database for every permission check after that change, so it sees its own change. This holds when the
change and the check use the same session. While such a session commits, Redis holds the **write-in-progress value** in
place of the permission cache token for a few seconds, and other sessions that load permission grants read the database
and store no entry. Each commit replaces the permission cache token, so a change to a group's role assignment or to a
role's permissions reaches every member or holder at once. A process that stops right after its commit does not leave
old entries usable, apart from the rare case described below the table.

Write the tables behind these changes through their models, with the session or with a statement on the model. A
statement on the table object, or raw SQL text, is not noticed, so a session that has loaded the permission grants
keeps answering from the old ones.

Each session has its own cache, and one request or tool can open more than one session. A session that has
loaded a user's permission grants does not see a change that another session commits. A revoked role assignment keeps
authorizing on that session until the session ends.

How soon a change reaches a session that loads the permission grants afterwards depends on how it was made:

| Change                                                                                             | When access follows                                                                                                                         |
|----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------|
| Made through Sparkth (the API or the CLI)                                                          | On the next session that loads the permission grants                                                                                        |
| Made by a migration                                                                                | On the next session that loads the permission grants after the `migrate` command has upgraded the app database, or after the next app start |
| Made by a direct edit of the database                                                              | Once `roles replace-permission-cache-token` runs, or within `PERMISSION_CACHE_TTL_SECONDS`, whichever comes first                           |
| Made through Sparkth while Redis rejects the write-in-progress value and every replacement attempt | Within `PERMISSION_CACHE_TTL_SECONDS`                                                                                                       |
| Made by a migration while Redis rejects every replacement attempt                                  | Within `PERMISSION_CACHE_TTL_SECONDS`, or once a later replacement of the permission cache token succeeds, whichever comes first            |
| Any change, on a session that already loaded the permission grants                                 | When that session ends                                                                                                                      |

The `migrate` command replaces the permission cache token after it upgrades the app database, the one that holds the
authorization tables. Every app start replaces it too, which also covers a migration run with Alembic directly. A
Redis that rejects the permission cache token stops neither the migration nor the app start, and the `migrate` command
prints a warning.

A direct edit of `role_assignment`, `group_role_assignment`, `group_membership` or `role_permission`, by hand or by a
script, does not replace the permission cache token by itself. To make the edit take effect at once, run this command
after the edit is committed:

```bash
make cli -- roles replace-permission-cache-token
```

The command changes no data. It exits with a non-zero code when Redis did not store the permission cache token.

In a rare case, an entry with the old permission grants stays usable after a change made through Sparkth, until it
expires after at most `PERMISSION_CACHE_TTL_SECONDS`. Several faults must coincide for one commit: the
write-in-progress value is lost before the commit completes, an entry stored under the permission cache token then in
Redis holds the permission grants from before the change, and that permission cache token is not replaced, because the
process stops or Redis rejects every attempt.

A failed read from Redis is a miss: the check reads the database. It leaves the permission cache token in place, so
the entries stored under it stay valid. When Redis refuses both the write-in-progress value and the new permission
cache token of a commit, the old entries keep answering for at most `PERMISSION_CACHE_TTL_SECONDS`. During that time a
revoked user can still be allowed.

The shared permission cache decides access: whoever can write to Redis can store an entry that gives a user any
permission. The permission cache token shows that an entry is current, not who wrote it. A production Redis must
therefore require authentication.

`PERMISSION_CACHE_TTL_SECONDS` is how long an entry lives in Redis. It is set in `.env`; see the
[configuration guide](configuration.md). Setting it to `0` stops the process from reading and
storing entries, so its checks use the session permission cache and the database only. A process with `0` still
replaces the permission cache token, so a change made by a CLI run with the shared permission cache off is seen by a
web app with it on.

The code lives in `sparkth/core/permissions/cache.py`.

## Permissions and scopes are declared in code

The vocabulary the system draws on — which permission strings and which scope kinds exist —
is declared in application code, not kept in a catalogue table.

- **Permissions** are declared with `Permission.create("assignment.grade", ...)`, which
  registers the permission on the **`PERMISSIONS`** hook. Core permissions are declared this way in
  `sparkth.core.permissions`; plugins declare their own at module level in their `plugin.py`, or in a module
  their routes import when the routes need the constant.
- **A permission says what it is for** when it is created: `Permission.create` takes a label
  ("Edit roles"), a one-line description and the category it is listed under, all marked with `gettext_noop` so
  they can be translated. It also takes its risks, from `PermissionRisk`, and the other permissions a holder needs
  for it to be of use (`requires`, as `Permission` objects, never names; none is declared today, as the
  permission system has no hierarchy yet). A plugin's permission uses the plugin's name as its category. The
  risks are:
  - `delegates_access`: the holder can give others access, by creating roles, changing what a role or group
    grants, adding people to a group, or giving a role to people;
  - `private_data`: the holder can see information about other people;
  - `deletes`: the holder can delete something for everyone.

  `GET /api/v1/permissions` lists every permission with this information, translated into the request's language,
  for anyone who holds `permission.read`.
- **A permission declares its scopes.** Pass them to `Permission.create` as a tuple of `PermissionScope` objects.
  The permission can be granted at those scope kinds and at every parent of them, and nowhere else.
  `compose.conversation.read` declares `conversation`, so it can be granted at `conversation`, `user` and `global`.
  Pass `allowed_at_parent_scopes=False` to leave the parents out. The permission can then be granted only at the
  scope kinds it declares. [Shipped with the app](#shipped-with-the-app) lists each permission's scopes.
  `GET /api/v1/permissions` returns every scope kind a permission can be granted at as `scopes`.
- **Scope kinds** are declared with `PermissionScope.create("course", parent=...)`, which
  registers the scope on the **`PERMISSION_SCOPES`** hook. The root `global` scope is declared
  this way in `sparkth.core.permissions.scopes`; plugins declare their own at module level in
  their `plugin.py`, or in a module their routes import when the routes need the constant.

Each hook is keyed by name: declaring two permissions or two scope kinds with the same name
**raises `ValueError`**, so a collision fails fast at import time.
Resolve a name back to its registered object with `get_permission(name)` /
`get_permission_scope(name)`.

!!! warning "Always declare via `.create()`, never the bare constructor"
    Only `.create()` registers the object on its hook (the source of truth) and makes a
    duplicate name fail fast. Bind each declaration to a constant and reference that one
    instance wherever the permission or scope is used (e.g. `EMAIL_WHITELIST_READ`, `GLOBAL`).
    The bare `Permission(name)` / `PermissionScope(name)` constructors are internal/test-only.
    A bare-constructed **scope** is absent from the hook, so resolving it by name raises
    `PermissionScopeNotFound` — exactly the no-op `--scope` assignment the CLI rejects.

## Scopes: *where*, not *what*

A scope answers *where* a role applies. It is the pair of columns on `role_assignment`:

- **`scope`** — the *kind* of boundary (e.g. `global`, `course`), one of the kinds declared
  through `PERMISSION_SCOPES`. A free-form string, not a foreign key.
- **`scope_object_id`** — *which* specific entity of that kind. Polymorphic, so deliberately
  **not** a foreign key.

Scope is **not a power level.** Authorization is purely permission-based: `can()` authorizes
only when the user's role actually contains the checked permission. Assigning a role at
`global` grants only that role's permissions, applied platform-wide — it is not an admin or
superuser tier (there is no superuser bypass; `is_superuser` was removed). The `admin` role
is far-reaching because of the permissions it *bundles*, not the scope it is assigned at.

Every scope kind is either a **`PermissionScope`** — which names one object of its kind (a
non-`NULL` `scope_object_id`) — or an **`ObjectlessPermissionScope`**, a singleton naming no
object (`scope_object_id = NULL`). This pairing is enforced in application code (`assign_role_to_user`
calls the scope's `validate_object_id`, raising `InvalidScopeObjectId` on a mismatch), not a
database `CHECK` constraint.

`can()` cascades a grant **parent → child**. A grant at an
`ObjectlessPermissionScope` ancestor (`global`, `whitelist`) satisfies a check at any of its
descendants. A grant at an ancestor that names an object (one `org`) also applies to the objects
beneath it (its `course`s), by way of the checked object's **scope path**: the
materialized path of the object, one `<scope name>:<object id>` segment per level, joined by
`/`, root first. A quiz inside course 123 of org 5 has the path `org:5/course:123/quiz:777`,
so a check at that quiz is satisfied by a grant at any of these, nearest first:

```text
quiz:777 → course:123 → org:5 → global
```

The path rules:

- The caller supplies the path: `can(user, permission, scope, scope_path, session)` takes it, and a
  `ScopeObjectMixin` record handed to `require_for_object()` carries it. It is the only input naming the
  checked object. A route guard that gets only an id finds the path from the scope and the id, and so does
  the `/permissions/can/batch` probe.
- Pass `None` for an objectless scope.
- A single-segment path (`quiz:777`) names the object without ancestry, so only a grant at that object and
  the objectless ancestors count.
- The path must end at a segment named after the checked scope (`quiz:777` for a check at `quiz`). Any
  segments before it must be the ancestors of that scope that name an object, in order
  (`org:5/course:123/quiz:777`). Any other path raises `ValueError`.
- An object id may not contain `/` wherever it becomes a path: `PermissionScopeObject.path`, the ids given to
  `require_for_object()`, and `scope_object_id` on `/permissions/can/batch` (answered with 422).

To write a path by hand, name the object and read its `path`. Give the id as a string, and the path of
its parent as `parent_path` when it has one:

```python
from sparkth.lib.permissions.scopes import GLOBAL, USER, PermissionScope, PermissionScopeObject

ORG = PermissionScope.create("org", parent=GLOBAL)
COURSE = PermissionScope.create("course", parent=ORG)

PermissionScopeObject(USER, str(user_id)).path  # "user:5"
PermissionScopeObject(COURSE, "123", parent_path="org:5").path  # "org:5/course:123"
```

Role assignment and revocation never cascade: a grant is stored at exactly the scope it was
assigned at.

## Shipped with the app

| Kind | Names | Notes |
|---|---|---|
| **Scopes** | `global`, `whitelist`, `role`, `group`, `user`, `plugin`, `conversation` | `global` is the objectless root (applies platform-wide). `whitelist` is an objectless singleton nested under `global` for the registration whitelist. `role` is object-bearing (nested under `global`) so role management can be delegated per-role by that role's id. `group` is object-bearing (nested under `global`) so group management can be delegated per-group by that group's id. `user` is object-bearing (nested under `global`) and names one user by id: a user's own records live at their `user` scope, so a grant there reaches that user's records only. `plugin` is object-bearing (nested under `global`) and names one plugin by its name, so a grant there reaches that plugin only (`plugin.use` to use it, `plugin.manage` to switch it on or off for everyone, `analytics.read` to read its analytics). `conversation` is object-bearing, declared by Compose and nested under `user`, and names one conversation by its UUID: a grant at the owner's `user` scope or at `global` cascades to it. A `global` grant cascades down to all six. |
| **Permissions** | `email.whitelist.{read,create,delete}`; `role.{create,read,update,delete,assign,revoke}`; `group.{create,read,update,delete}`; `group.member.{add,remove}`; `permission.read`; `analytics.read`; `audit.read`; `user.read`; `llm.config.{create,read,update,delete}`; `plugin.use`; `plugin.manage`; `file.upload`; `compose.conversation.{read,write}`; `googledrive.{read,sync,delete}`; `pxc.activity.{read,update,delete,place,play,edit}`; `slack.workspace.connect` | Gate the registration email-whitelist endpoints, the role-management API, the group-management API, listing the assignable permission vocabulary, the analytics dashboards and their read API, querying and exporting the audit trail, and reading user identities (Explore's `/analytics/query`, which names each actor, and its saved `/analytics/views`, both of which also need `analytics.read`; and `user.read` also lists and reads users, with their email addresses, through `GET /api/v1/users` and `GET /api/v1/users/{user_id}`, checked at each user's `user` scope, so a `global` holder reads every user and a holder at one user reads only that user, while Explore and its saved views need it at `global`) respectively. `group.member.add` adds a user to a group and `group.member.remove` takes one out, and `group.read` lists a group's members, all through `/api/v1/permissions/groups/{group_id}/members`, checked at that group's `group` scope; `group.read` also lists the roles a group holds, through `/api/v1/permissions/groups/{group_id}/roles`. `role.assign` gives a role to a user or a group and `role.revoke` takes it away, and `role.read` lists the users or groups holding it, all through `/api/v1/permissions/roles/{role_id}/assignments/users` and `/api/v1/permissions/roles/{role_id}/assignments/groups`, checked at that role's `role` scope. A holder of `role.assign` at one role can give that role at any scope where all its permissions can be granted. The `llm.config.*`, `compose.conversation.*` and `googledrive.*` names authorize actions on one user's records. The PXC plugin declares `pxc.activity.read`, `pxc.activity.update`, `pxc.activity.delete` and `pxc.activity.place` for actions on one user's activities, checked at the `user` scope of the activity's owner. It also declares `pxc.activity.play` and `pxc.activity.edit`. `pxc.activity.play` or `pxc.activity.edit` launches a learner preview of an activity and `pxc.activity.edit` an author preview, both at the owner's `user` scope; `pxc.activity.read` and `pxc.activity.update` launch neither. `pxc.activity.read` lists an owner's activities (the `owner_id` query parameter, the caller's own without it) and `pxc.activity.delete` deletes one; the routes answer 404 for an unknown activity and 403 when the caller lacks the permission at the owner's scope. The chat tools check the same scope: `pxc_get_activity_source`, `pxc_get_activity_failures` and `pxc_run_activity` need `pxc.activity.read`, `pxc_update_activity` needs `pxc.activity.update`, and `pxc_list_activities` needs `pxc.activity.read` at the caller's own scope. A refused tool call records `permission.denied`, except one whose id names no activity, which is reported as unknown and records nothing. `pxc.activity.place` gates placing an activity in a course: placing a generated activity needs it at the activity owner's scope. Without it, placing is refused with the same message an unknown id gets, and the refusal records `permission.denied`; an unknown id records nothing. The placement options offer the caller's own activities only when they hold it at their own scope, and record nothing when they do not. `llm.config.*` and `googledrive.*` are checked at the `user` scope of the record's owner; `compose.conversation.*` is checked as described below the table. `compose.conversation.read` lists and reads Compose conversations and their attachments, `compose.conversation.write` sends turns and attaches and detaches documents; `llm.config.create`, `llm.config.read`, `llm.config.update` and `llm.config.delete` to create, list, change (edit, rotate the key, set active) and delete AI keys; `googledrive.read` to list and read Google Drive folders and files and download files, `googledrive.sync` to sync and refresh folders, and `googledrive.delete` to delete files. A plugin's analytics read checks `analytics.read` at that plugin's `plugin:<name>` scope (Compose at `plugin:compose`, Drive at its own `plugin:<name>` scope), so a `global` holder reads every plugin's and a holder at one plugin reads only that plugin's. A plugin-scoped `analytics.read` serves that plugin's read API only; the analytics dashboards need it at `global`. `plugin.use` authorizes using one plugin's routes, at that plugin's `plugin` scope (every Compose route except its analytics read needs it at `plugin:compose`, every Google Drive route except the OAuth callback and its analytics read needs it at its own `plugin:<name>` scope, the PXC authoring routes need it at `plugin:pxc` (the learner routes need no user login), and every Slack route except the OAuth callback and the events webhook needs it at `plugin:slack`), and the `/api/v1/plugins` routes list only the plugins the caller holds it at (an empty list, not 403, when it holds it at none), while reading, configuring, enabling or disabling one plugin needs it at that plugin; a Compose turn is given the agents of only the plugins its caller holds it at; `plugin.manage` authorizes `PATCH /api/v1/plugins/{plugin_name}/system`, which switches one plugin on or off for every user (one permission covers both directions), checked at that plugin's `plugin` scope, so a `global` holder switches any plugin and a holder at `plugin:<name>` switches only that one; it leaves each user's own preference and configuration untouched, and the change is recorded in the audit trail as `plugin.system_enabled_changed`; `file.upload` authorizes `POST /api/v1/parser/upload`, checked at the uploader's own `user` scope (a `global` holder passes too). The Slack plugin declares `slack.workspace.connect`, which authorizes connecting the instance's Slack workspace (`GET /api/v1/slack/oauth/authorize`) and disconnecting it (`DELETE /api/v1/slack/oauth/disconnect`), checked at `plugin:slack`, so a `global` holder passes too; both routes also need `plugin.use` there. |
| **Roles** | `admin`, `sparkth_user`, `plugin_user`, `pxc_lms_user` (none can be changed or deleted) | `admin` grants the three `email.whitelist.*`, the six `role.{create,read,update,delete,assign,revoke}`, the four `group.{create,read,update,delete}`, `group.member.add`, `group.member.remove`, `permission.read`, `analytics.read`, `audit.read`, `user.read`, `plugin.manage`, and `slack.workspace.connect` (it does not hold the `llm.config.*`, `compose.conversation.*`, `googledrive.*` or `pxc.activity.*` names). A seed migration also assigned it at `global` to every account that was a superuser when the migration ran — a one-time backfill. `sparkth_user` is the default role: every person's account holds it at its own `user` scope (a migration assigned it to every existing account; registration, Google sign-up and `create-user` assign it to each new one), and its default permissions, the `llm.config.*`, `compose.conversation.*`, `googledrive.*`, `file.upload` and `pxc.activity.*` names, are granted by later migrations, one of which also assigns the role to any account that never had it. `plugin_user` holds `plugin.use`; every person's account holds it at `global` (registration, Google sign-up and `create-user` assign it to each new one), so every person can use every plugin. The `pxc_lms` account holds neither default role. `pxc_lms_user` holds `pxc.activity.play` and `pxc.activity.edit`; a seed migration assigns it at `global` to the built-in `pxc_lms` account, which stands for the connected LMS, and to no other account. |

This table shows the scope each shipped permission declares and where it can be granted. Every shipped
permission declares one scope and is allowed at its parents.

| Declared scopes | Permissions | Can be granted at |
|---|---|---|
| `global` | `role.create`, `group.create`, `permission.read`, `audit.read` | `global` |
| `whitelist` | `email.whitelist.{read,create,delete}` | `whitelist`, `global` |
| `role` | `role.{read,update,delete,assign,revoke}` | `role`, `global` |
| `group` | `group.{read,update,delete}`, `group.member.{add,remove}` | `group`, `global` |
| `plugin` | `plugin.use`, `plugin.manage`, `analytics.read` | `plugin`, `global` |
| `user` | `user.read`, `llm.config.{create,read,update,delete}`, `file.upload`, `googledrive.{read,sync,delete}`, `pxc.activity.{read,update,delete,place,play,edit}` | `user`, `global` |
| `conversation` | `compose.conversation.{read,write}` | `conversation`, `user`, `global` |

Roles and their permissions are managed at runtime through the role-management REST API
under `/api/v1/permissions` (gated by `role.*` / `permission.read`). See the REST API docs
(`/docs`) for the endpoints. Permissions and scope kinds themselves are **not** editable
there — they are declared in code. A role can be created with its permissions in one request, as
when duplicating a role, so creating one needs `role.update` at `global` as well as `role.create`.
The request either lists the permissions, each of which must be declared, or names the role to
duplicate with `duplicate_of`; the new role then starts with that role's permissions, leaving out
any that is no longer declared.

You cannot add a permission to a role that is assigned at a scope where the permission cannot be granted.
The request answers 422 and names the permission and the scope. Revoke those assignments first, or put the
permission in another role.

A role can also be given to a user and taken from one through the API, with three routes (for a group, see
[Groups](#groups)):

| Route | Does | Needs |
|---|---|---|
| `GET /api/v1/permissions/roles/{role_id}/assignments/users?limit=&offset=` | Lists the active holders by assignment id, 50 a page (1 to 200), as `id`, `user_id`, `name`, `username`, `role_id`, `role_name`, `scope`, `scope_object_id` and `assigned_at` | `role.read` |
| `POST /api/v1/permissions/roles/{role_id}/assignments/users` with `{"user_ids": [7, 9], "scope": "global"}` | Gives the role to 1 to 100 users at one scope and answers 201 with one assignment per distinct user, in request order. It answers 409 and changes nothing when a user already holds the role at that scope | `role.assign` |
| `DELETE /api/v1/permissions/roles/{role_id}/assignments/users` with `{"assignment_ids": [3, 4]}` | Takes the role away by 1 to 100 assignment ids and answers 204 | `role.revoke` |

Each route checks its permission at the `role` scope, so a grant at one role reaches that role only. `scope` is
required, with `scope_object_id` for a scope that names objects, and is checked as the CLI checks it: an unknown
scope kind, an object id on a scope without objects, a missing object id on one with objects, and, for the
`plugin` scope, a plugin that is not loaded are all 422. A scope where one of the role's permissions cannot be
granted is 422 too. So is a role that holds a permission that is no longer registered. The error names the
permission. An unknown or deleted user, an unknown role, and an
assignment that is revoked, unknown or the assignment of another role are 404. A user who already holds the role
at that scope is 409. Giving and taking away are each all
or nothing: if any listed user or assignment is refused, nothing is changed and nothing is recorded. A request with
no ids, or with more than 100, is 422. `role.assign` is checked at the role, not at the scope being given. So a
holder at one role can give that role at any scope where all its permissions can be granted.
Revoking an assignment whose scope kind is no longer registered is 422 and leaves it, and every other assignment
in the request, in place.

Compose checks a conversation's permissions at the conversation itself where one is named, except that attaching
documents is checked at the owner's `user` scope. Reading one conversation, its last message and its attachments,
sending a turn into it, and detaching documents are checked at that conversation's `conversation` scope; listing
conversations and starting one are checked at a `user` scope. Attaching a document is checked at the conversation
owner's `user` scope, so a role granted at one conversation cannot add the owner's documents to it, and documents
such a holder names on a turn are not attached. A conversation granted this way does not appear in the holder's
conversation list, the holder opens it by id. A role assigned at a conversation takes effect there only for the
conversation permissions it holds, so a role holding only `compose.conversation.read` shares it view-only. A holder
of `compose.conversation.write` can also learn the conversation's history, because a turn replays it to the model;
a turn also retrieves from the documents already attached to the conversation, so a write grant exposes their
content too.

```bash
# let jane open one conversation, through a role that holds compose.conversation.read
make cli -- roles assign-role jane conversation-reader --scope conversation --scope-object-id <uuid>
```

Management of one role can be delegated through the `role` scope, the way a group's can (see
[Groups](#groups)): a role assigned at `role` with that role's id covers that role only. Listing
returns the roles the caller holds `role.read` at (every role for a `global` grant). A caller who
holds `role.read` nowhere gets 403, not an empty list. Creating a role stays at `global`.

Roles shipped with the app (`admin`, `sparkth_user`, `plugin_user`, `pxc_lms_user`) are **built-in**
(`is_builtin = true`) and cannot be changed: renaming one, editing its description, granting or revoking its
permissions, and deleting it all return `409`. Their permissions change only through a migration. An operator
who needs a variant creates a role of their own and grants it the permissions they want. Assigning a built-in
role to users or groups, and revoking it, work as for any other role. `pxc_lms_user` is seeded onto the
`pxc_lms` account, at `global`, and is not a default role. Roles created through the API are not built-in. A
migration that seeds a new shipped role sets `is_builtin = true` on it. Deleting a role also removes every
user and group assignment of it (active and revoked), recording `role.unassigned` per active user assignment
and `group.role_revoked` per active group assignment; the history stays in the audit trail. It removes every
grant scoped to the role (`role:<id>`) too, so a later role that reuses the id never inherits them.

Every role response also says who holds the role. `is_default` is true for the roles every person's account is
given when it is created (`sparkth_user` and `plugin_user`). `user_count` is how many people hold the role directly
and `group_count` how many groups hold it. Both count active assignments, each person or group once however
many scopes they hold it at. Someone who holds a role only through a group adds to its `group_count`, not its
`user_count`. `risks` lists the risks of the role's permissions, each once, so a client can warn before granting
the role.

`GET /api/v1/permissions/assignments` lists who holds which role, and where: the active role assignments of
users, a page of users at a time. `limit` and `offset` count users, every assignment of each user on the page
is returned together, and `total` is the number of users across all pages. Groups are not listed themselves: a
role a group holds is listed once for each of its members. It lists only the assignments of roles the caller
holds `role.read` at; a caller who holds it at `global` sees every role, and one who holds it at no role is
refused with 403. A page past the last one is empty and reports a `total` of 0. `role_id`, `scope` (a scope
kind) and `search` narrow the list and the total. `role_id` and `scope` each take a list of up to 10 values
and keep the assignments that match any of them. `search` keeps the users whose name contains every word of
the text, in any order and whatever its case. It matches the name only, never the email or username. A
`search` of only spaces is refused. A `role_id` the caller does not have access to is ignored. If the caller
has access to none of the requested roles, nothing is listed.

Each assignment carries `source`, how the user got the role: `user` when someone gave it to them, `group` when
they hold it through a group, or `system` for the two roles every account is given when it is created
(`sparkth_user` at its own `user` scope and `plugin_user` at `global`). Only a `group` assignment carries
`group_id` and `group_name`, and its `id` is the group's assignment. Reading a role's assignments therefore
shows which of its groups a user belongs to, without `group.read` on that group.

Users are ordered by their newest assignment, newest first, and users who only have system-granted roles come
last. Each user's assignments are ordered: given by a user, then through a group, then granted by the system.

A user who holds `plugin_user` at `plugin:<name>` instead of at `global` can use only those plugins.
Every person's account holds `plugin_user` at `global`, so an assignment at a plugin changes nothing until the `global`
assignment is revoked. To limit a user to some plugins, assign `plugin_user` at each allowed plugin and revoke
the `global` assignment:

```bash
make cli -- roles assign-role jane plugin_user --scope plugin --scope-object-id compose
make cli -- roles revoke-role jane plugin_user --scope global
```

A group the user belongs to that holds `plugin_user` (or any role with `plugin.use`) at `global` still gives them
every plugin; revoke that grant with `groups revoke-role-from-group`.

Every route of the built-in plugins is gated on `plugin.use` at `plugin:<name>`, except those the table above
names; a test fails on any plugin route that is neither gated nor listed with a reason.

A Compose turn is given the agents of only the plugins its caller holds `plugin.use` at. Course design is its own
plugin, `course-design`, so a user limited to `plugin:compose` can open Compose but is offered no agent. Assign
`plugin_user` at `course-design` too, at `rag` so Compose can read the documents they attach, and at each plugin whose
agent the user should get in Compose. If the planner still calls an agent it wasn't given, the call doesn't run and
records a `permission.denied` event whose target is that agent. A call to a name no agent has records a `tool.failed`
event naming it instead.

An LMS publishing tool lists and places the content of a plugin only for a caller who holds `plugin.use` at that
plugin. Asking by name for the content of another plugin is refused and records a `permission.denied` event;
listing records none.

When the account that connected a Slack workspace lacks `plugin.use` at `plugin:slack`, the bot replies in that
workspace that it is disabled instead of answering.

A PXC activity is shown to a browser through routes that carry a launch token instead of a Sparkth session: the
embed page, each of its assets, each action POST, and the activity's WebSocket. Each of these is checked, the
socket when it opens and again on every action it sends. A refused HTTP request answers 403 and a refused socket
is closed with code 4403. A token minted for a preview inside Sparkth is checked for the user it names. Any other
token comes from the LMS, which has no Sparkth accounts for its learners, and is checked for the built-in
`pxc_lms` account. The check needs `pxc.activity.edit` for an `edit` launch and `pxc.activity.play` or
`pxc.activity.edit` for any other, at the `user` scope of the activity's owner, or at `global` for a bundled
activity; a grant at `global` counts for either.

An operator narrows what the LMS may launch by revoking the `pxc_lms_user` assignment from `pxc_lms` and assigning
a role that holds the wanted permissions at the wanted scopes:

```bash
make cli -- roles revoke-role pxc_lms pxc_lms_user --scope global
make cli -- roles assign-role pxc_lms some_role --scope user --scope-object-id 12
```

Taking `pxc.activity.play` from `pxc_lms` does not stop learners while it still holds `pxc.activity.edit`, because
that permission allows a `play` launch too; remove both to stop them. A change reaches launches within 60
seconds, since a launch's answer is reused for that long. A refused launch records `permission.denied` for the
first permission that allows its level. On these routes the actor of that event is the account whose grant was
checked, the previewing user or `pxc_lms`, because the request carries no signed-in caller. When that account
does not exist, as when code serves before the `pxc_lms` seed migration has run, the event has no actor.
A denial recorded from a socket carries no request id and no address.

## Groups

A **group** is a flat, named set of users — the second assignee source for role grants.
Granting a role to a group at a scope is one `group_role_assignment` row, and every active
member holds that role there: "every math instructor gets the teacher role in course 42" is
one grant instead of one `role_assignment` per instructor, and membership churn (someone
joins or leaves the set) is a membership edit, not a grant edit.

- Groups are **flat by design** — no group-in-group nesting. Organizational hierarchy
  ("teachers belong to departments, which belong to universities") is a *scope*-hierarchy
  concern, answered by where in the scope tree a group's grant is placed, not by nesting
  groups.
- `can()` resolves group grants through the **same scope chain** as direct
  assignments — a group grant at `global` cascades to descendant scopes exactly like a
  direct one, and a role held through a group counts for `can()` like a direct role
  assignment.
- Membership and group-role assignments are **soft-deleted**: removing a member (or revoking
  a group's role) drops the inherited access, after the delay in [Caching](#caching), while keeping the
  history row for auditing.
  Deleting the group itself hard-deletes those history rows along with the group.
- Membership rows carry a **`source`** column (`"manual"` today); rule-driven membership can
  later own its `"rule"` rows without touching manually managed ones.

Group structure is managed through the REST API under `/api/v1/permissions/groups`
(CRUD, gated by `group.create`, `group.read`, `group.update` and `group.delete`; deleting a group
also deletes its memberships, its role assignments and every grant scoped to it). Every route that
returns a group includes `member_count` and `role_count`. `member_count` counts the active members
whose account is not deleted. `role_count` counts each role the group holds once, however many scopes
it holds it at, and leaves out revoked roles. Membership is
managed through the REST API as well as the CLI, with three routes under
`/api/v1/permissions/groups/{group_id}/members`:

| Route | Does | Needs |
|---|---|---|
| `GET /api/v1/permissions/groups/{group_id}/members` | Lists a page of the active members, oldest first, as `user_id`, `name`, `username` and `added_at` | `group.read` |
| `POST /api/v1/permissions/groups/{group_id}/members` with `{"user_ids": [7, 9]}` | Adds 1 to 100 users and answers 201 with one member per distinct user, in request order; a user already in the group is returned unchanged | `group.member.add` |
| `DELETE /api/v1/permissions/groups/{group_id}/members` with `{"user_ids": [7, 9]}` | Takes 1 to 100 users out and answers 204; a user who was not a member is skipped | `group.member.remove` |

A request for an unknown group is 404, and so is adding an unknown or deleted user. Adding is all or
nothing: if any listed user is unknown or deleted, no one is added and nothing is recorded. A request with no
users, or with more than 100, is 422. Each route checks its permission at the `group` scope, so a grant at one
group reaches that group's members only.
`GET /api/v1/permissions/groups/{group_id}/roles` lists the roles a group holds, with `group.read` checked at
that group's `group` scope. It returns a page of the active assignments, oldest first, each as `id`, `group_id`,
`group_name`, `role_id`, `role_name`, `scope`, `scope_object_id` and `assigned_at`; revoked ones are left out,
and an unknown group is 404.
Both listings are paged with the `limit` (1 to 200, default 50) and `offset` (default 0) query parameters.
A holder of `group.member.add` at a group can add any user, themselves included, and the added user then holds
every role the group holds.

A group's roles are managed through the REST API as well as the CLI, with three routes:

| Route | Does | Needs |
|---|---|---|
| `GET /api/v1/permissions/roles/{role_id}/assignments/groups?limit=&offset=` | Lists the active group assignments of the role by assignment id, 50 a page (1 to 200), as `id`, `group_id`, `group_name`, `role_id`, `role_name`, `scope`, `scope_object_id` and `assigned_at` | `role.read` |
| `POST /api/v1/permissions/roles/{role_id}/assignments/groups` with `{"group_ids": [3, 5], "scope": "global"}` | Gives the role to every member of 1 to 100 groups at one scope and answers 201 with one assignment per distinct group, in request order. It answers 409 and changes nothing when a group already holds the role at that scope | `role.assign` |
| `DELETE /api/v1/permissions/roles/{role_id}/assignments/groups` with `{"assignment_ids": [4, 6]}` | Takes the role away by 1 to 100 group assignment ids and answers 204 | `role.revoke` |

These routes check their permission at the `role` scope, not the group's, and `scope` and `scope_object_id` are
validated as for users. An unknown group, an unknown role, and an assignment that is revoked, unknown or the
assignment of another role are 404. A group that already holds the role at that scope is 409.
Giving and taking away are each all or nothing: if any listed group or
assignment is refused, nothing is changed and nothing is recorded. A request with no ids, or with more than 100, is
422. A user assignment's id is not found on the groups path, nor a group assignment's on the users path. Revoking
an assignment whose scope kind is no longer registered is 422 and leaves it, and every other assignment in the
request, in place. Members gain the role when it is assigned and lose it when it is revoked, after the delay in
[Caching](#caching).

The CLI manages the same operations:

```bash
# add a user (by username or email) to a group, or remove one
make cli -- groups add-member john cs-staff
make cli -- groups remove-member john cs-staff
# grant a role to every member of a group, at the global scope — and take it back
make cli -- groups assign-role-to-group cs-staff grader
make cli -- groups revoke-role-from-group cs-staff grader
# or scoped to one object — same --scope/--scope-object-id rules as roles assign-role
make cli -- groups assign-role-to-group cs-staff grader --scope course --scope-object-id 42
```

From application code, use the façade (`sparkth.lib.permissions`): `add_group_member`,
`remove_group_member`, `assign_role_to_group`, `revoke_role_from_group`,
`get_group_by_name`.

Management of one group can be delegated, like the per-role `role` scope. The endpoints that
address one group by `{group_id}` (get, update, delete, the member routes and the roles list) authorize
at the `group` scope, so a role assigned at `group` with that group's id covers that group only. A `global`
grant still satisfies them through the cascade. Listing returns the groups the caller holds `group.read` at
(every group for a `global` grant). A caller who holds `group.read` nowhere gets 403, not an
empty list. Creating a group stays at `global`. The scope object id is the group's numeric id,
listed by `GET /api/v1/permissions/groups`:

```bash
# let jane manage group 7 only, through a role that holds group.read / group.update
make cli -- roles assign-role jane group-manager --scope group --scope-object-id 7
```

## Audit trail

Every change to access control is written to the audit trail, in the same transaction as
the change itself, so a change that fails or is rolled back leaves no record. The engine
functions record the events, so the REST API, the CLI, and application code are all covered;
CLI commands are attributed to the `cli` system actor.

| Event | Recorded by | Target | Snapshot |
|---|---|---|---|
| `role.created`, `role.updated`, `role.deleted` | `create_role`, `update_role`, `delete_role` | `role` | name and description (before and after for an update) |
| `role.permission_granted`, `role.permission_revoked` | `update_role_permissions`, `create_role` (one event for each permission granted or revoked) | `role` | the permission |
| `role.assigned`, `role.unassigned` | `assign_role_to_user`, `revoke_role`, `delete_role`, `delete_group` | `user` | role id and name, scope, and scope object id |
| `group.created`, `group.updated`, `group.deleted` | `create_group`, `update_group`, `delete_group` | `group` | name and description (before and after for an update) |
| `group.member_added`, `group.member_removed` | `add_group_member`, `remove_group_member`, `delete_group` | `group` | the member's user id |
| `group.role_assigned`, `group.role_revoked` | `assign_role_to_group`, `revoke_role_from_group`, `delete_role`, `delete_group` | `group` | role id and name, scope, and scope object id |

The grant and add-member functions are idempotent, and so are the revoke and remove
functions. A call that changes nothing records nothing: the grant already exists, or there is
nothing active to revoke. Assigning a role is not idempotent. Giving a user or a group a role
it already holds at that scope raises `RoleAlreadyAssigned`. Nothing is stored or recorded. An
update that leaves a role's or group's name and description as they were also records nothing.
Deleting a role records `role.unassigned`
and `group.role_revoked` for each of its active assignments (users and groups) and for each
active grant scoped to it (revoked grants record nothing). Deleting a group records
`group.member_removed` and `group.role_revoked` for its active memberships and assignments, and
`role.unassigned` and `group.role_revoked` for the active grants at `group:<id>`.

A refused attempt to start a conversation is recorded against a conversation id that was never stored.

## Before adding one

A permission name is stored as a literal string in every `role_permission` row that grants
it, and `can()` matches it literally. Once a permission has been granted, renaming it revokes
it from every holder at once, and a rename or a removal leaves the old rows behind until a data
migration rewrites or deletes them. A scope kind is stored the same way, in the `scope` column of every assignment made at
it. Settle these before declaring one:

- **Is the action already covered?** If a declared permission already means exactly this
  action, gate on it. Reuse only on an exact match: gating a new action on an existing
  permission hands that action to everyone who already holds it.
- **What does it gate?** Name the routes or features that check it, and declare the
  permission in the same change as the code that checks it.
- **One permission or several?** A permission is the smallest thing an operator can grant.
  Actions behind one permission cannot later be granted apart without a data migration that
  rewrites every role holding it. Permissions that are always granted together add vocabulary
  with nothing to show for it.
- **Where is it checked?** At `global`, at an existing scope kind, or at a new one. A new
  scope kind needs a parent and is either objectless or object-bearing, and a grant at an
  objectless ancestor satisfies the check at every descendant (see
  [Scopes](#scopes-where-not-what)).
- **Who holds it after deploy?** Nobody, unless a data migration grants it to a seeded role
  (see *Add a role and its permissions* below). Granting it to `admin` that way gives it to
  every current admin after the delay that [Caching](#caching) gives for a migration. Left ungranted, an operator
  grants it at runtime through the role-management API, to a role they created: a built-in role's permissions change
  only by migration.
- **Does the UI check it?** The frontend checks a permission with `usePermissionCheck` (or
  `usePermissionChecks` for several), from `frontend/lib/permissions/hooks.ts`, which
  accept only a `PermissionName`, defined in `frontend/lib/permissions/names.ts`. The names are
  generated from the backend registries: core's go in `frontend/core/permissions/permissions.ts`, and a
  plugin's go in a `permissions.ts` inside that plugin (see [Frontend plugins](frontend-plugins.md)). Core's file
  also lists its scopes as `PERMISSION_SCOPES`, and the ones that name no object, such as `global`, as
  `OBJECTLESS_PERMISSION_SCOPES`. After you add, rename or remove a permission or a scope, run
  `make frontend.build.api` to regenerate them.
  `make test.frontend.api` fails while they are out of date.
  A plugin that adds a scope also registers it in the `PLUGIN_PERMISSION_SCOPES` slot, so the
  permissions pages can offer it (see [Frontend plugins](frontend-plugins.md#permissions-optional)).

## Extending the permission system

**Declare a permission or scope kind** — a plugin declares its own at module level in
`plugin.py`, or in a module of the plugin that its routes import when they need
the constant (routes cannot import from `plugin.py`, which imports them),
bound to a constant, never in the plugin class's `__init__`: the loader and the
plugin's own tests each construct the class, and a second declaration of a name raises
`ValueError`. Core declarations live in `sparkth.core.permissions` (permissions) and
`sparkth.core.permissions.scopes` (scope kinds). Import everything from
`sparkth.lib.permissions` — never from `sparkth.core` or the hook modules directly.

```python
# sparkth/plugins/grader/plugin.py
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.permissions import Permission
from sparkth.lib.permissions.scopes import GLOBAL, PermissionScope

# a scope kind's parent must already be registered (the global root always is)
COURSE = PermissionScope.create("course", parent=GLOBAL)
ASSIGNMENT_GRADE = Permission.create(
    "assignment.grade",
    gettext_noop("Grade assignments"),
    gettext_noop("Mark submissions and give feedback."),
    gettext_noop("Grader"),
    # the scopes it can be granted at; the parents of each are allowed too
    (COURSE,),
)
```

**Add a role and its permissions** — seed them in a migration:

```sql
INSERT INTO role (name, description, is_builtin, created_at, updated_at)
VALUES ('grader', 'Grades submissions', true, now(), now());
INSERT INTO role_permission (role_id, permission, created_at, updated_at)
VALUES ((SELECT id FROM role WHERE name = 'grader'), 'assignment.grade', now(), now());
```

**Assign a role to a user** — for bootstrapping, use the CLI (it looks the user up by
username or email):

```bash
# assign at the global scope
make cli -- roles assign-role john admin
# or at another objectless scope — no --scope-object-id, same as global
make cli -- roles assign-role jane "Whitelist Manager" --scope whitelist
# or scoped to one object — pass the scope kind and the object id
make cli -- roles assign-role john grader --scope course --scope-object-id 42
```

`--scope` must name a declared scope kind; an unknown kind is rejected rather than persisted
as a no-op. Whether `--scope-object-id` is required depends on the kind: an
`ObjectlessPermissionScope` must be assigned *without* one, a `PermissionScope` *with* one.
The CLI defers this to `assign_role_to_user`, which raises `InvalidScopeObjectId` on a mismatch. For the `plugin` scope
the CLI also checks that `--scope-object-id` names a loaded plugin, so a mistyped plugin name is rejected rather
than stored as a grant that reaches no plugin. The command also refuses a scope where one of the role's
permissions cannot be granted: it names the permission and the scope, and exits non-zero.
Assigning a role the user already holds at that scope says so and exits non-zero too. How soon the user's
permission checks see the new role assignment is in [Caching](#caching).

**Revoke a role from a user** with `roles revoke-role`, which takes the same arguments and `--scope` /
`--scope-object-id` options and removes only the assignment at that exact scope:

```bash
make cli -- roles revoke-role john admin
make cli -- roles revoke-role john grader --scope course --scope-object-id 42
```

An unknown scope kind or user, or a `--scope-object-id` that contradicts the scope kind, exits non-zero. A user
who holds no assignment of that role at that exact scope (a mistyped role name included) gets a "nothing revoked"
notice and exit zero, so a re-run is harmless. Built-in roles can be revoked from a user. `revoke-role` does not
check that a plugin is loaded, so a grant left on a plugin that was removed can still be revoked. How soon the
user's permission checks stop honouring it is in [Caching](#caching).

From application code, call `assign_role_to_user`:

```python
from sparkth.lib.permissions import assign_role_to_user
from sparkth.lib.permissions.scopes import GLOBAL

# GLOBAL names no object, so scope_object_id is None:
await assign_role_to_user("grader", user_id, GLOBAL, None, session)
# Scoped to one course (COURSE is your PermissionScope.create("course", …) result):
await assign_role_to_user("grader", user_id, COURSE, "42", session)
```

**Gate an endpoint on a permission** — call the gate that fits the route on the permission itself:
`.require(at)` for an objectless scope, `.require_for_object(at, ...)` for one object of an object-bearing
scope, and `.require_for_any_object(at)` for a route that names no object. `at` is the declared
`PermissionScope` **object** the permission must be granted at (e.g. `GLOBAL`, `WHITELIST`, your `COURSE`),
not its name.

The route names its object through exactly one keyword of `require_for_object`:

- `object_id`: a fixed id string.
- `path_param`: the name of the route's path parameter that holds the id. The path the guard checks at
  depends on the id:

    - An id of a stored object, in a scope that has a table model, is checked at the path stored for the
      object, so a role assignment at an ancestor object authorizes the route.
    - An id with no stored object is checked at the one-segment path `<scope name>:<id>`.
    - Every id of a scope that has no table model is checked at the one-segment path too, and the guard
      runs no lookup query for such a scope.
    - Every id of a scope with no ancestor object, such as `role` or `group`, is checked at the one-segment
      path too. Its records have no parent path, so the guard runs no lookup query either.

- `dependency`: an async FastAPI dependency returning the id as a `str` or `int`, the loaded
  `ScopeObjectMixin` record, or `None`:

    - An id is handled as under `path_param`, and so is a fixed `object_id`.
    - A record is checked at its own `path`, so a role assignment at an ancestor object authorizes it. The
      guard runs no lookup query for a record, so return the record when the route already loaded it.

  A record returned by a `dependency` is checked at its own scope, so to
  authorize at an owner's scope the dependency returns the owner's record or id, not the
  child record. The dependency returns `None` for a missing record. `None` is checked at the scope
  itself, so a caller who holds the permission only at objects gets 403 (and a denial audit row)
  and cannot tell a missing object from one they may not access. A caller who passes the check
  reaches the route, which raises its own not-found. The dependency runs after authentication, so
  an anonymous caller gets 401 first.

  To gate a record owned by a user, the dependency loads the record and raises the record's not-found
  error when it is missing (a 404 for everyone, with no denial audit row). A record that is itself a
  scope object is gated by returning the record, so grants at the record, at its owner and at `global`
  all authorize. A record that is not one is gated by returning the owner's id as the object id of the
  `user` scope. A caller who lacks the permission on an existing record gets 403.

A wrong combination of gate, scope and keywords raises `ValueError` at import time (a wiring error, never a silent 403):
`require` on an object-bearing scope, `require_for_object` on an objectless scope, and `require_for_object`
with none or more than one keyword.

```python
from fastapi import Depends
from sparkth.lib.permissions import COURSE_EDIT, EMAIL_WHITELIST_READ, THING_READ
from sparkth.lib.permissions.scopes import COURSE, GLOBAL, WHITELIST


# Global scope, as a route dependency:
@router.get("/things", dependencies=[Depends(THING_READ.require(GLOBAL))])
async def list_things(): ...


# Objectless scope — WHITELIST is a singleton, so it names no object:
@router.get("/whitelist", dependencies=[Depends(EMAIL_WHITELIST_READ.require(WHITELIST))])
async def list_whitelist(): ...


# Object-bearing scope — pass the PermissionScope object and the name of the path parameter
# carrying the object id (read from the URL on each request):
@router.patch(
    "/courses/{course_id}",
    dependencies=[Depends(COURSE_EDIT.require_for_object(COURSE, path_param="course_id"))],
)
async def edit_course(course_id: int): ...
```

**Gate a route that names no object** — a list or create route has no object of its own in its path, so it
cannot name one directly. Gate each kind of route as follows:

- **Create** checks at the scope the new object will live in. A root object (a group, a role) lives
  under `global`, so the route gates with `require(GLOBAL)`. A record the caller will own is created at
  the caller's own `user` scope: gate the route with `require_for_object(USER, dependency=get_current_user_id)`,
  where `get_current_user_id` returns the caller's id.
- **List** uses `.require_for_any_object(at)`. The dependency tells the route where the caller holds the
  permission, as `PermissionScopeObject` values. Each has the `permission_scope` and `scope_object_id` a role
  assignment is held at. It gives `None` when a role assignment at an objectless ancestor (`global`) covers
  every object. A role assignment whose object id contains a `/` names no object, so it is left out. A caller
  who holds the permission nowhere is refused with 403 and a `permission.denied` audit event. An objectless
  scope names no objects to list, so `require_for_any_object` raises `ValueError` for one. The route narrows
  its own query with the result:
  - For a scope with no ancestor object, such as `group`, the `scope_object_id` of each one is the id of an
    object the caller may list, as a string, and `get_scope_object_ids` collects them. A scope whose objects
    have integer keys passes the ids through `object_id_str_to_int`, which skips any id that is not a plain
    integer and keeps `None` as `None`.
  - For a scope under an ancestor object, the ids are not enough, because a role assignment at an ancestor
    object covers records whose ids it does not name. The route uses `get_accessible_scope_object_filter`
    (see "List the records under an ancestor object" below).

  Two kinds of list route gate another way:
  - A list route that must answer a caller who holds the permission nowhere with an empty list, not 403,
    calls `get_accessible_scope_role_assignments(user, permission, scope, session)` in its own dependency.
    `None` means every object, an empty set means none, and no audit row is written.
  - A list of one user's records takes an optional `owner_id` query parameter and gates with
    `require_for_object(USER, dependency=get_listed_owner_id)`. It returns `owner_id`, or the caller's id when
    absent, so listing another user's records needs the permission at that user's scope or at `global`.
    An `owner_id` that names no user is not looked up: a holder gets an empty list, a non-holder 403.

```python
from sparkth.lib.permissions import GROUP_READ, get_scope_object_ids, object_id_str_to_int
from sparkth.lib.permissions.scopes import GROUP, PermissionScopeObject


@router.get("/groups")
async def list_groups(
    accessible_scope_objects: set[PermissionScopeObject] | None = Depends(GROUP_READ.require_for_any_object(GROUP)),
    session: AsyncSession = Depends(get_async_session),
) -> list[GroupResponse]:
    # None: every group. Otherwise only the groups whose id is in the set.
    group_ids = object_id_str_to_int(get_scope_object_ids(accessible_scope_objects))
    return await load_groups(group_ids, session)  # your own query
```

**List the records under an ancestor object** — a role assignment at an ancestor object covers the records
beneath it, and a set of ids of the scope itself cannot say that. When the objects of a scope are the
records of a table model that inherits `ScopeObjectMixin` (see below), the route passes the model and what
`require_for_any_object` gives to `get_accessible_scope_object_filter(model, scope_objects)`. It returns a
SQL condition for the route to add to its own query:

- A record of the model matches by its own id, or when its stored parent path holds one of the scope objects
  as a whole segment, compared by exact text.
- A role assignment at an ancestor object with no records beneath it matches nothing, so the route answers
  with an empty list.

`get_accessible_scope_object_filter` raises `ValueError` for a model that overrides `path`. The
condition reads the stored `parent_scope_path`, so it cannot match a record by a path the model works out in
another way.

```python
from sqlmodel import select
from sparkth.lib.permissions import COURSE_READ, get_accessible_scope_object_filter
from sparkth.lib.permissions.scopes import PermissionScopeObject


@router.get("/courses")
async def list_courses(
    accessible_scope_objects: set[PermissionScopeObject] | None = Depends(COURSE_READ.require_for_any_object(COURSE)),
    session: AsyncSession = Depends(get_async_session),
) -> list[CourseResponse]:
    statement = select(Course)
    if accessible_scope_objects is not None:  # None: every course
        statement = statement.where(get_accessible_scope_object_filter(Course, accessible_scope_objects))
    return await load_courses(statement, session)  # your own query
```

**Make an object cascade** — a table model that is an object of a scope inherits `ScopeObjectMixin`,
sets its `scope`, and stores the path of its parent as `parent_scope_path` when it is created:

```python
from sqlmodel import Field
from sparkth.lib.permissions.scopes import ScopeObjectMixin


class Course(ScopeObjectMixin, table=True):
    scope = COURSE  # the PermissionScope this model is an object of

    id: int | None = Field(default=None, primary_key=True)


async def create_course(org: Org, session: AsyncSession) -> Course:
    course = Course(parent_scope_path=org.path)
    session.add(course)
    await session.flush()
    return course  # course.path is now "org:5/course:<id>"
```

`path` is the parent's path plus the object's own `<scope name>:<scope_id>` segment, derived
when read, so the stored column never needs the object's own id (which an autoincrement key only
gets on insert). `scope_id` is the record's `id` as a string. A model keyed by another attribute names
that attribute in `scope_id_field_name`, as in `scope_id_field_name = "uuid"`. Every table model that
adopts the mixin is registered under its scope when the class is defined, with no registration code, so
core can find the table model of a scope. Defining the class raises `ValueError` in two cases:

- The table model overrides `scope_id`.
- The scope already has another table model.

The core models `Role` and `Group` adopt the mixin for the `role` and `group` scopes. Both scopes sit
directly under `global`, so their `parent_scope_path` stays empty.

An id may not contain `/`, since it would add path segments; building the path raises
`InvalidScopeObjectId`. A root-level object, whose parent scope is objectless, leaves
`parent_scope_path` as `None`. **Moving an object means rewriting the `parent_scope_path`** of it
and of everything beneath it: nothing derives it later.

Then gate routes with `require_for_object`, with a fixed `object_id` or a `dependency` returning the record:

```python
# Fixed id: a plugin's routes check the grant held at plugin:grader.
@router.get("/status", dependencies=[Depends(PLUGIN_USE.require_for_object(PLUGIN, object_id="grader"))])
async def status(): ...


async def load_course(course_id: int, session: AsyncSession = Depends(get_async_session)) -> Course | None:
    return await session.get(Course, course_id)  # None for a missing course: the check denies, not 404


# The record's path includes its org, so a grant at the org authorizes the edit.
@router.patch(
    "/courses/{course_id}",
    dependencies=[Depends(COURSE_EDIT.require_for_object(COURSE, dependency=load_course))],
)
async def edit_course(course_id: int): ...
```

The returned dependency resolves the current user, checks the permission, and returns the
authenticated `User`. Put it in `dependencies=[...]` to gate a route, or inject it as a
parameter (`user: User = Depends(...)`) when the handler needs the authorized user — both
enforce the permission identically. A missing permission yields **403**.

Every 403 from these dependencies is recorded in the audit trail as a `permission.denied`
event: the caller is the actor, the target is the permission checked, and `error_detail`
names the scope (e.g. `scope=role:7`). The row is committed in its own transaction before
the 403 is raised, so it survives the request's rollback; if the write fails, the request
fails rather than returning 403. Calling `can()` or `batched_can()` directly, or the
`/permissions/can/batch` probe below, records nothing.

Code that turns down one thing a caller asked for by name, without refusing the whole request, records
the same event with `await PERMISSION.record_denial(SCOPE, scope_path)`. It writes the row the same way
and does not refuse the request; a failed write still fails the caller. A list that only leaves out what
the caller may not use records nothing.

To turn object ids into the paths a check runs at, call
`get_permission_scope_objects(scope, ids, session)` from `sparkth.lib.permissions`. It returns one
`PermissionScopeObject` for each distinct id, in the order given, with the id in `scope_object_id`, the
stored object in `scope_object` (`None` when nothing is stored) and the scope path in `path`. The path
depends on what is stored:

- The id of a stored object, in a scope that has a table model, gets the path stored for the object.
  That path includes the ancestor objects, so a role assignment held at one of them counts.
- An id with no stored object gets the one-segment path `<scope name>:<id>`.
- Every id of a scope that has no table model gets the one-segment path too.
- Every id of a scope with no ancestor object gets the one-segment path too. Nothing is read for such a
  scope, so `scope_object` is `None` for a role or a group even when it is stored.

When the objects are read, two spellings of one value (`07` and `7`, or an upper-case UUID) get the same
stored object.

**Check the current user's permissions** — a client (e.g. the web UI) can ask whether the
authenticated user holds permissions via `POST /api/v1/permissions/can/batch`. The body is a list of
checks, at most `MAX_PERMISSION_CHECKS` (50), each with `permission`, `scope` (required, e.g.
`global`) and an optional `scope_object_id`. The response has one result per check, in request
order. Each result repeats its check and adds `allowed` (`true` or `false`), so the same permission
can be checked at two scopes. A single check is a list of one, and `batched_can()` answers them all
from the user's permission grants (see [Caching](#caching)).

What a check answers depends on what it names:

- With the `scope_object_id` of a stored object, in a scope that has a table model, the check runs at the
  path stored for the object. A role assignment at an ancestor object answers `true`: `assignment.grade` held at
  `org:5` is `true` for a `course` stored under that org.
- With a `scope_object_id` that names no stored object, the check runs at the one-segment path
  `<scope name>:<id>`. Only a role assignment at the object itself or at an objectless ancestor answers `true`.
- With a `scope_object_id` in a scope that has no table model, or in a scope with no ancestor object, the
  check runs at the one-segment path too.
- Without `scope_object_id`, an object-bearing scope answers `true` when the user holds the permission in
  any of three places: at an object of the scope, at an object of an ancestor scope, or at an objectless
  ancestor. `require_for_any_object()` lets a caller through by the same rule.
  `{"permission": "group.read", "scope": "group"}` is `true` for a role assignment at `global` or at any
  `group:<id>`. `{"permission": "assignment.grade", "scope": "course"}` is `true` for a role assignment at
  any `org:<id>`, even when no course is stored under that org.
- An objectless scope answers for the scope itself.

A check without a scope, an unknown permission or scope name, or a `scope_object_id` containing `/`
rejects the whole request with 422, and no check is answered.

The probe is a convenience for gating UI, not a security boundary, since every endpoint still
enforces its own permission and returns 403.

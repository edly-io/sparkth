# Permissions

The permission system decides who can do what in Sparkth, and where they can do it. This page covers its terms, the
scopes, permissions and roles that ship with Sparkth, how to add your own, and how to manage roles and groups.

## Terminology

| Term                | Meaning                                                                                                |
|---------------------|--------------------------------------------------------------------------------------------------------|
| **Permission**      | One action a user can be allowed to do, such as `role.create` for creating roles.                      |
| **Role**            | A named set of permissions, such as `admin`. Users get permissions only through roles.                 |
| **Scope**           | Where a permission applies, such as everywhere (`global`) or for one plugin (`plugin`).                |
| **Parent scope**    | The wider scope that contains another one, such as `user`, which contains that user's `conversation`s. |
| **Role assignment** | A role given to a user or a group at one scope, such as `admin` given to Jane at `global`.             |
| **Group**           | A named set of users. Every member gets the roles assigned to the group.                               |
| **Built-in role**   | A role that ships with Sparkth. It can be assigned to anyone, but not edited or deleted.               |

## Scopes

A scope answers "where?". A role assigned at a scope also applies to everything inside that scope, so a role assigned
at `global` applies everywhere.

| Scope          | Type            | Parent   | What a role assigned here applies to                              |
|----------------|-----------------|----------|-------------------------------------------------------------------|
| `global`       | Without objects | None     | All of Sparkth.                                                   |
| `whitelist`    | Without objects | `global` | The list of emails and domains that may sign up.                  |
| `role`         | With objects    | `global` | One role, such as letting a user edit only that role.             |
| `group`        | With objects    | `global` | One group, such as letting a user manage only that group.         |
| `user`         | With objects    | `global` | One user's own records, such as their AI keys and files.          |
| `plugin`       | With objects    | `global` | One plugin, such as letting a user use only Compose.              |
| `conversation` | With objects    | `user`   | One Compose conversation. The Compose plugin declares this scope. |

### Types of Scopes

#### Objectless Scopes

Scopes that do not have multiple objects or rows in the codebase and database respectively. For example there is only
one whitelist for the entire platform, not multiple. Hence the `whitelist` is an objectless scope.

#### Object-Bearing Scopes

Scopes that do have multiple objects or rows in the codebase and database respectively. For example, there will be
multiple courses with different IDs, and each course is an object of the course scope.

#### Comparison

Every scope is one of two types. The type decides whether a role assignment has to name an object:

|                                        | Scope with objects                        | Scope without objects           |
|----------------------------------------|-------------------------------------------|---------------------------------|
| **What it covers**                     | One object out of many, such as one group | One thing that exists only once |
| **Does a role assignment need an id?** | Yes, the id of the object                 | No                              |
| **Example**                            | `group`, id `7`: only group 7             | `global`: all of Sparkth        |
| **Class to declare it**                | `PermissionScope`                         | `ObjectlessPermissionScope`     |

### The same role at different scopes

The same role gives different access at different scopes. For example, take a role that holds `group.update`:

| Assigned at     | What its holder can rename |
|-----------------|----------------------------|
| `global`        | Every group.               |
| `group`, id `7` | Group 7 only.              |

And take a role that holds `compose.conversation.read`:

| Assigned at               | What its holder can open          |
|---------------------------|-----------------------------------|
| `global`                  | Every conversation of every user. |
| `user`, id `12`           | Every conversation of user 12.    |
| `conversation`, id `<id>` | That one conversation.            |

### How a permission is checked up the hierarchy

Scopes form a hierarchy, with `global` at the top. A check starts at the object the user wants to act on and moves
up through its parents. It passes as soon as one of the user's roles has the permission at any of those levels.

For example, say a plugin declares `org` under `global`, `course` under `org`, and `quiz` under `course`. A check on
quiz 777, which is in course 123 of org 5, looks for the permission at these levels:

```text
quiz:777 → course:123 → org:5 → global
```

Here is who can edit quiz 777, given a role that holds `quiz.edit`:

| Role assigned at   | Can edit quiz 777? | Why                                    |
|--------------------|--------------------|----------------------------------------|
| `quiz`, id `777`   | Yes                | It is the quiz itself.                 |
| `course`, id `123` | Yes                | The quiz is in this course.            |
| `org`, id `5`      | Yes                | The quiz's course is in this org.      |
| `global`           | Yes                | `global` contains everything.          |
| `quiz`, id `778`   | No                 | It is another quiz in the same course. |
| `course`, id `124` | No                 | It is another course.                  |

A check only moves up, never down. A role assigned at quiz 777 gives no access to course 123.

To move up from a quiz, Sparkth has to know which course it is in. The database model of the quiz must inherit
`ScopeObjectMixin` from `sparkth.lib.permissions.scopes`, and each quiz must store the path of its parent, here
`org:5/course:123`, in `parent_scope_path`. The `Conversation` model in `sparkth/plugins/compose/models.py` is an
example.

### Declare a scope

Give the scope a name and a parent, and pick the class for its [type](#types-of-scopes). Use `PermissionScope`
for a scope with objects:

```python
from sparkth.lib.permissions.scopes import GLOBAL, PermissionScope

FOO = PermissionScope.create("foo", parent=GLOBAL)
```

Use `ObjectlessPermissionScope`, from the same module, for a scope without objects. Only core can declare one. A
plugin's scope must have objects.

## Permissions

A permission answers "what?". Its name is what it acts on, then the action, joined by dots: `role.create`,
`group.member.add`. A plugin puts its own name first, as in `googledrive.sync`.

The **Scope** column is the narrowest scope the permission can be given at. Its parent scopes work too.

### Core permissions

| Permission               | Scope       | What it allows                                                   |
|--------------------------|-------------|------------------------------------------------------------------|
| `email.whitelist.read`   | `whitelist` | See which emails and domains may sign up.                        |
| `email.whitelist.create` | `whitelist` | Let a new email or domain sign up.                               |
| `email.whitelist.delete` | `whitelist` | Stop an email or domain from signing up.                         |
| `role.create`            | `global`    | Create roles. Also needs `role.update` at `global`.              |
| `role.read`              | `role`      | See roles, what each one allows and who holds it.                |
| `role.update`            | `role`      | Rename a role and change its permissions.                        |
| `role.delete`            | `role`      | Delete a role and take it away from everyone.                    |
| `role.assign`            | `role`      | Give a role to users or groups.                                  |
| `role.revoke`            | `role`      | Take a role away from users or groups.                           |
| `group.create`           | `global`    | Create groups.                                                   |
| `group.read`             | `group`     | See a group, its members and its roles.                          |
| `group.update`           | `group`     | Rename a group and change its description.                       |
| `group.delete`           | `group`     | Delete a group and take its roles away from its members.         |
| `group.member.add`       | `group`     | Add users to a group, which gives them the group's roles.        |
| `group.member.remove`    | `group`     | Take users out of a group, and the group's roles away from them. |
| `permission.read`        | `global`    | List the permissions a role can hold.                            |
| `analytics.read`         | `plugin`    | See a plugin's analytics. The dashboards need it at `global`.    |
| `audit.read`             | `global`    | Read and export the audit log.                                   |
| `user.read`              | `user`      | See a user's details, such as their name and email.              |
| `llm.config.create`      | `user`      | Add an AI key.                                                   |
| `llm.config.read`        | `user`      | See saved AI providers and models.                               |
| `llm.config.update`      | `user`      | Edit, rotate or switch the active AI key.                        |
| `llm.config.delete`      | `user`      | Delete an AI key.                                                |
| `plugin.use`             | `plugin`    | Use a plugin's features.                                         |
| `plugin.manage`          | `plugin`    | Switch a plugin on or off for every user.                        |
| `file.upload`            | `user`      | Upload files to read in conversations.                           |

### Plugin permissions

| Permission                   | Scope          | What it allows                                            |
|------------------------------|----------------|-----------------------------------------------------------|
| `compose.conversation.read`  | `conversation` | Open a Compose conversation and its files.                |
| `compose.conversation.write` | `conversation` | Send messages and attach files in a Compose conversation. |
| `googledrive.read`           | `user`         | See connected Google Drive folders and synced files.      |
| `googledrive.sync`           | `user`         | Fetch new and changed files from Google Drive.            |
| `googledrive.delete`         | `user`         | Delete synced files from Sparkth.                         |
| `pxc.activity.read`          | `user`         | List PXC activities and read their files.                 |
| `pxc.activity.update`        | `user`         | Change a PXC activity from chat.                          |
| `pxc.activity.delete`        | `user`         | Delete a PXC activity and its learners' data.             |
| `pxc.activity.place`         | `user`         | Put a PXC activity into an LMS course.                    |
| `pxc.activity.play`          | `user`         | Open a PXC activity as a learner.                         |
| `pxc.activity.edit`          | `user`         | Open a PXC activity as its author or as a learner.        |
| `slack.workspace.connect`    | `plugin`       | Connect or disconnect the Slack workspace for every user. |

### Declare a permission

A permission says what it is for and where it can be given:

```python
from sparkth.lib.i18n import gettext_noop
from sparkth.lib.permissions import Permission, PermissionRisk
from sparkth.lib.permissions.scopes import GLOBAL, PermissionScope

FOO = PermissionScope.create("foo", parent=GLOBAL)

FOO_CREATE = Permission.create(
    "foo.create",
    gettext_noop("Create foos"),
    gettext_noop("Add new foos."),
    gettext_noop("Foo"),
    (GLOBAL,),
)
FOO_DELETE = Permission.create(
    "foo.delete",
    gettext_noop("Delete foos"),
    gettext_noop("Delete a foo for everyone."),
    gettext_noop("Foo"),
    (FOO,),
    risks=(PermissionRisk.DELETES,),
)
```

| Argument    | What it is                                                                                                                                |
|-------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| Name        | The name that roles store. It must be unique.                                                                                             |
| Label       | The short name people see in the web app.                                                                                                 |
| Description | One sentence on what the permission allows.                                                                                               |
| Category    | The heading the permission is listed under. A plugin uses its own name.                                                                   |
| Scopes      | Where the permission can be given. The parents of each scope are allowed too.                                                             |
| `risks`     | Optional. A warning for whoever gives the permission out: it deletes things, shows private data or lets its holder give access to others. |

Creating a foo is checked at `global`, because the foo does not exist yet. Deleting one is checked at that foo.

!!! warning "Always declare via `.create()`, never the bare constructor"
    Only `.create()` registers a permission or a scope with Sparkth, and only `.create()` refuses a name that is
    already taken. One built with `Permission(...)` or `PermissionScope(...)` looks the same in code, but Sparkth does
    not know it exists: a permission allows nothing, and a role cannot be assigned at the scope.

    Bind each declaration to a constant at the top level of the module, and import that constant wherever you need it.

## Roles

A role answers "who can do what?" by bundling permissions that belong together. A user can hold many roles, each at its
own scope.

A role is only as powerful as the permissions in it. Assigning a role at `global` applies it everywhere, but does not
make its holder an admin.

### Built-in roles

| Role           | Who holds it                              | What it allows                                                             |
|----------------|-------------------------------------------|----------------------------------------------------------------------------|
| `admin`        | Users an operator assigns it to           | Manage users' access, the whitelist, plugins, analytics and the audit log. |
| `sparkth_user` | Every user, at their own `user` scope     | Work with their own AI keys, files, conversations and activities.          |
| `plugin_user`  | Every user, at `global`                   | Use every plugin.                                                          |
| `pxc_lms_user` | The `pxc_lms` system account, at `global` | Let a connected LMS open PXC activities.                                   |

`admin` does not include the permissions of `sparkth_user`, so the role alone does not open another user's
conversations. It does let its holder assign any role to anyone, themselves included.

### Custom roles

Anyone who may create roles can add more, from the permissions pages of the web app or with the
[REST API](#manage-roles-and-groups-with-the-rest-api). Some examples:

| Role                | Permissions in it                                       | Assigned at            | What its holder can do                    |
|---------------------|---------------------------------------------------------|------------------------|-------------------------------------------|
| `compose-analyst`   | `analytics.read`                                        | `plugin`, id `compose` | See the analytics of Compose only.        |
| `team-lead`         | `group.read`, `group.member.add`, `group.member.remove` | `group`, id `7`        | Manage the members of group 7 only.       |
| `whitelist-manager` | `email.whitelist.read`, `email.whitelist.create`        | `whitelist`            | See who may sign up, and add to the list. |

A role can only be assigned at a scope that suits every permission in it. For example, a role that holds `audit.read`
can only be assigned at `global`.

## Gate an API route

To gate a route, add the permission to its dependencies. A user without the permission gets a 403. Choose the call by
what the route acts on:

| The route acts on                                              | Call                                                 | Example                                                                |
|----------------------------------------------------------------|------------------------------------------------------|------------------------------------------------------------------------|
| No object, such as a create route                              | `require(<scope>)`                                   | `FOO_CREATE.require(GLOBAL)`                                           |
| One object named in the URL                                    | `require_for_object(<scope>, path_param="<name>")`   | `FOO_DELETE.require_for_object(FOO, path_param="foo_id")`              |
| One fixed object                                               | `require_for_object(<scope>, object_id="<id>")`      | `PLUGIN_USE.require_for_object(PLUGIN, object_id="foo")`               |
| An object the route has to look up, such as the signed-in user | `require_for_object(<scope>, dependency=<function>)` | `FILE_UPLOAD.require_for_object(USER, dependency=get_current_user_id)` |
| A list of objects                                              | `require_for_any_object(<scope>)`                    | `GROUP_READ.require_for_any_object(GROUP)`                             |

The function given as `dependency` is an async FastAPI dependency. It returns the object's id or its database record,
or `None` when the object does not exist. `get_current_user_id` comes from `sparkth.lib.auth`.

With the permissions declared above in `sparkth/plugins/foo/permissions.py`, the routes look like this:

```python
from fastapi import APIRouter, Depends

from sparkth.lib.permissions.scopes import GLOBAL
from sparkth.plugins.foo.permissions import FOO, FOO_CREATE, FOO_DELETE

router = APIRouter()


@router.post("/foos", dependencies=[Depends(FOO_CREATE.require(GLOBAL))])
async def create_foo() -> None: ...


@router.delete("/foos/{foo_id}", dependencies=[Depends(FOO_DELETE.require_for_object(FOO, path_param="foo_id"))])
async def delete_foo(foo_id: int) -> None: ...
```

- A list route has to leave out the objects its user may not see. `require_for_any_object()` gives the route the
  objects the user's roles are assigned at, or `None` when the user may see all of them.
  `sparkth/api/v1/permissions/routes/groups.py` has an example.
- To check a permission outside a route, call `can()` from `sparkth.lib.permissions`.

## Manage roles and groups with the REST API

Every route below is under `/api/v1/permissions`. The full list of routes, with their parameters and responses, is in
the [REST API docs](https://sparkth.edly.space/docs).

| To do this                   | Call                                            | Permission needed               |
|------------------------------|-------------------------------------------------|---------------------------------|
| List all permissions         | `GET /api/v1/permissions`                       | `permission.read`               |
| List roles                   | `GET .../roles`                                 | `role.read`                     |
| Create a role                | `POST .../roles`                                | `role.create` and `role.update` |
| Replace a role's permissions | `PUT .../roles/{role_id}/permissions`           | `role.update`                   |
| Give a role to users         | `POST .../roles/{role_id}/assignments/users`    | `role.assign`                   |
| Take a role from users       | `DELETE .../roles/{role_id}/assignments/users`  | `role.revoke`                   |
| Give a role to groups        | `POST .../roles/{role_id}/assignments/groups`   | `role.assign`                   |
| Take a role from groups      | `DELETE .../roles/{role_id}/assignments/groups` | `role.revoke`                   |
| Create a group               | `POST .../groups`                               | `group.create`                  |
| Add users to a group         | `POST .../groups/{group_id}/members`            | `group.member.add`              |
| Take users out of a group    | `DELETE .../groups/{group_id}/members`          | `group.member.remove`           |

The examples below run against a local server, with an access token from `POST /api/v1/auth/login` in
`$TOKEN`.

### Create a role

```bash
curl -X POST http://localhost:7727/api/v1/permissions/roles \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name": "compose-analyst", "description": "Sees Compose analytics", "permissions": ["analytics.read"]}'
```

The response holds the `id` of the new role. The next examples use `5`.

### Give a role to users

This gives role 5 to users 7 and 9, for the Compose plugin only:

```bash
curl -X POST http://localhost:7727/api/v1/permissions/roles/5/assignments/users \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"user_ids": [7, 9], "scope": "plugin", "scope_object_id": "compose"}'
```

Leave `scope_object_id` out for a scope without objects, such as `{"user_ids": [7, 9], "scope": "global"}`.

### Give a role to a group

Create the group, add users to it, then give it the role. The example assumes the new group gets the id `3`:

```bash
curl -X POST http://localhost:7727/api/v1/permissions/groups \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name": "cs-staff", "description": "Computer science staff"}'

curl -X POST http://localhost:7727/api/v1/permissions/groups/3/members \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"user_ids": [7, 9]}'

curl -X POST http://localhost:7727/api/v1/permissions/roles/5/assignments/groups \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"group_ids": [3], "scope": "plugin", "scope_object_id": "compose"}'
```

A user added to the group later gets the role too, and loses it on leaving the group.

## Manage roles and groups with the CLI

The CLI assigns roles and changes who is in a group. It cannot create a role or a group, so create those in the web app
or with the REST API first. Users are named by username or email.

```bash
# Give a role to a user everywhere, then take it away
make cli -- roles assign-role jane admin
make cli -- roles revoke-role jane admin

# Give a role to a user for one plugin
make cli -- roles assign-role jane compose-analyst --scope plugin --scope-object-id compose

# Add a user to a group, then take them out
make cli -- groups add-member jane cs-staff
make cli -- groups remove-member jane cs-staff

# Give a role to a group for one plugin, then take it away
make cli -- groups assign-role-to-group cs-staff compose-analyst --scope plugin --scope-object-id compose
make cli -- groups revoke-role-from-group cs-staff compose-analyst --scope plugin --scope-object-id compose
```

- Without `--scope`, a command works at `global`.
- A role is taken away only at the scope you name. Revoking `admin` at `global` leaves an assignment at another scope
  in place.

The CLI skips the permission checks of the REST API. Use it to give the first `admin` role on a new server.

## Caching

Sparkth keeps the permissions of each user in Redis, so that a check does not have to read the database every time. How
soon a change takes effect depends on how it was made:

| Change                                                        | Takes effect                                                                                                                                     |
|---------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------|
| Made with the web app, the REST API or the CLI                | From the next request                                                                                                                            |
| Made by a migration                                           | From the next request after `make migrations` ends or the app starts                                                                             |
| Made directly in the database, such as by a raw SQL statement | From the next request after `roles clear-permission-cache` runs, or within `PERMISSION_CACHE_TTL_SECONDS` (60 by default), whichever comes first |
| Made while Redis is not working                               | Within `PERMISSION_CACHE_TTL_SECONDS`                                                                                                            |

- A request that is already running can keep the old permissions until it ends.
- To change roles or groups in your own code, use the functions in `sparkth.lib.permissions` or the database models,
  never raw SQL. Sparkth does not notice raw SQL, so users keep their old permissions for a while.
- After a change made directly in the database, run `make cli -- roles clear-permission-cache`. The change
  then takes effect from the next request.
- When Redis is down or slow, a check reads the database, so no request fails. A check waits up to one second for
  a Redis that does not answer. A change to roles or groups waits up to two seconds, and its database transaction
  stays open for the first half second.
- Set `PERMISSION_CACHE_TTL_SECONDS=0` to make a process read permissions from the database only. The process still
  needs Redis when it changes roles or groups, to tell the other processes to stop using the old permissions. Without
  Redis the change is saved, but those processes can keep the old permissions until their
  `PERMISSION_CACHE_TTL_SECONDS` passes.

!!! warning "Protect Redis with a password in production"
    Anyone who can write to Redis can give any user any permission.

## Where the code lives

| Path                                      | What it holds                                                        |
|-------------------------------------------|----------------------------------------------------------------------|
| `sparkth/lib/permissions/`                | The public library. Plugins import permissions only from here.       |
| `sparkth/core/permissions/`               | The core permissions, and the code that checks, assigns and revokes. |
| `sparkth/core/permissions/cache.py`       | The permission cache.                                                |
| `sparkth/core/permissions/scopes/`        | The core scopes.                                                     |
| `sparkth/plugins/<plugin>/permissions.py` | The permissions and scopes of one plugin.                            |
| `sparkth/api/v1/permissions/`             | The REST API for roles, groups and role assignments.                 |
| `sparkth/cli/`                            | The `roles` and `groups` commands.                                   |
| `frontend/lib/permissions/`               | The hooks a page or a frontend plugin uses to check a permission.    |
| `frontend/core/permissions/`              | The components behind the permissions pages.                         |

## Where to add code

| To add                                   | Put it in                                                                                                                                |
|------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------|
| A core permission                        | `sparkth/core/permissions/__init__.py`, exported from `sparkth/lib/permissions/__init__.py`, with its tests in `tests/permissions/`      |
| A core scope                             | `sparkth/core/permissions/scopes/__init__.py`, exported from `sparkth/lib/permissions/scopes.py`, with its tests in `tests/permissions/` |
| A plugin's permission or scope           | `sparkth/plugins/<plugin>/permissions.py`, with its tests in `sparkth/plugins/<plugin>/tests/`                                           |
| A permission check on a route            | The route's decorator, as shown in [Gate an API route](#gate-an-api-route)                                                               |
| A built-in role, or a permission for one | A new migration in `sparkth/migrations/app/versions/`                                                                                    |

- After you add, rename or remove a permission or a scope, run `make frontend.build.api` to update the names the
  frontend uses.
- After you add a scope to a plugin, register it in the
  [plugin's frontend](frontend-plugins.md#permissions-optional) too, so the permissions pages can offer it.
- Nobody holds a new permission until it is added to a role.
- Renaming a permission takes it away from everyone who holds it, unless a migration also renames it in the database.

## How it fits together

A route names the permission it needs and the scope to check it at. Sparkth lets the user through when one of their
roles, held directly or through a group, has that permission at that scope or at one of its parents. For example, a
user who holds `group.update` at one group can rename that group only, and a user who holds it at `global` can rename
any group.

The frontend checks permissions only to hide what a user cannot use. The backend route is what enforces them.

## Read next

- [Permissions reference](../reference/permissions.md): the classes and functions in detail.
- [User management](user-management.md): how to create users and reset passwords.
- [Frontend plugin development](frontend-plugins.md#permissions-optional): permissions in a plugin's frontend.
- [Audit events](audit-events.md): the audit log, and how to read the history of a role or a group.

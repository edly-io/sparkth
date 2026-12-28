---
name: sparkth-permissions
description: Use when adding, changing or removing a Sparkth permission, gating a route or a MCP tool with a Sparkth permission.
---

# Permissions

The following instructions explain how to define permissions for Sparkth and use them in gating API endpoint routes and 
MCP tools.
A detailed guide on Sparkth permissions is in [`docs/guides/permissions.md`](../../../docs/guides/permissions.md).

## 1. Defining Permissions

Sparkth's permisison core module is defined at `sparkth/core/permissions/`.

### i. Permisssions vs Scopes

Permissions are the actual permissions that a user can have such as `course.read` and `course.update` which give read 
and edit access of a cours. Scopes are entities where a permission is granted at. For example "Alice can read course 49" 
would be true when user "Alice" would have `course.read` permission granted at the scope `course:49` where 49 is the ID 
of the course. A scope is a representation of a database entity table.

### ii. Guidelines for Defining Permissions
- ALWAYS check if a permission or scope already exists, re-use them.
- NEVER declare, rename, split, merge or drop a permission or a scope, and never grant one to
a role, on your own judgement, ALWAYS get the developer's handoff first.
- ONLY define permissions via `sparkth.lib.permissions::Permission.create`.
- ALWAYS define permissions in a file named `permissions.py`, unless the developer asks for a different file.
- NEVER make a decision about a permissions yourself, always generate a message/document to get the developer's response
 about the relevant permission or scope.
- A permission named in an issue, or a requirement that implies one is still a proposal until the developer says to 
implement it. Ask once, naming anything left open, and take the answer as the decision.

### iii. Red Flags: Stop and Ask
Do no make any decisions yourself when it comes to defining and using permissions. Following are some of thescenarios 
where you should stop and get the handoff form the developer.

- You are about to write `Permission.create("...")` with a name nobody gave you
- You are choosing between one permission and several (`thing.read` vs `thing.read` + `thing.export`)
- You are gating a new action on an existing permission
- You are defining a scope, or choosing its parent or whether the scope is objectless or object-bearing.
- You are writing a migration that grants a permission a role.
- You are renaming or removing a declared permission.
- You are reading a requirement as the answer.

### iv. When to ask for Explicit Developer Handoff
You are only supposed to make recommendations about permissions to the user, you are never the decider. Following are 
some example scenarios where you should take explicit handoff from the developer.

| Rationalization                                                   | Reality |
|-------------------------------------------------------------------|-----------------------------------------------------------------------------------|
| "The developer is offline, so I'll decide and flag it"            | The proposal is the deliverable. Stop there.                                      |
| "The permission part doesn't depend on the open question"         | The name, the scope and the grant are open questions.                             |
| "'No manual setup' means a grant migration to admin"              | That hands it to every admin on deploy. Propose the grant.                        |
| "Splitting now is cheap, splitting later costs a migration"       | That is the trade-off to put in the proposal. The choice stays theirs.            |
| "It follows the resource.action pattern, so the name is obvious"  | A pattern makes a name plausible, not agreed. A rename after a grant revokes it.  |
| "An earlier grant migration is the template"                      | It shows how to grant, not that this permission should be granted.                |
| "An existing permission is close enough"                          | Reusing it hands the new action to everyone who already holds it.                 |

### v. Key Points to incldue while asking the Developer for Handoff
- **Does the permissions already exists?** - Check the existing permissions. 
- **What does it gate?** - The routes or features that check it.
- **One permission or several?** - State the trade-off both ways.
- **Where is it checked?** - The scope where the permission is gratned.
- **Who holds it after deploy?** - Which roles a migration grants it to, or none.
- **Does the UI check it?**

## 2. Using Permissions

### i. Using Permissions in FastAPI routes
A FastAPI route that needs a permission only as a gate declares it in the `dependencies=[...]` argument of the route 
decorator.  Do not add an unused parameter to the handler for the check.

Pick the gate that fits the route:

| The route                                                                    | Gate                                      |
|------------------------------------------------------------------------------|-------------------------------------------|
| Checks at an objectless scope, e.g. `GLOBAL`                                 | `FOO_READ.require(SCOPE)`                 |
| Checks at one object of an object-bearing scope                              | `FOO_READ.require_for_object(SCOPE, ...)` |
| Lists objects of an object-bearing scope, e.g. every foo the caller may read | `FOO_READ.require_for_any_object(SCOPE)`  |

Each gate is meant for one use case:

- `require`: the scope is objectless, so there is no object to name.
- `require_for_object`: the scope is object-bearing, and the route knows which object to check.
- `require_for_any_object`: the scope is object-bearing, and the route lists its objects, so there is no single object
  to check. It gives the route the objects the user holds the permission at, and the route filters its query with
  them.

A list of one owner's records checks at that owner:
`FOO_READ.require_for_object(USER, dependency=get_listed_owner_id)`.

`require_for_object` takes exactly one keyword, which says how the route names the object:

- `object_id`: a fixed id, the same on every request.
- `path_param`: the name of the route's path parameter that holds the id.
- `dependency`: an async dependency that returns the id, the record, or `None` when the object does not exist.

Following are a few examples of gating FastAPI routes with Sparkth permissions:
1. Create routes

A record with no owner, e.g. a group or a role, is created at `GLOBAL`:
```python
@router.post("/foos", dependencies=[Depends(FOO_CREATE.require(GLOBAL))])
```
A record the caller will own is created at the caller's own `USER` scope:
```python
@router.post(
    "/foos",
    dependencies=[Depends(FOO_CREATE.require_for_object(USER, dependency=get_current_user_id))],
)
```
2. List routes
```python
@router.get("", response_model=list[GroupResponse])
async def list_groups(
    accessible_scope_objects: set[PermissionScopeObject] | None = Depends(GROUP_READ.require_for_any_object(GROUP)),
    session: AsyncSession = Depends(get_async_session),
) -> list[GroupResponse]:
```
3. Delete route
```python
@router.delete(
    "/{role_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(ROLE_DELETE.require_for_object(ROLE, path_param="role_id"))],
)
```
4. Get route
```python
@router.get(
    "/conversations/{conversation_id}/attachments",
    response_model=list[AttachedDocumentResponse],
    dependencies=[Depends(CONVERSATION_READ.require_for_object(CONVERSATION, dependency=get_conversation))],
)
async def list_conversation_attachment(
    conversation: Conversation = Depends(get_conversation), ...
):
```

### ii. Using Permissions in FastMCP tools
TODO: Document how to gate a FastMCP tool with a permission.
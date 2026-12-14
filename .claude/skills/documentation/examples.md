# Documentation examples

Examples for the [documentation skill](SKILL.md). The first part shows the shape of a Python docstring. The second
shows text already in Sparkth that is written well. The third shows text that is not, beside its
plain rewrite.

## The shape of a Python docstring

A function with `Args:` and `Returns:`, then one that also raises:

```python
async def get_role_or_none(session: AsyncSession, name: str) -> Role | None:
    """Get a role by its name.

    Args:
        session: The database session to read through.
        name: The role's name, matched exactly.

    Returns:
        The role, or None when no role has that name.
    """
```

```python
async def assign_role(session: AsyncSession, user_id: int, role_name: str) -> RoleAssignment:
    """Give a user a role.

    Assigning a role the user already holds returns the existing assignment.

    Args:
        session: The database session to write through.
        user_id: The user who gets the role.
        role_name: The name of the role to give.

    Returns:
        The assignment that now links the user to the role.

    Raises:
        RoleNotFound: No role has that name.
    """
```

A module:

```python
"""Role grants: assigning, revoking and reading a role's assignments.

Reads return only active assignments.
"""
```

A class:

```python
class LanguageInfo(NamedTuple):
    """Display names for a supported language.

    Attributes:
        name: The language's name in English, such as "German".
        native_name: The language's name in that language, such as "Deutsch".
    """
```

## Good ones already in the codebase

Copy the shape of these. Each one says what the thing is for in words anyone on the team would use.

A function with `Args:` and `Returns:`:

```python
# sparkth/lib/testing.py
async def add_group_role_assignment(
    session: AsyncSession, group_name: str, role: Role, scope: str, scope_object_id: str | None
) -> GroupRoleAssignment:
    """Create a group and assign a role to it.

    Args:
        session: The database session to write with.
        group_name: The new group's name.
        role: The role to assign.
        scope: The scope kind to assign it at.
        scope_object_id: The object within that scope, or ``None`` for an objectless scope.

    Returns:
        The group's new role assignment.
    """
```

A private helper, documented as fully as a public function:

```python
# sparkth/core/permissions/grants.py
def _get_user_or_group_role_grant(row: Row[Any]) -> UserRoleGrant | GroupRoleGrant:
    """Build the user or group role grant that one row describes.

    Args:
        row: One grant, with its group when the user holds the role through one.

    Returns:
        A group role grant when the row names a group, else a user role grant.
    """
```

An exception class:

```python
# sparkth/core/permissions/exceptions.py
class RoleNotFound(Exception):
    """Raised when a role referenced by name does not exist."""
```

Functions that take nothing and return nothing, so the summary line is the whole docstring:

```python
# sparkth/memory_profiler.py
def clear_ram_logs() -> None:
    """Clear the RAM profiling log file."""


# a migration that adds a column
def upgrade() -> None:
    """Add the column and its index, then fill every existing row."""


def downgrade() -> None:
    """Drop the index, then the column."""
```

TypeScript functions. The comment says what comes back, including the empty case:

```ts
// frontend/core/plugins/metadata.ts
/** Whether the plugin is usable: on for the user and on system-wide. */
export function isPluginUsable(plugin: PluginState): boolean {

/** The backend-declared display name, falling back to the plugin name. */
export function displayNameOf(plugin: PluginState): string {

// frontend/core/llm/validation.ts
/** The error for an invalid AI key name, or an empty string when the name is valid. */
export function validateLLMConfigName(name: string): string {

// frontend/lib/slots.ts
/** Every item in `slot` with the plugin that set it, ordered by plugin name. */
export function slotItems<T>(slot: Slot<T>): [plugin: string, item: T][] {
```

TypeScript types, constants and components:

```ts
// frontend/core/auth/client.ts
/** A username and its password. */
export type LoginRequest = Schema<"UserLogin">;

/** The account a registration creates. */
export type RegisterResponse = Schema<"User">;

// frontend/core/whitelist/client.ts
/** An entry on the registration email whitelist: one address or one domain. */
export type WhitelistEntry = Schema<"WhitelistedEmailResponse">;

// frontend/core/sidebar/gatedSidebarLinks.ts
/** The permission-gated sidebar links, in the order the sidebar shows them. */
export const GATED_SIDEBAR_LINKS: GatedSidebarLink[] = [

// frontend/core/sidebar/components/ui/SidebarLink/SidebarLink.tsx
/** One link in the sidebar: an icon and a label, or only the icon while the sidebar is collapsed. */
export function SidebarLink({
```

Code comments. Each gives a reason the code cannot show:

```python
# sparkth/core/plugins/service.py
# cast: SQLModel types a column comparison as bool, so the composed ON clause does not
# satisfy outerjoin's signature without it.
on_clause = cast(
```

A user-guide page. It opens by saying what the feature is, then gives the steps with the labels
the screen shows:

```markdown
<!-- docs/user-guide/ai-keys.md -->
# AI keys

Compose and the Slack TA Bot call an AI provider (such as OpenAI) to write their answers.
They use an API key that you add to Sparkth and that only your account can use.

## Add a key

1. Open **AI Keys** from the sidebar.
2. Click **New Config** (or **Create Your First Config** if you have none yet).
3. Give the key a name you will recognise, choose the provider and the model, and paste your
   API key.
4. Click **Create Config**.
```

A developer guide. One sentence says what the page covers, then the command comes first:

````markdown
<!-- docs/guides/test-coverage.md -->
# Test coverage

This guide covers how to measure the test coverage of the backend and frontend unit suites, and records a
baseline.

## Measuring coverage

Run both suites with coverage:

```bash
make test with-coverage=1
```
````

## Before and after

Wordy, and the entries only restate the signature:

```python
def get_active_role_names(session: AsyncSession, user_id: int) -> list[str]:
    """This function is responsible for retrieving the names of all of the roles.

    It utilizes the provided database session in order to perform a query against the role
    assignment table, filtering by the given user id and excluding any revoked assignments,
    and then returns the resulting role names as a list of strings sorted alphabetically.

    Args:
        session: The database session.
        user_id: The id of the user.

    Returns:
        A list of strings.
    """
```

Plain, with entries that tell the reader something:

```python
def get_active_role_names(session: AsyncSession, user_id: int) -> list[str]:
    """Get the names of the roles a user holds now.

    Args:
        session: The database session to read through.
        user_id: The user whose roles to list.

    Returns:
        The role names in alphabetical order. A revoked role is left out.
    """
```

The same phrase tacked onto every entry:

```python
class Permission:
    """A permission a role can hold.

    Attributes:
        name: The name that identifies it, such as "role.create".
        label: What it lets its holder do, in English marked for translation.
        description: One sentence on what it allows, in English marked for translation.
        category: The group it is listed under, in English marked for translation.
    """
```

Plain. Each entry says only what that attribute is. The shared fact is said once:

```python
class Permission:
    """A permission a role can hold, and what it is for as people read it.

    The label, description and category are written in English and translated when shown.

    Attributes:
        name: The name that identifies it, such as "role.create".
        label: The name people see for it, such as "Create roles".
        description: One sentence on what it allows.
        category: The group it is listed under.
    """
```

A route docstring that gives status codes:

```python
async def delete_role(role_id: int, session: AsyncSession) -> None:
    """Delete a role and its assignments. Refused with 409 for a role shipped with Sparkth. Returns 204."""
```

Plain. It names the exceptions and leaves the status codes out:

```python
async def delete_role(role_id: int, session: AsyncSession) -> None:
    """Delete a role and its assignments.

    Args:
        role_id: The role to delete.
        session: The database session to write through.

    Raises:
        RoleNotFound: No role has that id.
        RoleIsBuiltin: The role is shipped with Sparkth.
    """
```

A docstring that says who calls the function and what the caller does with the result:

```python
async def get_foo_or_none(session: AsyncSession, name: str) -> Foo | None:
    """Get a foo by its name. Used by the bar route and the foo settings page.

    Args:
        session: The database session to read through.
        name: The name to look for.

    Returns:
        The foo, or None so the settings page can show its error.
    """
```

Plain. It says only what the function does:

```python
async def get_foo_or_none(session: AsyncSession, name: str) -> Foo | None:
    """Get a foo by its name.

    Args:
        session: The database session to read through.
        name: The name to look for.

    Returns:
        The foo, or None when no foo has that name.
    """
```

Machine-sounding sentences, and missing sections:

```python
def record_login(session: AsyncSession, user: User) -> None:
    """Seamlessly records a login event, ensuring a robust and comprehensive audit trail.

    Not only does it persist the event, but it also updates the user's last-seen timestamp —
    providing accurate, reliable and up-to-date activity data for downstream consumers.
    """
```

Plain:

```python
def record_login(session: AsyncSession, user: User) -> None:
    """Record a login in the audit trail and set the user's last-seen time.

    Args:
        session: The database session to write through.
        user: The user who logged in.
    """
```

A component comment that lists everything it renders:

```tsx
/**
 * RoleCard component. Renders a card containing the role's name as a heading, a badge showing
 * whether it is built in, the description paragraph, the permission count, and an Assign button
 * which is disabled while loading and hidden when the user lacks the assign permission.
 */
export function RoleCard({ role }: RoleCardProps) {
```

Plain:

```tsx
/** One role as a card, with a button to assign it. */
export function RoleCard({ role }: RoleCardProps) {
```

Comments that repeat the code, carry history and sound machine-written:

```python
# Iterate over each of the users in order to check their status
for user in users:
    # NOTE: This was refactored in #1234 to leverage the new helper, ensuring robust handling
    if not user.is_active:
        continue
    # Skip the system account
    if user.id == 1:
        continue
```

Plain. Only the line that needs a reason keeps a comment:

```python
for user in users:
    if not user.is_active:
        continue
    # The first account is the system account. It never receives email.
    if user.id == SYSTEM_USER_ID:
        continue
```

A guide paragraph full of invented terms and packed sentences:

```markdown
Groups are **flat by design** — no group-in-group nesting. Organizational hierarchy is a
*scope*-hierarchy concern, answered by where in the scope tree a group's grant is placed, not by
nesting groups (see Phase 2 for object-bearing cascade).
```

Plain:

```markdown
A group cannot contain another group. A role given to a group at a scope is held by every member
of the group. A grant at `global` also reaches every scope under it, as a direct grant does.
```

A user-guide step that talks about the code, not the screen:

```markdown
To initiate the synchronization process, the user should trigger the folder sync endpoint by
leveraging the sync functionality, which will seamlessly import the files into the system.
```

Plain:

```markdown
1. Click **Sync Folder**.
2. Choose a folder in the picker.

Its files appear in the list, each with a status.
```

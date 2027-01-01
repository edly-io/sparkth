---
name: sparkth-writing-python-docstrings
description: Use when writing doc-string in python code. This is a complete guide for writing doc-strings for functions, classes and modules in python, and the comment above a constant.
---

# Doc-Strings
A docstring should only say what the function/class/module does. It should not hold any information about
its callers such as who calls it, where it is used or what a caller does with the result.

## i. Structure of Doc-String
Following are the structures for writing doc-strings for functions, classes and modules, and the comment above a
constant.

### a. Function Doc-String
- The first line should a clear and easy to understand line about WHAT THE FUNCTION DOES, up to a maximum of 120 
characters.
- After the first line, an optional 2-3 line paragraph can be added to explain any complicated operation the function 
performs OR different behaviors the function can have based on different scenarios.
- Each scenario should be explained in one line, starting with a hyphen (`-`) up to a maximum of 120 characters.
- The next section is for explaining the argumnets of the function, one argument per line, with a maximum of 120 
characters.
- The next section is for explaining what the function returns, with a maximum of 120 characters.
- The next section is optional, it is for explaining if a function raises any exceptions. One exception per line, 
indented under `Raises:` like the arguments, up to a maximum of 120 characters.
- The first line starts with the verb of the function name: `Get` for a `get_` function, `Create` for a `create_`
function. NEVER use a synonym, e.g `Build`, `Make`, `Fetch` or `Retrieve`.
- A route handling function should never mention the HTTP status code it can return. For errors it should only mention 
what exceptions can the route handing function can raise.

Following is a skeleton of how a function doc-string should look like:
```python
"""Clear and easy to understand line about WHAT THE FUNCTION DOES

[Optional] Additional information about the operations of the function.
- Scenario A: Happens when situation A happens (max 120 chars).
- Scenario B: Happens when situation B happens (max 120 chars).
...

Args:
  first_argument: 1-line description for `first_argument` (max 120 chars).
  second_argument: 1-line description for `second_argument` (max 120 chars).
  ...

Returns:
  1-line description for what the function returns (max 120 chars).

[Optional] Raises:
  BarNotFound: 1-line explanation for when this exception is raised (max 120 chars).
  BarNotAllowed: 1-line explanation for when this exception is raised (max 120 chars).
  FooIsBuiltin: 1-line explanation for when this exception is raised (max 120 chars).
  ...
"""
```

### b. Class Doc-String
- The first line should a clear and easy to understand line about WHAT THE CLASS DOES, up to a maximum of 120 
characters.
- After the first line, an optional 2-3 line paragraph can be added to explain any specific operation the class 
performs OR different behaviors the class can have based on different scenarios.
- Each scenario should be explained in one line, starting with a hyphen (`-`) up to a maximum of 120 characters.
- The next section is for explaining the class level attributes of the class, one attribute per line, with a maximum of 
120 characters.

Following is a skeleton of how a class doc-string should look like:
```python
"""Clear and easy to understand line about WHAT THE CLASS DOES

[Optional] Additional information about the operations of the class.
- Scenario A: Happens when situation A happens (max 120 chars).
- Scenario B: Happens when situation B happens (max 120 chars).
...

Attributes:
  first_attribute: 1-line description for `first_attribute` (max 120 chars).
  second_attribute: 1-line description for `second_attribute` (max 120 chars).
  ...
"""
```

### c. Module Doc-String
- The first line should a clear and easy to understand line about WHAT THE MODULE DOES, up to a maximum of 120 
characters.
- After the first line, an optional 2-3 line paragraph can be added to explain any specific operation the module 
performs OR different behaviors the module can have based on different scenarios.
- Each scenario should be explained in one line, starting with a hyphen (`-`) up to a maximum of 120 characters.

Following is a skeleton of how a class doc-string should look like:
```python
"""Clear and easy to understand line about WHAT THE MODULE DOES

[Optional] Additional information about the operations of the module.
- Scenario A: Happens when situation A happens (max 120 chars).
- Scenario B: Happens when situation B happens (max 120 chars).
...
"""
```

### d. Constant Comment
A constant has no doc-string. It is described by a comment.

- Write one `#` comment line directly above the constant, about WHAT THE CONSTANT HOLDS, up to a maximum of 120
  characters.
- NEVER write a string below the constant to describe it.
- The rules in section ii also apply to this comment.

Following is a skeleton of a constant comment:
```python
# Clear and easy to understand line about WHAT THE CONSTANT HOLDS (max 120 chars).
CONSTANT_NAME = "value"
```

## ii. Rules for Every Doc-String
- NEVER name other modules, functions or classes in a doc-string, so it cannot go stale when they change. A
  doc-string may name the exceptions its own code raises.
- Describe what the code does now. NEVER write its history, its versioning policy or why an earlier design changed.

## iii. Keeping Doc-Strings and Comments Up to Date
- ALWAYS update a doc-string in the same commit as the code change. A module, class or function doc-string MUST
  reflect the current behaviour.
- Remove or update an inline comment that describes logic that has changed. NEVER leave a comment that contradicts
  the code.
- This applies to new work and to incidental changes. If you touch a file and notice a stale doc-string or comment
  nearby, fix it in the same commit.

## Examples
### a. Examples of Good Doc-strings
1. A function with `Args` and `Returns`:
```python
async def get_role_or_none(name: str, session: AsyncSession) -> Role | None:
    """Get a role by its name.

    Args:
        name: The role's name, matched exactly.
        session: The database session to read through.

    Returns:
        The role, or None when no role has that name.
    """
```
2. A function with `Args`, `Returns` and `Raises`:
```python
async def assign_role_to_user(role_name: str, user_id: int, session: AsyncSession) -> RoleAssignment:
    """Give a user a role.

    Assigning a role the user already holds returns the existing assignment.

    Args:
        role_name: The name of the role to give.
        user_id: The user who gets the role.
        session: The database session to write through.

    Returns:
        The assignment that now links the user to the role.

    Raises:
        RoleNotFound: No role has that name.
    """
```
3. A function with different scenarios
```python
@property
def path(self) -> str:
    """The scope path of the object.

    - A stored object gives its own path, which includes its ancestor objects: ``org:5/course:42``.
    - With nothing stored, the path is the parent path, then one segment made of the scope and the id:
      ``org:5/course:99``, or ``course:99`` with no parent path.
    """
    if self.scope_object is not None:
        return self.scope_object.path
    return get_scope_path(self.permission_scope.name, self.scope_object_id, self.parent_path)
```
4.  A class: 
```python
class LanguageInfo(NamedTuple):
    """Display names for a supported language.

    Attributes:
        name: The language's name in English, for logs and admin screens.
        native_name: The language's name in that language, for the picker users see.
    """
```
5. An exception class:
```python
class RoleNotFound(Exception):
    """Raised when a role referenced by name does not exist."""
```
6. A module:
```python
"""Role assignments: assigning, revoking and reading them, and removing the ones scoped to an object.

Reads return only active assignments.
"""
```

7. A constant:
```python
# Joins the segments of a scope path, root first (org:5/course:123).
SCOPE_PATH_SEPARATOR = "/"
```

### b. Examples of Bad Doc-strings
1. Machine-sounding sentences, and missing sections:
```python
def record_login(session: AsyncSession, user: User) -> None:
    """Seamlessly records a login event, ensuring a robust and comprehensive audit trail.

    Not only does it persist the event, but it also updates the user's last-seen timestamp —
    providing accurate, reliable and up-to-date activity data for downstream consumers.
    """
```
2. A route docstring that mentions HTTP status codes:
```python
async def delete_role(role_id: int, session: AsyncSession) -> None:
    """Delete a role and its assignments. Refused with 409 for a role shipped with Sparkth. Returns 204."""
```
3. Wordy, and the entries only restate the signature:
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
4. A constant described by a string below it, instead of a comment above it:
```python
SCOPE_PATH_SEPARATOR = "/"
"""Joins the segments of a scope path, root first (org:5/course:123)."""
```

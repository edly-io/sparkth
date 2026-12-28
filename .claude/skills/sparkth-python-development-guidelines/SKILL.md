---
name: sparkth-python-development-guidelines
description: Use when writing python code. This is a complete guide DOs and DONTs for writing python code.
---

# Python Development Guidelines

Development guidelines for all python code written in Sparkth. Treat them as RULES not instructions.

## 1. General Development Guidelines

### Using the publuc library `spakth/lib/`
- Sparkth has a public library which plugins and modules can use to perform certain operations.
- ALWAYS check this public library before creating new functions/classes.
- ALWAYS re-use the utilities available in the public library instead of creating new ones.

### Database access

- All database access is async. Never open a synchronous session.
- Take the session from `sparkth/lib/db.py`: the `get_async_session` dependency in a route handler, and `session_scope` 
in code that runs outside a request.


## 2. How to write Functions

### i. General Guidelines
- A function that performs one operation should have at most 50-60 lines of function body. If the function body
 exceeds this limit, it is an indicator that it should be broken down into multiple functions.
- ALWAYS design and implement the function for maximum RE-USABILITY.
- NEVER create a function for an operation that already exisits.
- ALWAYS priorituze to re-use existing functions.
- AVOID nesting a function inside another function. Define the helper at module level.
- ONLY declare a function `async` when its body uses `await`, `async for` or `async with`. A function that awaits
 nothing is a plain `def`, even when it takes an `AsyncSession`. The only exception is a function whose caller
 requires a coroutine, e.g an override of an `async` method.
- NEVER write a thin wrapper of one or two lines around another function. If a thin wrapper is required use `lambda` 
functions

### ii. Single Responsibility Principle - SRP
A function is responsible for performing a single job as per the `Single Responsibility Principle` or `SRP`.

A function responsible for getting a value should only get a value and a function responsible for making a calculation 
should only make that calculation. No function should ever do both.

#### a. Example of a function following SRP
```python
async def get_user_or_none(user_id: int, session: AsyncSession) -> User | None:
    return await session.get(User, user_id)
```

#### b. Example of a function violating SRP
```python
def create_user(username: str) -> User:
    try:
        if username is None:
            username = ""
        user = db.user.create(username)
    except DBError:
        logger.log("The user could not be created due to some DB error")
        user = None

    return user
```
In the above example a `Creator Funciton` is executing multiple responsibilites:
- Checking validity of arguments.
- Catching and swallowing an exception.
- Returning `None` in case of a failure.
 
The `create_user` function should only be responsible for adding the user to the DB. The responsibility of checking 
argument validity and catching exceptions should be the responsibility of the caller.

### iii. Function Name
ONLY use verbs for function names.

#### a. Getter Function Names
`Getter Function` is a function that fetches/gets a value or multiple values. It can be public or private. Following 
are the guidelines to name a `Getter Function`:
- ALWAYS prefix the function name with `get_` for a public function and `_get_` for a private function, followed by the 
name of the value/object (the name should be a noun) it is getting.
- For functions that return `None` in cases where no value can be returned, suffix their name with `_or_none`.
- For function that raise exceptions in cases where no value can be returned, suffix their name with `_or_raise`.
- DO NOT use any other prefix such as `fetch_`, `retrieve_`, `find_` etc for `Getter Function`s, only use `get_`.
- Follwing are examples of GOOD `Getter Function` names:
  - `get_username`
  - `_get_username`
  - `get_role_or_none`
  - `get_permission_or_raise`
- Following are examples of BAD `Getter Function` names:
  - `fetch_username`
  - `_find_role`
  - `retrieve_user` 

##### Exceptions
Following are the only cases where a `Getter Function` is exempted from a `get_` or `_get_prefix`:
- If the function is a `@property` of a class.

#### b. Creator Function Names
`Creator Function` is a function that creates an object or multiple objects. It can be public or private. Following are 
the guidelines to name a `Creator Function`:
- ALWAYS prefix the function name with `create_` for a public function and `_create_` for a private function, followed 
by the  name of the value/object (the name should be a noun) it is creating.
- A `Creator Function` should always return the object it created, regardless of whether the caller uses it or not. 
- DO NOT use any other prefix such as `build_`, `store_` etc for `Creator Function`s, only use `create_`.
- Follwing are examples of GOOD `Creator Function` names:
  - `create_role_assignment`
  - `_create_user`
  - `_create_audit_snapshot`
- Following are examples of BAD `Creator Function` names:
  - `_store_role_assignment`
  - `build_dependency`
  - `build_user_dependency`

#### c. Hybrid Function Names
`Hybrid Functions` are functions that do more than just one thing. They do not violate the 
`Single Responsibility Principle` because they are not actually performing operations themselves, they delegate the 
responsibility to other functions based on a certain criteria. Hence, their responsibility is only to choose which 
function actually runs.

They are meant to make the code more cleaner and readable. Following is an example of a GOOD `Hybrid Function`:
```python
def get_or_create_foo(name: str) -> Foo:
    foo = get_foo_or_none(name)
    if foo is None:
        foo = create_foo(name)

    return foo
```

### iv. Return Types
NEVER use `Any` as return types for functions. Always use the actual python data type.

#### a. Return Python Objects
PREFER returning a class object such as a dataclass object, a pydantic model object etc over returning primitive
python data types such as a `string`, `dict`, `tuple` etc. A simple function that returns a single value, e.g
`get_username(...) -> str`, may return a primitive data type.

##### Example of Good Return Type
```python
async def create_group(name: str, description: str | None, session: AsyncSession) -> Group: ...
```

##### Example of Bad Return Type
```python
async def get_group_member_counts(group_ids: list[int], session: AsyncSession) -> dict[int, int]: ...
```

### v. Function Arguments/Parameters
A function's arguments/parameters should always be in the order of relevance, with the most relevant argument passed 
first.

##### Example of Good Argument Order
The information related to the user being fetched is more relevant so they are the first  arguments. Since the user is 
to be fetched from DB, `db_session` is the listed after user info and the `metadata` is  least relevant so its listed 
at the end.
```python
async def get_user(user_id: str | None, user_name: str | None, db_session: DBSession, metadata: dict) -> User:
    """Returns the user based on either ID or username"""
    ...
```
In the following example, the function name says `role` before it says `user`, this is why the `role_name` is the  first 
argument and `user_id` is the second argument, and then the least relevant argument `db_session` at the end.
```python
async def assign_role_to_user(role_name: str, user_id: int, db_session: AsyncSession) -> RoleAssignment: ...
```

##### Example of Bad Argument Order
`db_session` is the first argument but its not the most relevant for searcing a user, `user_id` and `user_name` should 
have been the first two arguments.
```python
async def get_user(db_session: DBSession, user_id: str | None, user_name: str | None, metadata: dict) -> User:
    """Returns the user based on either ID or username"""
    ...
```

### vi. Calling Functions
The callers (also called the clients) of functions also need to follow a pattern for calling functions.

- The caller is responsible for checking the validity of arguments before passing them to the helper funciton.
- The caller is responsible for catching and handling exceptions raised by a helper function.
- The caller should pass arguments by position when a keyword is not needed:
```python
# Avoid
get_foos(query=query, bar_ids=bar_ids, user_id=user_id, llm=llm)

# Prefer
get_foos(query, bar_ids, user_id, llm)
```

## 3. How to write Classes

### i. General Guidelines

- ONLY implement a class when its methods share state.
- AVOID implementing classes for performing operations that that module-level functions can perform.
- A class SHOULD only have one logical purpose and SHOULD only hold code that serves it.
- NEVER create a class for an operation that already exisits.
- ALWAYS priorituze to re-use existing classes.

### ii. Single Responsibility Principle - SRP
A class is responsible for representing a single data type as per the `Single Responsibility Principle` or `SRP`.

A class responsible for representing permissions in the codebase should only have permission related attributes and 
methods in the class. It should NEVER have any attribute or method that are unrelated to permissions.

### iii. Class Name
- ALWAYS use nouns for class names.
- The class name should clearly define what the class is for.

### iv. When you should create classes
- For defining custom exceptions.
- For creating `dataclasses` to represent data types.
- For creating pydantic base models.
- For creating/defining entities that would be used in mulitple places. Some examples in the codebase are `Permission` 
and `PermissionScope` classes.


## 4. How to write Modules

### i. General Guidelines
- A package or module solves one problem.

### ii. Single Responsibility Principle - SRP
A module is responsible for providing a solution for one type fo work as per the `Single Responsibility Principle` or 
`SRP`.

A module for RAG should only RAG related utilities such as functions, classes, constants, enums etc. It should not have 
ay utilities related to any other solutions for example permissions, analytics, audit etc. All three of these should 
have their separate modules.


### iii. File Naming Convention in a module

Every file should only have one type of content. Following are the filenames to use when creating new files.

| #  | Filename          | Description                                                                                 |
|----|-------------------|---------------------------------------------------------------------------------------------|
| 1  | `lib.py`, `lib/`  | Public library. Use a `lib/` package with one file per category when it exports several.    |
| 2  | `enums.py`        | File for enum classes.                                                                      |
| 3  | `types.py`        | File for python dataclasses.                                                                |
| 4  | `models.py`       | File for SQLAlchemy `SQLModel` sub-classes.                                                 |
| 5  | `plugin.py`       | File for `SparkthPlugin` sub-classes.                                                       |
| 6  | `routes.py`       | File for defining API routes.                                                               |
| 7  | `config.py`       | File for environment config.                                                                |
| 8  | `audit.py`        | File for defining audit events.                                                             |
| 9  | `schemas.py`      | File for pydantic `BaseModel` sub-classes.                                                  |
| 10 | `constants.py`    | File for constant values e.g `BEARER_SCHEME = "bearer"`.                                    |
| 11 | `analytics.py`    | File for defining analytics events.                                                         |
| 12 | `exceptions.py`   | File for defning custom exceptions.                                                         |
| 13 | `permissions.py`  | File for defining permissions.                                                              |

### iv. Module Name - File vs Sub-Module
- A module's name MUST tell what the module does. A developer who reads the name should know what the module does
  without opening it.
- ALWAYS start writing code in a file, named as section `4.iii` describes.
- When the file grows and has to hold different types of code, e.g routes, dataclasses, pydantic classes and SQL models,
  convert the file into a sub-module with the same name as the file. Move each type of code into its own file inside
  the sub-module, named as section `4.iii` describes.


## 5. Imports

Sparkth's codebase follows the plugin architecture, which means it has a core (at `sparkth/core/`) and numerous plugins 
(at `sparkth/plugins/`). The core has utilities which it exports via the public library (at `sparkth/lib/`). All the 
plugins that need to leverage the utilities provided by core, they have to import via the public library.

### i. Core-to-Plugin Imports
A plugin importing anything directly from the core is STRICTLY PROHIBITED. The plugin should only import core utilities 
via the public library.

### ii. Plugin-to-Core Imports
The core importing anything from a plugin is STRICTLY PROHIBITED.

### iii. Plugin-to-Plugin Imports
A plugin importing directly form another plugin is STRICTLY PROHIBITED. The only exception where a plugin can import 
from another plugin is that via the exporting plugin's public library, NEVER from the plugin's other files.

### iv. Core-to-API Imports
The API importing directly from the core is STRICTLY PROHIBITED. The API (at `sparkth/api/`) should only import core 
utilities via the public library.

### v. Placement of Imports
- ALWAYS place every import at the top of the file, with the rest of the imports. This applies to tests as well.
- NEVER import inside a function, a method or a class, or in the middle of a file.
- The only exception is an import that is circular at the top of the file. Mark it with a 1-line comment that says so.


## 6. Exports

- Re-exports are ONLY allowed for core and plugin public libraries.
- AVOID re-exports in every file other than public library.
- Do not add `__all__` to a file, unless it is what stops mypy from flagging an export as unused.

# Development Guidelines

Rules for all code written in Sparkth. Follow every one of them, and include them in the instructions
of any subagent that writes code.

## Functions

- Before writing a function, check whether one already does the job, and reuse it.
- Give a function one job (the Single Responsibility Principle). Split a function that does two things,
  so every function has a distinct role.
- Keep a function or method under 70-80 lines. A longer one should be split into several.
- Never nest a function inside another function. Define the helper at module level.
- Never use `Any` as a function's return type. Name the exact type.
- Prefer returning a Python object over a plain string or dict. When a dataclass or any other class
  models the value, return an instance of it.
- Never write a thin wrapper of one or two lines around another function. Callers call the function
  they want.
- Never write a one-line function for a single call site. Write a `lambda` there, with a one-line
  comment above it that says why:

  ```python
  # A foo with no bar has nothing to look up.
  return lambda: None
  ```

- List the parameters in a function definition from most to least relevant:

  ```python
  async def get_foos(query: str, bar_ids: list[int], user_id: int, llm: BaseChatModel) -> list[Foo]:
  ```

- Pass arguments by position when a keyword is not needed:

  ```python
  # Avoid
  get_foos(query=query, bar_ids=bar_ids, user_id=user_id, llm=llm)

  # Prefer
  get_foos(query, bar_ids, user_id, llm)
  ```

## Naming

- Prefix a function that retrieves something with `get_`, and a function that creates something with
  `create_`.
- A function that builds a value and returns it starts with `get_`, never `build_`. This holds for a public
  function and a private helper alike: `get_foo_filter`, not `build_foo_filter`, and `_get_foo_dependency`,
  not `_build_foo_dependency`.
- When one call must do both, write the get function and the create function separately, then a
  `get_or_create_` factory that only combines them, with this structure:

  ```python
  def get_or_create_foo(name: str) -> Foo:
      foo = get_foo_or_none(name)
      if foo is None:
          foo = create_foo(name)

      return foo
  ```

## Classes, modules and packages

- Avoid classes for logic. Write module-level functions, and use a class only when its methods share
  state.
- A class has one logical purpose and holds only code that serves it.
- A package or module solves one problem. A package for RAG holds RAG utilities and nothing else.

## Imports and exports

- Avoid re-exports. Every importer imports a function, class or module from the place that defines
  it. If a re-export looks useful, ask the user first and discuss the benefit.
- The existing exceptions are `sparkth/lib/`, which is the façade to core, and the `router` re-export
  of an API package described in the [architectural patterns](architectural_patterns.md).
- Do not add `__all__` to a file, unless it is what stops mypy from flagging an export as unused.

## Database access

- All database access is async. Never open a synchronous session.
- Take the session from `sparkth/lib/db.py`: the `get_async_session` dependency in a route handler,
  and `session_scope` in code that runs outside a request.

## Routes

- A route that needs a permission only as a gate declares it in the `dependencies=[...]` argument of
  the route decorator. Do not add an unused parameter to the handler for the check:

  ```python
  @router.get("/foos", dependencies=[Depends(FOO_READ.require_globally())])
  ```

- A route's docstring names the domain exceptions the route raises, never the HTTP status codes they
  become. The exception handlers map each exception to its status, so a reader looks for the status
  there.
- When the docstring describes several cases, give each case its own line, starting with a hyphen:

  ```python
  """Make the foo hold exactly the listed bars, in one transaction.

  Adds what is missing, removes what is not listed and returns the updated foo.

  - Raises BarNotFound, changing nothing, when a bar being added is not registered.
  - Raises BarNotAllowed when a bar cannot be held at a scope the foo is assigned at.
  - Raises FooIsBuiltin for a foo shipped with Sparkth.
  """
  ```

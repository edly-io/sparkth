# Performing actions in LMSes via Sparkth

A Sparkth user lets Sparkth call the API of a learning management system (LMS) as them, for example to author a course.
This page covers how Sparkth acts in an LMS as a Sparkth user, and the record of which LMS user each Sparkth user is.

## Terminology

| Term                 | Meaning                                                                                                                                                                                                               |
|----------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **LMS user**         | A person's account on an LMS, such as a teacher's account on their school's LMS.                                                                                                                                      |
| **LMS user mapping** | One identity of one person on one LMS, linked to one Sparkth user, such as a teacher's LMS account tied to that teacher's Sparkth user, and keyed by the LMS plugin's name, as a deployment has one site of each LMS. |
| **Identity kind**    | Which id a mapping holds, `lti` or `api`, so a person known by both, such as a teacher who opens Sparkth from the LMS (`lti`) and also lets Sparkth author a course as them (`api`), has two mappings.                |
| **Active mapping**   | A mapping that is not soft-deleted (such as a teacher's until disconnected, or a deleted user's until a create soft-deletes it), of which an LMS user, and a Sparkth user, has at most one per LMS and identity kind. |
| **Credentials**      | The tokens of the LMS account, such as the one that lets Sparkth act as a teacher, stored encrypted on an `api` mapping only.                                                                                         |
| **LTI id**           | The id of a person that a request from the LMS carries over LTI (Learning Tools Interoperability), the standard by which an LMS opens a tool such as Sparkth.                                                         |
| **API id**           | The id the LMS API gives for the account whose tokens a mapping holds, such as the id of a teacher's account.                                                                                                         |

## Where the code lives

| Path                                  | What it holds                                                                 |
|---------------------------------------|-------------------------------------------------------------------------------|
| `sparkth/core/models/user_mapping.py` | The database model of a mapping, `LmsUserMapping`.                            |
| `sparkth/core/users/mappings.py`      | Reading, creating and soft-deleting a mapping.                                |
| `sparkth/core/users/enums.py`         | The identity kinds, `LmsIdentityKind`.                                        |
| `sparkth/core/users/exceptions.py`    | The user errors, such as a mapping that conflicts with an active one.         |
| `sparkth/lib/models.py`               | The public library for models. A plugin imports `LmsUserMapping` from it.     |
| `sparkth/lib/users.py`                | The public library for users. A plugin imports everything else from it.       |

## Where to add code

| To add                                | Put it in                                                                                                                                                                        |
|---------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| A new identity kind                   | `sparkth/core/users/enums.py`, with its tests in `tests/core/users/`                                                                                                             |
| A mapping to another kind of platform | Its own class beside `LmsUserMapping` in `sparkth/core/models/user_mapping.py`, with a new migration in `sparkth/migrations/app/versions/` and its tests in `tests/core/models/` |

Code that uses a mapping imports the model from `sparkth.lib.models` and everything else from `sparkth.lib.users`, and
follows these rules:

- Write a mapping only with `create_lms_user_mapping`, and never build an `LmsUserMapping` row. The function is what
  refuses credentials on an `lti` mapping and records the create in the audit log.
- A create that conflicts with the active mapping of a Sparkth user that is not deleted is refused, never merged.
  `LmsUserAlreadyMapped` says that the LMS user is taken, and `UserAlreadyMappedToLms` that the Sparkth user is. A
  deleted user is one who is soft-deleted or no longer exists. A create that succeeds soft-deletes the mapping of a
  deleted user that is in its way. A refused create leaves that mapping as it was, with its credentials.
- Read a mapping with `get_lms_user_mapping_by_lms_user_id_or_none` or `get_lms_user_mapping_by_user_id_or_none`.
  Neither returns the mapping of a deleted user.
- These functions check no permission, so the caller does. To give `LmsUserAlreadyMapped` and `UserAlreadyMappedToLms`
  an HTTP status, register each once for the whole application with `register_exception_handler`, in the core API under
  `sparkth/api/`. Never register these two in a plugin, because a second registration of the same exception fails.
- Disconnect a user by passing their `api` mapping to `soft_delete_lms_user_mapping`. This removes its tokens and lets
  the user connect a different account of that LMS. Their `lti` mapping is untouched.
- `credentials` that cannot be decrypted with `ENCRYPTION_KEY` load as an empty object. Treat that as "connect again".
- `lms_username` and `lms_email` are for display. Never match a person by them.

No plugin writes a mapping. The LMS plugins read LMS credentials from the plugin configuration,
`UserPluginPreference.config`.

## How it fits together

An LMS can give one person a different id over LTI than over its API, so the two are recorded apart, each with its
identity kind, and one cannot be looked up as the other. The LTI id comes in on each launch, which is the LMS opening
Sparkth for a person. It is the key that finds the `lti` mapping, which answers "which Sparkth user is this LMS user?".
The API id is learned when an account is connected.

Acting as a user uses the [OAuth2 authorization code grant](https://datatracker.ietf.org/doc/html/rfc6749): the user
signs in on the LMS, the LMS gives Sparkth a token to act as them, and Sparkth never sees the user's password. The
`api` mapping answers "which LMS account does this Sparkth user act as, and with which tokens?" and is looked up by
the Sparkth user's id. Calls to the LMS are made with the tokens in its `credentials`, not with the API id, which is
recorded to say which account the tokens belong to.

## Read next

- [Managing users in Sparkth](user-management.md): the accounts people sign in with.
- [Permissions](permissions.md): how to check what a user may do before a function is called.
- [Audit events](audit-events.md): how an action is recorded in the audit log, and how to read an object's history.
- [`sparkth.lib.users`](../reference/lib.md#users): the functions and classes in detail.

# Sparkth Documentation

Sparkth's documentation is written in Markdown and built into a website using MkDocs.

## 1. Codebase Structure
The documentation is split by its audience: a guide for the users of Sparkth, and guides and a reference for
developers. The following table explains the directories for documentation:

| Directory           | What it contains                                                                  |
|---------------------|-----------------------------------------------------------------------------------|
| `docs/index.md`     | The home page of the documentation website.                                       |
| `docs/user-guide`   | The User Guide, for instructors and administrators who use the Sparkth web app.   |
| `docs/guides`       | The Developer Guide, for developers who contribute to Sparkth or set it up.       |
| `docs/reference`    | The reference for configuration and the Python API.                               |
| `docs/img`          | Images used in the documentation, e.g screenshots for the User Guide.             |

**NOTE:** The configuration for the website lives outside this directory, in `mkdocs.yml`.

## 2. Kinds of Documentation

| Kind            | Directory          | How it is written                                                                               |
|-----------------|--------------------|-------------------------------------------------------------------------------------------------|
| User Guide      | `docs/user-guide`  | By hand, using the `sparkth-writing-user-guide` skill.                                          |
| Developer Guide | `docs/guides`      | By hand, using the `sparkth-writing-developer-guide` skill.                                     |
| Python API      | `docs/reference`   | Generated from the docstrings in the code, except `configuration.md`, which is written by hand. |

##### Important instructions:
- ALWAYS use the specific skill for the type of documentation you are about to write or update, e.g use 
`sparkth-writing-developer-guide` for developer documentation, `sparkth-writing-user-guide` for end user documentation 
etc.
- NEVER write a description of a function or a class in a reference page. Update its docstring in the code.
- NEVER add technical detail to the User Guide. It belongs in the Developer Guide.

## 3. Building the Documentation

| Command           | What it does                                                         |
|-------------------|----------------------------------------------------------------------|
| `make docs`       | Builds the website into `site/`. The build fails on a warning.       |
| `make docs.serve` | Serves the website at `http://127.0.0.1:8000` with live reload.      |

The website is published when a change to the documentation reaches the `main` branch.

##### Important instructions:
- ALWAYS add a new page to the `nav` of `mkdocs.yml`. A page that is not in the `nav` does not show in the sidebar.
- ALWAYS run `make docs` after changing a page, and check the built page.

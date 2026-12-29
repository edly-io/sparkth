# Quick start

Sparkth is a learning platform made of a core and a set of plugins. This page gives an overview of the developer
documentation, introduces plugin development and tells you which page to read for each topic.

## Terminology

| Term               | Meaning                                                                                              |
|--------------------|------------------------------------------------------------------------------------------------------|
| **Plugin**         | A pluggable feature that can be turned on and off, such as the Slack plugin.                         |
| **Core**           | The part of Sparkth that belongs to no plugin, such as sign-in, permissions and the settings page.   |
| **Backend plugin** | The part of a plugin that runs on the server, such as its API routes and its AI tools.               |
| **Frontend plugin**| The part of a plugin that runs in the browser, such as its page in the web app.                      |
| **Public library** | The code that a plugin may import from core or from another plugin, such as `sparkth/lib/`.          |

## How the documentation is organised

| Section                                           | What it holds                                                            |
|---------------------------------------------------|--------------------------------------------------------------------------|
| [User guide](../user-guide/index.md)              | How instructors and administrators use the Sparkth web app.              |
| [Setup guide](setup.md)                           | How to run Sparkth on your machine.                                      |
| Guides, under **Core**                            | The areas of core, such as configuration, permissions and translations.  |
| Guides, under **Plugins**                         | How to build the backend and the frontend part of a plugin.              |
| [Reference](../reference/configuration.md)        | Every environment variable, and the Python API generated from the code.  |

The REST API is not part of this website. A running backend serves its documentation at `/docs`.

## Plugin development

Most new features in Sparkth are plugins. A plugin has a backend part and often a frontend part, and both parts have
the same name. A plugin builds on core through the public library and never imports any other core code.

| Path                | What it holds                                                                |
|---------------------|------------------------------------------------------------------------------|
| `sparkth/plugins/`  | The backend plugins, one directory per plugin.                               |
| `frontend/plugins/` | The frontend plugins, one directory per plugin.                              |
| `sparkth/lib/`      | The public library of the backend core. The only core code a plugin imports. |
| `frontend/lib/`     | The public library of the frontend core.                                     |

To build your first plugin, read these pages in order:

1. [Setup guide](setup.md): run Sparkth on your machine.
2. [Backend plugin development](backend-plugins.md): create the plugin and add its routes, tools and settings.
3. [Frontend plugin development](frontend-plugins.md): add the plugin's page to the web app.

## Read next

| To learn about                                   | Read                                                            |
|--------------------------------------------------|-----------------------------------------------------------------|
| Environment variables and how to set them        | [Configuration](configuration.md)                               |
| Who may do what, and how to gate a route         | [Permissions](permissions.md)                                   |
| Accounts, sign-up and the `create-user` command  | [User management](user-management.md)                           |
| Recording what users do for the analytics page   | [Analytics events](analytics-events.md)                         |
| Recording actions for the audit trail            | [Audit events](audit-events.md)                                 |
| Making text translatable                         | [Translations](translations.md)                                 |
| Giving Compose more to answer from               | [Giving Context to Compose](compose-context.md)                 |
| The classes and hooks a plugin uses, in detail   | [Plugin authoring reference](../reference/plugins.md)           |
| What `sparkth.lib` exports                       | [Public library reference](../reference/lib.md)                 |

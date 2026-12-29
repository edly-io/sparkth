# Quick start

Sparkth is a tool designed to extend any learning ecosystem. It seamlessly integrates into any existing ecosystem
and adds more functionality to it.

Sparkth is based on the [plugin architecture](https://cs.uwaterloo.ca/~m2nagapp/courses/CS446/1195/Arch_Design_Activity/PlugIn.pdf).
It has a core and a list of plugins. This is an overview of the developer documentation.

## Terminology

| Term                | Meaning                                                                                |
|---------------------|----------------------------------------------------------------------------------------|
| **Plugin**          | An independent and self-contained pluggable feature that can be turned on and off.     |
| **Core**            | The main application. It provides core functionality on which plugins are built.       |
| **Backend plugin**  | The part of a plugin that runs on the server, such as its API routes and its AI tools. |
| **Frontend plugin** | The part of a plugin that runs in the browser, such as its page in the web app.        |
| **Public library**  | The public interface/library of the core or a plugin.                                  |

## How the documentation is organised

| Section                              | What it holds                                               |
|--------------------------------------|-------------------------------------------------------------|
| [User guide](../user-guide/index.md) | How instructors and administrators use the Sparkth web app. |
| [Setup guide](setup.md)              | How to run Sparkth on your machine.                         |
| Guides, under **Core**               | How to use or contribute to Sparkth core modules.           |
| Guides, under **Plugins**            | How to build the backend and the frontend part of a plugin. |

**NOTE:** The REST API documentation is available at [Sparkth REST API Docs](https://sparkth.edly.space/docs).

## Plugin development

Features in Sparkth are plugins. Each plugin normally contains one new feature. A plugin has a backend part and
optionally a frontend part. A plugin builds on core through the public library.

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

| To learn about                                  | Read                                            |
|-------------------------------------------------|-------------------------------------------------|
| Environment variables and how to set them       | [Configuration](configuration.md)               |
| Who may do what, and how to gate a route        | [Permissions](permissions.md)                   |
| Accounts, sign-up and the `create-user` command | [User management](user-management.md)           |
| Recording what users do for the analytics page  | [Analytics events](analytics-events.md)         |
| Recording actions for the audit trail           | [Audit events](audit-events.md)                 |
| Making text translatable                        | [Translations](translations.md)                 |
| Giving Compose more to answer from              | [Giving Context to Compose](compose-context.md) |

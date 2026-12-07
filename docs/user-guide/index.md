# Getting started

Sparkth's Compose feature helps you turn an idea into a course. You describe the course to an
AI assistant, optionally attach documents for it to draw on, and it builds the course for you
in your LMS.

This guide is for instructors and administrators using Sparkth in the browser.

## Find your way around

After you sign in, the sidebar on the left takes you everywhere. It groups its entries into
**Configuration**, **Administration** and **Plugins**; click a category's heading to hide or show its entries.

| Sidebar entry | What it opens |
|---|---|
| **Settings** | Turn features on and configure them. The **Settings** link in your user menu opens the same page. |
| **AI Keys** | The keys Sparkth uses to call your AI provider. |
| **Analytics** | [Usage figures](analytics.md). Shown only if your account has the [required permission](analytics.md#required-permissions). |
| **Whitelist** | [The email whitelist](whitelist.md), which decides who may create an account. Shown only if your account has the [required permissions](whitelist.md#required-permissions). |
| **Compose** | The AI Assistant for course authoring. Shown once Compose is turned on in **Settings**. |
| **Resources** | Files you have imported from an online drive for the assistant to use. Shown once a drive plugin is turned on in **Settings**. |
| **Documentation** | This documentation, in a new browser tab. |

The **Dashboard** lists the plugins you have turned on that have a page of their own. LMS
plugins never appear there: you configure them in **Settings** and use them through the
assistant.

## From first sign-in to a course

1. [Sign in](account.md) to Sparkth.
2. [Add an AI key](ai-keys.md) for your AI provider.
3. In [Settings](plugins.md), turn on Compose and select that key in its configuration.
4. Turn on and [configure the plugin for your LMS](publish-to-lms.md).
5. Open **Compose** and [describe the course you want](create-course.md).

## Supported integrations

As of the latest release, Sparkth connects to:

| Kind | Supported |
|---|---|
| LMS | Canvas, Open edX, Moodle |
| Online drive | Google Drive |
| Team chat | Slack |

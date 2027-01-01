# Frontend plugin development

A frontend plugin adds a page, a settings row or other pieces to the Sparkth web app. This page explains the terms and
shows how to build one, step by step, with a made-up plugin called `foo`.

The [backend plugin development guide](backend-plugins.md) covers the other half of a plugin. Except where a path
starts with `sparkth/` or `frontend/`, every path on this page is inside `frontend/`.

## Terminology

| Term                  | Meaning                                                                                              |
|-----------------------|------------------------------------------------------------------------------------------------------|
| **Frontend plugin**   | The part of a plugin that runs in the browser, such as the Compose chat page.                        |
| **Backend plugin**    | The part of a plugin that runs on the server. Both parts have the same name.                         |
| **Core**              | The part of the web app that belongs to no plugin, such as the sidebar and the settings page.        |
| **Entry point**       | The file that the app loads for a plugin, `src/index.ts`.                                            |
| **Plugin definition** | The object that tells core the plugin's name and how to load its page.                               |
| **Slot**              | A place where core or a plugin lets other plugins add something, such as a row on the settings page. |
| **Public library**    | The files that others may import: `lib/` for core, and `plugins/<plugin>/lib/` for a plugin.         |

## Plugin Directory

Each plugin has one folder in `plugins/`, and all plugins use the same layout:

```text
plugins/foo/
  src/
    index.ts          # the entry point
    constants.ts      # the plugin's name
    pages/            # its pages
    components/
      layout/         # how the regions of a page are arranged
      ui/             # everything shown in those regions
    hooks/            # its React hooks
    client.ts         # its calls to the backend
    types.ts          # its types
    slots/            # what it adds to slots
    i18n/             # its translations
    analytics.ts      # its analytics calls and chart helpers
    permissions.ts    # its permission names, a generated file
  lib/
    index.ts          # what other plugins may import
  tests/              # its tests
  .oxlintrc.json      # its import rules
```

Create only what the plugin needs. A plugin without a page, such as `plugins/canvas/`, has only `src/index.ts`,
`src/constants.ts`, `src/slots/` and `.oxlintrc.json`.

## 1. Defining a new plugin

Create a folder in `plugins/` with the same name as the folder of the backend plugin. Use lowercase letters without
hyphens:

| Backend                        | Frontend                        |
|--------------------------------|---------------------------------|
| `sparkth/plugins/googledrive/` | `frontend/plugins/googledrive/` |
| `sparkth/plugins/foo/`         | `frontend/plugins/foo/`         |

Then write the plugin's name once, as a constant. It must be the name that the backend plugin declares:

```ts
// plugins/foo/src/constants.ts
export const FOO_PLUGIN_NAME = "foo";
```

Use the constant everywhere the plugin names itself. The one exception is `useTranslations("foo")`, because the
translation check can only read plain text there.

## 2. Create the Plugin UI Component

The plugin's page is a React component. Make it the default export, and start the file with `"use client"`:

```tsx
// plugins/foo/src/pages/Foo.tsx
"use client";

import { useAuth } from "@/lib/auth/hooks";
import { Button } from "@/lib/components/ui/Button";

export default function Foo() {
  const { user } = useAuth();

  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">Foos of {user?.name}</h1>
      <Button variant="primary">New foo</Button>
    </div>
  );
}
```

Take what the page needs from the public library of core:

| For                                             | Import                                          |
|-------------------------------------------------|-------------------------------------------------|
| Buttons, dialogs and other small components     | `@/lib/components/ui/<Name>`                    |
| Panels that fill a page, such as "not found"    | `@/lib/components/layout/<Name>`                |
| The signed-in user and their access token       | `useAuth` from `@/lib/auth/hooks`               |
| The plugin's own settings, and whether it is on | `usePlugin` from `@/lib/plugins/context`        |
| A link to a plugin's page                       | `pluginPath("foo")` from `@/lib/plugins/routes` |

Settings values have the type `unknown`, so check the type of a value before you use it.

## 3. Define the Plugin (index.ts)

The entry point creates the plugin definition and adds it to the `PLUGINS` slot. That is how core finds the plugin:

```ts
// plugins/foo/src/index.ts
import { PLUGINS } from "@/lib/plugins/slots";
import type { PluginDefinition } from "@/lib/plugins/types";
import { FOO_PLUGIN_NAME } from "@/plugins/foo/src/constants";

export const foo: PluginDefinition = {
  name: FOO_PLUGIN_NAME,
  loadComponent: () => import("@/plugins/foo/src/pages/Foo"),
};

PLUGINS.set(foo.name, foo);
```

| Field           | What it is                                                           |
|-----------------|----------------------------------------------------------------------|
| `name`          | The plugin's name. It is also the address of its page.               |
| `loadComponent` | Optional. Loads the page, only when a user opens it.                 |
| `loadMessages`  | Optional. Loads the plugin's [translations](#translations-optional). |

A plugin with no page, such as one that only contributes to [slots](#slots-optional), leaves `loadComponent` out and
registers a definition with its name and, if it has messages, `loadMessages`.

The title, description, icon and sidebar link of the plugin are not in the frontend. The backend plugin declares them,
as the [backend guide](backend-plugins.md#frontend-metadata) shows.

### Add the icons

The backend sends an icon as a name, such as `plus`. The plugin says which component to show for that name, in the
`PLUGIN_ICONS` slot. Most plugins use an icon from [lucide](https://lucide.dev/icons/):

```ts
// plugins/foo/src/slots/icons.ts
import { Plus } from "lucide-react";

import { PLUGIN_ICONS } from "@/lib/icons/slots";
import { FOO_PLUGIN_NAME } from "@/plugins/foo/src/constants";

PLUGIN_ICONS.set(FOO_PLUGIN_NAME, [{ name: "plus", component: Plus }]);
```

Import this file in `src/index.ts`, or it never runs:

```ts
import "@/plugins/foo/src/slots/icons";
```

A name without a component shows no icon, and prints a warning in the browser console during development.

## 4. Register the Plugin

There is no list of plugins to edit. The app loads the `src/index.ts` of every folder in `plugins/`, so a new plugin
shows up the next time you build the frontend or start the development server.

Two things have to be in place:

- **The entry point is `plugins/<plugin>/src/index.ts`.** The app does not find it anywhere else.
- **The plugin has its own `.oxlintrc.json`.** Copy it from another plugin and change the folder name in it. A test
  fails without it. [Import Rules](#import-rules) explains what it does.

## 5. The Plugin's Page

The page of a plugin is at `/dashboard/<plugin>`, such as `/dashboard/foo`. Core creates the address from the plugin
definition, so there is nothing to add in `app/`. An address with an unknown plugin name shows the "not found" page.

### When a URL names something that doesn't exist

A plugin's page can take an id in its address, such as `/dashboard/foo?id=7`. The page opens even when foo 7 does not
exist, so the plugin has to handle that. Choose what to show by how the request failed:

| The request failed because    | How to tell               | Show             |
|-------------------------------|---------------------------|------------------|
| The item does not exist       | `isNotFoundError(error)`  | `NotFound`       |
| The user may not see the item | `isForbiddenError(error)` | `Forbidden`      |
| Anything else                 | Neither of the two        | An error message |

Both functions are in `@/lib/api/errors`, and both components are in `@/lib/components/layout/`. Give `NotFound` a
title and a way to go on:

```tsx
// plugins/foo/src/components/ui/FooNotFound.tsx
import Link from "next/link";

import { NotFound } from "@/lib/components/layout/NotFound";
import { Button } from "@/lib/components/ui/Button";
import { pluginPath } from "@/lib/plugins/routes";
import { FOO_PLUGIN_NAME } from "@/plugins/foo/src/constants";

export function FooNotFound() {
  return (
    <NotFound
      title="This foo does not exist"
      action={
        <Button asChild variant="primary">
          <Link href={pluginPath(FOO_PLUGIN_NAME)}>See all foos</Link>
        </Button>
      }
    />
  );
}
```

- Keep the plugin's own navigation on the screen, and hide anything the user could type into.
- If the item is private, show `NotFound` for a refused request too. `Forbidden` would tell the user that the item
  exists. Compose does this for the chats of other users.

## Translations (Optional)

A plugin keeps its translations in its own folder. The [translations guide](translations.md) explains the terms and how
to write the text. A plugin sets them up in four steps.

**1. Create the catalogs.** Add one file for each language, `en.json`, `es.json` and `fr.json`, all with the same keys.
The top-level key is the plugin's name:

```json
{
  "foo": {
    "title": "Your foos"
  }
}
```

**2. Load them in the plugin definition:**

```ts
// plugins/foo/src/index.ts
import type { Locale } from "@/lib/i18n/config";
import { PLUGINS } from "@/lib/plugins/slots";
import type { PluginDefinition } from "@/lib/plugins/types";
import { FOO_PLUGIN_NAME } from "@/plugins/foo/src/constants";
import "@/plugins/foo/src/slots/icons";

const messageCatalogs: Record<Locale, () => Promise<{ default: Record<string, unknown> }>> = {
  en: () => import("@/plugins/foo/src/i18n/en.json"),
  es: () => import("@/plugins/foo/src/i18n/es.json"),
  fr: () => import("@/plugins/foo/src/i18n/fr.json"),
};

export const foo: PluginDefinition = {
  name: FOO_PLUGIN_NAME,
  loadComponent: () => import("@/plugins/foo/src/pages/Foo"),
  loadMessages: (locale) => messageCatalogs[locale]().then((catalog) => catalog.default),
};

PLUGINS.set(foo.name, foo);
```

**3. Add the types,** so that a misspelled key fails the type check:

```ts
// plugins/foo/src/i18n/messages.d.ts
import type catalog from "@/plugins/foo/src/i18n/en.json";

type Catalog = typeof catalog;

declare module "@/lib/i18n/messages" {
  interface PluginMessages extends Catalog {}
}
```

**4. Use the text in a component:**

```tsx
const t = useTranslations("foo");

<h1>{t("title")}</h1>
```

A plugin uses only its own text, never the text of core. Run `make test.frontend.i18n` to find missing or unused keys.

## Import Rules

These rules keep plugins independent, so that one can be changed or removed without breaking the others:

| Code in            | May import                                                    | May not import                  |
|--------------------|---------------------------------------------------------------|---------------------------------|
| A plugin           | `@/lib/...`                                                   | `@/core/...` and `@/app/...`    |
| A plugin           | Its own files, by their full path: `@/plugins/foo/src/client` | Any path that starts with `../` |
| A plugin           | The public library of another plugin: `@/plugins/compose/lib` | Any other file of that plugin   |
| `core/` and `lib/` | Each other                                                    | Any plugin                      |

Only `app/` may import both core and plugins. When core has to show something from a plugin, it uses a
[slot](#slots-optional).

`make lint.frontend` checks the rules, and the message says which one an import breaks. The rules for core are in
`frontend/.oxlintrc.json`, and the rules for a plugin are in its own `.oxlintrc.json`.

## Tests

A plugin keeps its tests in its own folder. The path of a test follows the path of the file it tests:

| To test                                           | Put the test in                                    |
|---------------------------------------------------|----------------------------------------------------|
| `plugins/foo/src/client.ts`                       | `plugins/foo/tests/client.test.ts`                 |
| `plugins/foo/src/components/ui/FooList.tsx`       | `plugins/foo/tests/components/ui/FooList.test.tsx` |
| The plugin in a real browser, with Playwright     | `plugins/foo/tests/e2e/`                           |
| A browser script in `sparkth/plugins/foo/static/` | `plugins/foo/tests/static/`                        |

Run them with `make test.frontend.vitest plugins/foo`, and the browser tests with `make test.e2e`.

Take helpers from `@/lib/testing/`, never from `@/core` or `frontend/tests/`:

| Helper                                                     | What it does                                                                                    |
|------------------------------------------------------------|-------------------------------------------------------------------------------------------------|
| `renderWithIntl(<Foo />, fooEn)` from `@/lib/testing/intl` | Renders a component with the text of core and of the plugin. `fooEn` is the plugin's `en.json`. |
| `mockFetch()` from `@/lib/testing/fetch`                   | Answers the plugin's request to the backend, so no server is needed.                            |
| `sentRequest()` from `@/lib/testing/fetch`                 | Returns the request that the plugin sent, so you can check it.                                  |

## Slots (Optional)

A slot lets a plugin add something to a screen that it does not own. The screen reads the slot and shows what it finds,
without knowing any plugin by name. These are the slots a plugin can add to:

| Slot                       | Import from               | What a plugin adds                                              |
|----------------------------|---------------------------|-----------------------------------------------------------------|
| `PLUGINS`                  | `@/lib/plugins/slots`     | Its [plugin definition](#3-define-the-plugin-indexts)           |
| `PLUGIN_ICONS`             | `@/lib/icons/slots`       | Its [icons](#add-the-icons)                                     |
| `SETTINGS_ITEMS`           | `@/lib/settings/slots`    | Its row on the [settings page](#settings)                       |
| `PLUGIN_PERMISSION_SCOPES` | `@/lib/permissions/slots` | Its [scopes](#permissions-optional), for the permissions pages  |
| `ATTACHMENT_SOURCES`       | `@/plugins/compose/lib`   | A [place to attach documents from](#compose-attachment-sources) |
| `PROPOSED_CALL_VIEWS`      | `@/plugins/compose/lib`   | A [card for a proposed call of its tool](#compose-proposed-call-views) |

To add to a slot, call its `set()` with the plugin's name, in a file in `src/slots/`. Then import that file in
`src/index.ts`. Put all of the plugin's items in one call, because a second call replaces the first.

### Create a new slot

Create a slot when a screen should show items from plugins and no slot exists for it. This example lets plugins add
items to a made-up screen called `bar`.

**1. Declare the slot** and the type of its items. A slot that core reads goes in `lib/<area>/slots.ts`:

```ts
// lib/bar/slots.ts
import type { Slot } from "@/lib/slots";

export interface BarItem {
  title: string;
}

export const BAR_ITEMS: Slot<BarItem> = new Map();
```

A slot that a plugin reads goes in that plugin's `src/slots/`, and its `lib/index.ts` exports it.

**2. Add items from a plugin:**

```ts
// plugins/foo/src/slots/bar.ts
import { BAR_ITEMS } from "@/lib/bar/slots";
import { FOO_PLUGIN_NAME } from "@/plugins/foo/src/constants";

BAR_ITEMS.set(FOO_PLUGIN_NAME, [{ title: "Your foos" }]);
```

**3. Read the slot** on the screen. `slotItems()` returns every item with the name of its plugin. Here the screen shows
only the items of plugins that the user has turned on:

```tsx
// core/bar/components/ui/BarItems.tsx
import { usePluginContext } from "@/core/plugins/context";
import { BAR_ITEMS } from "@/lib/bar/slots";
import { slotItems } from "@/lib/slots";

export function BarItems() {
  const { isPluginUsable } = usePluginContext();
  const items = slotItems(BAR_ITEMS).filter(([plugin]) => isPluginUsable(plugin));

  return (
    <ul>
      {items.map(([plugin, item]) => (
        <li key={`${plugin}:${item.title}`}>{item.title}</li>
      ))}
    </ul>
  );
}
```

### Compose attachment sources

The attach menu of Compose lists places to pick documents from, such as Google Drive. A plugin adds its own place with
the `ATTACHMENT_SOURCES` slot:

```ts
// plugins/foo/src/slots/attachments.ts
import { Plus } from "lucide-react";

import { ATTACHMENT_SOURCES } from "@/plugins/compose/lib";
import { FOO_PLUGIN_NAME } from "@/plugins/foo/src/constants";

ATTACHMENT_SOURCES.set(FOO_PLUGIN_NAME, [
  {
    id: FOO_PLUGIN_NAME,
    label: "Pick from Foo",
    icon: Plus,
    loadPicker: () => import("@/plugins/foo/src/components/ui/AttachmentPicker"),
  },
]);
```

The `id` must be the source name that the backend plugin gives to `create_document`. Compose uses it to show the right
icon beside a document.

The picker is a component that lets the user choose documents. Compose gives it three props:

| Prop       | What it is                                                                             |
|------------|----------------------------------------------------------------------------------------|
| `selected` | The documents that are already attached. Show them as selected.                        |
| `onSelect` | Call it with every document the user picked. The list replaces all attached documents. |
| `onClose`  | Call it when the user cancels.                                                         |

```tsx
// plugins/foo/src/components/ui/AttachmentPicker.tsx
import { Button } from "@/lib/components/ui/Button";
import type { AttachmentPickerProps } from "@/plugins/compose/lib";

export default function AttachmentPicker({ selected, onSelect, onClose }: AttachmentPickerProps) {
  const report = { documentId: 7, name: "report.pdf" };

  return (
    <div>
      <Button onClick={() => onSelect([...selected, report])}>Attach report.pdf</Button>
      <Button onClick={onClose}>Cancel</Button>
    </div>
  );
}
```

`plugins/googledrive/src/components/ui/AttachmentPicker.tsx` is a complete example.

### Compose proposed-call views

When the [agent](backend-plugins.md#compose-agents) wants to run a [tool](backend-plugins.md#tools) that changes something, it makes a proposed call: a
call of the tool that waits for the author's approval before it runs. The author is the user writing in Compose. Compose
asks the author to confirm or cancel the call, and shows the call's arguments as a collapsed block of JSON. A plugin
whose tool deserves a card of its own, such as a preview of what the call will create, registers a view for the tool
with the `PROPOSED_CALL_VIEWS` slot. Compose shows the view only while the plugin is usable:

```ts
// plugins/foo/src/slots/proposedCalls.ts
import { PROPOSED_CALL_VIEWS } from "@/plugins/compose/lib";
import { FOO_PLUGIN_NAME } from "@/plugins/foo/src/constants";

PROPOSED_CALL_VIEWS.set(FOO_PLUGIN_NAME, [
  {
    toolName: "foo_create_bar",
    load: () => import("@/plugins/foo/src/components/ui/CreateBarCard"),
    answersForItself: true,
  },
]);
```

A proposed call of any other tool, or one whose arguments are not a JSON object, stays a collapsed block. Compose
gives the view five props:

| Prop          | What it is                                                                                      |
|---------------|-------------------------------------------------------------------------------------------------|
| `args`        | The arguments of the proposed call, as the agent gave them.                                     |
| `interactive` | Whether the author can still answer. Disable the buttons when it is `false`.                    |
| `options`     | The choices of the reply: the first approves the call and the second cancels it.                |
| `answer`      | The choice the author made, once they answered. Show it on the card in the history.             |
| `onAnswer`    | Call it with one of the `options` to send it. It resolves `true` when sent, `false` if refused. |

The answer goes without the attachments of the message box. Like any send, Compose refuses it while no AI key is
selected or a reply is still running, and it refuses an answer sent while another is still being sent, so a double
click sends once. A view that disables its buttons after a click enables them again when `onAnswer` resolves `false`.

By default Compose still lists the options of the reply under the view. Set `answersForItself` to `true` when the view
has its own buttons, so Compose hides that list.

```tsx
// plugins/foo/src/components/ui/CreateBarCard.tsx
import { useState } from "react";

import { Button } from "@/lib/components/ui/Button";
import type { ProposedCallViewProps } from "@/plugins/compose/lib";

export default function CreateBarCard({ args, interactive, options, answer, onAnswer }: ProposedCallViewProps) {
  const [approve, cancel] = options;
  const [sending, setSending] = useState(false);

  const send = async (choice: string) => {
    setSending(true);
    if (!(await onAnswer(choice))) setSending(false);
  };

  return (
    <div>
      <p>Create {String(args.name)}?</p>
      {answer ? (
        <p>{answer}</p>
      ) : (
        <>
          <Button disabled={!interactive || sending} onClick={() => send(approve)}>{approve}</Button>
          <Button disabled={!interactive || sending} onClick={() => send(cancel)}>{cancel}</Button>
        </>
      )}
    </div>
  );
}
```

## Analytics (Optional)

A plugin that records analytics keeps the frontend code for it in `src/analytics.ts`: the call to its analytics route,
the types of the response, and the helpers for its charts. `@/lib/analytics` has the shared parts, such as the date
type. `plugins/compose/src/analytics.ts` is an example.

The analytics pages are in `app/dashboard/analytics/`. To list a new one in the menu, add it to
`app/dashboard/analytics/views.ts` with the plugin's name, such as `plugin: "foo"`. The menu then shows it only while
the plugin is installed.

## Permissions (Optional)

The backend plugin declares the permissions. The [permissions guide](permissions.md) explains the terms and how to
declare one. The frontend uses them to hide what a user cannot do.

### Get the permission names

Run this after you change the permissions or the scopes of a backend plugin:

```bash
make frontend.build.api
```

It writes the names to `plugins/<plugin>/src/permissions.ts`. Never edit that file. With it, a misspelled permission
fails the type check. `make test.frontend.api` fails while the file is out of date.

### Hide what a user cannot do

`usePermissionCheck` asks the backend about one permission. This button shows only to users who may create foos:

```tsx
// plugins/foo/src/components/ui/NewFooButton.tsx
import { useAuth } from "@/lib/auth/hooks";
import { Button } from "@/lib/components/ui/Button";
import { usePermissionCheck } from "@/lib/permissions/hooks";

export function NewFooButton() {
  const { token } = useAuth();
  const access = usePermissionCheck(token, "foo.create", { scope: "global" });

  if (access !== "allowed") return null;
  return <Button variant="primary">New foo</Button>;
}
```

| Answer       | Meaning                                             |
|--------------|-----------------------------------------------------|
| `"checking"` | The answer is not here yet, or nobody is signed in. |
| `"allowed"`  | The user has the permission.                        |
| `"denied"`   | The user does not have it, or the request failed.   |

- To check one object, pass its id too: `{ scope: "foo", scopeObjectId: "7" }`.
- To check several permissions at once, use `usePermissionChecks`. It sends one request.

!!! warning "Hiding a button does not protect anything"
    A user can still call the backend directly. The route has to check the permission itself, as in
    [Gate an API route](permissions.md#gate-an-api-route).

### Offer the plugin's scopes

If the backend plugin declares a scope, add it to the `PLUGIN_PERMISSION_SCOPES` slot. The permissions pages can then
offer it when somebody assigns a role. A test fails while a scope is missing from the slot.

A plugin's scope must have objects. `make frontend.build.api` stops with an error for a plugin scope without objects.

```ts
// plugins/foo/src/slots/scopes.ts
import { useTranslations } from "next-intl";

import { PLUGIN_PERMISSION_SCOPES } from "@/lib/permissions/slots";
import { listFoos } from "@/plugins/foo/src/client";
import { FOO_PLUGIN_NAME } from "@/plugins/foo/src/constants";

function useFooLabel(): string {
  const t = useTranslations("foo");
  return t("whichFoo");
}

PLUGIN_PERMISSION_SCOPES.set(FOO_PLUGIN_NAME, [
  { name: "foo", useObjectLabel: useFooLabel, listObjects: listFoos },
]);
```

| Field            | What it is                                                                                                                                                                                                                       |
|------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `name`           | The name of the scope.                                                                                                                                                                                                           |
| `useObjectLabel` | A hook that returns the label of the field to pick an object, such as "Which foo".                                                                                                                                               |
| `listObjects`    | Returns the objects to pick from, each with an `id` and a `name`. It gets the access token.                                                                                                                                      |
| `description`    | Optional. A component that says what the scope covers.                                                                                                                                                                           |
| `parent`         | Only for a scope inside another scope with objects, such as `user`. Take it from `PERMISSION_SCOPE_PARENTS` in the plugin's `permissions.ts`. The user picks the parent first, and `listObjects` also gets the id of the parent. |

`plugins/compose/src/slots/scopes.ts` is an example of a scope with a parent.

## Settings

The **Settings** page shows one row for each plugin, with a switch to turn it on or off. A plugin adds its row with the
`SETTINGS_ITEMS` slot. Without it, the plugin is not on the page:

```ts
// plugins/foo/src/slots/settings.ts
import { SettingsListItem } from "@/lib/components/settings/SettingsListItem";
import { SETTINGS_ITEMS } from "@/lib/settings/slots";
import { FOO_PLUGIN_NAME } from "@/plugins/foo/src/constants";

SETTINGS_ITEMS.set(FOO_PLUGIN_NAME, {
  listItem: SettingsListItem,
  loadConfigModal: () => import("@/lib/components/settings/ConfigModal"),
});
```

| Field             | What it is                                                                                                            |
|-------------------|-----------------------------------------------------------------------------------------------------------------------|
| `listItem`        | The row. `SettingsListItem` shows the plugin's name, description and switch.                                          |
| `loadConfigModal` | Loads the form for the plugin's settings. `ConfigModal` builds it from the settings that the backend plugin declares. |

- The button that opens the form shows only when the backend plugin has settings. You can pass `ConfigModal` from the
  start.
- A plugin without a page still needs this file, and a `src/index.ts` that imports it. `plugins/canvas/` is an example.

### Use a custom field in the form

The form picks a field by the type of the setting, or by the `widget` that the backend plugin gives it. Core has fields
for text, passwords, numbers, checkboxes, long text and AI keys. For anything else, the plugin adds its own field by
wrapping the form:

```tsx
// plugins/foo/src/components/ui/FooConfigModal.tsx
import PluginConfigModal from "@/lib/components/settings/ConfigModal";
import type { ConfigModalProps } from "@/lib/settings/slots";
import FooPicker from "@/plugins/foo/src/components/ui/FooPicker";

const CONTROLS = { "foo-picker": FooPicker };

export default function FooConfigModal(props: ConfigModalProps) {
  return <PluginConfigModal {...props} controls={CONTROLS} />;
}
```

- `foo-picker` is the name of the `widget` in the backend. Add a new name to `sparkth/core/plugins/widgets.py`.
- `FooPicker` gets `ConfigWidgetProps`, from `@/lib/settings/slots`.
- Load `FooConfigModal` in `loadConfigModal`, in place of `ConfigModal`.
- Core asks the browser not to fill saved logins into its text and password fields. Your own field has to do that
  itself.

`plugins/slack/src/components/ui/SlackConfigModal.tsx` is an example.

## Plugin Loading Flow (Summary)

1. The app loads the `src/index.ts` of every folder in `plugins/`.
2. Each `src/index.ts` adds the plugin to its slots, and the plugin definition to `PLUGINS`.
3. Core registers every plugin definition it finds there, and creates a page for it.
4. The backend sends the title, icon and sidebar link of each plugin.
5. The user opens the page, and core loads its component.

## Troubleshooting

| Problem                                       | What to check                                                                                                  |
|-----------------------------------------------|----------------------------------------------------------------------------------------------------------------|
| The plugin does not show up                   | The entry point is `src/index.ts`, and it adds the definition to `PLUGINS`.                                    |
| The plugin still does not show up             | You restarted the development server after you added the folder.                                               |
| The page is blank                             | `loadComponent` has the right path, and the page is a default export.                                          |
| The page is not found                         | The address uses the plugin's name, and the name is the same in the backend and the frontend.                  |
| There is no sidebar link                      | The [backend plugin declares it](backend-plugins.md#frontend-metadata), and the user has the plugin turned on. |
| There is no icon                              | The name in `PLUGIN_ICONS` is the name that the backend plugin declares.                                       |
| An icon, a settings row or a scope is missing | `src/index.ts` imports the file from `src/slots/`.                                                             |

## Read next

- [Backend plugin development](backend-plugins.md): the other half of a plugin.
- [Translations](translations.md#translate-frontend-text): how to write text that can be translated.
- [Permissions](permissions.md): how to declare and check permissions.

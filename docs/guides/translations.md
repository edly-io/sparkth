# Translations

Sparkth shows its text in English, Spanish and French. This page explains the terms, how to mark text for translation
in the backend and the frontend, and how to add the translations.

## Terminology

| Term                   | Meaning                                                                                     |
|------------------------|---------------------------------------------------------------------------------------------|
| **Interface language** | The language of text that Sparkth itself writes, such as buttons and error messages.        |
| **Generated language** | The language of text that the AI writes, such as chat replies and course content.           |
| **Language code**      | The short name of a language in code, such as `es` for Spanish.                             |
| **Source text**        | The English text a translation is made from.                                                |
| **Marking**            | Wrapping text in a function, such as `_("Course not found")`, so that it can be translated. |
| **Catalog**            | A file that holds the translations for one language, such as `es.json`.                     |
| **Namespace**          | The top-level key that groups one feature's text in a frontend catalog, such as `auth`.     |

## Two languages, resolved separately

The interface language and the generated language have nothing to do with each other:

|                     | Interface language                         | Generated language                   |
|---------------------|--------------------------------------------|--------------------------------------|
| Example             | The error "Incorrect username or password" | A lesson, or a reply in the chat     |
| Who writes the text | Sparkth's developers                       | The AI                               |
| How it is chosen    | From the user's or the browser's language  | From the language the user writes in |
| Which languages     | Only the supported ones                    | Any language the AI knows            |

For example, a user with an English interface can chat in Japanese and get a course in Japanese.

The rest of this page is about the interface language. The
[user management guide](user-management.md#which-language-is-used) explains how it is chosen for each user.

## Translate backend text

Import the marking functions from `sparkth.lib.i18n`. The English text is the source text, so write it in full in the
code. Which function to use depends on where the text is:

| Where the text is                        | Use                     | Example                                        |
|------------------------------------------|-------------------------|------------------------------------------------|
| Inside a function                        | `_()`                   | `_("Foo not found")`                           |
| Inside a function, with a value in it    | `_()`, then `.format()` | `_("Foo not found: {name}").format(name=name)` |
| In a constant                            | `lazy_gettext()`        | `GREETING = lazy_gettext("Hello!")`            |
| In a constant that must be a plain `str` | `gettext_noop()`        | `LABEL = gettext_noop("Create foos")`          |

```python
from sparkth.lib.i18n import _, gettext_noop, lazy_gettext

GREETING = lazy_gettext("Hello!")
LABEL = gettext_noop("Create foos")


def create_foo_messages(name: str) -> list[str]:
    return [
        _("Foo not found: {name}").format(name=name),
        str(GREETING),
        _(LABEL),
    ]
```

A constant is created when the server starts, before any user's language is known. That is why it needs its own
functions: `lazy_gettext()` translates when you call `str()` on it, and `gettext_noop()` only marks the text, so you
translate it with `_()` where you show it.

!!! warning "Never mark an f-string"
    `_(f"Foo not found: {name}")` is never translated, because the text is different for every name. Use `.format()`,
    as in the example above.

### What not to mark

Mark only text that a user reads. Leave the following in English:

- log lines
- prompts for the AI, and the descriptions of MCP tools
- codes that a program reads, such as `"expired_token"`
- errors about the server's configuration, which only an operator sees
- messages about invalid request parameters, to match the ones that Pydantic writes

A test fails when the `detail` of an `HTTPException` is not marked. For one that should stay in English, say why in a
comment: `# i18n-exempt: machine-read code`.

### Add the translations

1. Collect the marked text into every catalog:

    ```bash
    make i18n.update
    ```

2. Fill in each empty `msgstr` in the `messages.po` files, for every language:

    ```text
    msgid "Foo not found: {name}"
    msgstr "No se encontró el foo: {name}"
    ```

3. Build the files that the server reads:

    ```bash
    make i18n.compile
    ```

- Keep placeholders such as `{name}` exactly as they are.
- Text without a translation is shown in English.
- Commit the `.po` files. The `.pot` and `.mo` files are built from them, and git ignores them.
- The Docker image runs the last step itself. On a server without the image, run it before you start Sparkth.

## Translate frontend text

The frontend uses [next-intl](https://next-intl.dev). Text goes in a catalog under a key, and a component reads it by
that key.

1. Add the text to the `en.json` of the feature that uses it, such as `frontend/core/auth/i18n/en.json`:

    ```json
    {
      "foo": {
        "title": "Your foos",
        "welcome": "Welcome, {name}",
        "count": "{count, plural, one {# foo} other {# foos}}"
      }
    }
    ```

2. Add the same keys, translated, to the `es.json` and `fr.json` beside it.

3. Read the text in the component, by its namespace and key:

    ```tsx
    const t = useTranslations("foo");

    <h1>{t("title")}</h1>
    <p>{t("welcome", { name: user.name })}</p>
    <p>{t("count", { count: foos.length })}</p>
    ```

4. Check that no key is missing, unused or misspelled in any catalog:

    ```bash
    make test.frontend.i18n
    ```

- A key that is not in `en.json` fails the type check.
- A new feature folder has to be added to each file in `frontend/core/i18n/catalogs/`, or its text is never loaded.
- Outside a component, `useTranslations` does not work. `frontend/core/api/errors.ts` shows what to do there.
- To show a date from analytics, format it with `timeZone: "UTC"`. Otherwise users west of UTC see the day before.

## Translate a plugin

A plugin keeps its translations in its own folder, so that they move with it. Text of a plugin never goes in the
catalogs of core.

| Part     | Catalogs                              | How Sparkth finds them                                |
|----------|---------------------------------------|-------------------------------------------------------|
| Backend  | `sparkth/plugins/<plugin>/locale/`    | The plugin adds the folder to the `LOCALE_DIRS` hook  |
| Frontend | `frontend/plugins/<plugin>/src/i18n/` | The plugin's definition has a `loadMessages` function |

The [backend](backend-plugins.md#translations-optional) and
[frontend](frontend-plugins.md#translations-optional) plugin guides show the code for each.

To create the backend catalogs of a new plugin, here one called `foo`, run:

```bash
mkdir -p sparkth/plugins/foo/locale
make i18n.extract
uv run pybabel init -i sparkth/plugins/foo/locale/messages.pot -d sparkth/plugins/foo/locale -l es
uv run pybabel init -i sparkth/plugins/foo/locale/messages.pot -d sparkth/plugins/foo/locale -l fr
```

Then add the translations, as in [Add the translations](#add-the-translations).

!!! warning "Never run `make i18n.init` for a language that already exists"
    It replaces the catalogs of core and of every plugin with empty ones, and does not warn you. Use it only to add a
    language that Sparkth does not have yet.

## Let Claude Code translate

The `sparkth-translator` agent in Claude Code does the translation steps for you. It collects the new text, fills in
the missing translations, and runs the checks. Have somebody who speaks the language review the result.

## Test code that shows translated text

Test what the code does, not what its text says. Do not write a test that checks whether a text is translated, or what
its translation is.

A component that calls `useTranslations` needs the catalogs to render, so render it with `renderWithIntl()` from
`frontend/lib/testing/intl.tsx`. A plugin's test also passes the plugin's own English catalog, here `fooEn`:

```tsx
renderWithIntl(<FooPage />, fooEn);
```

## Adding a language

Add a language only when all of its text is translated and reviewed. These steps use German (`de`):

1. Add `de` to `SUPPORTED_LANGUAGES` in `sparkth/core/config.py`.
2. Create the backend catalogs with `make i18n.init -- de`, translate them, and run `make i18n.compile`.
3. Add `de` to `locales` in `frontend/lib/i18n/config.ts`.
4. Add a `de.json` beside every `en.json` in `frontend/core/`, and a `de.ts` in `frontend/core/i18n/catalogs/`.
5. Add `de` to the `catalogs` list in `frontend/core/i18n/messages.ts`.
6. Add a `de.json` to every frontend plugin that has translations, and load it in the plugin's definition.
7. Run `make test.frontend.i18n` and `make test.frontend.typecheck` to find anything you missed.
8. Add the language to the table in the [user management guide](user-management.md#supported-languages).

## Where the code lives

| Path                            | What it holds                                                                  |
|---------------------------------|--------------------------------------------------------------------------------|
| `sparkth/lib/i18n.py`           | The public library. Import the backend's marking functions from here.          |
| `sparkth/core/i18n/`            | The code that picks the language of a request and looks up translations.       |
| `sparkth/core/config.py`        | The list of supported languages.                                               |
| `sparkth/locale/`               | The backend catalogs of core, one folder per language.                         |
| `frontend/core/<feature>/i18n/` | The frontend catalogs of one core feature.                                     |
| `frontend/core/i18n/`           | The text used across the whole web app, and the code that loads every catalog. |
| `frontend/lib/i18n/`            | The languages of the frontend, and the types that check the keys.              |

## Where to add code

| To add                          | Put it in                                                                                            |
|---------------------------------|------------------------------------------------------------------------------------------------------|
| Backend text                    | The code that shows it, with its translations in `sparkth/locale/<language>/LC_MESSAGES/messages.po` |
| Text of a plugin's backend      | The plugin, with its translations in `sparkth/plugins/<plugin>/locale/`                              |
| Frontend text                   | `frontend/core/<feature>/i18n/`, in the file of every language                                       |
| Text of a plugin's frontend     | `frontend/plugins/<plugin>/src/i18n/`, in the file of every language                                 |
| A test for the translation code | `tests/core/i18n/` or `frontend/tests/core/i18n/`                                                    |

## Read next

- [Managing users in Sparkth](user-management.md#preferred-language): how a user's language is set.
- [Configuration](../reference/configuration.md#default_language): the default language of the server.
- [Python API reference](../reference/lib.md): the backend functions in detail.

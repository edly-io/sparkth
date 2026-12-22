# Sparkth Frontend

Sparkth's frontend is built using Typescript and Next.js.

## 1. Codebase Structure
Similar to Sparkth's backend, Sparkth's frontend also follows a plugin based codebase structure, which means it has a 
core and plugins. The following table explains the directories for frontend:

| Directory             | What it contains                                            |
|-----------------------|-------------------------------------------------------------|
| `frontend/app`        | The Next.js app directory.                                  |
| `frontend/core`       | The frontend core of Sparkth.                               |
| `frontend/lib`        | The shared public library for the frontend core of Sparkth. |
| `frontend/plugins`    | Frotend plugins of Sparkth.                                 |
| `frontend/tests`      | Tests for Sparkths frontend.                                |
| `frontend/e2e-tests`  | End-to-end tests for Sparkth's frontend.                    |
| `frontend/scripts`    | Scripts that `package.json` runs, e.g the i18n check.       |

## 2. The `components/` directory
Every core module or plugin that defines UI componenets, defines them in a `componenets/` directory. The directroy has 
two and only two sub-directories.
1. `components/ui/` - For defining re-usable UI components.
2. `components/layout` - For defining the layout of a page.

## 3. Tests

### i. Tools

| Tool       | What it runs     | Collects tests by                               | Run with                    |
|------------|------------------|-------------------------------------------------|-----------------------------|
| Vitest     | Unit tests       | `include` in `frontend/vitest.config.ts`        | `make test.frontend.vitest` |
| Playwright | End-to-end tests | `testMatch` in `frontend/playwright.config.ts`  | `make test.e2e`             |

**NOTE:** A unit test placed outside the Vitest `include` is silently never run.

### ii. Layout
Core and `app/` tests live in two central directories, `frontend/tests/` and `frontend/e2e-tests/`.
A plugin's tests MUST live inside the plugin, so the plugin is self-contained.

#### a. Core Tests
Unit tests live in [`frontend/tests/`](tests/), a single central mirror of the source file's path:

| Source file                                                | Test file                                                                           |
|------------------------------------------------------------|-------------------------------------------------------------------------------------|
| `core/components/ui/Input.tsx`                             | `frontend/tests/core/components/ui/Input.test.tsx`                                  |
| `lib/slots.ts`                                             | `frontend/tests/lib/slots.test.ts`                                                  |
| `third_party_plugins/openedx/xblock/sparkth_pxc/resize.js` | `frontend/tests/third_party_plugins/openedx/xblock/sparkth_pxc/resize.test.ts`      |

The last row is a browser script that lives outside `frontend/` and is not served from a backend plugin's `static/`
folder. It mirrors its repo path under `frontend/tests/`, and its test imports the script as `@/../<repo path>`.

##### Important instructions:
- ALWAYS import the code under test via the `@/` alias.
- NEVER use a relative path for importing.
- Any helper under `frontend/tests/` is imported through alias, NEVER with `../`, e.g `@/tests/intl` instead of 
`../../intl`.

#### b. Plugin Tests
Tests for a plugin live inside the plugin's directory `frontend/plugins/<plugin>` under `tests/`. The test file paths 
mirror the paths of plugin's files e.g the test file for `plugins/compose/src/hooks/useChatStream.ts` should be at 
`plugins/compose/tests/hooks/useChatStream.test.tsx`.

Both Vitest and Playwright collect tests from this directory.

##### Important instructions:
- A plugin test takes its helpers from `@/lib/testing/` such as `renderWithIntl`, `IntlTestProvider`, `mockFetch`,
`sentRequest`.
- A plugin test NEVER takes its helpers from `frontend/tests/` or `@/core`.

**NOTE:** A browser script that the plugin's backend half serves from `sparkth/plugins/<plugin>/static/` is tested in
`frontend/plugins/<plugin>/tests/static/`, e.g The test for `sparkth/plugins/pxc/static/sparkth-pxc.js` is at 
`frontend/plugins/pxc/tests/static/sparkth-pxc.test.ts`. Such a test imports the script as `@/../<repo path>`.

#### c. `Next.js` App tests
Unit tests for the `app/` directory live in `frontend/tests/app/`, mirroring the source file's path. A route group
such as `(tabs)` and a dynamic segment such as `[pluginName]` keep their names in the test path:

| Source file                                            | Test file                                                             |
|--------------------------------------------------------|-----------------------------------------------------------------------|
| `app/login/LoginForm.tsx`                              | `frontend/tests/app/login/LoginForm.test.tsx`                         |
| `app/dashboard/[pluginName]/page.tsx`                  | `frontend/tests/app/dashboard/[pluginName]/page.test.tsx`             |
| `app/dashboard/permissions/(tabs)/roles/RolesPage.tsx` | `frontend/tests/app/dashboard/permissions/(tabs)/roles/RolesPage.test.tsx` |

The import rules of the core tests apply here as well.

#### d. End-to-End Tests
Core Playwright specs live in [`frontend/e2e-tests/`](e2e-tests/), outside the Vitest `include`.
A plugin's Playwright specs live in `frontend/plugins/<plugin>/tests/e2e/`.

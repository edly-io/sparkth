---
name: sparkth-writing-typescript-docstrings
description: Use when writing doc comments in TypeScript code. This is a complete guide for writing `/** */` doc comments for functions, React components, hooks, types, interfaces, constants and modules in TypeScript.
---

# Doc Comments
A doc comment only says what the function, component, hook, type or constant does. It holds no information about
its callers, who calls it, which page uses it, or what a caller does with the result.

## i. Rules for Every Doc Comment
- ALWAYS use `/** … */` blocks to add doc-strings to exported functions, components, hooks, types, interfaces and 
constants.
- NEVER use `//` comments to add doc-strings.
- A comment says three things, in this order, and nothing else:
  1. **What it is for** - ALWAYS in the first line.
  2. **What comes out** - What a function or hook gives back, or what a component shows, and what happens when there is 
     nothing to give or show. Add it when the first line does not already say it.
  3. **What it does** - It fetches, saves, navigates, writes to storage or throws. Add it only when it does one of these.
- Never write a type in a comment. TypeScript already carries, only add 1-line descriptions.
- Use the word the UI uses. If the button says Revoke, the comment says revoke, nothing else.
- Keep every line under 120 characters.
- NEVER add references to anything in doc-string. References such as ticket numbers, previous implementations etc.
- Any specific explanation goes in a `//` comment with the line of code, not in the doc-string.
- Describe what the code does now. NEVER write its history, its versioning policy or why an earlier design changed.

## ii. Tags

| Tag           | Add it when                                           | Form                                                         |
|---------------|-------------------------------------------------------|--------------------------------------------------------------|
| `@param`      | ALWAYS                                                | `@param name 1-line description of the param.`               |
| `@throws`     | The code throws an error the caller should handle     | `@throws Error when <the condition>.`                        |
| `@example`    | A call is hard to get right from the signature alone  | a fenced code block with one short call                      |
| `@returns`    | ALWAYS, unless the function returns `void`            | `@returns 1-line description of what the function returns.`  |
| `@typeParam`  | A generic parameter's role is not clear from its name | `@typeParam T What the type stands for.`                     |
| `@deprecated` | It must not be used in new code                       | `@deprecated Use the replacement described here.`   |

- Write tags after the description, in the order of the table, with one blank `*` line before the first tag.
- Never put a type in braces after a tag. Write `@param name What it means.`, not `@param {string} name`.
- A `@param` entry says what the value means: `@param userId The user to answer for.`, not `@param userId The user id.`
- When you add `@param`, list every parameter, in signature order.
- For a destructured options object, document each property on its own type instead of in `@param` entries.
- A function that calls the API never names an HTTP status code such as 404 or 409. Say in words what the server
  refuses, because the status for each case is set on the server and can change.

## iii. Structure of a Doc Comment
Following are the structures for writing doc comments for each kind of export.

### a. Function Doc Comment
- The first line says WHAT THE FUNCTION DOES, up to a maximum of 120 characters.
  - A function that acts starts with a verb, e.g `Adds an address or a domain to the registration whitelist.`
  - A function that only answers with a value may name that value, e.g `Whether the plugin is usable…`,
    `Every entry on the registration whitelist.`
- After the first line, an optional 2-3 line paragraph says what comes out when it is not obvious, and what the
  function does that the types do not show.
- Each scenario goes on its own line, starting with a hyphen (`-`), up to a maximum of 120 characters.
- Tags come last, and only those the table above calls for.

Following is a skeleton of how a function doc comment should look:
```ts
/**
 * Clear and easy to understand line about WHAT THE FUNCTION DOES.
 *
 * [Optional] What comes out, and what the function does that the types do not show.
 * - Scenario A: what happens when situation A happens (max 120 chars).
 * - Scenario B: what happens when situation B happens (max 120 chars).
 *
 * @param firstParam What `firstParam` means (max 120 chars).
 * @returns What comes back, also when nothing is found (max 120 chars).
 * [Optional] @throws Error when the condition happens (max 120 chars).
 */
```

### b. React Component Doc Comment
- The first line says WHAT THE COMPONENT SHOWS, as a noun phrase, up to a maximum of 120 characters, e.g 
  `One link in the sidebar…`.
- After the first line, an optional paragraph says what it shows when there is nothing to show, and what it does
  that the types do not show: it fetches, saves or navigates.
- Leave out the markup it renders, its props and its internal states. Each prop is documented on the props type.

Following is a skeleton of how a component doc comment should look:
```tsx
/**
 * Clear and easy to understand line about WHAT THE COMPONENT SHOWS.
 *
 * [Optional] What it shows when there is nothing to show, and what it fetches, saves or navigates to.
 * - Scenario A: what it shows when situation A happens (max 120 chars).
 * - Scenario B: what it shows when situation B happens (max 120 chars).
 */
```

### c. Hook Doc Comment
- The first line says WHAT THE HOOK GIVES BACK, up to a maximum of 120 characters.
- After the first line, an optional paragraph says what it gives back while loading or when there is nothing to
  give, and what it does that the types do not show: it fetches, subscribes or writes to storage.
- Add `@throws` when the hook throws, for example when it is used outside the provider it needs.

Following is a skeleton of how a hook doc comment should look:
```ts
/**
 * Clear and easy to understand line about WHAT THE HOOK GIVES BACK.
 *
 * [Optional] What it gives back while loading or when there is nothing, and what it fetches or stores.
 *
 * [Optional] @throws Error when the condition happens (max 120 chars).
 */
```

### d. Type and Interface Doc Comment
- The first line says WHAT ONE VALUE OF THE TYPE IS, as a noun phrase, up to a maximum of 120 characters, e.g 
  `A username and its password.`
- Each property of an interface or object type gets its own one-line `/** … */` above it.
- A union of string literals says what each member means only when the names do not say it.

Following is a skeleton of how a type doc comment should look:
```ts
/** Clear and easy to understand line about WHAT ONE VALUE OF THE TYPE IS. */
export interface Foo {
  /** What `firstProperty` means (max 120 chars). */
  firstProperty: string;
  /** What `secondProperty` means, and what it means when it is absent (max 120 chars). */
  secondProperty?: number;
}
```

### e. Constant Doc Comment
- One line that says what the value is, up to a maximum of 120 characters. For a list, mention its order when the
  order matters.
Example:
```ts
/** Clear and easy to understand line about WHAT THE VALUE IS. */
export const FOO_LIMIT = 50;
```

### f. Module Doc Comment
- Most files need none: the comments on their exports say enough.
- A file whose exports only make sense together, such as a library entry point, opens with a `/** … */` block
  that says what the file holds, followed by `@packageDocumentation`.

```ts
/**
 * Clear and easy to understand line about WHAT THE FILE HOLDS.
 *
 * @packageDocumentation
 */
```

## iv. Keeping Doc Comments and Comments Up to Date
- ALWAYS update a doc comment in the same commit as the code change. A doc comment MUST reflect the current
  behaviour.
- Remove or update a `//` comment that describes logic that has changed. NEVER leave a comment that contradicts
  the code.
- This applies to new work and to incidental changes. If you touch a file and notice a stale doc comment or `//`
  comment nearby, fix it in the same commit.

## Examples
### a. Examples of Good Doc Comments
1. Functions whose first line says what comes back, including the empty case:
```ts
/**
 * Whether the plugin is usable: on for the user and on system-wide.
 *
 * @param plugin The plugin's state for the current user.
 * @returns True when the plugin is on for the user and on system-wide.
 */
export function isPluginUsable(plugin: PluginState): boolean {

/**
 * The error for an invalid AI key name, or an empty string when the name is valid.
 *
 * @param name The name the user typed for the AI key.
 * @returns The error message to show, or an empty string when the name is valid.
 */
export function validateLLMConfigName(name: string): string {

/**
 * Every item in `slot` with the plugin that set it, ordered by plugin name.
 *
 * @param slot The slot to read the items from.
 * @returns A pair of the plugin name and the item for every item, ordered by plugin name.
 */
export function slotItems<T>(slot: Slot<T>): [plugin: string, item: T][] {
```
2. A function that acts, with a scenario paragraph and `@throws`:
```ts
/**
 * Register a plugin definition.
 *
 * A second registration under a taken name is skipped with a warning, so a plugin module
 * that runs again on hot reload changes nothing.
 *
 * @param plugin The plugin to add to the registry.
 * @throws Error when the definition lacks a name or `loadComponent`, or its name is not kebab-case
 */
export function registerPlugin(plugin: PluginDefinition): void {
```
3. A function that calls the API:
```ts
/**
 * Adds an address or a domain (`@example.com`) to the registration whitelist.
 *
 * @param token The access token of the user making the change.
 * @param value The email address, or the domain starting with `@`, to allow.
 * @returns The entry as the server stored it.
 */
export async function addWhitelistEntry(token: string, value: string): Promise<WhitelistEntry> {
```
4. Types:
```ts
/** A username and its password. */
export type LoginRequest = Schema<"UserLogin">;

/** An entry on the registration email whitelist: one address or one domain. */
export type WhitelistEntry = Schema<"WhitelistedEmailResponse">;
```
5. A constant whose order matters:
```ts
/** The permission-gated sidebar links, in the order the sidebar shows them. */
export const GATED_SIDEBAR_LINKS: GatedSidebarLink[] = [
```
6. A component:
```tsx
/** One link in the sidebar: an icon and a label, or only the icon while the sidebar is collapsed. */
export function SidebarLink({
```

### b. Examples of Bad Doc Comments
1. An opener that says nothing, and a `@throws` that names a component:
```ts
/**
 * Hook to access the plugin context
 * @throws Error if used outside PluginProvider
 */
export function usePluginContext(): PluginContextValue {
```
Better:
```ts
/**
 * The plugins the app knows about, with the actions that turn them on or off and change their settings.
 *
 * @throws Error when the hook is used outside the plugin provider.
 */
```
2. A `//` comment on an export, which editors and the docs build do not read:
```ts
// Gets the foos for a bar
export function getFoos(barId: number): Foo[] {
```
3. Tags that only repeat the signature, with types in braces:
```ts
/**
 * Gets foos.
 * @param {number} barId - the bar id
 * @param {string} query - the query
 * @returns {Promise<Foo[]>} a promise of foos
 */
export async function getFoos(barId: number, query: string): Promise<Foo[]> {
```
4. A comment that describes its callers, and an HTTP status code:
```ts
/** Deletes a foo. Used by the bar page's delete button. Fails with 409 for a built-in foo. */
export async function deleteFoo(token: string, fooId: number): Promise<void> {
```
5. A component comment that walks through the markup and props:
```tsx
/**
 * Renders a div with a header, a list of FooRow components and a button. Takes `foos`, `onSave` and
 * `isLoading` props, and shows a spinner when `isLoading` is true.
 */
export function FooList({ foos, onSave, isLoading }: FooListProps) {
```

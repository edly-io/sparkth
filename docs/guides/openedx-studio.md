# Open edX Studio sessions

Sparkth can run Compose inside Open edX Studio. Studio signs in the author for Sparkth: it mints a
short-lived JWT for the signed-in author, and Sparkth trades that JWT for a Sparkth token. No
Open edX password is stored, and nothing is published by Compose.

This guide covers the Sparkth side: registering a site, switching sessions on, what the
session route checks, what a Compose turn sent in a session may do, and how its changes are
undone. The Studio side lives in
two other repositories: the `sparkth-studio` CMS plugin, which mints the JWT and answers the
access check, and the `frontend-plugin-sparkth-compose` Studio frontend plugin.

## How a session opens

1. Studio's frontend asks its own CMS for an author JWT, then sends it to
   `POST /api/v1/openedx/studio/session` with the site id and the course key.
2. Sparkth loads the registered site and verifies the JWT: `RS512`, signed by one of the site's
   public keys, with the site's issuer and audience, and not expired.
3. Sparkth asks the site's Studio, with the author's own JWT, whether the author may edit the
   course (`GET /api/sparkth/v1/courses/{course_key}/access`). A valid signature alone proves
   only "some user of this site", because every learner holds a JWT signed with the same key.
4. Sparkth finds the Sparkth account linked to the author's Open edX account, or creates one.
   An author is never attached to an account that already exists.
5. Sparkth caches the author JWT and the access answer in Redis, and replies with a Sparkth
   token that expires no later than a minute before the author JWT does.

Studio calls the route at the start of every Compose turn. Only a call that finds no live
session for the author is recorded as a login. A call that refreshes a live session is not.

## What the route refuses

| Situation | Status |
| --- | --- |
| Studio sessions are switched off | 404 |
| The site is not registered, or is disabled | 404 |
| The JWT is not one the site signed, or expires within a minute | 401 |
| The site has not verified the author's email | 403 |
| A new author's email already belongs to a Sparkth account | 409 |
| The author may not edit the course, or Studio does not know the course | 403 |
| Compose is switched off for the course | 409 |
| A new author's email is longer than a Sparkth account can hold (50 characters) | 422 |
| Studio cannot be reached, or its answer cannot be used | 502 |
| The cache cannot keep the session | 503 |

A registered site is trusted to say who its authors are, including their email. Register only
sites you operate: a site's administrator can sign in as any account the site creates, and can
create an account for any email address no Sparkth account uses yet. Two refusals limit that
trust. An author with an unverified email is refused, and a new author whose email already
belongs to a Sparkth account is refused instead of being attached to it, so a site can never
take over an existing account.

## Send a turn from Studio

A session's Sparkth token carries the claim `oe_site`, the id of its site. Every request made
with that token is a Studio session. Compose turns are sent to the usual routes,
`POST /api/v1/compose/conversations` and `POST /api/v1/compose/conversations/{id}/turns`, with
two differences.

**The turn says where the author is.** Add a `context` to the request body:

```json
{
  "messages": [{ "role": "user", "content": "Add a short summary" }],
  "stream": true,
  "context": {
    "site_id": "edly-acme",
    "course_key": "course-v1:Acme+BIO101+2027",
    "surface": "unit",
    "block_key": "block-v1:Acme+BIO101+2027+type@vertical+block@abc",
    "selected_block_keys": []
  }
}
```

| Field | Meaning |
| --- | --- |
| `site_id` | The session's own site. |
| `course_key` | The course the author is working in, as `course-v1:Org+Num+Run`. |
| `surface` | The Studio page the turn is sent from: `outline`, `unit` or `settings`. |
| `block_key` | Optional. The block that page shows, such as the open unit. It must be a block of the course. |
| `selected_block_keys` | Optional, at most 100. The blocks the author selected, each a block of the course. |

The course named by the context is the only course the turn can read or write. A turn sent
without a context has no course, so every tool that works in a course refuses.

Before the turn runs, Sparkth checks the session again: the cached author JWT must still be
there, and the author must still be allowed to use Compose in the course. The access answer is
cached for five minutes. When it has expired, Sparkth asks Studio again with the author's JWT,
at the start of the turn and before any tool call.

**The turn can run on the site's AI key.** `llm_config_id` may be left out. The turn then runs
on the AI key registered for the site (see [Give the site an AI key](#give-the-site-an-ai-key)).
A turn that names an `llm_config_id` runs on that key of the author's own, as anywhere else.
The site's operator chooses the model of the site's key, so a turn that runs on it may not send
`model_override`.
Outside a Studio session `llm_config_id` is still required.

### What a turn is refused for

| Situation | Status |
| --- | --- |
| A `context` that does not fit the shapes above | 422 |
| A `context` sent outside a Studio session | 403 |
| A `context` for another site than the session's | 403 |
| The conversation belongs to another site, or is about another course | 403 |
| The author may no longer edit the course, or Studio does not know the course | 403 |
| The turn attaches documents or files in a course that switched documents off | 403 |
| The turn attaches documents or files and carries no `context` | 403 |
| No `llm_config_id`, and the turn names a `model_override` | 403 |
| The cached author JWT is gone, so the session has expired | 401 |
| The site is no longer registered or enabled, or Studio sessions were switched off | 404 |
| Compose is switched off for the course | 409 |
| Studio cannot be reached, or its answer cannot be used | 502 |
| No `llm_config_id`, and the site has no AI key that works | 503 |
| `approved_plan_id` names a plan that is not waiting in the conversation | 410 |

On a 401, open a session again and resend the turn.

### What the tools do in a session

In a Studio session the Open edX tools act as the author: they call the site's LMS and Studio
with the cached author JWT. They never read stored Open edX settings and never fall back to
them. When Open edX rejects the JWT, the session is over and the tool reports it.

A turn writes drafts only, and what it may write depends on the page it was sent from:

- With `surface` `unit` and a `block_key` that is a unit, the turn can create components in
  that unit, change the unit's title and the order of its components, and change the components
  inside it. Nothing anywhere else.
- With `surface` `outline`, the turn can create sections, subsections, units and components
  anywhere in the course, each under the kind of parent the outline gives it: a section in the
  course, a subsection in a section, a unit in a subsection, a component in a unit.
  A `block_key` on this page is the block the author pointed at, such as
  with "Compose here" on a subsection: the model is told to work there, and the hard limit stays
  the course.
  Open edX publishes a section or a subsection the moment it is created, as it does when an
  author adds one in Studio. The units and components inside it stay drafts.
  The turn can also change any unit or component of the course. It changes only the sections and
  subsections it created in the same reply: Open edX would publish a change to one that already
  existed at once. The one exception is order: `openedx_reorder_outline_children` puts the
  sections of the course, the subsections of a section or the units of a subsection in a new
  order, and Open edX makes that order live for learners at once, as when the author drags a block
  in Studio's outline. The model is told to do it only when the author asks for a new order or a
  place, such as "at the start".
- With `surface` `settings`, the turn can write nothing.
- On every page a turn sets only these fields on a block that existed before it:

    | Block type | Fields |
    | --- | --- |
    | `html` | `data`, `display_name` |
    | `problem` | `data`, `display_name`, `max_attempts`, `showanswer`, `rerandomize`, `show_reset_button` |
    | `vertical` (a unit) | `display_name`, and its order with `openedx_reorder_unit_components` |
    | `chapter`, `sequential` | their order only, with `openedx_reorder_outline_children` on the outline page; one the reply created also takes `display_name` |
    | `course` | its order only, with `openedx_reorder_outline_children` on the outline page |
    | any other component | `display_name` |

  A problem's `weight` is left out: Studio answers a weight that was never set with a score it
  computes, so the weight it had could not be put back by an undo.
  A block the turn created takes any other setting, such as a problem's `weight` or a video's
  settings, until the reply ends.
  Release, visibility, access and grading settings are refused on every block, new ones too:
  `start`, `due`, `graded`, `format`, `graceperiod`, `visible_to_staff_only`, `group_access`,
  `days_early_for_beta`, `hide_after_due`, `show_correctness`, `hide_from_toc`, `self_paced`,
  `relative_weeks_due`, `in_entrance_exam`, `is_entrance_exam`, `is_time_limited`,
  `default_time_limit_minutes`, `is_proctored_enabled`, `is_practice_exam`, `is_onboarding_exam`,
  `exam_review_rules`, `course_staff_only` and `xml_attributes`. So are `data` and `children` sent
  as settings. A turn never deletes a block.
- A problem's OLX may set only `display_name`, `max_attempts`, `showanswer`, `rerandomize` and
  `show_reset_button` on its root `<problem>` element, since Open edX turns each root attribute
  into a setting on export and import. Any other attribute is refused, when the problem is created
  or changed, and so is OLX whose `<problem>` element cannot be read.
- A problem whose OLX changes loses its markdown, as when the author saves it from Studio's
  advanced editor, so Studio's editor shows the new OLX. Asset links of the course, versioned
  (`/assets/courseware/v1/<digest>/asset-v1:...`) or not, with or without a host, are written back
  as `/static/` links, as Studio's editors write them.
- `openedx_reorder_unit_components` (`course_id`, `unit_locator`, `children`) puts a unit's
  components in a new order. `openedx_reorder_outline_children` (`course_id`, `parent_locator`,
  `children`) does the same for the course block, a section or a subsection. The order must name
  each block the parent holds, once, and nothing else, so no block is added, dropped or moved to
  another parent. Each tool refuses the other's kind of parent and names the right one. A unit
  page reorders only the open unit; the outline order is changed from the outline page.
- In every Studio turn, a tool call that fails reaches the model with a note: the step is not
  done, it must not say it is, and here are the blocks the reply created so far, to use rather
  than create again. The author's stream shows the tool's own output without the note. The
  prompt says the same: say plainly what was not done and what is in place.
- On no page can it create a course page or a second course block (`about`, `static_tab`,
  `course_info`, `course`): Open edX would publish those at once.
- It can read any block of the course, drafts included. The course tree comes from Studio's own
  outline, down to units. Reading a section or a subsection lists the blocks inside it. Reading a
  unit also returns each component's content, up to 2,000 characters each and 12,000 for the
  unit, so one read is enough to work from it. The LMS is not asked, since it serves only what is
  published.
- It never publishes, never creates a course, and never lists other courses.
- The settings check returns the author's own Open edX account, since a session has no stored settings.
- A course whose Compose settings switch activities off gets no activity blocks.

Each refusal reaches the model as a tool error that says why, so the reply can tell the author.

### The change set

A turn sent with a `context` reports every block it changed in the course's draft. Each entry
has `action` (`created`, `updated` or `deleted`), `locator`, `block_type`, `display_name`,
`parent_locator`, `course_key`, `undone` and `changed_fields`. A component and the content written
into it are one `created` entry. Blocks are listed in the order they were created, so a section
comes before the subsections created inside it. `undone` is `false` until the change is undone (see
[Undo what a reply did](#undo-what-a-reply-did)).

A block that existed before the turn and that the turn changed is one `updated` entry, however
often it changed. `changed_fields` lists the fields that changed, such as `["data", "display_name"]`,
or `["children"]` for a reordered course, section, subsection or unit, and is `null` on a `created`
entry. A block the turn
created and then changed stays one `created` entry. Before the first change, the block is read from
Studio and kept with the reply, never sent: an undo puts it back from there.

- A streamed turn sends `{"status": "change_set", "changes": [...], "done": false}` as its last
  status event, just before the final event. The list is empty when the turn changed nothing.
- A turn that is not streamed returns the same list as `change_set` in its response.
- The list is stored with the reply and returned as `change_set` on each message of
  `GET /api/v1/compose/conversations/{id}`, so a reloaded conversation still shows it.
- A turn that was stopped, or that failed after it had written something, still stores the
  list, with the error message when it failed, and still sends it while the stream is open.
- The stream's error event names what to undo from:
  `{"error": "...", "done": true, "conversation_id": "<uuid>", "message_id": 123}`. `message_id` is
  the stored error message, which carries the change set of a turn sent with a `context`.

A turn sent without a `context` sends no `change_set` event and stores none.

### Undo what a reply did

`POST /api/v1/openedx/studio/changes/undo` removes blocks a reply created, and puts back blocks it
changed, as the author:

```json
{
  "conversation_id": "01a27930-6428-7b63-8c73-5391737e3352",
  "message_id": 123,
  "locators": ["block-v1:Acme+BIO101+2027+type@html+block@abc"]
}
```

`locators` takes 1 to 200 usage keys. The reply says what became of each one, in the order they
were sent, and returns the reply's whole change set as it is now stored:

```json
{
  "results": [
    { "locator": "block-v1:Acme+BIO101+2027+type@html+block@abc", "status": "undone", "detail": null }
  ],
  "change_set": [
    {
      "action": "created",
      "locator": "block-v1:Acme+BIO101+2027+type@html+block@abc",
      "block_type": "html",
      "display_name": "Summary",
      "parent_locator": "block-v1:Acme+BIO101+2027+type@vertical+block@unit1",
      "course_key": "course-v1:Acme+BIO101+2027",
      "undone": true,
      "changed_fields": null
    }
  ]
}
```

| `status` | Meaning |
| --- | --- |
| `undone` | Studio deleted the block, or put back what the reply changed in it. |
| `already_undone` | The reply changed the block and it was put back before. Nothing is touched. |
| `already_gone` | A block the reply created was undone before, went with a block it was inside, or is gone from Studio. A block the reply changed is gone from Studio, so nothing was put back and its entry stays `undone: false`. |
| `not_in_change_set` | The reply does not list the block as created or changed. Nothing is touched. |
| `failed` | The block now holds content the reply did not create, it changed after the reply, or Studio could not delete or restore it. `detail` is a sentence for the author. |

- Only a block the named reply lists as `created`, in the course its conversation is about, is
  ever deleted. A block from another reply, another conversation or another author never is.
- Blocks are deleted children first, whatever order they are sent in.
- Deleting a block deletes everything inside it in Studio, so Sparkth first reads what the block
  holds now, at every depth. A block that holds only what the reply created is deleted, and what
  the reply created inside it is marked `undone` with it. A block that holds anything else, such
  as a component the author or a later reply added, is kept and answered as `failed`. What the
  reply created inside it can still be undone one by one.
- A block the reply changed gets back each field the reply changed: content, title, settings,
  or an order. Sparkth first reads the block and compares it with what the reply left. A block
  changed since, by the author or a later reply, is left as it is and answered as `failed`.
- An order goes back for the blocks the parent still holds, for a unit and for the course, a
  section or a subsection alike. A block the reply added and undid first does not stop it. One it
  added before reordering goes back to its place in the earlier order, and one it added after
  reordering stays, at the end. A block the author moved since counts as a change after the reply.
  Putting back the order of the course, a section or a subsection is live for learners at once,
  like the reorder was. Created blocks are undone before changed ones in the
  same request.
- One block failing does not stop the others. The request still answers 200.

### Review what a reply changed

`GET /api/v1/openedx/studio/changes/diff?conversation_id=<uuid>&message_id=123&locator=<usage key>`
returns a block the reply changed as it was before the reply and as Studio holds it now:

```json
{
  "locator": "block-v1:Acme+BIO101+2027+type@problem+block@quiz",
  "block_type": "problem",
  "changed_fields": ["data", "max_attempts"],
  "before": { "display_name": "Quiz", "data": "<problem>…</problem>", "settings": { "max_attempts": 2 }, "children": null },
  "after": { "display_name": "Quiz", "data": "<problem>…</problem>", "settings": { "max_attempts": 5 }, "children": null }
}
```

- `display_name` is always there. `data` is there only when the reply changed it, `settings` holds
  only the settings it changed, and `children` (`[{locator, type, display_name}]`) only when it
  reordered the block's children.
- `after` is `null` when the block is gone.
- A block the reply created, or did not touch, answers 404. So does someone else's reply or a reply
  held at another site. The route is gated like the undo route, and a request that is not a Studio
  session answers 403.

The route needs a Studio session, and is refused like a turn is:

| Situation | Status |
| --- | --- |
| The request does not come from a Studio session | 403 |
| The caller may not use the Open edX plugin | 403 |
| The author may no longer edit the course | 403 |
| The cached author JWT is gone, so the session has expired | 401 |
| No such reply with a change set, someone else's, or held at another site | 404 |
| The site is no longer enabled, or Studio sessions are switched off | 404 |
| Compose is switched off for the course | 409 |
| Studio cannot confirm the author's access | 502 |

### Ask for the plan first

A turn can stop at its plan, so the author approves it before anything is written. This works
for any Compose turn, in Studio or not.

1. Send the turn with `"mode": "plan_only"`. The planner shows its plan and the turn ends. No
   agent runs and no tool is called. The plan has 1 to 10 steps.
2. Read the plan. A streamed turn sends `{"status": "plan", "plan": {...}, "plan_id": "<uuid>"}`
   and its final event carries `message.plan` and `message.plan_id`. A turn that is not streamed
   returns `plan` and `plan_id`. `plan.tasks` lists the steps, and the reply's text is the same
   steps as a numbered list.
3. Send the approval as the next turn of the same conversation, with `"mode": "run"` and
   `"approved_plan_id": "<uuid>"`. The first step runs at once, and the planner can only carry on
   with the following steps of that plan, in order.

A turn that needs no plan, such as a greeting or a question, answers as usual and carries no
`plan_id`. A plan can be approved once, and only while it is the conversation's latest reply.
Otherwise the approval answers 410, and the author asks for a new plan. To change a plan, send
another `plan_only` turn.

### Attach a file

Studio authors attach a file the way the Sparkth app does, with their session's token:

1. `POST /api/v1/parser/upload` as `multipart/form-data` with one field, `file`. It takes
   `text/plain` and `application/pdf` up to 100 KB, and answers
   `{"filename": "notes.txt", "length": 15, "text": "..."}`. Nothing is stored.
2. Send the text with the turn, as `"files": [{"name": "notes.txt", "text": "...", "size": 15}]`.
   `size` is the file's size in bytes. Compose keeps a conversation's files for 24 hours after
   its last turn, up to 100 KB in all.
3. `GET /api/v1/compose/conversations/{id}/uploaded-files` lists them, and
   `DELETE /api/v1/compose/conversations/{id}/uploaded-files/{file_name}` removes one.

| Upload refused | Status |
| --- | --- |
| Another content type than `text/plain` or `application/pdf` | 400 |
| No text could be read from the file | 400 |
| The file is larger than 100 KB | 413 |

A turn whose files take the conversation over 100 KB answers 413, and a course that switched
documents off refuses any turn with `files` or `document_ids` (403).

`document_ids` name documents already in the author's Sparkth library. Sparkth has no route that
uploads a document into that library: documents arrive there through the Google Drive plugin.

### List a course's conversations

A conversation remembers the site and the course its turns were sent from.
`GET /api/v1/compose/conversations?course_key=course-v1:Acme+BIO101+2027` returns only the
conversations about that course. In a Studio session the filter also keeps to the session's own
site, because a course key is unique only within its site.

The stored site also tells you who a conversation's AI use is billed to: every conversation of
a Studio session carries `studio_site_id`, with or without a course.

## Give the site an AI key

Authors never add an AI key for Studio use: the site pays. The key is an ordinary AI key that
belongs to a service account.

1. Create a Sparkth account for the site (see the [user management guide](user-management.md)):

    ```bash
    make create-user -- --username acme-service --email acme-service@example.com --name "Acme service"
    ```

2. Sign in as that account, add the AI key under **AI Keys** and pick its model.
3. Still signed in as that account, read the two ids: `GET /api/v1/user/me` returns the account's
   `id`, and `GET /api/v1/llm/configs` lists the key with its `id`.
4. Add both ids to the site's JSON file as `service_user_id` and `llm_config_id`, and register
   the site again (see [Register a site](#register-a-site)).

The key must belong to the service account, be active and have a model. Otherwise a turn that
names no `llm_config_id` is refused, with a message that tells the author to ask the site's
administrator.

## Register a site

Describe the site in a JSON file:

```json
{
  "id": "edly-acme",
  "name": "Acme Academy",
  "lms_url": "https://lms.acme.example",
  "studio_url": "https://studio.acme.example",
  "jwt_issuer": "https://lms.acme.example/oauth2",
  "jwt_audience": "openedx",
  "jwks": { "keys": [{ "kty": "RSA", "kid": "…", "n": "…", "e": "AQAB" }] },
  "allowed_origins": ["https://apps.acme.example"],
  "enabled": true
}
```

| Field | Where it comes from |
| --- | --- |
| `id` | A lower-case slug. It must equal the site's `SPARKTH_COMPOSE["SITE_ID"]` in the CMS. |
| `jwt_issuer`, `jwt_audience` | The site's `JWT_AUTH["JWT_ISSUER"]` and `JWT_AUTH["JWT_AUDIENCE"]`. |
| `jwks` | The site's `JWT_AUTH["JWT_PUBLIC_SIGNING_JWK_SET"]`, as JSON. RSA public keys only: a private key is refused. |
| `allowed_origins` | The origins Studio's frontend is served from: scheme and host, no path. |
| `llm_config_id`, `service_user_id` | Optional. The AI key that pays for the site's Studio use, and the account that owns it. Without them, every turn must name a key of the author's own. |

Then register it:

```bash
make cli -- openedx register-site site.json
```

Running the command again with the same `id` replaces every detail of the site with the file's
contents, so the file is the whole truth about its site. Set `"enabled": false` to switch one
site off without deleting it.

The site's CMS must have `JWT_AUTH["JWT_PRIVATE_SIGNING_JWK"]` set, not only its LMS: the CMS
mints the author JWT.

## Switch sessions on

Set `OPENEDX_STUDIO_SESSIONS_ENABLED=true` (see the
[configuration reference](../reference/configuration.md#openedx_studio_sessions_enabled)) and
restart Sparkth.

## Cross-origin access

Studio's frontend is served from another origin than Sparkth, so its browser requests are
cross-origin. Sparkth answers them only for origins listed in an enabled site's
`allowed_origins`, with credentials off: the Sparkth token travels in the `Authorization`
header, never in a cookie. Allowed methods are `GET`, `POST`, `PATCH` and `DELETE`, and allowed
headers are `Authorization` and `Content-Type`.

The origin list is read from the database and reused for a minute. After registering or
changing a site, allow up to a minute for every worker to pick the change up.

Streamed replies carry `X-Accel-Buffering: no`, so an nginx ingress passes each event on as it
is written. Any other reverse proxy in front of Sparkth must be set not to buffer
`text/event-stream` responses.

## How another plugin takes part

Compose itself knows nothing about Open edX. The Open edX plugin tells Compose about the request
in progress through `STUDIO_SESSION_PROVIDERS` in `sparkth.plugins.compose.lib.studio`: whether
the request is a Studio session, and what that session lets a turn do. The same module holds the
turn context, the Studio turn in progress that tools append their changes to, and the shapes of
a change. See the [plugin reference](../reference/plugins.md#compose-in-open-edx-studio).

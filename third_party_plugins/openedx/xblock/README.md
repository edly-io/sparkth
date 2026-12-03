# sparkth-pxc-xblock

An Open edX XBlock that renders a PXC activity hosted by Sparkth inside a course unit.

The block itself stores no activity data — only the activity type's name and the activity instance id
that Sparkth minted when the course content was published. When a learner opens the unit, the
block mints a short-lived, signed launch token carrying the learner's Open edX user id, the
course id and the activity instance id, and renders a sandboxed iframe pointed at Sparkth's embed route
with that token. Sparkth verifies the token's signature, resolves the learner's identity from
its claims, and serves the activity; all activity state (answers, scores, progress) is stored
and stays in Sparkth, and never reaches the Open edX gradebook.

The iframe sizes itself to the activity. The activity's page reports its content height to the
unit page, and a small script the block sends inline with its markup sets the iframe to that
height, so the whole activity shows and nothing scrolls inside the frame.

A block copied in Studio, with Duplicate or with Copy then Paste, gets a new activity instance id, so the
copy keeps its own activity data instead of sharing the original's. The copy starts from the
activity's defaults, not from the original's configuration, and the editing view's notice tells
the author so.

This package is a separate Python distribution, installed into the Open edX instance rather than
into Sparkth. It is not a Django app — no models, no migrations, no `INSTALLED_APPS` entry — and
neither `XBlock` nor `web-fragments` requires Django; it is depended on only to read the settings
below through `django.conf.settings`, which is how anything inside Open edX is configured.

Sparkth's own application never installs it and never imports it: it is built and iterated here
for convenience while the integration is under development. Whether it eventually moves into the
`edly-io/pxc` repository as a remote-backend mode of the existing `pxc-xblock`, or stays a
standalone package, is not yet decided.

## Installing

Install this distribution into the Open edX instance (e.g. `pip install ./third_party_plugins/openedx/xblock`). That is
what registers the `pxc` entry point, and it is the only step Sparkth's publishing tool needs
— verify it resolved with:

```bash
./manage.py lms shell -c "from xblock.core import XBlock; print(XBlock.load_class('pxc'))"
```

Adding `pxc` to the course's **Advanced Module List** in Studio's Advanced Settings is
optional, and only affects course authors: it is what puts the block in Studio's *Advanced*
component picker. It does not gate blocks created through the Studio API, and it does not
gate rendering in the LMS. A block added from that picker has no activity, so both its views
show a notice saying so instead of launching: activities are placed in a course from Sparkth.

**A published block is required, though.** `openedx_add_plugin_content` creates the block in
Studio's draft branch. The LMS reads the published branch, so until the unit is published the
LMS raises `ItemNotFoundError` for the block and the learner sees nothing at all. Publish the
unit in Studio, or:

```bash
./manage.py cms shell -c "
from opaque_keys.edx.keys import UsageKey
from xmodule.modulestore.django import modulestore
modulestore().publish(UsageKey.from_string('<unit locator>'), <user id>)"
```

## Editing an activity in Studio

**Deploy Sparkth before this XBlock.** Sparkth treats an absent `prm` claim as `play`, so an
older XBlock talking to a newer Sparkth stays safe; the reverse — a newer XBlock talking to an
older Sparkth — renders the editing notice above a *learner* view with no Save button, telling
the author to click a button that is not there.

Click **Edit** on the component. Studio renders the activity in PXC's `edit` mode, where the
author can change the question, the answers and which answers are correct.

**Studio's Save and Cancel buttons do not apply to the activity's content.** The activity
persists a change through Sparkth the moment the author clicks the activity's *own* Save
button, which happens before Studio's buttons are reachable — so Cancel reverts nothing.

This is a consequence of where the content lives, not an oversight. Studio's buttons operate
on XBlock fields, and no XBlock field holds activity content: the course stores only a
reference, and the activity's data stays in Sparkth. Making Cancel behave would mean copying
activity content into XBlock fields, putting the same state in two places and reintroducing
exactly the drift this design avoids. The editing view therefore carries a notice saying so,
because an author has no other way to find out.

By default, Studio renders the editing view only to users who may author the course, and the
launch token it mints carries `edit` inside its signed payload; Sparkth verifies the signature
and takes the permission from the claim. That default holds only while Open edX's
`FEATURES['ENABLE_XBLOCK_VIEW_ENDPOINT']` stays off: with it on, the LMS's `xblock_view`
endpoint renders any `view_name` — including `studio_view` — for any authenticated user with
access to the block, so an enrolled learner can request one directly and receive an `edit`
token.

The launch token's lifetime also bounds how long an editing session can run: it defaults to
300 seconds (`SPARKTH_PXC_LAUNCH_TOKEN_TTL_SECONDS`), and Sparkth refuses a save submitted
after it lapses. The socket re-verifies the token on every action, so this bound applies to a
socket session exactly as it applies to the HTTP routes.

A refused save is not reported as an error at the moment it is refused. `sendAction` resolves as
soon as the action is in the page's in-memory queue, before any network round-trip, so the
activity's own "Configuration saved!" message can appear for an edit the server has not seen yet.
Nothing in the transport contradicts it: actions are not acknowledged one by one. The queue lives
only as long as the page, so an action still queued when the page reloads is lost.

What the author does get is a notice once the edit is known to be undeliverable. A lapsed token
closes the socket with code 4401 (4000 plus the HTTP status), and a missing activity with 4404.
`sparkth-pxc.js` then stops retrying and puts a message at the top of the embed that names the
cause and asks for a reload. Any other drop gets a generic "disconnected" message after a bounded
number of retries. The queued edit is still lost: the notice makes the loss visible, and the
earlier success message was about the queue, not the server.

## Django settings

The block reads three settings from the Open edX instance's Django settings:

| Setting | Purpose |
|---|---|
| `SPARKTH_PXC_BASE_URL` | The base URL of the Sparkth instance to embed activities from. |
| `SPARKTH_PXC_LAUNCH_SECRET` | The HMAC secret used to sign launch tokens. **Must be set to the exact same value as Sparkth's `PXC_LAUNCH_SECRET`** — the two sides sign and verify with the same shared secret, and a mismatch fails every learner's launch. |
| `SPARKTH_PXC_LAUNCH_TOKEN_TTL_SECONDS` | How many seconds a minted launch token stays valid. Kept short, since a token is minted fresh on every page render. For a generated activity, Sparkth cuts the page's token to its own `PXC_REVISION_RETENTION_SECONDS` (default 3600), so a longer value has no effect there. |

`SPARKTH_PXC_BASE_URL` is fetched by the **learner's browser**, not by Open edX itself — it
goes into the iframe's `src`. It therefore has to be a URL that reaches Sparkth from the
browser. Pointing it at a container-internal host such as `host.docker.internal` yields a
blank iframe and no server-side error at either end.

### Getting the secret to Sparkth

Set `PXC_LAUNCH_SECRET` in Sparkth's `.env.local` (git-ignored, and where the sensitive
values belong) to the same string as `SPARKTH_PXC_LAUNCH_SECRET` here. An environment
variable of the same name overrides it, which is how a containerised deployment supplies it.

An empty secret fails closed: Sparkth refuses every launch with a 401, and the embed shows the
learner a page saying the link is no longer valid. Sparkth's log names the cause:
`Launch tokens are not configured` for an empty secret, `Bad launch token signature` for one that
is set but does not match this side. Read the log to tell the two apart when a learner reports a
launch failure.

## Scores and grading

Scores and all other activity state live in Sparkth's own storage. This block does not report a
grade to Open edX's gradebook — that integration does not exist yet.

## Deployment limits

### One worker, for now

An activity's clients exchange events through an in-memory bus inside a single Sparkth
process. Two learners on one activity therefore have to be served by the same process: run
Sparkth with **one** uvicorn worker and one replica, or route by activity instance so that both
parties land together.

With more than one worker the failure is silent. Each learner's actions succeed, each sees
their own events, and neither sees the other's — no error appears at either end. Sharing the
bus across processes (Redis pub/sub) is the way out and is not built.

### The socket URL's scheme follows the forwarded scheme

`request.url_for` derives `ws` versus `wss` from the scheme of the incoming request. Sparkth
runs under `fastapi run`, whose uvicorn server takes that scheme from `X-Forwarded-Proto` when
the request comes from an address in `FORWARDED_ALLOW_IPS` (default `127.0.0.1`), and only when
the header holds a single scheme. Sparkth's `docker-compose.dev.yml` sets `FORWARDED_ALLOW_IPS`
to `*`, and its bundled nginx forwards the first scheme a TLS-terminating proxy in front of it
reports, else its own.

Any other Sparkth deployment behind a TLS-terminating proxy or ingress must set
`FORWARDED_ALLOW_IPS` to the proxy's address, and the proxy must send `X-Forwarded-Proto`.
Otherwise an HTTPS learner is seen as `http`, the inline configuration's `ws_url` comes back
`ws://`, and the browser refuses it as mixed content. This is not unique to the socket —
`ui_url`, `state_url`, `asset_base_url` and `action_base_url` are all built from `request.url_for`
and share the same dependency — but it matters more here, because a blocked WebSocket kills the
activity outright rather than one asset.

### A socket that drops after the token expires cannot be restored without a reload

`pxc.js`'s `_getWebsocketUrl` returns the cached socket URL unconditionally once one is set,
and its reconnect loop simply reopens that same URL, so every reconnect presents the same
launch token. Once that token has expired, the server refuses the reconnect's handshake
outright and the client never reaches an open socket at all.

`sparkth-pxc.js` gives up after 30 consecutive failures — roughly a minute, on `pxc.js`'s
backoff — and shows a notice telling the viewer to reload. A reload mints a fresh token and
recovers; nothing inside the page can. The ceiling is what keeps a forgotten tab from costing a
refused handshake every two seconds for as long as it stays open, and it is generous enough
that an ordinary network blip reconnects and flushes the queue instead of tripping it.

The trigger is any network interruption more than `SPARKTH_PXC_LAUNCH_TOKEN_TTL_SECONDS`
(default 300 seconds) after the page rendered. Raising that TTL is the operator's only lever on
how long a session can survive one. For a generated activity it reaches only as far as Sparkth's
`PXC_REVISION_RETENTION_SECONDS` (default 3600), since Sparkth cuts the page's token to that.

Reloading the configuration inside the page is **not** an available remedy, which is worth
stating because it is the obvious one to reach for. The configuration is written into the embed
page when it is served, and it carries that page's own launch token rather than a new one.
Recovering inside the browser requires a credential the browser does not have, so any real fix
has to change where the socket's authorization comes from.

## Security

An activity's `ui.js` is third-party code. `sparkth-pxc.js`'s `_loadScript` loads it with
`await import(url)` into the embed document, so it runs in the same JavaScript realm as the
embed shell; a closed shadow root isolates markup, not script. The embed therefore must not run
on Sparkth's origin, where `frontend/core/auth/tokens.ts` keeps the signed-in user's bearer token
in `localStorage`.

Two independent layers force an opaque origin:

- The iframe is sandboxed with `allow-scripts allow-forms` and without `allow-same-origin`.
- Sparkth serves the embed page and every activity asset with
  `Content-Security-Policy: sandbox allow-scripts allow-forms`. The document gets an opaque
  origin however it is opened: this iframe, an embedding page that grants `allow-same-origin`, a
  direct link, or Sparkth's own preview page.

In an opaque origin the activity code cannot reach Sparkth's `localStorage` or any other storage
or cookie of Sparkth's origin. IndexedDB and `localStorage` throw there, which is why the client
keeps its action queue in memory.

The page needs nothing from Sparkth's origin. Every route it uses authenticates by the launch
token in the query string, never by cookie. The activity configuration is inlined in the embed
page without the state, which the client fetches from the state route. The client scripts, the
activity assets, the activity state and the action POSTs answer with
`Access-Control-Allow-Origin: *` (the POSTs also answer their preflight).

The plugin's own errors, such as a 401 for an expired token, carry the same header, so the
client reads the status and shows the same notices as the socket. FastAPI's 422 for a malformed
request, an unhandled 500 and the 403 for a disabled plugin carry no CORS header, so the browser
reports them as a network failure. In every failure the action is not sent and stays queued.

Course staff who edit this block's `activity` field directly in Studio or in OLX can point it at
any activity id, and the block signs it. Sparkth checks that an author owns an activity only
when its agent places it in a course.

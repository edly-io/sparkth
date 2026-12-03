// SparkthPXC — the <pxc-activity> variant for activities hosted by Sparkth.
//
// Uses pxc.js's own WebSocket transport: actions go out over the socket, and the events any
// action produces arrive on that socket — including events caused by somebody else's action,
// which is what a shared activity needs.
//
// Two things differ from the base class, both because this deployment authenticates every
// request with a launch token in the query string rather than a cookie:
//
//   * the socket URL comes from the inline configuration, not pxc.js's default path
//   * _postAction, which _flushQueue uses for payloads above its 512 KiB socket ceiling, is
//     overridden to address Sparkth's route and carry the token
//
// A third: reconnection stops, and says why. pxc.js retries a dropped socket forever. Here a
// socket the server refuses (an expired token, a missing activity, a launch the account may
// not make) stops at once with a notice naming the cause, and any other drop stops with a
// notice after a bounded number of retries.
// sendAction resolves as soon as the action is queued, so without the notice an author would
// never learn that a save they were told succeeded did not reach the server.
//
// A fourth: the queue lives in memory, not in pxc.js's IndexedDB store. The embed page runs in
// an opaque origin, where IndexedDB throws, so an action still queued when the page reloads is
// lost.
//
// A fifth: a frame carrying "error" (an action the sandbox failed or the manifest refused) shows a
// notice instead of reaching the activity, and so does a 422 on the POST path. A refusal or
// disconnect notice already up stays instead, since it is the one asking for a reload. The action
// notice comes down when the learner sends the next action, and shows again if that one fails too.
//
// A sixth: inside another page's iframe, it posts its content height to that page as
// { type: "pxc:resize", height }, so the page can size the iframe to fit and nothing scrolls.
//
// A seventh: loading shows. The element renders nothing of its own ("Empty activity" in pxc.js),
// the page's loading indicator stays up until the activity's setup has run, and a state request
// or a UI script that fails replaces it with a notice asking for a reload. pxc.js only logs a
// failed UI script, so the frame would stay blank.
//
// The configuration is a <script type="application/json"> child of the element, written by the
// embed route. The state is fetched from the state route it names, before the UI script loads.
//
// data-pxc-token is one _initFromAttrs() already reads, into this._pxcToken. Every route this
// class calls requires it as a query parameter, so both _postAction() and the getAssetUrl()
// override append it themselves rather than having it baked into a base URL — a base URL that
// already ended in "?token=..." would land the token mid-path once a segment or another query
// string is appended after it.

import { PXC } from "./pxc.js";

// How many consecutive failed connections to accept before giving up. pxc.js's backoff caps at
// two seconds, so this is roughly a minute of retrying: long enough to ride out an ordinary
// network blip, after which the queued actions flush and nothing is lost, and short enough that
// a lapsed token stops costing the server a refused handshake every two seconds per stale tab.
const MAX_RECONNECT_ATTEMPTS = 30;

// pxc.js's own ceiling for one socket frame; a larger action goes through _postAction instead.
const WS_PAYLOAD_MAX = 512 * 1024;

// What to tell the viewer when the server refuses, by HTTP status. A refused socket closes with
// 4000 plus the same status.
const REFUSAL_NOTICES = {
  401: "This activity link is no longer valid. Reload the page to try again, and tell your instructor if it keeps happening.",
  403: "You do not have permission to do this.",
  404: "This activity is no longer available.",
};
const CLOSE_CODE_BASE = 4000;

const DISCONNECTED_NOTICE =
  "Disconnected from Sparkth. Anything changed since may not have been saved. Reload this page to continue.";

const ACTION_NOTICE =
  "Your last action did not go through. Try again, and tell your instructor if it keeps happening.";

const LOAD_FAILED_NOTICE =
  "This activity could not be loaded. Reload the page to try again, and tell your instructor if it keeps happening.";

// The loading indicator the embed page shows until the activity has rendered.
const LOADING_SELECTOR = "[data-pxc-loading]";

// The message that tells an embedding page how tall this page's content is, in pixels.
const RESIZE_MESSAGE = "pxc:resize";

// A POST refused with this failed for good (the action was refused, or the sandbox failed running
// it), so retrying it would only block the queue. A proxy never sends it, unlike a 5xx.
const ACTION_FAILURE_STATUS = 422;

export class SparkthPXC extends PXC {
  constructor() {
    super();
    this._actionUrl = null;
    this._queue = [];
    this._flushing = false;
    this._reconnectAttempts = 0;
    this._notice = null;
    this._onSocketOpen = this._onSocketOpen.bind(this);
  }

  async connectedCallback() {
    this._initFromAttrs();
    const config = JSON.parse(this.querySelector('script[type="application/json"]').textContent);
    this.context = config.context;
    this.permission = config.permission;
    this._assetBaseUrl = config.asset_base_url;
    this._actionUrl = config.action_base_url;
    this._wsUrl = config.ws_url;
    this._stateUrl = config.state_url;

    // No render(): pxc.js's "Empty activity" placeholder would show; the page's loading indicator covers that time.
    this._initShadow();
    this._watchHeight();
    // Before _loadScript: _pushAction reads this._ws.readyState, which throws if the
    // activity's own script calls sendAction before a socket object exists.
    this._connectWebSocket();
    await this._loadActivity(config.ui_url);
  }

  // Fetches the state, then loads the activity's UI script, which renders from it. The page's
  // loading indicator comes down once that is done or has failed with a notice, which then stays.
  async _loadActivity(uiUrl) {
    try {
      this._loadFailed = !((await this._fetchState()) && (await this._loadScript(uiUrl)));
    } finally {
      document.querySelector(LOADING_SELECTOR)?.remove();
    }
  }

  // Sets this.state from the state route. Resolves to whether it did; a failure shows a notice.
  async _fetchState() {
    let response;
    try {
      response = await fetch(this._stateUrl);
      if (response.ok) {
        this.state = await response.json();
        return true;
      }
    } catch (error) {
      console.error("Failed to fetch activity state:", error);
      this._showNotice(LOAD_FAILED_NOTICE);
      return false;
    }
    console.error("Failed to fetch activity state:", response.status);
    this._showNotice(REFUSAL_NOTICES[response.status] ?? LOAD_FAILED_NOTICE);
    return false;
  }

  // Overrides PXC's own _loadScript(), which neither awaits setup nor tells the viewer when the
  // script fails. A module without a setup fails too: it would render nothing. Resolves to whether
  // setup ran; a failure shows a notice.
  async _loadScript(url) {
    try {
      const module = await import(url);
      await module.setup(this);
      return true;
    } catch (error) {
      console.error("Failed to load activity script:", error);
      this._showNotice(LOAD_FAILED_NOTICE);
      return false;
    }
  }

  // Reports the page's height to the page embedding it, now and whenever it changes. Does
  // nothing when the page is opened on its own.
  _watchHeight() {
    if (window.parent === window) return;
    new ResizeObserver(() => this._reportHeight()).observe(document.body);
  }

  // The body's own height, not the document's: the document is never shorter than the iframe,
  // so it could not report that the content shrank. "*" because the embedding page's origin is
  // not known here, and a height is not a secret.
  _reportHeight() {
    const height = Math.ceil(document.body.getBoundingClientRect().height);
    window.parent.postMessage({ type: RESIZE_MESSAGE, height }, "*");
  }

  // Overrides PXC's own _pushAction(), which writes to IndexedDB.
  _pushAction(action) {
    // A new action makes "your last action failed" stale; a refusal or disconnect notice stays.
    if (this._notice?.textContent === ACTION_NOTICE) this._removeNotice();
    this._queue.push(action);
    if (this._ws.readyState === WebSocket.OPEN) this._flushQueue();
  }

  // Overrides PXC's own _flushQueue(). Drains in order and stops at the first action that cannot
  // go yet, so a later action never overtakes it; one pushed mid-drain is picked up by the loop.
  async _flushQueue() {
    if (this._flushing) return;
    this._flushing = true;
    try {
      while (this._queue.length > 0 && (await this._sendQueued(this._queue[0]))) {
        this._queue.shift();
      }
    } finally {
      this._flushing = false;
    }
  }

  // Sends one queued action, over the socket or by POST past the frame ceiling. Resolves to
  // whether it went.
  async _sendQueued({ action, value, permission }) {
    const payload = JSON.stringify({ action, value, permission });
    if (payload.length > WS_PAYLOAD_MAX) return this._postAction(action, value);
    if (this._ws.readyState !== WebSocket.OPEN) return false;
    this._ws.send(payload);
    return true;
  }

  // Overrides PXC's own _postAction(), which posts to /api/activity/{id}/actions/{name} with
  // cookie credentials — a route this deployment does not serve and a credential it does not
  // use. _flushQueue() calls this only for payloads above its 512 KiB socket ceiling, and reads
  // the returned boolean as whether the action has left the queue: throwing instead would
  // abort the flush and strand every record behind this one.
  async _postAction(name, value) {
    const url = `${this._actionUrl}/${encodeURIComponent(name)}?token=${encodeURIComponent(this._pxcToken)}`;
    let response;
    try {
      response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(value),
      });
    } catch (error) {
      console.error("Action failed:", name, error);
      return false;
    }
    if (!response.ok) {
      console.error("POST action failed:", name, response.status);
      if (response.status === ACTION_FAILURE_STATUS) {
        if (!this._notice) this._showNotice(ACTION_NOTICE);
        return true;
      }
      const notice = REFUSAL_NOTICES[response.status];
      if (notice) this._showNotice(notice);
      return false;
    }
    return true;
  }

  // Overrides PXC's own getAssetUrl(), which builds `${this._assetBaseUrl}/${path}` with no
  // token. This transport's asset route requires one, and unlike _postAction()'s URL nothing is
  // appended after this one, so the token can go on as a trailing query string.
  getAssetUrl(path) {
    return `${super.getAssetUrl(path)}?token=${encodeURIComponent(this._pxcToken)}`;
  }

  // Listens on the socket rather than on pxc.js's own `pxc:connection` window event, which
  // every activity on a page would share, and rather than reassigning the onopen handler the
  // base class sets in _connectWebSocket(). Two handlers are wrapped: onmessage keeps error
  // frames from the activity, and onclose ends retries on a refusal (the same token would only
  // be refused again).
  _connectWebSocket() {
    super._connectWebSocket();
    const deliver = this._ws.onmessage;
    this._ws.onmessage = (event) => {
      if (!JSON.parse(event.data).error) deliver(event);
      else if (!this._notice) this._showNotice(ACTION_NOTICE);
    };
    this._ws.addEventListener("open", this._onSocketOpen);
    const reconnect = this._ws.onclose;
    this._ws.onclose = (event) => {
      const notice = REFUSAL_NOTICES[event.code - CLOSE_CODE_BASE];
      if (notice) this._showNotice(notice);
      else reconnect(event);
    };
  }

  // A socket that opens means the queue is draining again, so the count starts over and the
  // notice comes down, unless the activity failed to load. Reached only on a real
  // handshake: a refused one closes without opening.
  _onSocketOpen() {
    this._reconnectAttempts = 0;
    if (!this._loadFailed) this._removeNotice();
  }

  // Overrides PXC's own _scheduleReconnect(), which retries without a ceiling.
  _scheduleReconnect() {
    this._reconnectAttempts += 1;
    if (this._reconnectAttempts > MAX_RECONNECT_ATTEMPTS) {
      this._showNotice(DISCONNECTED_NOTICE);
      return;
    }
    super._scheduleReconnect();
  }

  // Into the document rather than the shadow root: an activity's UI owns that root and rewrites
  // its innerHTML on every render, which would take the notice with it.
  _showNotice(message) {
    if (!this._notice) {
      this._notice = document.createElement("div");
      this._notice.setAttribute("role", "alert");
      this._notice.style.cssText =
        "padding:0.75em 1em;background:#fdecea;color:#611a15;font:inherit;border-bottom:1px solid #f5c6cb";
      document.body.prepend(this._notice);
    }
    this._notice.textContent = message;
  }

  _removeNotice() {
    if (!this._notice) return;
    this._notice.remove();
    this._notice = null;
  }
}

customElements.define("pxc-activity", SparkthPXC);

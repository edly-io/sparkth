import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import "@/../sparkth/plugins/pxc/static/sparkth-pxc.js";

const CONFIG = {
  activity: "mcq",
  context: { activity_id: "instance-1", course_id: "course-1", user_id: "learner-7" },
  permission: "play",
  state: { question: "2 + 2?" },
  ui_url: "https://sparkth.test/api/v1/pxc/assets/ui.js?token=tok",
  asset_base_url: "https://sparkth.test/api/v1/pxc/assets",
  action_base_url: "https://sparkth.test/api/v1/pxc/actions",
  ws_url: "wss://sparkth.test/api/v1/pxc/ws?token=tok",
};

// Large enough that SparkthPXC routes it through HTTP rather than the socket.
const OVERSIZED = "x".repeat(600 * 1024);

const NOT_PERMITTED_NOTICE = "You do not have permission to do this.";

class FakeSocket extends EventTarget {
  static OPEN = 1;
  static instances: FakeSocket[] = [];
  readyState = 0;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;

  constructor(public url: string) {
    super();
    FakeSocket.instances.push(this);
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {}

  open(): void {
    this.readyState = FakeSocket.OPEN;
    this.onopen?.();
    this.dispatchEvent(new Event("open"));
  }

  closeFromServer(code: number): void {
    this.readyState = 3;
    this.onclose?.(new CloseEvent("close", { code }));
  }
}

function notice(): string | null | undefined {
  return document.querySelector('[role="alert"]')?.textContent;
}

interface ActivityElement extends HTMLElement {
  permission: string;
  state: Record<string, unknown>;
  sendAction(name: string, value: unknown): Promise<void>;
  onEvent: (name: string, value: unknown) => void;
  getAssetUrl(path: string): string;
}

const ACTION_NOTICE =
  "Your last action did not go through. Try again, and tell your instructor if it keeps happening.";

const DISCONNECTED_NOTICE =
  "Disconnected from Sparkth. Anything changed since may not have been saved. Reload this page to continue.";

// How many connections in a row SparkthPXC lets fail before it stops reconnecting.
const MAX_RECONNECT_ATTEMPTS = 30;

// Drops the newest socket and waits out the reconnect delay, `times` in a row.
function failConnections(times: number): void {
  for (let attempt = 0; attempt < times; attempt += 1) {
    FakeSocket.instances[FakeSocket.instances.length - 1].closeFromServer(1006);
    vi.advanceTimersByTime(2_000);
  }
}

function serverFrame(socket: FakeSocket, frame: object): void {
  socket.onmessage?.(new MessageEvent("message", { data: JSON.stringify(frame) }));
}

function mountActivity(): ActivityElement {
  // "<" is escaped the way the embed route escapes it, so a "</script>" in state cannot end the block.
  const json = JSON.stringify(CONFIG).replaceAll("<", "\\u003c");
  document.body.innerHTML = `<pxc-activity data-pxc-token="tok"><script type="application/json">${json}</script></pxc-activity>`;
  return document.querySelector("pxc-activity") as ActivityElement;
}

function sentActions(socket: FakeSocket): string[] {
  return socket.sent.map((frame) => JSON.parse(frame).action);
}

describe("SparkthPXC", () => {
  beforeEach(() => {
    FakeSocket.instances = [];
    vi.stubGlobal("WebSocket", FakeSocket);
    vi.stubGlobal("fetch", vi.fn());
    // The activity's ui.js URL is not loadable here; its failure is logged and ignored.
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  afterEach(() => {
    vi.useRealTimers();
    document.body.innerHTML = "";
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("reads its configuration from the page without a request", () => {
    const activity = mountActivity();

    expect(activity.permission).toBe("play");
    expect(activity.state).toEqual(CONFIG.state);
    expect(FakeSocket.instances[0].url).toBe(CONFIG.ws_url);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("sends an action over an open socket", async () => {
    const activity = mountActivity();
    const socket = FakeSocket.instances[0];
    socket.open();

    await activity.sendAction("answer.submit", [0]);

    await vi.waitFor(() => expect(sentActions(socket)).toEqual(["answer.submit"]));
  });

  it("holds actions sent while disconnected and delivers them in order on connect", async () => {
    const activity = mountActivity();
    const socket = FakeSocket.instances[0];

    await activity.sendAction("answer.submit", [0]);
    await activity.sendAction("answer.submit", [1]);
    expect(socket.sent).toEqual([]);
    socket.open();

    await vi.waitFor(() =>
      expect(socket.sent.map((frame) => JSON.parse(frame).value)).toEqual([[0], [1]]),
    );
  });

  it("posts a payload too large for the socket to the action route with the token", async () => {
    vi.mocked(fetch).mockResolvedValue(new Response(null, { status: 204 }));
    const activity = mountActivity();
    FakeSocket.instances[0].open();

    await activity.sendAction("config.save", OVERSIZED);

    await vi.waitFor(() =>
      expect(fetch).toHaveBeenCalledWith(
        `${CONFIG.action_base_url}/config.save?token=tok`,
        expect.anything(),
      ),
    );
  });

  it.each(["action_failed", "action_rejected"])(
    "tells the learner when the server answers an action with %s, and keeps the frame from the activity",
    (error) => {
      const activity = mountActivity();
      activity.onEvent = vi.fn();
      const socket = FakeSocket.instances[0];
      socket.open();

      serverFrame(socket, { error, action: "answer.submit" });

      expect(notice()).toBe(ACTION_NOTICE);
      expect(activity.onEvent).not.toHaveBeenCalled();
    },
  );

  it("takes the action notice down when the learner acts again", async () => {
    const activity = mountActivity();
    const socket = FakeSocket.instances[0];
    socket.open();
    serverFrame(socket, { error: "action_failed", action: "answer.submit" });
    expect(notice()).toBe(ACTION_NOTICE);

    await activity.sendAction("answer.submit", [1]);

    await vi.waitFor(() => expect(sentActions(socket)).toEqual(["answer.submit"]));
    expect(notice()).toBeUndefined();
  });

  it("keeps a refusal notice up when the learner acts", async () => {
    const activity = mountActivity();
    const socket = FakeSocket.instances[0];
    socket.closeFromServer(4401);

    await activity.sendAction("answer.submit", [1]);

    expect(notice()).toBe("Your session has expired. Reload this page to continue.");
  });

  it("hands an ordinary event to the activity", () => {
    const activity = mountActivity();
    activity.onEvent = vi.fn();
    const socket = FakeSocket.instances[0];
    socket.open();

    serverFrame(socket, { name: "answer.result", value: JSON.stringify({ correct: true }) });

    expect(activity.onEvent).toHaveBeenCalledWith("answer.result", { correct: true });
    expect(notice()).toBeUndefined();
  });

  it("tells the learner a post refused with 422 failed, and lets later actions go", async () => {
    vi.mocked(fetch).mockResolvedValue(new Response(null, { status: 422 }));
    const activity = mountActivity();
    const socket = FakeSocket.instances[0];
    socket.open();

    await activity.sendAction("config.save", OVERSIZED);
    await vi.waitFor(() => expect(notice()).toBe(ACTION_NOTICE));
    await activity.sendAction("answer.submit", [0]);

    await vi.waitFor(() => expect(sentActions(socket)).toEqual(["answer.submit"]));
  });

  it("keeps a refusal notice up when a post fails after it", async () => {
    let answer: (response: Response) => void = () => {};
    vi.mocked(fetch).mockReturnValue(new Promise((resolve) => (answer = resolve)));
    const activity = mountActivity();
    const socket = FakeSocket.instances[0];
    socket.open();
    await activity.sendAction("config.save", OVERSIZED);
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());

    socket.closeFromServer(4401);
    answer(new Response(null, { status: 422 }));
    // Every microtask of the failed drain has run once a macrotask comes round.
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(notice()).toBe("Your session has expired. Reload this page to continue.");
  });

  it("keeps a refusal notice up when an action fails on the socket", async () => {
    vi.mocked(fetch).mockResolvedValue(new Response(null, { status: 401 }));
    const activity = mountActivity();
    const socket = FakeSocket.instances[0];
    socket.open();
    await activity.sendAction("config.save", OVERSIZED);
    await vi.waitFor(() =>
      expect(notice()).toBe("Your session has expired. Reload this page to continue."),
    );

    serverFrame(socket, { error: "action_failed", action: "answer.submit" });

    expect(notice()).toBe("Your session has expired. Reload this page to continue.");
  });

  it.each([
    ["a proxy answered with 502", () => Promise.resolve(new Response(null, { status: 502 }))],
    ["a proxy answered with 503", () => Promise.resolve(new Response(null, { status: 503 }))],
    ["the network dropped", () => Promise.reject(new TypeError("Failed to fetch"))],
  ])("keeps a post %s queued and stops later actions overtaking it", async (_cause, answerPost) => {
    vi.mocked(fetch).mockImplementation(answerPost);
    const activity = mountActivity();
    const socket = FakeSocket.instances[0];
    socket.open();

    await activity.sendAction("config.save", OVERSIZED);
    await activity.sendAction("answer.submit", [0]);
    // Every microtask of the failed drain has run once a macrotask comes round.
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(fetch).toHaveBeenCalled();
    expect(socket.sent).toEqual([]);
    expect(notice()).toBeUndefined();

    vi.mocked(fetch).mockResolvedValue(new Response(null, { status: 204 }));
    socket.open();

    await vi.waitFor(() => expect(sentActions(socket)).toEqual(["answer.submit"]));
  });

  it("says the session expired and stops reconnecting when the socket's token is refused", () => {
    vi.useFakeTimers();
    mountActivity();

    FakeSocket.instances[0].closeFromServer(4401);
    vi.advanceTimersByTime(10_000);

    expect(notice()).toBe("Your session has expired. Reload this page to continue.");
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it("says the activity is gone and stops reconnecting when the server cannot find it", () => {
    vi.useFakeTimers();
    mountActivity();

    FakeSocket.instances[0].closeFromServer(4404);
    vi.advanceTimersByTime(10_000);

    expect(notice()).toBe("This activity is no longer available.");
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it("says the viewer may not do this and stops reconnecting when the server refuses the socket", () => {
    vi.useFakeTimers();
    mountActivity();

    FakeSocket.instances[0].closeFromServer(4403);
    vi.advanceTimersByTime(10_000);

    expect(notice()).toBe(NOT_PERMITTED_NOTICE);
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it("reconnects without a notice after an ordinary disconnect", () => {
    vi.useFakeTimers();
    mountActivity();

    FakeSocket.instances[0].closeFromServer(1006);
    vi.advanceTimersByTime(10_000);

    expect(notice()).toBeUndefined();
    expect(FakeSocket.instances.length).toBeGreaterThan(1);
  });

  it("says the session expired when a post is refused for its token", async () => {
    vi.mocked(fetch).mockResolvedValue(new Response(null, { status: 401 }));
    const activity = mountActivity();
    FakeSocket.instances[0].open();

    await activity.sendAction("config.save", OVERSIZED);

    await vi.waitFor(() =>
      expect(notice()).toBe("Your session has expired. Reload this page to continue."),
    );
  });

  it("says the viewer may not do this when a post is refused for permission", async () => {
    vi.mocked(fetch).mockResolvedValue(new Response(null, { status: 403 }));
    const activity = mountActivity();
    FakeSocket.instances[0].open();

    await activity.sendAction("config.save", OVERSIZED);

    await vi.waitFor(() => expect(notice()).toBe(NOT_PERMITTED_NOTICE));
  });

  it("puts the launch token on an asset's URL", () => {
    const activity = mountActivity();

    expect(activity.getAssetUrl("images/logo.png")).toBe(
      `${CONFIG.asset_base_url}/images/logo.png?token=tok`,
    );
  });

  it("stops reconnecting and says so once too many connections in a row have failed", () => {
    vi.useFakeTimers();
    mountActivity();
    failConnections(MAX_RECONNECT_ATTEMPTS);
    expect(notice()).toBeUndefined();

    failConnections(1);

    expect(notice()).toBe(DISCONNECTED_NOTICE);
    expect(FakeSocket.instances).toHaveLength(MAX_RECONNECT_ATTEMPTS + 1);
  });

  it("counts failed connections afresh once a socket opens", () => {
    vi.useFakeTimers();
    mountActivity();
    failConnections(MAX_RECONNECT_ATTEMPTS);
    FakeSocket.instances[MAX_RECONNECT_ATTEMPTS].open();

    failConnections(MAX_RECONNECT_ATTEMPTS);

    expect(notice()).toBeUndefined();
    expect(FakeSocket.instances).toHaveLength(2 * MAX_RECONNECT_ATTEMPTS + 1);
  });

  describe("inside another page's iframe", () => {
    let resizeBody: () => void;
    const embeddingPage = { postMessage: vi.fn() };

    beforeEach(() => {
      embeddingPage.postMessage.mockClear();
      vi.stubGlobal("parent", embeddingPage);
      vi.stubGlobal(
        "ResizeObserver",
        class {
          constructor(callback: () => void) {
            resizeBody = callback;
          }
          observe(): void {}
        },
      );
    });

    function setBodyHeight(height: number): void {
      vi.spyOn(document.body, "getBoundingClientRect").mockReturnValue({ height } as DOMRect);
    }

    it("tells the embedding page how tall its content is", () => {
      mountActivity();
      setBodyHeight(612.4);

      resizeBody();

      expect(embeddingPage.postMessage).toHaveBeenLastCalledWith(
        { type: "pxc:resize", height: 613 },
        "*",
      );
    });

    it("reports again when the content changes height", () => {
      mountActivity();
      setBodyHeight(400);
      resizeBody();
      setBodyHeight(900);

      resizeBody();

      expect(embeddingPage.postMessage).toHaveBeenLastCalledWith(
        { type: "pxc:resize", height: 900 },
        "*",
      );
    });
  });

  it("reports no height when it is not inside an iframe", () => {
    const post = vi.spyOn(window, "postMessage");

    mountActivity();

    expect(post).not.toHaveBeenCalled();
  });
});

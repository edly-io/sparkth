import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import ReactMarkdown from "react-markdown";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  getProposedCallToolOrNone,
  ProposedCallAnswerContext,
  ReplyCodeBlock,
} from "@/plugins/compose/src/components/ui/messages/ReplyCodeBlock";
import type { ProposedCallViewProps } from "@/plugins/compose/src/slots/proposedCalls";
import {
  clearProposedCallViews,
  createProposedCallMarkdown,
  registerProposedCallView,
  TEST_PLUGIN,
  usablePlugins,
} from "@/plugins/compose/tests/helpers";

vi.mock("@/lib/plugins/context", async () =>
  (await import("@/plugins/compose/tests/helpers")).createPluginContextMock(),
);

const OPTIONS = ["Confirm", "Cancel"];
const ARGS = '{"change_set_id": 7}';

function TestView({ args, interactive, options, onAnswer }: ProposedCallViewProps) {
  return (
    <div>
      <p>{`change set ${String(args.change_set_id)}`}</p>
      <p>{interactive ? "can answer" : "cannot answer"}</p>
      <button onClick={() => onAnswer(options[0])}>{options[0]}</button>
    </div>
  );
}

function ThrowingView(): never {
  throw new Error("bad args");
}

const onAnswer = vi.fn();
const onViewShown = vi.fn();

function renderReply(markdown: string, interactive = true) {
  return render(
    <ProposedCallAnswerContext.Provider
      value={{ interactive, options: OPTIONS, onAnswer, onViewShown }}
    >
      <ReactMarkdown components={{ pre: ReplyCodeBlock }}>{markdown}</ReactMarkdown>
    </ProposedCallAnswerContext.Provider>,
  );
}

describe("ReplyCodeBlock — proposed call views", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    registerProposedCallView({
      toolName: "storyboard_create_course",
      load: async () => ({ default: TestView }),
    });
  });
  afterEach(clearProposedCallViews);

  it("renders the registered view of a proposed call with its arguments", async () => {
    renderReply(createProposedCallMarkdown("storyboard_create_course", ARGS));

    expect(await screen.findByText("change set 7")).toBeInTheDocument();
    expect(screen.queryByText("storyboard_create_course")).not.toBeInTheDocument();
  });

  it("passes whether the author can still answer", async () => {
    renderReply(createProposedCallMarkdown("storyboard_create_course", ARGS), false);

    expect(await screen.findByText("cannot answer")).toBeInTheDocument();
  });

  it("sends the choice the view answers", async () => {
    renderReply(createProposedCallMarkdown("storyboard_create_course", ARGS));

    await userEvent.click(await screen.findByRole("button", { name: "Confirm" }));

    expect(onAnswer).toHaveBeenCalledWith("Confirm");
  });

  it("reports the view is shown once it has loaded, and gone once it unmounts", async () => {
    const { unmount } = renderReply(createProposedCallMarkdown("storyboard_create_course", ARGS));

    await screen.findByText("change set 7");
    expect(onViewShown).toHaveBeenLastCalledWith(true);
    unmount();
    expect(onViewShown).toHaveBeenLastCalledWith(false);
  });

  it("collapses the block while the view loads", () => {
    registerProposedCallView({ toolName: "slow_tool", load: () => new Promise(() => {}) });
    renderReply(createProposedCallMarkdown("slow_tool", ARGS));

    expect(screen.getByText("slow_tool").closest("details")).toHaveTextContent("change_set_id");
    expect(onViewShown).not.toHaveBeenCalledWith(true);
  });

  it("still collapses a proposed call that has no view", () => {
    renderReply(createProposedCallMarkdown("delete_page", ARGS));

    const summary = screen.getByText("delete_page");
    expect(summary.tagName).toBe("SUMMARY");
    expect(summary.closest("details")).toHaveTextContent('"change_set_id": 7');
  });

  it.each([
    ["not JSON", "not json"],
    ["a JSON array", "[1, 2]"],
    ["a JSON null", "null"],
  ])("still collapses a proposed call whose arguments are %s", (_, code) => {
    renderReply(createProposedCallMarkdown("storyboard_create_course", code));

    const summary = screen.getByText("storyboard_create_course");
    expect(summary.closest("details")).toHaveTextContent(code);
    expect(screen.queryByText(/change set/)).not.toBeInTheDocument();
  });

  it("still collapses a proposed call when no answer context is provided", () => {
    render(
      <ReactMarkdown components={{ pre: ReplyCodeBlock }}>
        {createProposedCallMarkdown("storyboard_create_course", ARGS)}
      </ReactMarkdown>,
    );

    expect(screen.getByText("storyboard_create_course").closest("details")).not.toBeNull();
  });

  it("renders any other code block as it is", () => {
    renderReply("```python\nprint(1)\n```");

    expect(screen.getByText("print(1)").closest("details")).toBeNull();
  });

  it("collapses a proposed call whose plugin is switched off", () => {
    usablePlugins.delete(TEST_PLUGIN);
    renderReply(createProposedCallMarkdown("storyboard_create_course", ARGS));

    expect(screen.getByText("storyboard_create_course").closest("details")).not.toBeNull();
    expect(screen.queryByText(/change set/)).not.toBeInTheDocument();
  });

  it("shows the view that is registered now, not one an earlier render loaded for the tool", async () => {
    clearProposedCallViews();
    registerProposedCallView({
      toolName: "x_tool",
      load: async () => ({ default: () => <p>first view</p> }),
    });
    const first = renderReply(createProposedCallMarkdown("x_tool", ARGS));
    expect(await screen.findByText("first view")).toBeInTheDocument();
    first.unmount();

    clearProposedCallViews();
    registerProposedCallView({
      toolName: "x_tool",
      load: async () => ({ default: () => <p>second view</p> }),
    });
    renderReply(createProposedCallMarkdown("x_tool", ARGS));

    expect(await screen.findByText("second view")).toBeInTheDocument();
  });
});

describe("ReplyCodeBlock — a view that fails", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, "error").mockImplementation(() => {});
  });
  afterEach(() => {
    clearProposedCallViews();
    vi.restoreAllMocks();
  });

  it("falls back to the collapsed block when the view fails to load", async () => {
    registerProposedCallView({
      toolName: "rejecting_tool",
      load: () => Promise.reject(new Error("chunk")),
    });
    renderReply(createProposedCallMarkdown("rejecting_tool", ARGS));

    await waitFor(() =>
      expect(console.error).toHaveBeenCalledWith(
        "compose: the proposed-call view failed",
        expect.any(Error),
        expect.any(String),
      ),
    );
    const summary = screen.getByText("rejecting_tool");
    expect(summary.closest("details")).toHaveTextContent("change_set_id");
  });

  it("falls back to the collapsed block when the view throws while rendering", async () => {
    registerProposedCallView({
      toolName: "throwing_tool",
      load: async () => ({ default: ThrowingView }),
    });
    renderReply(createProposedCallMarkdown("throwing_tool", ARGS));

    const summary = await screen.findByText("throwing_tool");
    expect(summary.closest("details")).toHaveTextContent("change_set_id");
  });

  it("does not report a view that failed as shown", async () => {
    registerProposedCallView({
      toolName: "throwing_tool",
      load: async () => ({ default: ThrowingView }),
    });
    renderReply(createProposedCallMarkdown("throwing_tool", ARGS));

    await screen.findByText("throwing_tool");
    expect(onViewShown).not.toHaveBeenCalledWith(true);
  });
});

describe("getProposedCallToolOrNone", () => {
  it("names the tool after the proposed-call fence", () => {
    expect(
      getProposedCallToolOrNone(
        "Shall I?\n\n" + createProposedCallMarkdown("a_tool", "{}") + "\n\nok",
      ),
    ).toBe("a_tool");
  });

  it("is null for a reply without a proposed call", () => {
    expect(getProposedCallToolOrNone("```python\nprint(1)\n```")).toBeNull();
  });
});

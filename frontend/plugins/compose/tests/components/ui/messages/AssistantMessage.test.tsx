import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { AssistantMessage } from "@/plugins/compose/src/components/ui/messages/AssistantMessage";
import {
  clearProposedCallViews,
  createProposedCallMarkdown,
  registerProposedCallView,
  TEST_PLUGIN,
  usablePlugins,
} from "@/plugins/compose/tests/helpers";
import composeEn from "@/plugins/compose/src/i18n/en.json";
import { NextIntlClientProvider } from "next-intl";
import { renderWithIntl } from "@/lib/testing/intl";
import type { ChatMessage } from "@/plugins/compose/src/types";

vi.mock("@/lib/plugins/context", async () =>
  (await import("@/plugins/compose/tests/helpers")).createPluginContextMock(),
);

const defaultProps = {
  onOptionCheck: vi.fn(),
  onAnswer: vi.fn(),
  isLatest: true,
};

function makeMessage(overrides: Partial<ChatMessage> = {}): ChatMessage {
  return {
    id: "msg-1",
    role: "assistant",
    content: "Still scanning your attached files — this may take a moment.",
    ...overrides,
  };
}

function renderMessage(overrides: Partial<ChatMessage> = {}) {
  return renderWithIntl(<AssistantMessage message={makeMessage(overrides)} {...defaultProps} />, {
    compose: composeEn.compose,
  });
}

describe("AssistantMessage — pending indicator", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows pulsing dot when isPending is true", () => {
    renderMessage({ isPending: true });
    expect(screen.getByTestId("pending-indicator")).toBeInTheDocument();
  });

  it("does not show pulsing dot when isPending is false", () => {
    renderMessage({ isPending: false });
    expect(screen.queryByTestId("pending-indicator")).not.toBeInTheDocument();
  });

  it("does not show pulsing dot when isPending is not set", () => {
    renderMessage();
    expect(screen.queryByTestId("pending-indicator")).not.toBeInTheDocument();
  });

  it("does not show pulsing dot when isError is true even if isPending is true", () => {
    renderMessage({ isPending: true, isError: true });
    expect(screen.queryByTestId("pending-indicator")).not.toBeInTheDocument();
  });

  it("still renders content text when isPending is true", () => {
    renderMessage({ isPending: true });
    expect(screen.getByText(/still scanning your attached files/i)).toBeInTheDocument();
  });

  it("says the reply is still being generated under text restored after a refresh", () => {
    renderMessage({ id: "restored-stream", isPending: true, content: "Half a lesson." });
    expect(screen.getByText("Half a lesson.")).toBeInTheDocument();
    expect(screen.getByText(composeEn.compose.stillGenerating)).toBeInTheDocument();
  });

  it("does not repeat it under a placeholder that already says so", () => {
    renderMessage({ id: "pending-response", isPending: true });
    expect(screen.queryByText(composeEn.compose.stillGenerating)).not.toBeInTheDocument();
  });
});

describe("AssistantMessage — status sentence", () => {
  beforeEach(() => vi.clearAllMocks());

  it("says what it is doing while streaming with no text and no tool calls", () => {
    renderMessage({ content: "", isTyping: true });
    expect(screen.getByText("Working out what to do…")).toBeInTheDocument();
  });

  it("renders the phase the stream reported instead of the default sentence", () => {
    renderMessage({ content: "", isTyping: true, statusPhase: "generating" });
    expect(screen.getByText("Writing the answer…")).toBeInTheDocument();
    expect(screen.queryByText("Working out what to do…")).not.toBeInTheDocument();
  });

  it("drops the phase once the turn has recorded a tool call", () => {
    renderMessage({
      content: "",
      isTyping: true,
      statusPhase: "generating",
      toolCalls: [{ name: "moodle_create_course", status: "done" }],
    });
    expect(screen.queryByText("Writing the answer…")).not.toBeInTheDocument();
    expect(screen.getByTestId("thinking-dots")).toBeInTheDocument();
  });

  it("drops the sentence once a tool call has been recorded", () => {
    renderMessage({
      content: "",
      isTyping: true,
      toolCalls: [{ name: "moodle_create_course", status: "done" }],
    });
    expect(screen.queryByText("Working out what to do…")).not.toBeInTheDocument();
  });

  it("shows neither the sentence nor the dots once the reply has text", () => {
    renderMessage({ content: "Here are your courses", isTyping: true });
    expect(screen.queryByText("Working out what to do…")).not.toBeInTheDocument();
    expect(screen.queryByTestId("thinking-dots")).not.toBeInTheDocument();
  });
});

describe("AssistantMessage — tool call count", () => {
  beforeEach(() => vi.clearAllMocks());

  it("counts a single running tool call while the turn streams", () => {
    renderMessage({
      content: "",
      isTyping: true,
      toolCalls: [{ name: "moodle_create_course", status: "running" }],
    });
    expect(screen.getByText("1 tool call made")).toBeInTheDocument();
    // The dots stay up while a tool runs; the sentence gives way to the count line
    expect(screen.getByTestId("thinking-dots")).toBeInTheDocument();
    expect(screen.queryByText("Working out what to do…")).not.toBeInTheDocument();
  });

  it("keeps activity visible without hovering while a tool runs", () => {
    renderMessage({
      content: "",
      isTyping: true,
      toolCalls: [{ name: "moodle_create_course", status: "running" }],
    });
    expect(screen.getByTestId("tool-activity-indicator")).toBeInTheDocument();
  });

  it("keeps the dots up between two tool calls", () => {
    renderMessage({
      content: "",
      isTyping: true,
      toolCalls: [{ name: "moodle_create_course", status: "done" }],
    });
    expect(screen.getByTestId("thinking-dots")).toBeInTheDocument();
    expect(screen.getByText("1 tool call made")).toBeInTheDocument();
  });

  it("keeps the activity dot between two tool calls, while the model decides", () => {
    renderMessage({
      content: "",
      isTyping: true,
      toolCalls: [{ name: "moodle_create_course", status: "done" }],
    });
    expect(screen.getByTestId("tool-activity-indicator")).toBeInTheDocument();
  });

  it("drops the activity indicator once every tool has finished", () => {
    renderMessage({
      content: "Here are your courses",
      isTyping: false,
      toolCalls: [{ name: "moodle_create_course", status: "done" }],
    });
    expect(screen.queryByTestId("tool-activity-indicator")).not.toBeInTheDocument();
  });

  it("counts every call once the tools have finished and no text has arrived", () => {
    renderMessage({
      content: "",
      isTyping: true,
      toolCalls: [
        { name: "moodle_create_course", status: "done" },
        { name: "moodle_create_section", status: "done" },
      ],
    });
    expect(screen.getByText("2 tool calls made")).toBeInTheDocument();
  });

  it("keeps the same count line beside the finished reply", () => {
    renderMessage({
      content: "Here are your courses",
      isTyping: false,
      toolCalls: [
        { name: "moodle_create_course", status: "done" },
        { name: "moodle_create_section", status: "done" },
      ],
    });
    expect(screen.getByText("2 tool calls made")).toBeInTheDocument();
    expect(screen.getByText("Here are your courses")).toBeInTheDocument();
    expect(screen.queryByText(/operations completed/)).not.toBeInTheDocument();
  });

  it("names every tool and marks the one still executing", () => {
    renderMessage({
      content: "",
      isTyping: true,
      toolCalls: [
        { name: "moodle_create_course", status: "done" },
        { name: "moodle_create_section", status: "running" },
      ],
    });
    expect(screen.getByText("moodle create course")).toBeInTheDocument();
    expect(screen.getByText("moodle create section")).toBeInTheDocument();
    expect(screen.getByText(/executing/)).toBeInTheDocument();
  });

  it("shows no count line when the turn called no tools", () => {
    renderMessage({ content: "Here are your courses", isTyping: false });
    expect(screen.queryByText(/tool calls? made/)).not.toBeInTheDocument();
  });

  it("keeps the record of what ran when the turn failed", () => {
    renderMessage({
      content: "An error occurred while generating a response. Please try again.",
      isTyping: false,
      isError: true,
      toolCalls: [{ name: "moodle_create_course", status: "done" }],
    });
    expect(screen.getByText("1 tool call made")).toBeInTheDocument();
    expect(screen.getByText(/an error occurred/i)).toBeInTheDocument();
  });
});

describe("AssistantMessage — stopped turns", () => {
  beforeEach(() => vi.clearAllMocks());

  it("marks a reply the author stopped", () => {
    renderMessage({ content: "Half a sentence", isTyping: false, stopped: true });
    expect(screen.getByText("Stopped")).toBeInTheDocument();
  });

  it("leaves a completed reply unmarked", () => {
    renderMessage({ content: "All of it", isTyping: false });
    expect(screen.queryByText("Stopped")).not.toBeInTheDocument();
  });
});

const OPTIONS_REPLY = "Who is the course for?\n\n```options\nBeginners\nProfessionals\n```";

describe("AssistantMessage — options widget", () => {
  beforeEach(() => vi.clearAllMocks());

  it("renders the options block as checkboxes under the question", () => {
    renderMessage({ content: OPTIONS_REPLY });
    expect(screen.getByText("Who is the course for?")).toBeInTheDocument();
    expect(screen.getByLabelText("Beginners")).toBeInTheDocument();
    expect(screen.getByText(composeEn.compose.optionsTypeElse)).toBeInTheDocument();
    expect(screen.queryByText("```options")).not.toBeInTheDocument();
  });

  it("renders an `options single` block as radio buttons", () => {
    renderMessage({ content: "One course or two?\n\n```options single\nOne\nTwo\n```" });
    expect(screen.getAllByRole("radio")).toHaveLength(2);
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("hands a checked option to onOptionCheck", async () => {
    renderMessage({ content: OPTIONS_REPLY });
    await userEvent.click(screen.getByLabelText("Professionals"));
    expect(defaultProps.onOptionCheck).toHaveBeenCalledWith("Professionals");
  });

  it("renders another fenced block as a normal code block", () => {
    const { container } = renderMessage({ content: "Example:\n\n```python\nprint(1)\n```" });
    expect(container.querySelector("pre code")).toHaveTextContent("print(1)");
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("renders the widget read-only while the message is streaming", () => {
    renderMessage({ content: "", streamedContent: OPTIONS_REPLY, isTyping: true });
    expect(screen.getByLabelText("Beginners")).toBeDisabled();
    expect(screen.queryByText(composeEn.compose.optionsTypeElse)).not.toBeInTheDocument();
  });

  it("renders the widget read-only when the turn was stopped mid-block", () => {
    renderMessage({ content: "Who is it for?\n\n```options\nBeginners\nProfess", stopped: true });
    expect(screen.getByLabelText("Beginners")).toBeDisabled();
    expect(screen.queryByText(composeEn.compose.optionsTypeElse)).not.toBeInTheDocument();
  });

  it("keeps the widget interactive when the turn was stopped after the block closed", () => {
    renderMessage({ content: OPTIONS_REPLY, stopped: true });
    expect(screen.getByLabelText("Beginners")).toBeEnabled();
    expect(screen.getByText(composeEn.compose.optionsTypeElse)).toBeInTheDocument();
  });

  it("does not say no option was selected when the reply is only an attachment", () => {
    renderWithIntl(
      <AssistantMessage
        message={makeMessage({ content: OPTIONS_REPLY })}
        {...defaultProps}
        reply=""
      />,
      { compose: composeEn.compose },
    );
    expect(screen.queryByText(composeEn.compose.optionsNoneSelected)).not.toBeInTheDocument();
  });

  it("renders the widget read-only on a restored, still-pending message", () => {
    renderMessage({ content: OPTIONS_REPLY, isPending: true });
    expect(screen.getByLabelText("Beginners")).toBeDisabled();
    expect(screen.queryByText(composeEn.compose.optionsTypeElse)).not.toBeInTheDocument();
  });

  it("renders the widget read-only when the message is not the latest", () => {
    renderWithIntl(
      <AssistantMessage
        message={makeMessage({ content: OPTIONS_REPLY })}
        {...defaultProps}
        isLatest={false}
      />,
      { compose: composeEn.compose },
    );
    expect(screen.getByLabelText("Beginners")).toBeDisabled();
    expect(screen.queryByText(composeEn.compose.optionsTypeElse)).not.toBeInTheDocument();
  });
});

const TASKS = ["Write the lesson", "Build the activity", "Publish both"];
const plan = (currentStep: number, hasCurrentStepRun: boolean) => ({
  tasks: TASKS,
  current_step: currentStep,
  has_current_step_run: hasCurrentStepRun,
});
const { planStepDone, planStepRunning, planStepToDo } = composeEn.compose;

/** The state each step of the shown plan reads as, in order. */
function stepStates(): string[] {
  const list = screen.getByRole("list", { name: composeEn.compose.planTitle });
  return within(list)
    .getAllByRole("listitem")
    .map((item) => item.textContent ?? "");
}

describe("AssistantMessage — the plan", () => {
  it("lists the plan's tasks above the reply", () => {
    renderMessage({ content: "Here is the lesson.", plan: plan(1, true) });
    const list = screen.getByRole("list", { name: composeEn.compose.planTitle });
    const reply = screen.getByText("Here is the lesson.");
    expect(within(list).getAllByRole("listitem")).toHaveLength(TASKS.length);
    expect(list.compareDocumentPosition(reply) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("marks the steps that ran, the one running and the ones to do", () => {
    renderMessage({ content: "", isTyping: true, plan: plan(2, false) });
    expect(stepStates()).toEqual([
      `${planStepDone}${TASKS[0]}`,
      `${planStepRunning}${TASKS[1]}`,
      `${planStepToDo}${TASKS[2]}`,
    ]);
  });

  it("shows a step the plan waits at, once the reply has ended, as to do", () => {
    renderMessage({ content: "I've done as much as I can.", plan: plan(2, false) });
    expect(stepStates()[1]).toBe(`${planStepToDo}${TASKS[1]}`);
  });

  it("marks every step done once the last has run", () => {
    renderMessage({ content: "Done.", plan: plan(3, true) });
    expect(stepStates()).toEqual(TASKS.map((task) => `${planStepDone}${task}`));
  });

  it("shows a plan made before its first step as all to do", () => {
    renderMessage({ content: "", isTyping: true, plan: plan(0, false) });
    expect(stepStates()).toEqual(TASKS.map((task) => `${planStepToDo}${task}`));
  });

  it("leaves the running step's status to the plan", () => {
    renderMessage({
      content: "",
      isTyping: true,
      plan: plan(1, false),
      stepLabel: "Working on your course design…",
    });
    expect(screen.queryByText("Working on your course design…")).not.toBeInTheDocument();
    expect(screen.queryByText(composeEn.compose.working)).not.toBeInTheDocument();
  });
});

describe("AssistantMessage — the running step without a plan", () => {
  it("says what the running step is doing while the reply is written", () => {
    renderMessage({ content: "", isTyping: true, stepLabel: "Working on your course design…" });
    expect(screen.getByRole("status")).toHaveTextContent("Working on your course design…");
    expect(screen.queryByText(composeEn.compose.working)).not.toBeInTheDocument();
  });

  describe("how long the step has run", () => {
    afterEach(() => vi.useRealTimers());

    it("says nothing in the first minute", () => {
      vi.useFakeTimers();
      renderMessage({ content: "", isTyping: true, stepLabel: "Checking the plan…" });
      act(() => vi.advanceTimersByTime(50_000));
      expect(screen.getByRole("status")).toHaveTextContent(/^Checking the plan…$/);
    });

    it("counts the minutes beside the status, whatever the status says", () => {
      vi.useFakeTimers();
      const { rerender } = renderMessage({
        content: "",
        isTyping: true,
        stepLabel: "Checking the plan…",
      });
      act(() => vi.advanceTimersByTime(4 * 60_000 + 5_000));
      expect(screen.getByRole("status")).toHaveTextContent("Checking the plan… · 4 min");

      rerender(
        <NextIntlClientProvider
          locale="en"
          timeZone="UTC"
          messages={{ compose: composeEn.compose }}
        >
          <AssistantMessage
            message={makeMessage({ content: "", isTyping: true, stepLabel: "Fixing the plan…" })}
            {...defaultProps}
          />
        </NextIntlClientProvider>,
      );
      expect(screen.getByRole("status")).toHaveTextContent("Fixing the plan… · 4 min");
    });
  });

  it("shows no plan for a reply without one", () => {
    renderMessage({ content: "Here is the lesson." });
    expect(
      screen.queryByRole("list", { name: composeEn.compose.planTitle }),
    ).not.toBeInTheDocument();
  });
});

describe("AssistantMessage — files not used in full", () => {
  it("says how much of a pruned file is used", () => {
    renderMessage({ prunedFileUsages: [{ name: "notes.txt", retained_percent: 60 }] });
    expect(
      screen.getByText(
        'Only the first 60% of "notes.txt" is used; the rest was dropped because this conversation\'s files are over the limit.',
      ),
    ).toBeInTheDocument();
  });

  it("says a dropped file is not used", () => {
    renderMessage({ prunedFileUsages: [{ name: "week2.txt", retained_percent: 0 }] });
    expect(
      screen.getByText(
        '"week2.txt" is not used because this conversation\'s files are over the limit.',
      ),
    ).toBeInTheDocument();
  });

  it("says nothing for a reply that used every file in full", () => {
    renderMessage();
    expect(screen.queryByText(/over the limit/)).not.toBeInTheDocument();
  });
});

describe("AssistantMessage — proposed call", () => {
  const question =
    "Shall I make this change?\n\n" +
    createProposedCallMarkdown("delete_page", '{\n  "page_url": "intro"\n}') +
    "\n\n```options single\nConfirm\nCancel\n```";

  it("collapses a proposed call under its tool's name", () => {
    renderMessage({ content: question });

    const summary = screen.getByText("delete_page");
    const details = summary.closest("details");
    expect(summary.tagName).toBe("SUMMARY");
    expect(details).not.toHaveAttribute("open");
    expect(details).toHaveTextContent('"page_url": "intro"');
  });

  it("leaves any other code block as it is", () => {
    renderMessage({ content: "```python\nprint(1)\n```" });

    expect(screen.getByText("print(1)").closest("details")).toBeNull();
  });

  describe("with a view for the tool", () => {
    afterEach(clearProposedCallViews);
    const registerView = (answersForItself: boolean, toolName = "delete_page") =>
      registerProposedCallView({
        toolName,
        load: async () => ({ default: () => <p>delete page view</p> }),
        answersForItself,
      });

    it("hides the reply's options when the proposed call's view answers for itself", async () => {
      registerView(true);
      renderMessage({ content: question });

      expect(await screen.findByText("delete page view")).toBeInTheDocument();
      expect(screen.queryByRole("radio", { name: "Confirm" })).not.toBeInTheDocument();
    });

    it("keeps the reply's options when the proposed call's view does not answer for itself", async () => {
      registerView(false);
      renderMessage({ content: question });

      expect(await screen.findByText("delete page view")).toBeInTheDocument();
      expect(screen.getByRole("radio", { name: "Confirm" })).toBeInTheDocument();
    });

    it("keeps the reply's options for a proposed call without a view", () => {
      renderMessage({ content: question });

      expect(screen.getByRole("radio", { name: "Confirm" })).toBeInTheDocument();
    });

    it("keeps the reply's options when the view's plugin is switched off", () => {
      registerView(true);
      usablePlugins.delete(TEST_PLUGIN);
      renderMessage({ content: question });

      expect(screen.getByRole("radio", { name: "Confirm" })).toBeInTheDocument();
    });

    it("keeps the reply's options when the proposed call's arguments are not a JSON object", () => {
      registerView(true);
      renderMessage({ content: question.replace('{\n  "page_url": "intro"\n}', "not json") });

      expect(screen.getByRole("radio", { name: "Confirm" })).toBeInTheDocument();
    });

    describe("the answer the view is given", () => {
      const showAnswer = ({ answer }: { answer?: string }) => (
        <p>{`answer: ${answer ?? "none"}`}</p>
      );
      const registerAnswerView = () =>
        registerProposedCallView({
          toolName: "delete_page",
          load: async () => ({ default: showAnswer }),
          answersForItself: true,
        });

      it("is the option the author chose once they replied", async () => {
        registerAnswerView();
        renderWithIntl(
          <AssistantMessage
            message={makeMessage({ content: question })}
            {...defaultProps}
            reply={"Cancel"}
          />,
          { compose: composeEn.compose },
        );

        expect(await screen.findByText("answer: Cancel")).toBeInTheDocument();
      });

      it("is absent while the author has not replied", async () => {
        registerAnswerView();
        renderMessage({ content: question });

        expect(await screen.findByText("answer: none")).toBeInTheDocument();
      });
    });

    it("keeps the reply's options when the view fails to load", async () => {
      vi.spyOn(console, "error").mockImplementation(() => {});
      registerProposedCallView({
        toolName: "delete_page",
        load: () => Promise.reject(new Error("chunk")),
        answersForItself: true,
      });
      renderMessage({ content: question });

      expect(await screen.findByText("delete_page")).toBeInTheDocument();
      expect(screen.getByRole("radio", { name: "Confirm" })).toBeInTheDocument();
      vi.restoreAllMocks();
    });

    it("keeps the reply's options while the view loads", () => {
      registerProposedCallView({
        toolName: "delete_page",
        load: () => new Promise(() => {}),
        answersForItself: true,
      });
      renderMessage({ content: question });

      expect(screen.getByRole("radio", { name: "Confirm" })).toBeInTheDocument();
    });
  });
});

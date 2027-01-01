import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, within } from "@testing-library/react";

import { renderWithIntl } from "@/lib/testing/intl";
import CoursePreview from "@/plugins/storyboard/src/components/ui/CoursePreview";
import { getChangeSet } from "@/plugins/storyboard/src/client";
import type { ChangeSetPreview } from "@/plugins/storyboard/src/client";
import en from "@/plugins/storyboard/src/i18n/en.json";

vi.mock("@/lib/auth/hooks", () => ({ useAuth: () => ({ token: "tok" }) }));
vi.mock("@/plugins/storyboard/src/client", () => ({ getChangeSet: vi.fn() }));

type Change = ChangeSetPreview["changes"][number];
type Problem = NonNullable<Change["problem"]>;

const ANSWERS_ARE_LOST = "Answers are lost";

function createChange(overrides: Partial<Change> & Pick<Change, "node_key" | "kind">): Change {
  return { action: "add", files: [], ...overrides };
}

function createProblem(overrides: Partial<Problem> & Pick<Problem, "kind" | "stem_html">): Problem {
  return { answers: [], hints_html: [], items: [], options: [], zones: [], ...overrides };
}

function createPreview(overrides: Partial<ChangeSetPreview> = {}): ChangeSetPreview {
  return {
    id: 7,
    kind: "create",
    status: "proposed",
    destination_lms: "Open edX",
    course_key: null,
    studio_url: null,
    decisions: {},
    block_statuses: {},
    course_title: null,
    course_run: null,
    module_count: 0,
    modules_written: 0,
    questions: [],
    review_groups: [],
    outline: {
      writer: "openedx",
      storyboard_revisions: [],
      sections: [],
      flags: [],
      instructions: [{ element_id: "5.1", instructs: "Keep the lessons in this order" }],
      settings: {
        title: { element_id: "1.1" },
        short_description: [],
        overview: [],
      },
    },
    element_texts: {
      "1.1": "Intro to Chess",
      "3.1": "Rooks sit in corners",
      "5.1": "Please keep the lessons in this order",
    },
    changes: [
      createChange({
        node_key: "course",
        kind: "course_details",
        course_details: {
          start: { value: "2027-01-10T09:00:00+05:00", source_text: "Starts 10 January, 9am PKT" },
          pacing: "self_paced",
          pacing_source_text: "Learn at your own pace",
          language: { value: "English", source_text: "Taught in English" },
        },
      }),
      createChange({ node_key: "s1", kind: "section", title: "Opening", position: 0 }),
      createChange({
        node_key: "ss1",
        kind: "subsection",
        title: "Basics",
        parent_key: "s1",
        position: 0,
      }),
      createChange({
        node_key: "u1",
        kind: "unit",
        title: "Pieces",
        parent_key: "ss1",
        position: 0,
      }),
      createChange({
        node_key: "t1",
        kind: "text",
        title: "Knights",
        parent_key: "u1",
        position: 0,
        html: "<p>Knights <strong>jump</strong> over pieces</p>",
      }),
      createChange({
        node_key: "p1",
        kind: "problem",
        title: "Which piece jumps?",
        parent_key: "u1",
        position: 1,
        problem: createProblem({
          kind: "single_select",
          stem_html: "<p>Which piece jumps?</p>",
          options: [
            {
              text: "Knight",
              html: "<p>Knight</p>",
              correct: true,
              correct_source_text: "Answer: the knight",
              feedback_html: "<p>Well done</p>",
            },
            { text: "Bishop", html: "<p>Bishop</p>", correct: false, feedback_html: null },
          ],
          hints_html: ["<p>Think of the horse</p>"],
          explanation_html: "<p>Only knights jump</p>",
          weight: { value: 2, source_text: "worth 2 points" },
          attempts: { value: 3, source_text: "three tries" },
          show_answer: "after_all_attempts",
        }),
      }),
      createChange({
        node_key: "grading",
        kind: "grading_policy",
        grading: {
          assignment_types: [
            { name: "Homework", weight: 40, weight_source_text: "Homework is 40%", drop_count: 1 },
          ],
          cutoffs: [{ label: "Pass", minimum: 60, minimum_source_text: "60 to pass" }],
        },
      }),
    ],
    flags: [
      {
        kind: "missing",
        severity: "review_later",
        message: "No due date for the unit",
        references: [{ element_id: "3.1" }],
        node_key: "u1",
      },
      { kind: "ambiguous", severity: "review_later", message: ANSWERS_ARE_LOST, references: [] },
    ],
    ...overrides,
  };
}

function renderPreview(args: Record<string, unknown> = { change_set_id: 7 }) {
  return renderWithIntl(
    <CoursePreview args={args} interactive options={["Confirm", "Cancel"]} onAnswer={vi.fn()} />,
    en,
  );
}

function reply(preview: ChangeSetPreview) {
  vi.mocked(getChangeSet).mockResolvedValue(preview);
}

beforeEach(() => {
  vi.mocked(getChangeSet).mockReset();
});

describe("CoursePreview", () => {
  it("loads the change set the call names, with the signed-in token", async () => {
    reply(createPreview());
    renderPreview();

    expect(screen.getByText("Loading the preview…")).toBeInTheDocument();
    await screen.findByText("Course preview");
    expect(getChangeSet).toHaveBeenCalledWith("tok", 7);
  });

  it("names the LMS the course is built in", async () => {
    reply(createPreview());
    renderPreview();

    expect(await screen.findByText("Builds the course in Open edX")).toBeInTheDocument();
  });

  it("shows the course title", async () => {
    reply(createPreview());
    renderPreview();

    expect(await screen.findByRole("heading", { name: "Intro to Chess" })).toBeInTheDocument();
  });

  it("shows the part of the title element the course is created with", async () => {
    const preview = createPreview();
    preview.outline.settings.title = { element_id: "1.1", excerpt: "Intro to Chess" };
    preview.element_texts["1.1"] = "Course: Intro to Chess (draft)";
    reply(preview);
    renderPreview();

    expect(await screen.findByRole("heading", { name: "Intro to Chess" })).toBeInTheDocument();
    expect(screen.queryByText("Course: Intro to Chess (draft)")).toBeNull();
  });

  it("shows the whole title element when no excerpt is cited", async () => {
    const preview = createPreview();
    preview.element_texts["1.1"] = "Course: Intro to Chess (draft)";
    reply(preview);
    renderPreview();

    expect(
      await screen.findByRole("heading", { name: "Course: Intro to Chess (draft)" }),
    ).toBeInTheDocument();
  });

  it("says the course is untitled when the title element has no text", async () => {
    const preview = createPreview();
    preview.outline.settings.title = { element_id: "9.9" };
    reply(preview);
    renderPreview();

    expect(await screen.findByRole("heading", { name: "Untitled" })).toBeInTheDocument();
  });

  it("shows the outline with each component's text", async () => {
    reply(createPreview());
    renderPreview();

    const outline = within(await screen.findByRole("region", { name: "Outline" }));
    expect(outline.getByText("Opening")).toBeInTheDocument();
    expect(outline.getByText("Basics")).toBeInTheDocument();
    expect(outline.getByText("Pieces")).toBeInTheDocument();
    expect(outline.getByText("jump").tagName).toBe("STRONG");
  });

  it("orders the outline by position", async () => {
    const preview = createPreview();
    preview.changes.push(
      createChange({ node_key: "s0", kind: "section", title: "Zero first", position: 1 }),
    );
    preview.changes[1].position = 2;
    reply(preview);
    renderPreview();

    const outline = within(await screen.findByRole("region", { name: "Outline" }));
    const titles = outline.getAllByText(/^(Zero first|Opening)$/).map((node) => node.textContent);
    expect(titles).toEqual(["Zero first", "Opening"]);
  });

  it("shows a section's release and a subsection's due date and grading with their sources", async () => {
    const preview = createPreview();
    preview.changes[1].schedule = {
      start: { value: "2027-02-01T08:00:00Z", source_text: "Opens on 1 February" },
    };
    preview.changes[2].schedule = {
      due: { value: "2027-03-01T17:30:00+05:00", source_text: "Due 1 March, 5:30pm" },
      graded_as: { value: "Homework", source_text: "Counts as homework" },
    };
    reply(preview);
    renderPreview();

    const section = (await screen.findByText("Opening")).closest("li")!;
    expect(within(section).getByText(/Released: Feb 1, 2027, 8:00\sAM UTC/)).toBeInTheDocument();
    expect(within(section).getByText("from: Opens on 1 February")).toBeInTheDocument();
    const subsection = screen.getByText("Basics").closest("li")!;
    expect(
      within(subsection).getByText(/Due: Mar 1, 2027, 5:30\sPM UTC\+05:00/),
    ).toBeInTheDocument();
    expect(within(subsection).getByText("from: Due 1 March, 5:30pm")).toBeInTheDocument();
    expect(within(subsection).getByText("Graded as: Homework")).toBeInTheDocument();
    expect(within(subsection).getByText("from: Counts as homework")).toBeInTheDocument();
  });

  it("shows no schedule for a node without one", async () => {
    reply(createPreview());
    renderPreview();

    await screen.findByText("Opening");
    expect(screen.queryByText(/Released:/)).toBeNull();
    expect(screen.queryByText(/Graded as:/)).toBeNull();
  });

  it("labels each node with its kind", async () => {
    const preview = createPreview();
    preview.changes.push(
      createChange({
        node_key: "v1",
        kind: "video",
        title: "Watch",
        parent_key: "u1",
        position: 2,
        html: '<iframe src="https://www.youtube.com/embed/abc" title="Watch"></iframe>',
      }),
    );
    reply(preview);
    renderPreview();

    const outline = within(await screen.findByRole("region", { name: "Outline" }));
    expect(outline.getByText("Section", { selector: "span" })).toBeInTheDocument();
    expect(outline.getByText("Subsection", { selector: "span" })).toBeInTheDocument();
    expect(outline.getByText("Unit", { selector: "span" })).toBeInTheDocument();
    expect(outline.getByText("Text", { selector: "span" })).toBeInTheDocument();
    expect(outline.getByText("Video", { selector: "span" })).toBeInTheDocument();
    expect(outline.getByText("Problem", { selector: "span" })).toBeInTheDocument();
  });

  it("shows the kind of each problem", async () => {
    reply(createPreview());
    renderPreview();

    expect(await screen.findByText("Problem type: Single select")).toBeInTheDocument();
  });

  it("shows which zone each drag and drop item goes in", async () => {
    const preview = createPreview();
    preview.changes.push(
      createChange({
        node_key: "p3",
        kind: "problem",
        title: "Sort",
        parent_key: "u1",
        position: 2,
        problem: createProblem({
          kind: "drag_and_drop",
          stem_html: "<p>Place the pieces</p>",
          zones: [
            { key: "centre", title: "Centre" },
            { key: "edge", title: "Edge" },
          ],
          items: [
            { text: "Knight", zone_keys: ["centre"] },
            { text: "Rook", zone_keys: ["centre", "edge"] },
          ],
        }),
      }),
    );
    reply(preview);
    renderPreview();

    expect(await screen.findByText("Problem type: Drag and drop")).toBeInTheDocument();
    expect(screen.getByText("Knight → Centre")).toBeInTheDocument();
    expect(screen.getByText("Rook → Centre and Edge")).toBeInTheDocument();
  });

  it("shows a problem's options with the correct answer and feedback", async () => {
    reply(createPreview());
    renderPreview();

    const knight = (await screen.findByText("Knight")).closest("li")!;
    expect(within(knight).getByText("Correct answer")).toBeInTheDocument();
    expect(within(knight).getByText("from: Answer: the knight")).toBeInTheDocument();
    expect(within(knight).getByText("Well done")).toBeInTheDocument();
    const bishop = screen.getByText("Bishop").closest("li")!;
    expect(within(bishop).queryByText("Correct answer")).toBeNull();
  });

  it("shows a problem's hints, explanation, weight, attempts and show-answer rule", async () => {
    reply(createPreview());
    renderPreview();

    expect(await screen.findByText("Think of the horse")).toBeInTheDocument();
    expect(screen.getByText("Only knights jump")).toBeInTheDocument();
    expect(screen.getByText("Weight: 2")).toBeInTheDocument();
    expect(screen.getByText("from: worth 2 points")).toBeInTheDocument();
    expect(screen.getByText("Attempts: 3")).toBeInTheDocument();
    expect(screen.getByText("Show answer: After all attempts")).toBeInTheDocument();
  });

  it("shows the accepted answers and the tolerance of an input problem", async () => {
    const preview = createPreview();
    preview.changes.push(
      createChange({
        node_key: "p2",
        kind: "problem",
        title: "Square root",
        parent_key: "u1",
        position: 2,
        problem: createProblem({
          kind: "numerical_input",
          stem_html: "<p>Root of 16?</p>",
          answers: [{ text: "4" }, { text: "four" }],
          tolerance: "0.5",
          tolerance_source_text: "give or take 0.5",
        }),
      }),
    );
    reply(preview);
    renderPreview();

    expect(await screen.findByText("Accepted answers")).toBeInTheDocument();
    expect(screen.getByText("four")).toBeInTheDocument();
    expect(screen.getByText("Tolerance: 0.5")).toBeInTheDocument();
    expect(screen.getByText("from: give or take 0.5")).toBeInTheDocument();
  });

  it("shows each setting with the text it was read from", async () => {
    reply(createPreview());
    renderPreview();

    const settings = within(await screen.findByRole("region", { name: "Course settings" }));
    expect(settings.getByText("from: Starts 10 January, 9am PKT")).toBeInTheDocument();
    expect(settings.getByText("Language: English")).toBeInTheDocument();
    expect(settings.getByText("from: Taught in English")).toBeInTheDocument();
    expect(settings.getByText("Pacing: Self-paced")).toBeInTheDocument();
    expect(settings.getByText("from: Learn at your own pace")).toBeInTheDocument();
  });

  it("shows a date with its time zone", async () => {
    reply(createPreview());
    renderPreview();

    const settings = within(await screen.findByRole("region", { name: "Course settings" }));
    expect(settings.getByText(/9:00 AM/)).toHaveTextContent("UTC+05:00");
  });

  it("shows the grading policy", async () => {
    reply(createPreview());
    renderPreview();

    const grading = within(await screen.findByRole("region", { name: "Grading" }));
    expect(grading.getByText("Homework: 40% of the grade")).toBeInTheDocument();
    expect(grading.getByText("Drops the lowest score")).toBeInTheDocument();
    expect(grading.getByText("Pass: 60% or more")).toBeInTheDocument();
    expect(grading.getByText("from: Homework is 40%")).toBeInTheDocument();
    expect(grading.getByText("from: 60 to pass")).toBeInTheDocument();
  });

  it("lists the elements read as instructions to Sparkth", async () => {
    reply(createPreview());
    renderPreview();

    const instructions = within(
      await screen.findByRole("region", { name: "Read as instructions to Sparkth" }),
    );
    expect(instructions.getByText("Please keep the lessons in this order")).toBeInTheDocument();
    expect(instructions.getByText("Keep the lessons in this order")).toBeInTheDocument();
  });

  it("lists every flag and marks what was left out", async () => {
    reply(createPreview());
    renderPreview();

    const flags = within(await screen.findByRole("region", { name: "Flags to review" }));
    const missing = flags.getByText("No due date for the unit").closest("li")!;
    expect(within(missing).getByText("Missing")).toBeInTheDocument();
    expect(within(missing).getByText("Rooks sit in corners")).toBeInTheDocument();
    expect(within(missing).getByText("Left out of the course")).toBeInTheDocument();
    const ambiguous = flags.getByText(ANSWERS_ARE_LOST).closest("li")!;
    expect(within(ambiguous).getByText("Ambiguous")).toBeInTheDocument();
    expect(within(ambiguous).queryByText("Left out of the course")).toBeNull();
  });

  it("lists a flag once even when the outline carries it too", async () => {
    const preview = createPreview();
    preview.outline.flags = preview.flags;
    reply(preview);
    renderPreview();

    expect(await screen.findAllByText(ANSWERS_ARE_LOST)).toHaveLength(1);
  });

  it("says there are no flags when there are none", async () => {
    reply(createPreview({ flags: [] }));
    renderPreview();

    expect(await screen.findByText("No flags.")).toBeInTheDocument();
  });

  it("shows no status before the course is created", async () => {
    reply(createPreview());
    renderPreview();

    await screen.findByText("Course preview");
    expect(screen.queryByText("Written, not verified")).toBeNull();
    expect(screen.queryByText("Failed")).toBeNull();
  });

  it("shows how each block stands once the course is created", async () => {
    reply(
      createPreview({
        status: "partly_applied",
        block_statuses: {
          s1: "applied",
          ss1: "differs",
          t1: "not_verified",
          p1: "failed",
        },
      }),
    );
    renderPreview();

    const outline = within(await screen.findByRole("region", { name: "Outline" }));
    expect(
      within(outline.getByText("Opening").closest("li")!).getAllByText("Created")[0],
    ).toBeInTheDocument();
    expect(outline.getByText("Created, differs from the plan")).toBeInTheDocument();
    expect(outline.getByText("Written, not verified")).toBeInTheDocument();
    expect(outline.getByText("Failed")).toBeInTheDocument();
  });

  it("says the preview couldn't be loaded when the request fails", async () => {
    vi.mocked(getChangeSet).mockRejectedValue(new Error("boom"));
    renderPreview();

    expect(await screen.findByRole("alert")).toHaveTextContent("The preview couldn't be loaded.");
  });

  it("says the preview couldn't be loaded when the call names no change set", async () => {
    renderPreview({ change_set_id: "7" });

    expect(await screen.findByRole("alert")).toHaveTextContent("The preview couldn't be loaded.");
    expect(getChangeSet).not.toHaveBeenCalled();
  });
});

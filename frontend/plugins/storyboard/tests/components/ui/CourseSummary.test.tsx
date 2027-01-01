import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import type { ReactElement } from "react";

import { IntlTestProvider, renderWithIntl } from "@/lib/testing/intl";
import CourseSummary from "@/plugins/storyboard/src/components/ui/CourseSummary";
import { getChangeSet } from "@/plugins/storyboard/src/client";
import type { ChangeSetPreview } from "@/plugins/storyboard/src/client";
import en from "@/plugins/storyboard/src/i18n/en.json";
import es from "@/plugins/storyboard/src/i18n/es.json";
import fr from "@/plugins/storyboard/src/i18n/fr.json";

vi.mock("@/lib/auth/hooks", () => ({ useAuth: () => ({ token: "tok" }) }));
vi.mock("@/plugins/storyboard/src/client", () => ({ getChangeSet: vi.fn() }));

const CATALOGS = { en, es, fr };
const OPTIONS = ["Confirm", "Cancel"];
const POLL_EVERY_MS = 5_000;

type Question = ChangeSetPreview["questions"][number];
type ReviewItem = ChangeSetPreview["review_groups"][number]["items"][number];
type UnsettledPart = ChangeSetPreview["unsettled_parts"][number];

function createQuestion(message: string): Question {
  return { kind: "missing", severity: "critical", message, references: [] };
}

function createItem(message: string, unit: string | null = null): ReviewItem {
  return { unit, message };
}

function createPart(
  kind: string,
  status: UnsettledPart["status"],
  title: string | null = null,
  unitTitle: string | null = null,
): UnsettledPart {
  return { title, unit_title: unitTitle, kind, status };
}

function createSummary(overrides: Partial<ChangeSetPreview> = {}): ChangeSetPreview {
  return {
    id: 7,
    kind: "create",
    status: "proposed",
    destination_lms: "Open edX",
    course_key: null,
    studio_url: null,
    unsettled_parts: [],
    course_title: "Intro to Chess",
    course_run: "2027_T1",
    module_count: 3,
    modules_written: 0,
    questions: [],
    review_groups: [],
    flags: [],
    ...overrides,
  };
}

function createView(answer?: string): ReactElement {
  return (
    <CourseSummary
      args={{ change_set_id: 7 }}
      interactive
      options={OPTIONS}
      answer={answer}
      onAnswer={vi.fn()}
    />
  );
}

function renderSummary(answer?: string): ReturnType<typeof renderWithIntl> {
  return renderWithIntl(createView(answer), en);
}

/** The card under a provider that stays the same across renders, so that a re-render keeps it mounted. */
function withIntl(answer?: string): ReactElement {
  return <IntlTestProvider messages={en}>{createView(answer)}</IntlTestProvider>;
}

function reply(...summaries: ChangeSetPreview[]) {
  const mocked = vi.mocked(getChangeSet);
  summaries.forEach((summary, index) => {
    if (index === summaries.length - 1) mocked.mockResolvedValue(summary);
    else mocked.mockResolvedValueOnce(summary);
  });
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.mocked(getChangeSet).mockReset();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("CourseSummary", () => {
  it("shows the course, LMS, run and module count and no section, unit or instruction", async () => {
    reply(createSummary());
    renderSummary();

    expect(await screen.findByRole("heading", { name: "Intro to Chess" })).toBeInTheDocument();
    expect(getChangeSet).toHaveBeenCalledWith("tok", 7);
    expect(screen.getByText("Builds in Open edX")).toBeInTheDocument();
    expect(screen.getByText("Run 2027_T1")).toBeInTheDocument();
    expect(screen.getByText("3 modules")).toBeInTheDocument();
    expect(screen.queryByText("Opening moves")).toBeNull();
    expect(screen.queryByText("Basics")).toBeNull();
    expect(screen.queryByText("Pieces")).toBeNull();
    expect(screen.queryByText("Please keep the lessons in this order")).toBeNull();
    expect(screen.queryByText("Keep the lessons in this order")).toBeNull();
  });

  it("leaves out the run when the course has none and says one module in the singular", async () => {
    reply(createSummary({ course_run: null, module_count: 1 }));
    renderSummary();

    expect(await screen.findByText("1 module")).toBeInTheDocument();
    expect(screen.queryByText(/^Run /)).toBeNull();
  });

  it("links to the course in Studio in a new tab when the course has an address", async () => {
    reply(
      createSummary({
        status: "building",
        course_key: "course-v1:Edly+CH101+2027_T1",
        studio_url: "https://studio.example.com/course/course-v1:Edly+CH101+2027_T1",
      }),
    );
    renderSummary("Confirm");

    const link = await screen.findByRole("link", { name: "Open in Studio (opens in a new tab)" });
    expect(link).toHaveAttribute(
      "href",
      "https://studio.example.com/course/course-v1:Edly+CH101+2027_T1",
    );
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("keeps the Studio link when the build went stale", async () => {
    reply(createSummary({ status: "stale", studio_url: "https://studio.example.com/course/c1" }));
    renderSummary("Confirm");

    expect(
      await screen.findByRole("link", { name: "Open in Studio (opens in a new tab)" }),
    ).toHaveAttribute("href", "https://studio.example.com/course/c1");
  });

  it("shows no Studio link while the course has no address", async () => {
    reply(createSummary());
    renderSummary();

    await screen.findByText("3 modules");
    expect(screen.queryByRole("link", { name: "Open in Studio (opens in a new tab)" })).toBeNull();
  });

  it("shows no progress before the course is built", async () => {
    reply(createSummary());
    renderSummary();

    await screen.findByText("3 modules");
    expect(screen.queryByText(/modules written/)).toBeNull();
  });

  it("shows how many modules are written while the course is built", async () => {
    reply(createSummary({ status: "building", modules_written: 2 }));
    renderSummary("Confirm");

    expect(await screen.findByText("2 of 3 modules written")).toBeInTheDocument();
  });

  it("shows the critical questions", async () => {
    reply(
      createSummary({
        status: "building",
        modules_written: 1,
        questions: [
          createQuestion("Which grading scheme applies?"),
          createQuestion("Is the final exam graded?"),
        ],
      }),
    );
    renderSummary("Confirm");

    const title = await screen.findByText("Sparkth needs your answers to go on");
    expect(title).toBeInTheDocument();
    expect(screen.getByText("Which grading scheme applies?")).toBeInTheDocument();
    expect(screen.getByText("Is the final exam graded?")).toBeInTheDocument();
  });

  it("shows no questions title when there are no questions", async () => {
    reply(createSummary({ status: "building", modules_written: 1 }));
    renderSummary("Confirm");

    await screen.findByText("1 of 3 modules written");
    expect(screen.queryByText("Sparkth needs your answers to go on")).toBeNull();
  });

  it("lists the review-later flags by module once the course is built, naming each unit", async () => {
    reply(
      createSummary({
        status: "applied",
        modules_written: 3,
        review_groups: [
          { module: null, title: null, items: [createItem("No start date given")] },
          {
            module: 2,
            title: "Openings",
            items: [createItem("The answer is missing", "Fork puzzle"), createItem("No due date")],
          },
          { module: 3, title: null, items: [createItem("Video link is private", "Endgames")] },
        ],
      }),
    );
    renderSummary("Confirm");

    expect(await screen.findByText("To review later")).toBeInTheDocument();
    const course = screen.getByRole("group", { name: "Course settings and front matter" });
    expect(within(course).getByText("No start date given")).toBeInTheDocument();
    const module = screen.getByRole("group", { name: "Module 2: Openings" });
    const items = within(module).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(within(items[0]).getByText("Fork puzzle")).toBeInTheDocument();
    expect(within(items[0]).getByText("The answer is missing")).toBeInTheDocument();
    expect(within(items[1]).getByText("No due date")).toBeInTheDocument();
    const untitled = screen.getByRole("group", { name: "Module 3" });
    expect(within(untitled).getByText("Endgames")).toBeInTheDocument();
  });

  it("keeps the full address in the link of a review item", async () => {
    const address = "https://cdn.example.com/files/Lesson%20Plan.pdf?v=2";
    reply(
      createSummary({
        status: "applied",
        review_groups: [
          {
            module: 2,
            title: "Openings",
            items: [createItem(`Check ${address}.`, "Fork puzzle")],
          },
        ],
      }),
    );
    renderSummary("Confirm");

    const link = await screen.findByRole("link", { name: "Lesson Plan.pdf" });
    expect(link).toHaveAttribute("href", address);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(link.closest("li")).toHaveTextContent("Fork puzzle Check Lesson Plan.pdf.");
    expect(screen.queryByText(address, { exact: false })).toBeNull();
  });

  it("labels a link in a question by its host when it has no file name", async () => {
    const address = "https://docs.google.com/document/d/1AbC/edit";
    reply(
      createSummary({
        status: "building",
        questions: [createQuestion(`Is ${address} the final draft?`)],
      }),
    );
    renderSummary("Confirm");

    const link = await screen.findByRole("link", { name: "docs.google.com" });
    expect(link).toHaveAttribute("href", address);
    expect(link.closest("li")).toHaveTextContent("Is docs.google.com the final draft?");
  });

  it("lists the review-later flags of a partly applied course", async () => {
    reply(
      createSummary({
        status: "partly_applied",
        review_groups: [{ module: 1, title: "Start", items: [createItem("Unclear date")] }],
      }),
    );
    renderSummary("Confirm");

    expect(await screen.findByText("Unclear date")).toBeInTheDocument();
  });

  it("names the parts of a partly applied course that were not created, changed or not verified", async () => {
    reply(
      createSummary({
        status: "partly_applied",
        unsettled_parts: [
          createPart("unit", "failed", "Pieces"),
          createPart("video", "differs"),
          createPart("problem", "not_verified", "Quiz 1"),
        ],
      }),
    );
    renderSummary("Confirm");

    await screen.findByText("1 part was not created: Pieces");
    const note = within(screen.getByRole("status"));
    expect(note.getByText("1 part was not created: Pieces")).toBeInTheDocument();
    expect(note.getByText("1 part was changed by Studio: Video")).toBeInTheDocument();
    expect(note.getByText("1 part could not be verified: Quiz 1")).toBeInTheDocument();
    expect(note.queryByText(/Welcome/)).toBeNull();
  });

  it("counts several parts and lists every title", async () => {
    reply(
      createSummary({
        status: "partly_applied",
        unsettled_parts: [
          createPart("unit", "failed", "Pieces"),
          createPart("unit", "failed", "Endgames"),
        ],
      }),
    );
    renderSummary("Confirm");

    expect(
      await screen.findByText("2 parts were not created: Pieces and Endgames"),
    ).toBeInTheDocument();
  });

  // A course is partly applied only when a part has no block, so a differing or unverified part
  // alone leaves it applied.
  it.each<[UnsettledPart["status"], ChangeSetPreview["status"], string]>([
    ["differs", "applied", "1 part was changed by Studio: Pieces"],
    ["not_verified", "applied", "1 part could not be verified: Pieces"],
    ["failed", "partly_applied", "1 part was not created: Pieces"],
  ])("shows a %s part of a course that is %s", async (status, courseStatus, text) => {
    reply(
      createSummary({
        status: courseStatus,
        unsettled_parts: [createPart("unit", status, "Pieces")],
      }),
    );
    renderSummary("Confirm");

    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  it("shows no note for an applied course whose every part is verified", async () => {
    reply(
      createSummary({
        status: "applied",
        modules_written: 3,
      }),
    );
    renderSummary("Confirm");

    expect(await screen.findByText("3 of 3 modules written")).toBeInTheDocument();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("names an untitled component by its kind and its unit", async () => {
    reply(
      createSummary({
        status: "applied",
        unsettled_parts: [
          createPart("video", "differs", null, "Pieces"),
          createPart("video", "differs", null, "Endgames"),
          createPart("course_details", "differs"),
          createPart("grading_policy", "differs"),
        ],
      }),
    );
    renderSummary("Confirm");

    expect(
      await screen.findByText(
        "4 parts were changed by Studio: Video in Pieces, Video in Endgames, Course details, and Grading policy",
      ),
    ).toBeInTheDocument();
  });

  it.each<["en" | "es" | "fr", string]>([
    [
      "en",
      "8 parts were changed by Studio: Section, Subsection, Unit, Text in Pieces, Video in Pieces, Problem in Pieces, Course details, and Grading policy",
    ],
    [
      "es",
      "8 partes fueron modificadas por Studio: Sección, Subsección, Unidad, Texto en Pieces, Vídeo en Pieces, Problema en Pieces, Detalles del curso y Política de calificación",
    ],
    [
      "fr",
      "8 parties ont été modifiées par Studio : Section, Sous-section, Unité, Texte dans Pieces, Vidéo dans Pieces, Problème dans Pieces, Détails du cours et Politique de notation",
    ],
  ])("names every kind of part by a translated label in %s", async (locale, sentence) => {
    const components = ["text", "video", "problem"];
    const kinds = [
      "section",
      "subsection",
      "unit",
      ...components,
      "course_details",
      "grading_policy",
    ];
    reply(
      createSummary({
        status: "applied",
        unsettled_parts: kinds.map((kind) =>
          createPart(kind, "differs", null, components.includes(kind) ? "Pieces" : null),
        ),
      }),
    );
    render(
      <NextIntlClientProvider locale={locale} timeZone="UTC" messages={CATALOGS[locale]}>
        {createView("Confirm")}
      </NextIntlClientProvider>,
    );

    await screen.findByText("Intro to Chess");
    const note = screen.getByRole("status");
    expect(note).toHaveTextContent(sentence);
    expect(note).not.toHaveTextContent("_");
  });

  it("names the parts a stale build did not create", async () => {
    reply(
      createSummary({
        status: "stale",
        unsettled_parts: [createPart("unit", "failed", "Pieces")],
      }),
    );
    renderSummary("Confirm");

    expect(await screen.findByText("1 part was not created: Pieces")).toBeInTheDocument();
  });

  it("shows no parts while the course is still being built", async () => {
    reply(
      createSummary({
        status: "building",
        unsettled_parts: [createPart("unit", "failed", "Pieces")],
      }),
    );
    renderSummary("Confirm");

    expect(await screen.findByText("Intro to Chess")).toBeInTheDocument();
    expect(screen.queryByText(/was not created/)).toBeNull();
  });

  it("does not list the review-later flags before the course is built", async () => {
    reply(
      createSummary({
        status: "building",
        modules_written: 1,
        review_groups: [{ module: 1, title: "Start", items: [createItem("Unclear date")] }],
      }),
    );
    renderSummary("Confirm");

    await screen.findByText("1 of 3 modules written");
    expect(screen.queryByText("To review later")).toBeNull();
    expect(screen.queryByText("Unclear date")).toBeNull();
  });

  it("lists the review-later flags of the modules written before the build went stale", async () => {
    reply(
      createSummary({
        status: "stale",
        modules_written: 1,
        review_groups: [{ module: 1, title: "Start", items: [createItem("Unclear date")] }],
      }),
    );
    renderSummary("Confirm");

    expect(await screen.findByText("To review later")).toBeInTheDocument();
    expect(screen.getByText("Unclear date")).toBeInTheDocument();
  });

  it("says the storyboards changed when the build went stale", async () => {
    reply(createSummary({ status: "stale", modules_written: 1 }));
    renderSummary("Confirm");

    expect(
      await screen.findByText(
        "The storyboards changed while the course was built. The modules written so far are in Studio.",
      ),
    ).toBeInTheDocument();
  });

  it("polls while the approved course is built and stops once it is applied", async () => {
    vi.useFakeTimers();
    reply(
      createSummary({ status: "building", modules_written: 1 }),
      createSummary({ status: "building", modules_written: 2 }),
      createSummary({ status: "applied", modules_written: 3 }),
    );
    renderSummary("Confirm");

    await advance(0);
    expect(screen.getByText("1 of 3 modules written")).toBeInTheDocument();
    await advance(POLL_EVERY_MS);
    expect(screen.getByText("2 of 3 modules written")).toBeInTheDocument();
    await advance(POLL_EVERY_MS);
    expect(screen.getByText("3 of 3 modules written")).toBeInTheDocument();
    expect(getChangeSet).toHaveBeenCalledTimes(3);
    await advance(POLL_EVERY_MS * 3);
    expect(getChangeSet).toHaveBeenCalledTimes(3);
  });

  it("starts polling when the author confirms a proposal it already showed", async () => {
    vi.useFakeTimers();
    reply(
      createSummary({ status: "proposed" }),
      createSummary({ status: "building", modules_written: 1 }),
      createSummary({ status: "applied", modules_written: 3 }),
    );
    const { rerender } = render(withIntl());

    await advance(0);
    await advance(POLL_EVERY_MS);
    expect(getChangeSet).toHaveBeenCalledTimes(1);
    rerender(withIntl("Confirm"));
    await advance(0);
    expect(screen.getByText("1 of 3 modules written")).toBeInTheDocument();
    await advance(POLL_EVERY_MS);
    expect(screen.getByText("3 of 3 modules written")).toBeInTheDocument();
    await advance(POLL_EVERY_MS * 3);
    expect(getChangeSet).toHaveBeenCalledTimes(3);
  });

  it("stops polling once the card is unmounted", async () => {
    vi.useFakeTimers();
    reply(createSummary({ status: "building", modules_written: 1 }));
    const { unmount } = renderSummary("Confirm");

    await advance(0);
    unmount();
    await advance(POLL_EVERY_MS * 3);

    expect(getChangeSet).toHaveBeenCalledTimes(1);
  });

  it("keeps the last course it loaded and polls again when a poll fails", async () => {
    vi.useFakeTimers();
    vi.mocked(getChangeSet)
      .mockResolvedValueOnce(createSummary({ status: "building", modules_written: 1 }))
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValue(createSummary({ status: "applied", modules_written: 3 }));
    renderSummary("Confirm");

    await advance(0);
    await advance(POLL_EVERY_MS);
    expect(screen.getByText("1 of 3 modules written")).toBeInTheDocument();
    expect(screen.queryByText("The course couldn't be loaded.")).toBeNull();
    await advance(POLL_EVERY_MS);
    expect(screen.getByText("3 of 3 modules written")).toBeInTheDocument();
  });

  it("never polls a proposal the author cancelled", async () => {
    vi.useFakeTimers();
    reply(createSummary({ status: "proposed" }));
    renderSummary("Cancel");

    await advance(0);
    await advance(POLL_EVERY_MS * 3);

    expect(getChangeSet).toHaveBeenCalledTimes(1);
  });

  it("never polls a proposal the author has not answered", async () => {
    vi.useFakeTimers();
    reply(createSummary({ status: "proposed" }));
    renderSummary();

    await advance(0);
    await advance(POLL_EVERY_MS * 3);

    expect(getChangeSet).toHaveBeenCalledTimes(1);
  });

  it("polls a proposal the author approved until the build starts", async () => {
    vi.useFakeTimers();
    reply(
      createSummary({ status: "proposed" }),
      createSummary({ status: "building", modules_written: 0 }),
    );
    renderSummary("Confirm");

    await advance(0);
    await advance(POLL_EVERY_MS);

    expect(getChangeSet).toHaveBeenCalledTimes(2);
    expect(screen.getByText("0 of 3 modules written")).toBeInTheDocument();
  });

  it("loads an old change set and shows its module count", async () => {
    reply(
      createSummary({
        status: "applied",
        course_title: "Old course",
        course_run: null,
        module_count: 4,
        modules_written: 4,
        questions: [],
        review_groups: [],
      }),
    );
    renderSummary("Confirm");

    expect(await screen.findByRole("heading", { name: "Old course" })).toBeInTheDocument();
    expect(screen.getByText("4 modules")).toBeInTheDocument();
    expect(screen.getByText("4 of 4 modules written")).toBeInTheDocument();
    expect(screen.queryByText("To review later")).toBeNull();
  });

  it("says it is loading the course until it arrives", async () => {
    reply(createSummary());
    renderSummary();

    expect(screen.getByText("Loading the course…")).toBeInTheDocument();
    await screen.findByText("3 modules");
    expect(screen.queryByText("Loading the course…")).toBeNull();
  });

  it("says the course couldn't be loaded when the request fails", async () => {
    vi.mocked(getChangeSet).mockRejectedValue(new Error("boom"));
    renderSummary();

    expect(await screen.findByRole("alert")).toHaveTextContent("The course couldn't be loaded.");
  });

  it("says the course couldn't be loaded when the call names no change set", () => {
    renderWithIntl(
      <CourseSummary args={{}} interactive options={OPTIONS} onAnswer={vi.fn()} />,
      en,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("The course couldn't be loaded.");
    expect(getChangeSet).not.toHaveBeenCalled();
  });
});

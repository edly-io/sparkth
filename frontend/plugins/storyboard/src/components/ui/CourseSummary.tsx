"use client";

import { useFormatter, useTranslations } from "next-intl";
import { Fragment, useEffect, useState } from "react";
import type { ReactNode } from "react";

import { useAuth } from "@/lib/auth/hooks";
import { Card } from "@/lib/components/ui/Card";
import type { ProposedCallViewProps } from "@/plugins/compose/lib";
import { getChangeSet } from "@/plugins/storyboard/src/client";
import type { ChangeSetPreview } from "@/plugins/storyboard/src/client";
import { getLinkLabel, splitLinks } from "@/plugins/storyboard/src/links";

type ReviewGroup = ChangeSetPreview["review_groups"][number];
type Status = ChangeSetPreview["status"];
type UnsettledPart = ChangeSetPreview["unsettled_parts"][number];
type LoadState =
  | { status: "loading" }
  | { status: "failed" }
  | { status: "loaded"; summary: ChangeSetPreview };

/** How often the course is loaded again while the approved course is built. */
const POLL_EVERY_MS = 5_000;

/** The statuses in which the course may still change, so that it is loaded again while the author waits. */
const CHANGING_STATUSES: Status[] = ["proposed", "building"];

/** The statuses in which the course has been, or is being, written to the LMS. */
const WRITTEN_STATUSES: Status[] = ["building", "applied", "partly_applied", "stale"];

/** The statuses in which the course stopped being written, so its review-later flags are listed for the author. */
const REVIEWED_STATUSES: Status[] = ["applied", "partly_applied", "stale"];

/** The block statuses that need the author's attention, each with the text that says how many parts have it. */
const UNSETTLED_PARTS: {
  status: UnsettledPart["status"];
  message: "notCreated" | "differs" | "notVerified";
}[] = [
  { status: "failed", message: "notCreated" },
  { status: "differs", message: "differs" },
  { status: "not_verified", message: "notVerified" },
];

/**
 * The course a change set builds, as its card shows it.
 *
 * Loads the change set once. While `follow` is set it loads it again every few seconds, until the
 * course is no longer changing. A failed load is shown only when nothing was loaded before; later
 * failures keep what is shown and are tried again.
 */
function useCourseSummary(changeSetId: number | null, follow: boolean): LoadState {
  const { token } = useAuth();
  const [state, setState] = useState<LoadState>({ status: "loading" });

  useEffect(() => {
    if (!token || changeSetId === null) return;
    let current = true;
    let loaded = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = () => {
      const again = (wanted: boolean) => {
        if (current && follow && wanted) timer = setTimeout(load, POLL_EVERY_MS);
      };
      getChangeSet(token, changeSetId).then(
        (summary) => {
          if (!current) return;
          loaded = true;
          setState({ status: "loaded", summary });
          again(CHANGING_STATUSES.includes(summary.status));
        },
        () => {
          if (!current) return;
          setState((previous) => (loaded ? previous : { status: "failed" }));
          again(loaded);
        },
      );
    };
    load();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [token, changeSetId, follow]);

  return state;
}

/** A titled part of the card. */
function SummarySection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="text-sm font-semibold">{title}</h3>
      {children}
    </section>
  );
}

/** A message in which every `http` or `https` address is a link, in a new tab, under a short label. */
function LinkedMessage({ message }: { message: string }) {
  return (
    <>
      {splitLinks(message).map((part, index) =>
        part.url === undefined ? (
          <Fragment key={index}>{part.text}</Fragment>
        ) : (
          <a
            key={index}
            href={part.url}
            target="_blank"
            rel="noopener noreferrer"
            className="underline"
          >
            {getLinkLabel(part.url)}
          </a>
        ),
      )}
    </>
  );
}

/** The critical questions the author must answer before the build goes on. */
function QuestionsView({ questions }: { questions: ChangeSetPreview["questions"] }) {
  const t = useTranslations("storyboard.summary");
  return (
    <SummarySection title={t("questionsTitle")}>
      <ul className="list-disc space-y-1 pl-5 text-sm">
        {questions.map((question, index) => (
          <li key={index}>
            <LinkedMessage message={question.message} />
          </li>
        ))}
      </ul>
    </SummarySection>
  );
}

/** One group of review-later flags: the course settings, or one module, with each flag's unit and message. */
function ReviewGroupView({ group }: { group: ReviewGroup }) {
  const t = useTranslations("storyboard.summary");
  let heading = t("courseGroup");
  if (group.module !== null) {
    heading = group.title
      ? t("moduleGroup", { number: group.module, title: group.title })
      : t("moduleGroupUntitled", { number: group.module });
  }
  return (
    <div role="group" aria-label={heading} className="space-y-1">
      <h4 className="text-xs font-medium text-neutral-500 dark:text-neutral-400">{heading}</h4>
      <ul className="list-disc space-y-1 pl-5 text-sm">
        {group.items.map((item, index) => (
          <li key={index}>
            {item.unit && <span className="font-medium">{item.unit} </span>}
            <span>
              <LinkedMessage message={item.message} />
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The review-later flags, grouped by the course settings and each module. */
function ReviewView({ groups }: { groups: ReviewGroup[] }) {
  const t = useTranslations("storyboard.summary");
  return (
    <SummarySection title={t("reviewTitle")}>
      <div className="space-y-3">
        {groups.map((group, index) => (
          <ReviewGroupView key={index} group={group} />
        ))}
      </div>
    </SummarySection>
  );
}

/**
 * What did not end as planned once the course was written: the parts that were not created, were changed by
 * Studio or could not be verified, each named by its title, or by its kind and its unit's title when it has none.
 *
 * Shows nothing when every part was created and verified.
 */
function UnsettledPartsView({ summary }: { summary: ChangeSetPreview }) {
  const t = useTranslations("storyboard.summary");
  const format = useFormatter();
  const nameOf = (part: UnsettledPart) => {
    if (part.title) return part.title;
    const kind = t("partKind", { kind: part.kind });
    return part.unit_title ? t("partInUnit", { part: kind, unit: part.unit_title }) : kind;
  };
  const notes = UNSETTLED_PARTS.map(({ status, message }) => ({
    message,
    titles: summary.unsettled_parts.filter((part) => part.status === status).map(nameOf),
  })).filter(({ titles }) => titles.length > 0);
  if (notes.length === 0) return null;
  return (
    <div role="status" className="space-y-1 text-sm text-warning-700 dark:text-warning-300">
      {notes.map(({ message, titles }) => (
        <p key={message}>{t(message, { count: titles.length, titles: format.list(titles) })}</p>
      ))}
    </div>
  );
}

/** The loaded course: its title, destination, run, modules and Studio link, then its questions and review flags. */
function SummaryBody({ summary }: { summary: ChangeSetPreview }) {
  const t = useTranslations("storyboard.summary");
  const written = WRITTEN_STATUSES.includes(summary.status);
  const reviewed = REVIEWED_STATUSES.includes(summary.status) && summary.review_groups.length > 0;
  return (
    <div className="space-y-4">
      <div className="space-y-1">
        {summary.course_title && <h3 className="text-lg font-semibold">{summary.course_title}</h3>}
        <p className="text-sm">{t("destination", { lms: summary.destination_lms })}</p>
        {summary.course_run && <p className="text-sm">{t("run", { run: summary.course_run })}</p>}
        <p className="text-sm">{t("modules", { count: summary.module_count })}</p>
        {summary.studio_url && (
          <a
            href={summary.studio_url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-sm underline"
          >
            {t("studioLink")} <span className="sr-only">{t("opensInNewTab")}</span>
          </a>
        )}
        {written && (
          <p className="text-sm">
            {t("progress", { written: summary.modules_written, count: summary.module_count })}
          </p>
        )}
      </div>
      {summary.status === "stale" && (
        <p role="status" className="text-sm text-warning-700 dark:text-warning-300">
          {t("stale")}
        </p>
      )}
      {REVIEWED_STATUSES.includes(summary.status) && <UnsettledPartsView summary={summary} />}
      {summary.questions.length > 0 && <QuestionsView questions={summary.questions} />}
      {reviewed && <ReviewView groups={summary.review_groups} />}
    </div>
  );
}

/**
 * A card that summarises the course a proposed change set builds: what the author approves, how far the
 * build has got, what the author must answer and what to review once the course is built.
 *
 * Shows the course title, the LMS, the run, the number of modules, a link to the course in Studio once the
 * course exists and, once the course is being written, how many modules are written. Shows the critical
 * questions whenever there are any. Once the course is applied, partly applied or stale, it shows the parts
 * that were not created, were changed by Studio or could not be verified, and the review-later flags grouped
 * by module. An address in a question or a flag is a link to that address, under a short label. Never shows
 * the outline or the instructions.
 * - While the author's approval is answered and the course is being built, it loads the course again every
 *   few seconds until the build ends. It never loads again for a cancelled or unanswered proposal.
 * - While the change set loads it says so; when it cannot be loaded, or the call names no change set, it says
 *   the course couldn't be loaded.
 */
export default function CourseSummary({ args, options, answer }: ProposedCallViewProps) {
  const t = useTranslations("storyboard.summary");
  const changeSetId = typeof args.change_set_id === "number" ? args.change_set_id : null;
  const approved = answer !== undefined && answer === options[0];
  const state = useCourseSummary(changeSetId, approved);

  const failed = changeSetId === null || state.status === "failed";
  return (
    <Card variant="outlined" className="my-3 space-y-3 p-4">
      <h2 className="text-xs font-semibold uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
        {t("title")}
      </h2>
      {failed ? (
        <p role="alert" className="text-sm text-error-600 dark:text-error-400">
          {t("failed")}
        </p>
      ) : state.status === "loading" ? (
        <p role="status" className="text-sm text-neutral-500 dark:text-neutral-400">
          {t("loading")}
        </p>
      ) : (
        <SummaryBody summary={state.summary} />
      )}
    </Card>
  );
}

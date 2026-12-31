"use client";

import { useFormatter, useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import type { ReactNode } from "react";

import { useAuth } from "@/lib/auth/hooks";
import { Card } from "@/lib/components/ui/Card";
import type { ProposedCallViewProps } from "@/plugins/compose/lib";
import { getChangeSet } from "@/plugins/storyboard/src/client";
import type { ChangeSetPreview } from "@/plugins/storyboard/src/client";
import { HtmlPreview } from "@/plugins/storyboard/src/components/ui/HtmlPreview";

type Change = ChangeSetPreview["changes"][number];
type Problem = NonNullable<Change["problem"]>;
type Details = NonNullable<Change["course_details"]>;
type Grading = NonNullable<Change["grading"]>;
type Reference = ChangeSetPreview["flags"][number]["references"][number];
type LoadState =
  | { status: "loading" }
  | { status: "failed" }
  | { status: "loaded"; preview: ChangeSetPreview };

const UTC_OFFSET = /(Z|[+-]\d{2}:?\d{2})$/i;

/** The text of a storyboard element a reference points to: its stored text, else its excerpt, else nothing. */
function getReferenceText(texts: Record<string, string>, reference: Reference): string | null {
  return texts[reference.element_id] ?? reference.excerpt ?? null;
}

/** The changes whose parent is `parentKey`, in the order of their positions. */
function getChildren(changes: Change[], parentKey: string | null): Change[] {
  return changes
    .filter(
      (change) => (change.parent_key ?? null) === parentKey && change.kind !== "course_details",
    )
    .filter((change) => change.kind !== "grading_policy")
    .sort((a, b) => (a.position ?? 0) - (b.position ?? 0));
}

/**
 * The wall-clock time of an ISO date and the UTC offset it was written with.
 *
 * @param value The ISO 8601 date and time.
 * @returns The time as written, held as if it were UTC, and the offset such as `UTC+05:00`; a date written
 * without an offset has no zone.
 */
function getWallClock(value: string): { date: Date; zone: string | null } {
  const offset = UTC_OFFSET.exec(value)?.[1].toUpperCase();
  if (!offset) return { date: new Date(`${value}Z`), zone: null };
  if (offset === "Z") return { date: new Date(value), zone: "UTC" };
  const digits = offset.slice(1).replace(":", "");
  const minutes =
    (offset[0] === "-" ? -1 : 1) * (Number(digits.slice(0, 2)) * 60 + Number(digits.slice(2)));
  return {
    date: new Date(new Date(value).getTime() + minutes * 60_000),
    zone: `UTC${offset[0]}${digits.slice(0, 2)}:${digits.slice(2)}`,
  };
}

/** How one block stands once the course is created; nothing before then. */
function StatusBadge({
  status,
}: {
  status: ChangeSetPreview["block_statuses"][string] | undefined;
}) {
  const t = useTranslations("storyboard.preview");
  if (!status) return null;
  // Keys must stay literal t("...") calls: i18n-check only traces literal calls.
  const texts = {
    applied: t("statusApplied"),
    differs: t("statusDiffers"),
    not_verified: t("statusNotVerified"),
    failed: t("statusFailed"),
  };
  const tone =
    status === "applied"
      ? "bg-success-100 text-success-800 dark:bg-success-900 dark:text-success-100"
      : "bg-warning-100 text-warning-800 dark:bg-warning-900 dark:text-warning-100";
  return (
    <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${tone}`}>{texts[status]}</span>
  );
}

/** The text of the element a value was read from, beside the value. */
function Source({ text }: { text: string }) {
  const t = useTranslations("storyboard.preview");
  return (
    <span className="text-xs text-neutral-500 dark:text-neutral-400">{t("source", { text })}</span>
  );
}

/** A titled part of the preview. */
function PreviewSection({ title, children }: { title: string; children: ReactNode }) {
  const titleId = useId();
  return (
    <section aria-labelledby={titleId} className="space-y-2">
      <h4 id={titleId} className="text-sm font-semibold">
        {title}
      </h4>
      {children}
    </section>
  );
}

/** A small caption above a part of a block, such as the hints of a problem. */
function Caption({ children }: { children: ReactNode }) {
  return <p className="text-xs font-medium text-neutral-500 dark:text-neutral-400">{children}</p>;
}

/** One `label: value` line, with the text the value was read from beside it when there is some. */
function Line({
  label,
  value,
  source,
}: {
  label: string;
  value: string | number;
  source?: string;
}) {
  const t = useTranslations("storyboard.preview");
  return (
    <p className="text-sm">
      {t("labelled", { label, value })}
      {source && (
        <>
          {" "}
          <Source text={source} />
        </>
      )}
    </p>
  );
}

/** A list of the elements' html. */
function HtmlList({ items }: { items: string[] }) {
  return (
    <ul className="list-disc space-y-1 pl-5">
      {items.map((html, index) => (
        <li key={index}>
          <HtmlPreview html={html} />
        </li>
      ))}
    </ul>
  );
}

/** A problem's question, answers and settings. */
function ProblemView({ problem }: { problem: Problem }) {
  const t = useTranslations("storyboard.preview");
  // Keys must stay literal t("...") calls: i18n-check only traces literal calls.
  const showAnswerTexts = {
    always: t("showAnswerAlways"),
    after_attempt: t("showAnswerAfterAttempt"),
    after_due: t("showAnswerAfterDue"),
    after_all_attempts: t("showAnswerAfterAllAttempts"),
    never: t("showAnswerNever"),
  };
  return (
    <div className="space-y-2">
      <HtmlPreview html={problem.stem_html} />
      {problem.options.length > 0 && (
        <ul className="space-y-1 pl-5">
          {problem.options.map((option, index) => (
            <li key={index} className="list-disc">
              <HtmlPreview html={option.html} />
              {option.correct && (
                <span className="text-xs font-medium text-success-700 dark:text-success-300">
                  {t("correct")}
                </span>
              )}
              {option.feedback_html && (
                <div className="ml-2 border-l border-neutral-300 pl-2 dark:border-neutral-600">
                  <Caption>{t("feedback")}</Caption>
                  <HtmlPreview html={option.feedback_html} />
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {problem.answers.length > 0 && (
        <div>
          <Caption>{t("answers")}</Caption>
          <ul className="list-disc pl-5 text-sm">
            {problem.answers.map((answer, index) => (
              <li key={index}>{answer.text}</li>
            ))}
          </ul>
        </div>
      )}
      {problem.tolerance && <Line label={t("tolerance")} value={problem.tolerance} />}
      {problem.zones.length > 0 && (
        <div>
          <Caption>{t("zones")}</Caption>
          <ul className="list-disc pl-5 text-sm">
            {problem.zones.map((zone) => (
              <li key={zone.key}>{zone.title}</li>
            ))}
          </ul>
        </div>
      )}
      {problem.items.length > 0 && (
        <div>
          <Caption>{t("items")}</Caption>
          <ul className="list-disc pl-5 text-sm">
            {problem.items.map((item, index) => (
              <li key={index}>{item.text}</li>
            ))}
          </ul>
        </div>
      )}
      {problem.hints_html.length > 0 && (
        <div>
          <Caption>{t("hints")}</Caption>
          <HtmlList items={problem.hints_html} />
        </div>
      )}
      {problem.explanation_html && (
        <div>
          <Caption>{t("explanation")}</Caption>
          <HtmlPreview html={problem.explanation_html} />
        </div>
      )}
      {problem.weight && (
        <Line
          label={t("weight")}
          value={problem.weight.value}
          source={problem.weight.source_text}
        />
      )}
      {problem.attempts && (
        <Line
          label={t("attempts")}
          value={problem.attempts.value}
          source={problem.attempts.source_text}
        />
      )}
      {problem.show_answer && (
        <Line label={t("showAnswer")} value={showAnswerTexts[problem.show_answer]} />
      )}
    </div>
  );
}

interface OutlineProps {
  changes: Change[];
  statuses: ChangeSetPreview["block_statuses"];
}

/** One node of the outline with its status and everything under it. */
function OutlineNode({ change, changes, statuses }: OutlineProps & { change: Change }) {
  const t = useTranslations("storyboard.preview");
  const isComponent =
    change.kind === "text" || change.kind === "video" || change.kind === "problem";
  return (
    <li className="space-y-1">
      <p className="flex items-center gap-2 text-sm font-medium">
        <span>{change.title || t("untitled")}</span>
        <StatusBadge status={statuses[change.node_key]} />
      </p>
      {isComponent ? (
        <div className="pl-3">
          {change.problem ? (
            <ProblemView problem={change.problem} />
          ) : change.html ? (
            <HtmlPreview html={change.html} />
          ) : null}
        </div>
      ) : (
        <OutlineList parentKey={change.node_key} changes={changes} statuses={statuses} />
      )}
    </li>
  );
}

/** The nodes under `parentKey`, as a nested list. */
function OutlineList({
  parentKey,
  changes,
  statuses,
}: OutlineProps & { parentKey: string | null }) {
  const children = getChildren(changes, parentKey);
  if (children.length === 0) return null;
  return (
    <ol className="space-y-2 pl-4">
      {children.map((child) => (
        <OutlineNode key={child.node_key} change={child} changes={changes} statuses={statuses} />
      ))}
    </ol>
  );
}

/** A function that writes a date with the time zone it was written in, or a note when it has none. */
function useDateText(): (value: string) => string {
  const t = useTranslations("storyboard.preview");
  const format = useFormatter();
  return (value) => {
    const { date, zone } = getWallClock(value);
    const formatted = format.dateTime(date, {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: "UTC",
    });
    return zone
      ? t("dateWithZone", { date: formatted, zone })
      : t("dateNoZone", { date: formatted });
  };
}

/** The course's own details, each with the text it was read from. */
function SettingsView({ details }: { details: Details }) {
  const t = useTranslations("storyboard.preview");
  const getDateText = useDateText();
  // Keys must stay literal t("...") calls: i18n-check only traces literal calls.
  const pacingTexts = {
    self_paced: t("pacingSelfPaced"),
    instructor_paced: t("pacingInstructorPaced"),
  };
  const dates = [
    [t("settingStart"), details.start],
    [t("settingEnd"), details.end],
    [t("settingEnrollmentStart"), details.enrollment_start],
    [t("settingEnrollmentEnd"), details.enrollment_end],
  ] as const;
  const texts = [
    [t("settingEffort"), details.effort],
    [t("settingLanguage"), details.language],
  ] as const;
  return (
    <div className="space-y-1">
      {dates.map(([label, date]) =>
        date ? (
          <Line
            key={label}
            label={label}
            value={getDateText(date.value)}
            source={date.source_text}
          />
        ) : null,
      )}
      {details.short_description && (
        <Line label={t("settingShortDescription")} value={details.short_description} />
      )}
      {details.overview_html && (
        <div>
          <Caption>{t("settingOverview")}</Caption>
          <HtmlPreview html={details.overview_html} />
        </div>
      )}
      {texts.map(([label, text]) =>
        text ? (
          <Line key={label} label={label} value={text.value} source={text.source_text} />
        ) : null,
      )}
      {details.pacing && <Line label={t("settingPacing")} value={pacingTexts[details.pacing]} />}
    </div>
  );
}

/** The grading policy: the kinds of graded work and the grade cutoffs. */
function GradingView({ grading }: { grading: Grading }) {
  const t = useTranslations("storyboard.preview");
  return (
    <ul className="list-disc space-y-1 pl-5 text-sm">
      {grading.assignment_types.map((type) => (
        <li key={type.name}>
          <span>{t("assignmentType", { name: type.name, weight: type.weight })}</span>
          {type.drop_count > 0 && (
            <>
              {" "}
              <span className="text-neutral-500 dark:text-neutral-400">
                {t("dropLowest", { count: type.drop_count })}
              </span>
            </>
          )}
        </li>
      ))}
      {grading.cutoffs.map((cutoff) => (
        <li key={cutoff.label}>{t("cutoff", { label: cutoff.label, minimum: cutoff.minimum })}</li>
      ))}
    </ul>
  );
}

/** The elements Sparkth read as instructions, each with what it was taken to instruct. */
function InstructionsView({ preview }: { preview: ChangeSetPreview }) {
  return (
    <ul className="space-y-2 text-sm">
      {preview.outline.instructions.map((instruction) => (
        <li key={instruction.element_id}>
          <blockquote className="border-l-2 border-neutral-300 pl-2 dark:border-neutral-600">
            {preview.element_texts[instruction.element_id]}
          </blockquote>
          <p>{instruction.instructs}</p>
        </li>
      ))}
    </ul>
  );
}

/** Every flag with its kind, message, the text it is about and whether it left something out. */
function FlagsView({ preview }: { preview: ChangeSetPreview }) {
  const t = useTranslations("storyboard.preview");
  if (preview.flags.length === 0) return <p className="text-sm">{t("noFlags")}</p>;
  // Keys must stay literal t("...") calls: i18n-check only traces literal calls.
  const kindTexts = {
    missing: t("flagMissing"),
    ambiguous: t("flagAmbiguous"),
    unsupported: t("flagUnsupported"),
    conflict: t("flagConflict"),
    destructive: t("flagDestructive"),
  };
  return (
    <ul className="space-y-3 text-sm">
      {preview.flags.map((flag, index) => (
        <li key={index} className="space-y-1">
          <p className="flex items-center gap-2">
            <span className="font-medium">{kindTexts[flag.kind]}</span>
            {flag.node_key && (
              <span className="rounded bg-warning-100 px-1.5 py-0.5 text-xs font-medium text-warning-800 dark:bg-warning-900 dark:text-warning-100">
                {t("leftOut")}
              </span>
            )}
          </p>
          <p>{flag.message}</p>
          {flag.references.map((reference, referenceIndex) => {
            const text = getReferenceText(preview.element_texts, reference);
            return text ? (
              <blockquote
                key={referenceIndex}
                className="border-l-2 border-neutral-300 pl-2 text-neutral-600 dark:border-neutral-600 dark:text-neutral-300"
              >
                {text}
              </blockquote>
            ) : null;
          })}
        </li>
      ))}
    </ul>
  );
}

/** The loaded preview, from the destination to the flags. */
function PreviewBody({ preview }: { preview: ChangeSetPreview }) {
  const t = useTranslations("storyboard.preview");
  const details = preview.changes.find((change) => change.course_details);
  const grading = preview.changes.find((change) => change.grading);
  const title = getReferenceText(preview.element_texts, preview.outline.settings.title);
  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-base font-semibold">{title}</h3>
        <p className="text-sm text-neutral-500 dark:text-neutral-400">
          {t("destination", { lms: preview.destination_lms })}
        </p>
      </div>
      <PreviewSection title={t("outline")}>
        <OutlineList parentKey={null} changes={preview.changes} statuses={preview.block_statuses} />
      </PreviewSection>
      {details?.course_details && (
        <PreviewSection title={t("settings")}>
          <StatusBadge status={preview.block_statuses[details.node_key]} />
          <SettingsView details={details.course_details} />
        </PreviewSection>
      )}
      {grading?.grading && (
        <PreviewSection title={t("grading")}>
          <StatusBadge status={preview.block_statuses[grading.node_key]} />
          <GradingView grading={grading.grading} />
        </PreviewSection>
      )}
      <PreviewSection title={t("instructions")}>
        <InstructionsView preview={preview} />
      </PreviewSection>
      <PreviewSection title={t("flags")}>
        <FlagsView preview={preview} />
      </PreviewSection>
    </div>
  );
}

/**
 * A card that previews the course a proposed change set builds, before the author approves it.
 *
 * Shows the destination, the course title, the outline with each block's content, the course settings, the
 * grading, the elements read as instructions and every flag. Once the course is created, each block shows how
 * it stands. The card does not answer for itself.
 * - While the change set loads it says so; when it cannot be loaded, or the call names no change set, it says
 *   the preview couldn't be loaded.
 */
export default function CoursePreview({ args }: ProposedCallViewProps) {
  const t = useTranslations("storyboard.preview");
  const { token } = useAuth();
  const changeSetId = typeof args.change_set_id === "number" ? args.change_set_id : null;
  const [state, setState] = useState<LoadState>({ status: "loading" });

  useEffect(() => {
    if (!token || changeSetId === null) return;
    let current = true;
    getChangeSet(token, changeSetId).then(
      (preview) => current && setState({ status: "loaded", preview }),
      () => current && setState({ status: "failed" }),
    );
    return () => {
      current = false;
    };
  }, [token, changeSetId]);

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
        <PreviewBody preview={state.preview} />
      )}
    </Card>
  );
}

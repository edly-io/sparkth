"use client";

import { useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import type { ReactNode } from "react";

import { useAuth } from "@/lib/auth/hooks";
import { Card } from "@/lib/components/ui/Card";
import type { ProposedCallViewProps } from "@/plugins/compose/lib";
import { getChangeSet } from "@/plugins/storyboard/src/client";
import type { ChangeSetPreview } from "@/plugins/storyboard/src/client";
import { HtmlPreview } from "@/plugins/storyboard/src/components/ui/HtmlPreview";
import { Caption, Line, Source } from "@/plugins/storyboard/src/components/ui/PreviewParts";
import { ProblemPreview } from "@/plugins/storyboard/src/components/ui/ProblemPreview";
import { useDateText } from "@/plugins/storyboard/src/dates";

type Change = ChangeSetPreview["changes"][number];
type Details = NonNullable<Change["course_details"]>;
type Grading = NonNullable<Change["grading"]>;
type Reference = ChangeSetPreview["flags"][number]["references"][number];
type LoadState =
  | { status: "loading" }
  | { status: "failed" }
  | { status: "loaded"; preview: ChangeSetPreview };

/** The text of a storyboard element a reference points to: its stored text, else its excerpt, else nothing. */
function getReferenceText(texts: Record<string, string>, reference: Reference): string | null {
  return texts[reference.element_id] ?? reference.excerpt ?? null;
}

/** The wording the course is written with for a reference: its excerpt, else the whole element's text, else nothing. */
function getWrittenText(texts: Record<string, string>, reference: Reference): string | null {
  return reference.excerpt ?? texts[reference.element_id] ?? null;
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

interface OutlineProps {
  changes: Change[];
  statuses: ChangeSetPreview["block_statuses"];
}

/** When a section or subsection is released and due, and what it is graded as, each with its source text. */
function ScheduleView({ schedule }: { schedule: NonNullable<Change["schedule"]> }) {
  const t = useTranslations("storyboard.preview");
  const getDateText = useDateText();
  return (
    <div className="space-y-0.5">
      {schedule.start && (
        <Line
          label={t("scheduleStart")}
          value={getDateText(schedule.start.value)}
          source={schedule.start.source_text}
        />
      )}
      {schedule.due && (
        <Line
          label={t("scheduleDue")}
          value={getDateText(schedule.due.value)}
          source={schedule.due.source_text}
        />
      )}
      {schedule.graded_as && (
        <Line
          label={t("scheduleGradedAs")}
          value={schedule.graded_as.value}
          source={schedule.graded_as.source_text}
        />
      )}
    </div>
  );
}

/** One node of the outline with its status and everything under it. */
function OutlineNode({ change, changes, statuses }: OutlineProps & { change: Change }) {
  const t = useTranslations("storyboard.preview");
  const isComponent =
    change.kind === "text" || change.kind === "video" || change.kind === "problem";
  // Keys must stay literal t("...") calls: i18n-check only traces literal calls.
  const kindTexts: Partial<Record<Change["kind"], string>> = {
    section: t("kindSection"),
    subsection: t("kindSubsection"),
    unit: t("kindUnit"),
    text: t("kindText"),
    video: t("kindVideo"),
    problem: t("kindProblem"),
  };
  return (
    <li className="space-y-1">
      <p className="flex items-center gap-2 text-sm font-medium">
        <span className="text-xs font-normal uppercase text-neutral-500 dark:text-neutral-400">
          {kindTexts[change.kind]}
        </span>
        <span>{change.title || t("untitled")}</span>
        <StatusBadge status={statuses[change.node_key]} />
      </p>
      {change.schedule && <ScheduleView schedule={change.schedule} />}
      {isComponent ? (
        <div className="pl-3">
          {change.problem ? (
            <ProblemPreview problem={change.problem} />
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
      {details.pacing && (
        <Line
          label={t("settingPacing")}
          value={pacingTexts[details.pacing]}
          source={details.pacing_source_text ?? undefined}
        />
      )}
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
          {type.weight_source_text && (
            <>
              {" "}
              <Source text={type.weight_source_text} />
            </>
          )}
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
        <li key={cutoff.label}>
          <span>{t("cutoff", { label: cutoff.label, minimum: cutoff.minimum })}</span>
          {cutoff.minimum_source_text && (
            <>
              {" "}
              <Source text={cutoff.minimum_source_text} />
            </>
          )}
        </li>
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
  const title = getWrittenText(preview.element_texts, preview.outline.settings.title);
  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-base font-semibold">{title ?? t("untitled")}</h3>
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

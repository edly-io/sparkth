"use client";

import { useFormatter, useTranslations } from "next-intl";

import type { ChangeSetPreview } from "@/plugins/storyboard/src/client";
import { HtmlPreview } from "@/plugins/storyboard/src/components/ui/HtmlPreview";
import {
  Caption,
  HtmlList,
  Line,
  Source,
} from "@/plugins/storyboard/src/components/ui/PreviewParts";

type Problem = NonNullable<ChangeSetPreview["changes"][number]["problem"]>;

/** A problem's question, answers and settings. */
export function ProblemPreview({ problem }: { problem: Problem }) {
  const t = useTranslations("storyboard.preview");
  const format = useFormatter();
  // Keys must stay literal t("...") calls: i18n-check only traces literal calls.
  const showAnswerTexts = {
    always: t("showAnswerAlways"),
    after_attempt: t("showAnswerAfterAttempt"),
    after_due: t("showAnswerAfterDue"),
    after_all_attempts: t("showAnswerAfterAllAttempts"),
    never: t("showAnswerNever"),
  };
  // Keys must stay literal t("...") calls: i18n-check only traces literal calls.
  const kindTexts: Partial<Record<Problem["kind"], string>> = {
    single_select: t("problemKindSingleSelect"),
    multiple_select: t("problemKindMultipleSelect"),
    dropdown: t("problemKindDropdown"),
    text_input: t("problemKindTextInput"),
    numerical_input: t("problemKindNumericalInput"),
    drag_and_drop: t("problemKindDragAndDrop"),
  };
  const kindText = kindTexts[problem.kind];
  const zoneTitles = new Map(problem.zones.map((zone) => [zone.key, zone.title]));
  return (
    <div className="space-y-2">
      {kindText !== undefined && <Line label={t("problemKind")} value={kindText} />}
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
              {option.correct_source_text && (
                <>
                  {" "}
                  <Source text={option.correct_source_text} />
                </>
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
      {problem.tolerance && (
        <Line
          label={t("tolerance")}
          value={problem.tolerance}
          source={problem.tolerance_source_text ?? undefined}
        />
      )}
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
              <li key={index}>
                {t("itemZones", {
                  item: item.text,
                  zones: format.list(item.zone_keys.map((key) => zoneTitles.get(key) ?? key)),
                })}
              </li>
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

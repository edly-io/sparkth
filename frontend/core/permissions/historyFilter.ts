import type { AuditHistoryPeriod } from "@/core/audit/types";
import { parseQuery } from "@/core/components/ui/QueryFilterBar/queryFilter";

/** The filter key that starts a history's period, as in `from:2026-12-01`. */
export const FROM_FILTER_KEY = "from";

/** The filter key that ends a history's period, as in `to:2026-12-15`. */
export const TO_FILTER_KEY = "to";

/** What a history query asks for. */
export interface HistoryFilters {
  period: AuditHistoryPeriod;
  /** Whether a date cannot be read, or the period ends before it starts. */
  isInvalid: boolean;
}

/**
 * The start of the day a filter names, in the viewer's time zone; null when the filter does not name
 * one day written as YYYY-MM-DD.
 */
function getDayStartOrNull(values: Set<string>): Date | null {
  const match = values.size === 1 ? /^(\d{4})-(\d{2})-(\d{2})$/.exec([...values][0]) : null;
  if (!match) return null;
  const [year, month, day] = match.slice(1).map(Number);
  const start = new Date(year, month - 1, day);
  // A day the calendar lacks, such as 2026-02-31, comes back as a day of another month.
  const isReal = start.getFullYear() === year && start.getMonth() === month - 1;
  return isReal && start.getDate() === day ? start : null;
}

/** The last millisecond of the day that starts at `dayStart`. */
function getDayEnd(dayStart: Date): Date {
  const nextDay = new Date(dayStart.getFullYear(), dayStart.getMonth(), dayStart.getDate() + 1);
  return new Date(nextDay.getTime() - 1);
}

/** The period a history query names with `from:` and `to:`. Plain words are ignored. */
export function getHistoryFilters(query: string): HistoryFilters {
  const { filters } = parseQuery(query, [FROM_FILTER_KEY, TO_FILTER_KEY]);
  const fromValues = filters.get(FROM_FILTER_KEY);
  const toValues = filters.get(TO_FILTER_KEY);
  const from = fromValues && getDayStartOrNull(fromValues);
  const lastDay = toValues && getDayStartOrNull(toValues);
  if (from === null || lastDay === null || (from && lastDay && from > lastDay)) {
    return { period: {}, isInvalid: true };
  }
  return {
    period: { from: from?.toISOString(), to: lastDay && getDayEnd(lastDay).toISOString() },
    isInvalid: false,
  };
}

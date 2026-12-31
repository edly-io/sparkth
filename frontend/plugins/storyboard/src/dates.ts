import { useFormatter, useTranslations } from "next-intl";

const UTC_OFFSET = /(Z|[+-]\d{2}:?\d{2})$/i;

/**
 * The wall-clock time of an ISO date and the UTC offset it was written with.
 *
 * @param value The ISO 8601 date and time.
 * @returns The time as written, held as if it were UTC, and the offset such as `UTC+05:00`; a date written
 * without an offset has no zone.
 */
export function getWallClock(value: string): { date: Date; zone: string | null } {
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

/** A function that writes a date with the time zone it was written in, or a note when it has none. */
export function useDateText(): (value: string) => string {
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

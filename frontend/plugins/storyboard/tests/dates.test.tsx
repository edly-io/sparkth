import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";

import { renderWithIntl } from "@/lib/testing/intl";
import { getWallClock, useDateText } from "@/plugins/storyboard/src/dates";
import en from "@/plugins/storyboard/src/i18n/en.json";

function DateText({ value }: { value: string }) {
  const getDateText = useDateText();
  return <p>{getDateText(value)}</p>;
}

describe("getWallClock", () => {
  it("keeps the time as written and names a positive offset", () => {
    const { date, zone } = getWallClock("2027-01-10T09:00:00+05:00");

    expect(date.toISOString()).toBe("2027-01-10T09:00:00.000Z");
    expect(zone).toBe("UTC+05:00");
  });

  it("keeps the time as written and names a negative offset", () => {
    const { date, zone } = getWallClock("2027-01-10T09:00:00-05:00");

    expect(date.toISOString()).toBe("2027-01-10T09:00:00.000Z");
    expect(zone).toBe("UTC-05:00");
  });

  it("names UTC for a date written with Z", () => {
    const { date, zone } = getWallClock("2027-01-10T09:00:00Z");

    expect(date.toISOString()).toBe("2027-01-10T09:00:00.000Z");
    expect(zone).toBe("UTC");
  });

  it("has no zone for a date written without an offset", () => {
    const { date, zone } = getWallClock("2027-01-10T09:00:00");

    expect(date.toISOString()).toBe("2027-01-10T09:00:00.000Z");
    expect(zone).toBeNull();
  });
});

describe("useDateText", () => {
  it("writes the date with its zone", () => {
    renderWithIntl(<DateText value="2027-01-10T09:00:00-05:00" />, en);

    expect(screen.getByText(/9:00\sAM UTC-05:00/)).toBeInTheDocument();
  });

  it("says when a date has no time zone", () => {
    renderWithIntl(<DateText value="2027-01-10T09:00:00" />, en);

    expect(screen.getByText(/9:00\sAM \(no time zone given\)/)).toBeInTheDocument();
  });
});

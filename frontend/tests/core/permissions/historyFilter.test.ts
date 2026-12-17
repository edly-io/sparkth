import { afterEach, beforeEach, describe, it, expect, vi } from "vitest";
import { getHistoryFilters } from "@/core/permissions/historyFilter";

describe("getHistoryFilters", () => {
  // A zone that is not UTC, so reading a date as UTC would give other times.
  beforeEach(() => {
    vi.stubEnv("TZ", "America/New_York");
  });

  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("names no period for an empty query", () => {
    expect(getHistoryFilters("")).toEqual({ period: {}, isInvalid: false });
  });

  it("reads `from` as the start of that day and `to` as its end, in the viewer's time zone", () => {
    expect(getHistoryFilters("from:2026-12-01 to:2026-12-15")).toEqual({
      period: { from: "2026-12-01T05:00:00.000Z", to: "2026-12-16T04:59:59.999Z" },
      isInvalid: false,
    });
  });

  it("reads one end of the period without the other", () => {
    expect(getHistoryFilters("to:2026-12-15").period).toEqual({ to: "2026-12-16T04:59:59.999Z" });
  });

  it("covers one whole day when both ends name it", () => {
    expect(getHistoryFilters("from:2026-12-01 to:2026-12-01").period).toEqual({
      from: "2026-12-01T05:00:00.000Z",
      to: "2026-12-02T04:59:59.999Z",
    });
  });

  it("ends a day with the hour the clocks repeat at midnight", () => {
    vi.stubEnv("TZ", "America/Santiago");

    expect(getHistoryFilters("to:2026-04-04").period).toEqual({ to: "2026-04-05T03:59:59.999Z" });
  });

  it("ignores plain words and a qualifier with no value yet", () => {
    expect(getHistoryFilters("renamed from:")).toEqual({ period: {}, isInvalid: false });
  });

  it.each([
    ["a date that is not written as YYYY-MM-DD", "from:yesterday"],
    ["a day the calendar lacks", "to:2026-02-31"],
    ["two dates for one end", "from:2026-12-01,2026-12-02"],
    ["a period that ends before it starts", "from:2026-12-15 to:2026-12-01"],
  ])("is invalid, with no period, for %s", (_case, query) => {
    expect(getHistoryFilters(query)).toEqual({ period: {}, isInvalid: true });
  });
});

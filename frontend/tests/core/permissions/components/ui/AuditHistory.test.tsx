import { afterEach, describe, it, expect, vi, beforeEach } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import en from "@/core/i18n/catalogs/en";
import { renderWithIntl } from "@/tests/intl";
import type { AuditHistoryEvent, AuditHistoryPage } from "@/core/audit/types";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token", user: null }) }));
const fetchAuditHistory = vi.hoisted(() => vi.fn());
vi.mock("@/core/audit/client", () => ({ fetchAuditHistory }));
import { HISTORY_PAGE_SIZE, AuditHistory } from "@/core/permissions/components/ui/AuditHistory";
import { RoleHistoryEvent } from "@/core/permissions/components/ui/RoleHistoryEvent";

/** The history of the role `roleId`, as the role page shows it. */
function RoleTimeline({ roleId }: { roleId: number }) {
  return (
    <AuditHistory
      targetType="role"
      targetId={String(roleId)}
      label="Role history"
      empty="No changes recorded for this role yet."
      renderMessage={(event) => <RoleHistoryEvent event={event} permissions={[]} />}
    />
  );
}

function event(id: number, category: string, action: string): AuditHistoryEvent {
  return {
    id,
    category,
    action,
    occurred_at: "2026-12-01T09:30:00Z",
    outcome: "success",
    source: "rest",
    actor_type: "user",
    actor_id: "1",
    actor_label: "Alice",
    target_type: "role",
    target_id: "7",
    target_label: null,
    old_values: null,
    new_values: null,
  };
}

// One event more than a page shows, so there is a next page. The last one shown is event 151.
const MORE_THAN_A_PAGE: AuditHistoryPage = {
  items: Array.from({ length: HISTORY_PAGE_SIZE + 1 }, (_, index) =>
    event(200 - index, "role", "updated"),
  ),
  next_before_id: null,
};
const LAST_SHOWN_ID = 151;
const PAGE_LIMIT = HISTORY_PAGE_SIZE + 1;

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(console, "error").mockImplementation(() => {});
});

describe("AuditHistory", () => {
  it("lists the role's history in the order the server sends it, most recent first", async () => {
    fetchAuditHistory.mockResolvedValue({
      items: [
        event(3, "role", "updated"),
        event(2, "role", "archived"),
        event(1, "role", "created"),
      ],
      next_before_id: null,
    });
    renderWithIntl(<RoleTimeline roleId={7} />);

    const rows = within(await screen.findByRole("list", { name: "Role history" })).getAllByRole(
      "listitem",
    );
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("Alice updated the role");
    expect(rows[1]).toHaveTextContent("Alice made another change");
    expect(rows[2]).toHaveTextContent("Alice created the role");
    expect(fetchAuditHistory).toHaveBeenCalledWith(
      "test-token",
      "role",
      "7",
      {},
      PAGE_LIMIT,
      undefined,
    );
  });

  it("says when each event happened, under what happened", async () => {
    fetchAuditHistory.mockResolvedValue({
      items: [event(1, "role", "created")],
      next_before_id: null,
    });
    renderWithIntl(<RoleTimeline roleId={7} />);

    const row = within(await screen.findByRole("list", { name: "Role history" })).getByRole(
      "listitem",
    );
    expect(row).toHaveTextContent("Alice created the role");
    expect(row.querySelector("time")).toHaveAttribute("dateTime", "2026-12-01T09:30:00Z");
    expect(row).toHaveTextContent("Dec 1, 2026");
  });

  it("says so when nothing has been recorded", async () => {
    fetchAuditHistory.mockResolvedValue({ items: [], next_before_id: null });
    renderWithIntl(<RoleTimeline roleId={7} />);

    expect(await screen.findByText("No changes recorded for this role yet.")).toBeInTheDocument();
  });

  it("shows a spinner while the history loads", () => {
    fetchAuditHistory.mockReturnValue(new Promise(() => {}));
    renderWithIntl(<RoleTimeline roleId={7} />);

    expect(screen.getByRole("status", { name: "Loading the history…" })).toBeInTheDocument();
  });

  it("says so when the history can't be loaded", async () => {
    fetchAuditHistory.mockRejectedValue(new Error("network down"));
    renderWithIntl(<RoleTimeline roleId={7} />);

    expect(
      await screen.findByText("Couldn't load the history. Try again later."),
    ).toBeInTheDocument();
  });

  it("ignores the history of a role it no longer shows", async () => {
    let answerFirst: (page: AuditHistoryPage) => void = () => {};
    fetchAuditHistory
      .mockReturnValueOnce(new Promise((resolve) => (answerFirst = resolve)))
      .mockResolvedValueOnce({ items: [], next_before_id: null });
    const { rerender } = renderWithIntl(<RoleTimeline roleId={7} />);
    rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <RoleTimeline roleId={8} />
      </NextIntlClientProvider>,
    );
    expect(await screen.findByText("No changes recorded for this role yet.")).toBeInTheDocument();

    await act(async () =>
      answerFirst({ items: [event(1, "role", "created")], next_before_id: null }),
    );

    expect(screen.queryByRole("list", { name: "Role history" })).not.toBeInTheDocument();
  });

  it("adds the next page after the events shown, and moves focus to the first", async () => {
    fetchAuditHistory
      .mockResolvedValueOnce(MORE_THAN_A_PAGE)
      .mockResolvedValueOnce({ items: [event(1, "role", "created")], next_before_id: null });
    renderWithIntl(<RoleTimeline roleId={7} />);

    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));

    const rows = within(screen.getByRole("list", { name: "Role history" })).getAllByRole(
      "listitem",
    );
    expect(rows).toHaveLength(HISTORY_PAGE_SIZE + 1);
    expect(rows[HISTORY_PAGE_SIZE]).toHaveTextContent("Alice created the role");
    expect(rows[HISTORY_PAGE_SIZE]).toHaveFocus();
    expect(fetchAuditHistory).toHaveBeenLastCalledWith(
      "test-token",
      "role",
      "7",
      {},
      PAGE_LIMIT,
      LAST_SHOWN_ID,
    );
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
  });

  it("ignores a page of a role it no longer shows", async () => {
    let answerMore: (page: AuditHistoryPage) => void = () => {};
    fetchAuditHistory
      .mockResolvedValueOnce(MORE_THAN_A_PAGE)
      .mockReturnValueOnce(new Promise((resolve) => (answerMore = resolve)))
      .mockResolvedValueOnce({ items: [event(9, "role", "created")], next_before_id: null });
    const { rerender } = renderWithIntl(<RoleTimeline roleId={7} />);
    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));
    rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        <RoleTimeline roleId={8} />
      </NextIntlClientProvider>,
    );
    await screen.findByText(/created the role/);

    await act(async () =>
      answerMore({ items: [event(1, "role", "updated")], next_before_id: null }),
    );

    const rows = within(screen.getByRole("list", { name: "Role history" })).getAllByRole(
      "listitem",
    );
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveTextContent("Alice created the role");
  });

  it("asks for the next page once while it loads", async () => {
    fetchAuditHistory
      .mockResolvedValueOnce(MORE_THAN_A_PAGE)
      .mockReturnValueOnce(new Promise(() => {}));
    renderWithIntl(<RoleTimeline roleId={7} />);
    const more = await screen.findByRole("button", { name: "Show more" });

    await userEvent.click(more);
    await userEvent.click(more);

    expect(more).toBeDisabled();
    expect(fetchAuditHistory).toHaveBeenCalledTimes(2);
  });

  it("moves focus to the first event added again after another role was shown", async () => {
    const firstPage = MORE_THAN_A_PAGE;
    const nextPage = { items: [event(1, "role", "created")], next_before_id: null };
    fetchAuditHistory
      .mockResolvedValueOnce(firstPage)
      .mockResolvedValueOnce(nextPage)
      .mockResolvedValueOnce({ items: [], next_before_id: null })
      .mockResolvedValueOnce(firstPage)
      .mockResolvedValueOnce(nextPage);
    const { rerender } = renderWithIntl(<RoleTimeline roleId={7} />);
    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));
    for (const roleId of [8, 7]) {
      rerender(
        <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
          <RoleTimeline roleId={roleId} />
        </NextIntlClientProvider>,
      );
      await screen.findAllByText(
        roleId === 8 ? "No changes recorded for this role yet." : /updated the role/,
      );
    }

    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));

    expect(screen.getAllByRole("listitem")[HISTORY_PAGE_SIZE]).toHaveFocus();
  });

  it("offers no more on the last page", async () => {
    fetchAuditHistory.mockResolvedValue({
      items: [event(1, "role", "created")],
      next_before_id: null,
    });
    renderWithIntl(<RoleTimeline roleId={7} />);

    await screen.findByRole("list", { name: "Role history" });
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
  });

  it("keeps the events shown and says so when more can't be loaded", async () => {
    fetchAuditHistory
      .mockResolvedValueOnce(MORE_THAN_A_PAGE)
      .mockRejectedValueOnce(new Error("network down"));
    renderWithIntl(<RoleTimeline roleId={7} />);

    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load more. Try again.");
    expect(screen.getAllByRole("listitem")).toHaveLength(HISTORY_PAGE_SIZE);
    expect(screen.getByRole("button", { name: "Show more" })).toBeInTheDocument();
  });

  it("adds the next page when asked again after a failure", async () => {
    fetchAuditHistory
      .mockResolvedValueOnce(MORE_THAN_A_PAGE)
      .mockRejectedValueOnce(new Error("network down"))
      .mockResolvedValueOnce({ items: [event(1, "role", "created")], next_before_id: null });
    renderWithIntl(<RoleTimeline roleId={7} />);
    await userEvent.click(await screen.findByRole("button", { name: "Show more" }));
    await screen.findByRole("alert");

    await userEvent.click(screen.getByRole("button", { name: "Show more" }));

    await waitFor(() =>
      expect(screen.getAllByRole("listitem")).toHaveLength(HISTORY_PAGE_SIZE + 1),
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(fetchAuditHistory).toHaveBeenLastCalledWith(
      "test-token",
      "role",
      "7",
      {},
      PAGE_LIMIT,
      LAST_SHOWN_ID,
    );
  });

  describe("filtering by date", () => {
    const period = { from: "2026-12-01T05:00:00.000Z", to: "2026-12-16T04:59:59.999Z" };

    // A zone that is not UTC, so reading a date as UTC would give other times.
    beforeEach(() => {
      vi.stubEnv("TZ", "America/New_York");
    });

    afterEach(() => {
      vi.unstubAllEnvs();
    });

    it("asks for the period the filter names", async () => {
      fetchAuditHistory.mockResolvedValue({
        items: [event(3, "role", "updated")],
        next_before_id: null,
      });
      renderWithIntl(<RoleTimeline roleId={7} />);
      await screen.findByRole("list", { name: "Role history" });

      await userEvent.type(
        screen.getByRole("combobox", { name: "Filter history" }),
        "from:2026-12-01 to:2026-12-15",
      );

      await waitFor(() =>
        expect(fetchAuditHistory).toHaveBeenLastCalledWith(
          "test-token",
          "role",
          "7",
          period,
          PAGE_LIMIT,
          undefined,
        ),
      );
    });

    it("keeps the period when showing more", async () => {
      fetchAuditHistory.mockResolvedValue(MORE_THAN_A_PAGE);
      renderWithIntl(<RoleTimeline roleId={7} />);
      await userEvent.type(
        await screen.findByRole("combobox", { name: "Filter history" }),
        "from:2026-12-01 to:2026-12-15",
      );
      await waitFor(() =>
        expect(fetchAuditHistory).toHaveBeenLastCalledWith(
          "test-token",
          "role",
          "7",
          period,
          PAGE_LIMIT,
          undefined,
        ),
      );

      await userEvent.click(await screen.findByRole("button", { name: "Show more" }));

      expect(fetchAuditHistory).toHaveBeenLastCalledWith(
        "test-token",
        "role",
        "7",
        period,
        PAGE_LIMIT,
        LAST_SHOWN_ID,
      );
    });

    it("announces that the period holds no changes", async () => {
      fetchAuditHistory.mockResolvedValue({ items: [], next_before_id: null });
      renderWithIntl(<RoleTimeline roleId={7} />);

      await userEvent.type(
        await screen.findByRole("combobox", { name: "Filter history" }),
        "from:2026-12-01",
      );

      await waitFor(() =>
        expect(screen.getByRole("status")).toHaveTextContent("No changes in this period."),
      );
    });

    it("keeps the list and asks for nothing when a date cannot be read, and says why", async () => {
      fetchAuditHistory.mockResolvedValue({
        items: [event(3, "role", "updated")],
        next_before_id: null,
      });
      renderWithIntl(<RoleTimeline roleId={7} />);
      await screen.findByRole("list", { name: "Role history" });

      await userEvent.type(screen.getByRole("combobox", { name: "Filter history" }), "from:soon");

      expect(await screen.findByRole("status")).toHaveTextContent(
        "Enter valid dates as YYYY-MM-DD. The start date must be on or before the end date.",
      );
      expect(screen.getByRole("list", { name: "Role history" })).toBeInTheDocument();
      expect(fetchAuditHistory).toHaveBeenCalledTimes(1);
    });

    it("ignores the history of a period it no longer shows", async () => {
      let resolveDecember = (_page: AuditHistoryPage) => {};
      fetchAuditHistory
        .mockResolvedValueOnce({ items: [], next_before_id: null })
        .mockReturnValueOnce(
          new Promise<AuditHistoryPage>((resolve) => (resolveDecember = resolve)),
        )
        .mockResolvedValueOnce({ items: [event(1, "role", "created")], next_before_id: null });
      renderWithIntl(<RoleTimeline roleId={7} />);
      const bar = await screen.findByRole("combobox", { name: "Filter history" });
      await userEvent.type(bar, "from:2026-12-01");
      await waitFor(() => expect(fetchAuditHistory).toHaveBeenCalledTimes(2));

      await userEvent.clear(bar);
      await userEvent.type(bar, "from:2026-11-01");
      await screen.findByText(/created the role/);
      await act(async () =>
        resolveDecember({ items: [event(3, "role", "updated")], next_before_id: null }),
      );

      expect(screen.queryByText(/updated the role/)).not.toBeInTheDocument();
      expect(screen.getByText(/created the role/)).toBeInTheDocument();
    });
  });
});

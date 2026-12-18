import { describe, it, expect, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithIntl } from "@/tests/intl";
import { useFocusOnShow } from "@/core/permissions/hooks";
import {
  ListFooter,
  ListTable,
  NameCell,
  SinceCell,
} from "@/core/permissions/components/ui/ListTable";

interface Person {
  id: number;
  name: string;
  joined: string;
}

const PEOPLE: Person[] = [
  { id: 1, name: "Sara Ahmed", joined: "2026-10-20T09:00:00Z" },
  { id: 2, name: "Omar Farooq", joined: "2026-11-02T09:00:00Z" },
];

const COLUMNS = [{ label: "Person" }, { label: "Since", className: "w-48" }];

/** The table of PEOPLE, with a button that focuses Omar's row. */
function PeopleTable({ onRemove }: { onRemove?: (person: Person) => void }) {
  const { getRef, focus } = useFocusOnShow();
  return (
    <>
      <ListTable
        label="People"
        columns={COLUMNS}
        entries={PEOPLE}
        getKey={(person) => String(person.id)}
        getRowRef={getRef}
        renderCells={(person) => (
          <>
            <NameCell avatar={<span>avatar</span>} name={person.name} detail={`#${person.id}`} />
            <SinceCell date={person.joined} />
          </>
        )}
        action={
          onRemove && {
            header: "Actions",
            button: "Remove",
            getLabel: (person) => `Remove ${person.name}`,
            onClick: onRemove,
          }
        }
      />
      <button onClick={() => focus("2")}>Focus</button>
    </>
  );
}

function renderTable(onRemove?: (person: Person) => void) {
  renderWithIntl(<PeopleTable onRemove={onRemove} />);
}

describe("ListTable", () => {
  it("shows a row of cells for each entry under the columns' headers", () => {
    renderTable();

    const table = screen.getByRole("table", { name: "People" });
    expect(within(table).getByRole("columnheader", { name: "Person" })).toBeInTheDocument();
    expect(within(table).getByRole("columnheader", { name: "Since" })).toHaveClass("w-48");
    const row = within(table).getByRole("row", { name: /Sara Ahmed/ });
    expect(within(row).getByText("#1")).toBeInTheDocument();
    expect(within(row).getByText("Oct 20, 2026")).toBeInTheDocument();
    expect(within(table).getByRole("row", { name: /Omar Farooq/ })).toBeInTheDocument();
  });

  it("moves focus to the row of the entry's key", async () => {
    renderTable();

    await userEvent.click(screen.getByRole("button", { name: "Focus" }));

    expect(screen.getByRole("row", { name: /Omar Farooq/ })).toHaveFocus();
  });

  it("offers the action on each row, named for its entry", async () => {
    const onRemove = vi.fn();
    renderTable(onRemove);

    expect(screen.getByRole("columnheader", { name: "Actions" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove Omar Farooq" }));

    expect(onRemove).toHaveBeenCalledWith(PEOPLE[1]);
  });

  it("has no action column without an action", () => {
    renderTable();

    expect(screen.queryByRole("columnheader", { name: "Actions" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove/ })).not.toBeInTheDocument();
  });
});

describe("ListFooter", () => {
  it("says how many show, with Show more when more remain", async () => {
    const onShowMore = vi.fn();
    renderWithIntl(
      <ListFooter
        summary="Showing 2 of 5"
        list={{ hasNextPage: true, more: "idle" }}
        onShowMore={onShowMore}
      />,
    );

    expect(screen.getByText("Showing 2 of 5")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(onShowMore).toHaveBeenCalledTimes(1);
  });

  it("gives Show more the ref it is handed, so it can take focus", () => {
    const showMoreRef = vi.fn();
    renderWithIntl(
      <ListFooter
        summary="Showing 2 of 5"
        list={{ hasNextPage: true, more: "idle" }}
        onShowMore={vi.fn()}
        showMoreRef={showMoreRef}
      />,
    );

    expect(showMoreRef).toHaveBeenCalledWith(screen.getByRole("button", { name: "Show more" }));
  });

  it("offers no more on the last page", () => {
    renderWithIntl(
      <ListFooter
        summary="Showing 2 of 2"
        list={{ hasNextPage: false, more: "idle" }}
        onShowMore={vi.fn()}
      />,
    );

    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();
  });

  it("says so when more can't be loaded", () => {
    renderWithIntl(
      <ListFooter
        summary="Showing 2 of 5"
        list={{ hasNextPage: true, more: "failed" }}
        onShowMore={vi.fn()}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't load more. Try again.");
  });
});

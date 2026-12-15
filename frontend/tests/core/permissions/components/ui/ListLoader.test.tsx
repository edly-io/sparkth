import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import en from "@/core/i18n/catalogs/en";
import { renderWithIntl } from "@/tests/intl";

const auth = vi.hoisted(() => ({ token: "test-token" as string | null }));
vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: auth.token }) }));

import { ListLoader } from "@/core/permissions/components/ui/ListLoader";

interface Entry {
  id: number;
  name: string;
  description: string | null;
}

const load = vi.fn<(token: string) => Promise<Entry[]>>();

beforeEach(() => {
  vi.clearAllMocks();
  auth.token = "test-token";
  vi.spyOn(console, "error").mockImplementation(() => {});
});

// A new element each call, so a re-render reaches the loader and it reads the token again.
const loader = () => (
  <ListLoader load={load} empty="No roles yet." loadFailed="Couldn't load.">
    {(entries) => (
      <ul aria-label="Roles">
        {entries.map(({ id, name, description }) => (
          <li key={id}>
            {name} {description}
          </li>
        ))}
      </ul>
    )}
  </ListLoader>
);

function renderLoader() {
  return renderWithIntl(loader());
}

describe("ListLoader", () => {
  it("hands its children the entries in the order loaded", async () => {
    load.mockResolvedValue([
      { id: 1, name: "admin", description: "Everything" },
      { id: 2, name: "viewer", description: null },
    ]);
    renderLoader();

    const list = await screen.findByRole("list", { name: "Roles" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("admin");
    expect(items[0]).toHaveTextContent("Everything");
    expect(items[1]).toHaveTextContent("viewer");
    expect(load).toHaveBeenCalledWith("test-token");
  });

  it("says so when there are no entries", async () => {
    load.mockResolvedValue([]);
    renderLoader();

    expect(await screen.findByText("No roles yet.")).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });

  it("shows an error when loading fails", async () => {
    load.mockRejectedValue(new Error("boom"));
    renderLoader();

    expect(await screen.findByText("Couldn't load.")).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });

  it("waits for a token before loading", () => {
    auth.token = null;
    renderLoader();

    expect(load).not.toHaveBeenCalled();
  });

  it("stops showing the entries when the token goes away", async () => {
    load.mockResolvedValue([{ id: 1, name: "admin", description: null }]);
    const { rerender } = renderLoader();
    await screen.findByRole("list", { name: "Roles" });

    auth.token = null;
    // A bare provider, as renderWithIntl renders, so the loader stays mounted.
    rerender(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={en}>
        {loader()}
      </NextIntlClientProvider>,
    );

    expect(screen.queryByRole("list", { name: "Roles" })).not.toBeInTheDocument();
  });
});

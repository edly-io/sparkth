import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { renderWithIntl } from "@/tests/intl";
import type { UserSummary } from "@/core/users/client";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const listUsers = vi.hoisted(() => vi.fn());
vi.mock("@/core/users/client", () => ({ listUsers }));

import { UserPicker } from "@/core/permissions/components/ui/UserPicker";
import type { SelectedUser } from "@/core/permissions/types";

const SARA: UserSummary = {
  id: 17,
  name: "Sara Ahmed",
  username: "sara",
  email: "sara@example.com",
};
const OMAR: UserSummary = {
  id: 18,
  name: "Omar Farooq",
  username: "omar",
  email: "omar@example.com",
};

/** The label, hint and no-matches message a page gives the picker. */
const USER_LABEL = {
  label: "Find users",
  hint: "Type at least 2 letters, then pick from the list. Add up to 100 users.",
  getNoMatches: (search: string) =>
    `No user matches “${search}”. Users need a Sparkth account before they can get a role.`,
};

/** A one-user picker that keeps the user it chose. */
function OneUserPicker({ onChange = () => {} }: { onChange?: (users: SelectedUser[]) => void }) {
  const [chosen, setChosen] = useState<SelectedUser[]>([]);
  return (
    <UserPicker
      {...USER_LABEL}
      label="Which user"
      selected={chosen}
      onChange={(users) => {
        setChosen(users);
        onChange(users);
      }}
    />
  );
}

/** Types `text` into the user search. */
async function search(text: string) {
  await userEvent.type(screen.getByRole("combobox", { name: "Find users" }), text);
}

describe("UserPicker", () => {
  beforeEach(() => {
    listUsers.mockReset();
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  it("searches once two letters are typed, and lists the users found under the box", async () => {
    listUsers.mockResolvedValue([SARA, OMAR]);
    renderWithIntl(<UserPicker {...USER_LABEL} max={100} selected={[]} onChange={() => {}} />);
    expect(
      screen.getByText("Type at least 2 letters, then pick from the list. Add up to 100 users."),
    ).toBeInTheDocument();

    await search("s");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    await search("a");

    const results = await screen.findByRole("listbox", { name: "Matching users" });
    expect(
      within(results)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual([
      expect.stringContaining("sara@example.com · sara"),
      expect.stringContaining("omar@example.com · omar"),
    ]);
    expect(listUsers).toHaveBeenCalledExactlyOnceWith("test-token", {
      identifier: "sa",
      limit: 10,
    });
  });

  it("adds a user when their result is clicked, and marks one already added", async () => {
    listUsers.mockResolvedValue([SARA, OMAR]);
    const onChange = vi.fn();
    renderWithIntl(<UserPicker {...USER_LABEL} max={100} selected={[OMAR]} onChange={onChange} />);

    await search("ah");
    await userEvent.click(await screen.findByRole("option", { name: /Sara Ahmed/ }));

    expect(onChange).toHaveBeenCalledExactlyOnceWith([OMAR, SARA]);
    const omar = screen.getByRole("option", { name: /Omar Farooq/ });
    expect(omar).toHaveAttribute("aria-selected", "true");
    expect(omar).toHaveTextContent("Added");
  });

  it("adds the highlighted user with the keyboard, keeping focus in the search", async () => {
    listUsers.mockResolvedValue([SARA, OMAR]);
    const onChange = vi.fn();
    renderWithIntl(<UserPicker {...USER_LABEL} max={100} selected={[]} onChange={onChange} />);

    await search("ah");
    await screen.findByRole("listbox");
    await userEvent.keyboard("{ArrowDown}{ArrowDown}{Enter}");

    expect(onChange).toHaveBeenCalledExactlyOnceWith([OMAR]);
    expect(screen.getByRole("combobox", { name: "Find users" })).toHaveFocus();
  });

  it("keeps the results open after adding a user, and lets the next search replace the last", async () => {
    listUsers.mockResolvedValue([SARA, OMAR]);
    renderWithIntl(<UserPicker {...USER_LABEL} max={100} selected={[]} onChange={() => {}} />);

    await search("ah");
    await userEvent.click(await screen.findByRole("option", { name: /Sara Ahmed/ }));
    expect(screen.getByRole("listbox", { name: "Matching users" })).toBeInTheDocument();
    await userEvent.keyboard("om");

    expect(screen.getByRole("combobox", { name: "Find users" })).toHaveValue("om");
  });

  it("lists the users added, and removes one, moving focus to the search", async () => {
    const onChange = vi.fn();
    renderWithIntl(
      <UserPicker {...USER_LABEL} max={100} selected={[SARA, OMAR]} onChange={onChange} />,
    );

    expect(screen.getByText("Selected (2)")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove Sara Ahmed from the list" }));

    expect(onChange).toHaveBeenCalledExactlyOnceWith([OMAR]);
    expect(screen.getByRole("combobox", { name: "Find users" })).toHaveFocus();
  });

  it("shows no selected list until someone is added", () => {
    renderWithIntl(<UserPicker {...USER_LABEL} max={100} selected={[]} onChange={() => {}} />);

    expect(screen.queryByText(/Selected/)).not.toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Selected users" })).not.toBeInTheDocument();
  });

  it("says when no user matches the search", async () => {
    listUsers.mockResolvedValue([]);
    renderWithIntl(<UserPicker {...USER_LABEL} max={100} selected={[]} onChange={() => {}} />);

    await search("zz");

    expect(
      await screen.findByText(
        "No user matches “zz”. Users need a Sparkth account before they can get a role.",
      ),
    ).toBeInTheDocument();
  });

  it("says so when the search fails", async () => {
    listUsers.mockRejectedValue(new Error("boom"));
    renderWithIntl(<UserPicker {...USER_LABEL} max={100} selected={[]} onChange={() => {}} />);

    await search("sa");

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't search users. Try again.");
  });

  it("keeps the search within the length the server accepts", () => {
    renderWithIntl(<UserPicker {...USER_LABEL} max={100} selected={[]} onChange={() => {}} />);

    expect(screen.getByRole("combobox", { name: "Find users" })).toHaveAttribute("maxLength", "50");
  });

  it("keeps the last results while the next search loads, then shows the new ones", async () => {
    let answerLater!: (users: UserSummary[]) => void;
    listUsers
      .mockResolvedValueOnce([SARA])
      .mockReturnValueOnce(new Promise((resolve) => (answerLater = resolve)));
    renderWithIntl(<UserPicker {...USER_LABEL} max={100} selected={[]} onChange={() => {}} />);

    await search("sa");
    await screen.findByRole("option", { name: /Sara Ahmed/ });
    await search("r");
    await waitFor(() => expect(listUsers).toHaveBeenCalledTimes(2));
    expect(screen.getByRole("option", { name: /Sara Ahmed/ })).toBeInTheDocument();
    answerLater([OMAR]);

    expect(await screen.findByRole("option", { name: /Omar Farooq/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Sara Ahmed/ })).not.toBeInTheDocument();
  });

  it("waits for typing to pause, then searches once for the whole text", async () => {
    listUsers.mockResolvedValue([SARA]);
    renderWithIntl(<UserPicker {...USER_LABEL} max={100} selected={[]} onChange={() => {}} />);

    await search("sara");
    await screen.findByRole("option", { name: /Sara Ahmed/ });

    expect(listUsers).toHaveBeenCalledOnce();
    expect(listUsers).toHaveBeenCalledWith("test-token", { identifier: "sara", limit: 10 });
  });

  it("drops an older answer that comes after a newer one", async () => {
    let answerFirst!: (users: UserSummary[]) => void;
    listUsers
      .mockReturnValueOnce(new Promise((resolve) => (answerFirst = resolve)))
      .mockResolvedValueOnce([OMAR]);
    renderWithIntl(<UserPicker {...USER_LABEL} max={100} selected={[]} onChange={() => {}} />);

    await search("sa");
    await waitFor(() => expect(listUsers).toHaveBeenCalledOnce());
    await search("r");
    await screen.findByRole("option", { name: /Omar Farooq/ });
    answerFirst([SARA]);

    await waitFor(() => expect(screen.queryByRole("option", { name: /Sara Ahmed/ })).toBeNull());
    expect(screen.getByRole("option", { name: /Omar Farooq/ })).toBeInTheDocument();
  });

  it("says no user matches only for the text that found no one", async () => {
    listUsers.mockResolvedValueOnce([]).mockReturnValueOnce(new Promise(() => {}));
    renderWithIntl(<UserPicker {...USER_LABEL} max={100} selected={[]} onChange={() => {}} />);

    await search("zzx");
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent("No user matches “zzx”."),
    );
    await userEvent.keyboard("{Backspace}");

    expect(screen.getByRole("status")).not.toHaveTextContent("No user matches");
  });

  it("says it is searching while the first answer is on its way", async () => {
    listUsers.mockReturnValue(new Promise(() => {}));
    renderWithIntl(<UserPicker {...USER_LABEL} max={100} selected={[]} onChange={() => {}} />);

    await search("sa");

    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Searching…"));
  });

  it("stops offering users once as many as allowed are added, and says why", async () => {
    listUsers.mockResolvedValue([SARA]);
    const three = Array.from({ length: 3 }, (_, index) => ({ ...OMAR, id: 1000 + index }));
    renderWithIntl(<UserPicker {...USER_LABEL} max={3} selected={three} onChange={() => {}} />);

    await search("sa");

    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent(
        "You've added 3 users, the most you can add at once.",
      ),
    );
    expect(screen.queryByRole("option")).not.toBeInTheDocument();
  });

  describe("choosing one user", () => {
    it("shows the user chosen in the box, without searching for them again", async () => {
      listUsers.mockResolvedValueOnce([SARA]);
      const onChange = vi.fn();
      renderWithIntl(<OneUserPicker onChange={onChange} />);

      await userEvent.type(screen.getByRole("combobox", { name: "Which user" }), "sa");
      await userEvent.click(await screen.findByRole("option", { name: /Sara Ahmed/ }));
      expect(onChange).toHaveBeenCalledWith([SARA]);
      await new Promise((resolve) => setTimeout(resolve, 400));

      expect(screen.getByRole("combobox", { name: "Which user" })).toHaveValue("Sara Ahmed");
      expect(listUsers).toHaveBeenCalledOnce();
      expect(screen.queryByRole("list", { name: "Selected users" })).not.toBeInTheDocument();
    });

    it("forgets the user chosen once the search changes", async () => {
      const onChange = vi.fn();
      renderWithIntl(
        <UserPicker {...USER_LABEL} label="Which user" selected={[SARA]} onChange={onChange} />,
      );

      await userEvent.type(screen.getByRole("combobox", { name: "Which user" }), "x");

      expect(onChange).toHaveBeenLastCalledWith([]);
    });
  });
});

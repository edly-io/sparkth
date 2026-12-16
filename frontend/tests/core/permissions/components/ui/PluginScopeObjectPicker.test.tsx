import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { renderWithIntl } from "@/tests/intl";
import { PluginScopeObjectPicker } from "@/core/permissions/components/ui/PluginScopeObjectPicker";
import type { ScopeObject } from "@/core/permissions/types";
import type { PluginPermissionScope } from "@/lib/permissions/slots";

vi.mock("@/core/auth/hooks", () => ({ useAuth: () => ({ token: "test-token" }) }));
const listUsers = vi.hoisted(() => vi.fn());
vi.mock("@/core/users/client", () => ({ listUsers }));

const listObjects = vi.fn<PluginPermissionScope["listObjects"]>();
const CONVERSATION: PluginPermissionScope = { name: "conversation", parent: "user", listObjects };
const SARA = { id: 17, name: "Sara Ahmed", username: "sara", email: "sara@example.com" };

/** A picker that keeps its own choice and reports every change to `onChange`. */
function Picker({
  pluginScope = CONVERSATION,
  initialChoice = null,
  onChange = () => {},
}: {
  pluginScope?: PluginPermissionScope;
  initialChoice?: ScopeObject | null;
  onChange?: (object: ScopeObject | null) => void;
}) {
  const [choice, setChoice] = useState<ScopeObject | null>(initialChoice);
  return (
    <PluginScopeObjectPicker
      pluginScope={pluginScope}
      objects={{ group: [{ id: "3", name: "CS staff" }] }}
      value={choice}
      onChange={(next) => {
        setChoice(next);
        onChange(next);
      }}
    />
  );
}

async function pickSara() {
  await userEvent.type(screen.getByRole("combobox", { name: "Which user" }), "sa");
  await userEvent.click(await screen.findByRole("option", { name: /Sara Ahmed/ }));
}

describe("PluginScopeObjectPicker", () => {
  beforeEach(() => {
    listUsers.mockReset();
    listUsers.mockResolvedValue([SARA]);
    listObjects.mockReset();
  });

  it("asks for the owner first, and lists nothing before one is picked", () => {
    renderWithIntl(<Picker />);

    expect(screen.getByRole("combobox", { name: "Which user" })).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Conversation" })).not.toBeInTheDocument();
    expect(listObjects).not.toHaveBeenCalled();
  });

  it("lists the picked owner's objects, and reports the one chosen", async () => {
    listObjects.mockResolvedValue([{ id: "abc", name: "Week 1 quiz" }]);
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);

    await pickSara();
    await userEvent.click(await screen.findByRole("combobox", { name: "Conversation" }));
    await userEvent.click(screen.getByRole("option", { name: "Week 1 quiz" }));

    expect(listObjects).toHaveBeenCalledWith("test-token", "17");
    expect(onChange).toHaveBeenLastCalledWith({ id: "abc", name: "Week 1 quiz" });
  });

  it("names an object that has no name Untitled", async () => {
    listObjects.mockResolvedValue([{ id: "def", name: "" }]);
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);

    await pickSara();
    await userEvent.click(await screen.findByRole("combobox", { name: "Conversation" }));
    await userEvent.click(screen.getByRole("option", { name: "Untitled" }));

    expect(onChange).toHaveBeenLastCalledWith({ id: "def", name: "Untitled" });
  });

  it("says so when the owner has nothing to pick", async () => {
    listObjects.mockResolvedValue([]);
    renderWithIntl(<Picker />);

    await pickSara();

    expect(await screen.findByText("There is nothing to pick here.")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Conversation" })).not.toBeInTheDocument();
  });

  it("says so when the list cannot be loaded", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    listObjects.mockRejectedValue(new Error("Failed to load conversations: HTTP 403"));
    renderWithIntl(<Picker />);

    await pickSara();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load the list. You may not have access to it, or try again later.",
    );
  });

  it("forgets the object chosen when another owner is searched for", async () => {
    listObjects.mockResolvedValue([{ id: "abc", name: "Week 1 quiz" }]);
    const onChange = vi.fn();
    renderWithIntl(<Picker onChange={onChange} />);
    await pickSara();
    await userEvent.click(await screen.findByRole("combobox", { name: "Conversation" }));
    await userEvent.click(screen.getByRole("option", { name: "Week 1 quiz" }));

    await userEvent.type(screen.getByRole("combobox", { name: "Which user" }), "x");

    expect(onChange).toHaveBeenLastCalledWith(null);
    expect(screen.queryByRole("combobox", { name: "Conversation" })).not.toBeInTheDocument();
  });

  it("forgets an object chosen earlier when it opens with no owner picked", () => {
    const onChange = vi.fn();

    renderWithIntl(
      <Picker initialChoice={{ id: "abc", name: "Week 1 quiz" }} onChange={onChange} />,
    );

    expect(onChange).toHaveBeenCalledWith(null);
  });

  it("lists the latest owner's objects when an earlier owner's list arrives late", async () => {
    const OMAR = { id: 18, name: "Omar Khan", username: "omar", email: "omar@example.com" };
    listUsers.mockResolvedValue([SARA, OMAR]);
    let answerForSara: (objects: ScopeObject[]) => void = () => {};
    listObjects.mockImplementation((_token, ownerId) =>
      ownerId === "17"
        ? new Promise((resolve) => {
            answerForSara = resolve;
          })
        : Promise.resolve([{ id: "omar-1", name: "Omar's notes" }]),
    );
    renderWithIntl(<Picker />);
    await pickSara();

    await userEvent.clear(screen.getByRole("combobox", { name: "Which user" }));
    await userEvent.type(screen.getByRole("combobox", { name: "Which user" }), "om");
    await userEvent.click(await screen.findByRole("option", { name: /Omar Khan/ }));
    await screen.findByRole("combobox", { name: "Conversation" });
    await act(async () => answerForSara([{ id: "sara-1", name: "Sara's notes" }]));

    await userEvent.click(screen.getByRole("combobox", { name: "Conversation" }));
    expect(screen.getByRole("option", { name: "Omar's notes" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "Sara's notes" })).not.toBeInTheDocument();
  });

  it("picks the parent from a list when the parent is not a user", async () => {
    listObjects.mockResolvedValue([{ id: "abc", name: "Week 1 quiz" }]);
    renderWithIntl(<Picker pluginScope={{ ...CONVERSATION, parent: "group" }} />);

    await userEvent.click(screen.getByRole("combobox", { name: "Which group" }));
    await userEvent.click(screen.getByRole("option", { name: "CS staff" }));

    expect(await screen.findByRole("combobox", { name: "Conversation" })).toBeInTheDocument();
    expect(listObjects).toHaveBeenCalledWith("test-token", "3");
  });

  it("lists every object straight away for a scope with no parent", async () => {
    listObjects.mockResolvedValue([{ id: "abc", name: "Week 1 quiz" }]);
    renderWithIntl(<Picker pluginScope={{ name: "conversation", listObjects }} />);

    expect(await screen.findByRole("combobox", { name: "Conversation" })).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Which user" })).not.toBeInTheDocument();
    expect(listObjects).toHaveBeenCalledWith("test-token", undefined);
  });
});

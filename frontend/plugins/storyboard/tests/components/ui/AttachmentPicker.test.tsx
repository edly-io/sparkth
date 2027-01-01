import { useState } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { AttachedDocument } from "@/plugins/compose/lib";
import { renderWithIntl } from "@/lib/testing/intl";
import AttachmentPicker from "@/plugins/storyboard/src/components/ui/AttachmentPicker";
import { attachStoryboards } from "@/plugins/storyboard/src/client";
import type { AttachStoryboardsResponse } from "@/plugins/storyboard/src/client";
import en from "@/plugins/storyboard/src/i18n/en.json";

vi.mock("@/lib/auth/hooks", () => ({ useAuth: () => ({ token: "tok" }) }));
vi.mock("@/plugins/storyboard/src/client", () => ({ attachStoryboards: vi.fn() }));

const LINK_A = "https://docs.google.com/document/d/a/edit";
const LINK_B = "https://docs.google.com/document/d/b/edit";

const notes = { documentId: 3, name: "notes.pdf" };
const module1 = { documentId: 12, name: "Module 1" };
const NOT_READABLE = "Sparkth cannot read this link. Check that you have access to it.";

beforeEach(() => {
  vi.mocked(attachStoryboards).mockReset();
});

function reply(response: Partial<AttachStoryboardsResponse>) {
  vi.mocked(attachStoryboards).mockResolvedValue({ documents: [], errors: [], ...response });
}

// Hosts the picker the way Compose does: choosing documents or closing unmounts it.
function Host({
  selected,
  onSelect,
  onClose,
}: {
  selected: AttachedDocument[];
  onSelect: (documents: AttachedDocument[]) => void;
  onClose: () => void;
}) {
  const [open, setOpen] = useState(true);
  if (!open) return <p>picker closed</p>;
  return (
    <AttachmentPicker
      selected={selected}
      onSelect={(documents) => {
        setOpen(false);
        onSelect(documents);
      }}
      onClose={() => {
        setOpen(false);
        onClose();
      }}
    />
  );
}

function renderPicker(selected = [notes]) {
  const onSelect = vi.fn();
  const onClose = vi.fn();
  renderWithIntl(<Host selected={selected} onSelect={onSelect} onClose={onClose} />, en);
  return { onSelect, onClose, user: userEvent.setup() };
}

function linksBox() {
  return screen.getByRole("textbox", { name: "Storyboard links" });
}

async function paste(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.click(linksBox());
  await user.paste(text);
}

const attachButton = () => screen.getByRole("button", { name: "Attach" });

describe("AttachmentPicker", () => {
  it("hands over the documents of pasted links beside the ones already attached, once", async () => {
    reply({ documents: [{ id: 12, name: "Module 1", source: "storyboard" }] });
    const { onSelect, onClose, user } = renderPicker();

    await paste(user, LINK_A);
    await user.click(attachButton());

    await waitFor(() => expect(onSelect).toHaveBeenCalledOnce());
    expect(attachStoryboards).toHaveBeenCalledWith("tok", [LINK_A]);
    expect(onSelect).toHaveBeenCalledWith([notes, module1]);
    expect(onClose).not.toHaveBeenCalled();
  });

  it("does not attach a document twice when it is already attached", async () => {
    reply({
      documents: [
        { id: 3, name: "notes.pdf", source: "storyboard" },
        { id: 12, name: "Module 1", source: "storyboard" },
      ],
    });
    const { onSelect, user } = renderPicker();

    await paste(user, LINK_A);
    await user.click(attachButton());

    await waitFor(() => expect(onSelect).toHaveBeenCalledOnce());
    expect(onSelect).toHaveBeenCalledWith([notes, module1]);
  });

  it("only closes when every document it found is already attached", async () => {
    reply({ documents: [{ id: 3, name: "notes.pdf", source: "storyboard" }] });
    const { onSelect, onClose, user } = renderPicker();

    await paste(user, LINK_A);
    await user.click(attachButton());

    await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("closes when the links gave no documents and no errors", async () => {
    reply({});
    const { onSelect, onClose, user } = renderPicker();

    await paste(user, LINK_A);
    await user.click(attachButton());

    await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("sends the trimmed links and ignores blank lines", async () => {
    reply({ documents: [{ id: 12, name: "Module 1", source: "storyboard" }] });
    const { onSelect, user } = renderPicker();

    await paste(user, `  ${LINK_A}  \n\n   \n${LINK_B}\n`);
    await user.click(attachButton());

    await waitFor(() => expect(onSelect).toHaveBeenCalled());
    expect(attachStoryboards).toHaveBeenCalledWith("tok", [LINK_A, LINK_B]);
  });

  it("cannot attach until a link is pasted", async () => {
    const { user } = renderPicker();

    expect(attachButton()).toBeDisabled();
    await paste(user, "  \n \n");
    expect(attachButton()).toBeDisabled();
    await paste(user, LINK_A);
    expect(attachButton()).toBeEnabled();
  });

  it("closes without attaching when cancelled before anything is attached", async () => {
    const { onSelect, onClose, user } = renderPicker();

    await paste(user, LINK_A);
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(onClose).toHaveBeenCalledOnce();
    expect(attachStoryboards).not.toHaveBeenCalled();
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("shows that it is attaching until the request ends", async () => {
    let finish: (response: AttachStoryboardsResponse) => void = () => {};
    vi.mocked(attachStoryboards).mockReturnValue(new Promise((resolve) => (finish = resolve)));
    const { onSelect, user } = renderPicker();

    await paste(user, LINK_A);
    await user.click(attachButton());

    expect(await screen.findByRole("button", { name: "Attaching…" })).toBeDisabled();
    expect(onSelect).not.toHaveBeenCalled();
    finish({ documents: [{ id: 12, name: "Module 1", source: "storyboard" }], errors: [] });
    await waitFor(() => expect(onSelect).toHaveBeenCalled());
  });

  it("lists the sources Sparkth can read for a link it does not recognise", async () => {
    const link = "https://contoso.sharepoint.com/x";
    reply({ errors: [{ link, error: "not_recognised", readers: ["Google Docs", "Notion"] }] });
    const { onSelect, onClose, user } = renderPicker();

    await paste(user, link);
    await user.click(attachButton());

    expect(
      await screen.findByText(
        "Sparkth cannot read this link. It can read links from: Google Docs and Notion.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(link, { selector: "li *" })).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("names the source the route reports as not connected", async () => {
    reply({
      errors: [
        { link: LINK_A, error: "source_not_connected", readers: [], source: "Google Drive" },
      ],
    });
    const { onSelect, user } = renderPicker();

    await paste(user, LINK_A);
    await user.click(attachButton());

    expect(
      await screen.findByText("Connect Google Drive to attach this link."),
    ).toBeInTheDocument();
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("keeps the attached documents and the failed links on screen after a partial success", async () => {
    reply({
      documents: [{ id: 12, name: "Module 1", source: "storyboard" }],
      errors: [{ link: LINK_B, error: "not_readable", readers: [], source: "Google Docs" }],
    });
    const { onSelect, onClose, user } = renderPicker();

    await paste(user, `${LINK_A}\n${LINK_B}`);
    await user.click(attachButton());

    expect(
      await screen.findByText(
        "Sparkth cannot read this link from Google Docs. Check that you have access to it.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Attached: Module 1")).toBeInTheDocument();
    expect(linksBox()).toHaveValue(LINK_B);
    expect(onSelect).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("hands the attached documents over when cancelled after a partial success", async () => {
    reply({
      documents: [{ id: 12, name: "Module 1", source: "storyboard" }],
      errors: [{ link: LINK_B, error: "not_readable", readers: [], source: null }],
    });
    const { onSelect, onClose, user } = renderPicker();
    await paste(user, `${LINK_A}\n${LINK_B}`);
    await user.click(attachButton());
    await screen.findByText("Attached: Module 1");

    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(onSelect).toHaveBeenCalledOnce();
    expect(onSelect).toHaveBeenCalledWith([notes, module1]);
    expect(onClose).not.toHaveBeenCalled();
  });

  it("hands the attached documents over once when closed with Escape", async () => {
    reply({
      documents: [{ id: 12, name: "Module 1", source: "storyboard" }],
      errors: [{ link: LINK_B, error: "not_readable", readers: [], source: null }],
    });
    const { onSelect, user } = renderPicker();
    await paste(user, `${LINK_A}\n${LINK_B}`);
    await user.click(attachButton());
    await screen.findByText("Attached: Module 1");

    await user.keyboard("{Escape}");

    expect(onSelect).toHaveBeenCalledOnce();
    expect(onSelect).toHaveBeenCalledWith([notes, module1]);
  });

  it("hands over the documents of every attempt once, without repeating one", async () => {
    reply({
      documents: [{ id: 12, name: "Module 1", source: "storyboard" }],
      errors: [{ link: LINK_B, error: "not_readable", readers: [], source: null }],
    });
    const { onSelect, user } = renderPicker();
    await paste(user, `${LINK_A}\n${LINK_B}`);
    await user.click(attachButton());
    await screen.findByText("Attached: Module 1");

    reply({
      documents: [
        { id: 12, name: "Module 1", source: "storyboard" },
        { id: 13, name: "Module 2", source: "storyboard" },
      ],
    });
    await user.click(attachButton());

    await waitFor(() => expect(onSelect).toHaveBeenCalledOnce());
    expect(onSelect).toHaveBeenCalledWith([notes, module1, { documentId: 13, name: "Module 2" }]);
  });

  it("clears the earlier errors when it attaches again", async () => {
    reply({ errors: [{ link: LINK_A, error: "not_readable", readers: [], source: null }] });
    const { onSelect, user } = renderPicker();
    await paste(user, LINK_A);
    await user.click(attachButton());
    await screen.findByText(NOT_READABLE);

    reply({ documents: [{ id: 12, name: "Module 1", source: "storyboard" }] });
    await user.click(attachButton());

    await waitFor(() => expect(onSelect).toHaveBeenCalled());
    expect(screen.queryByText(NOT_READABLE)).not.toBeInTheDocument();
  });

  it("announces the failed links and ties them to the field", async () => {
    reply({ errors: [{ link: LINK_A, error: "not_readable", readers: [], source: null }] });
    const { user } = renderPicker();

    expect(linksBox()).not.toHaveAttribute("aria-invalid");
    expect(linksBox()).not.toHaveAccessibleDescription();
    await paste(user, LINK_A);
    await user.click(attachButton());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(NOT_READABLE);
    expect(linksBox()).toHaveAttribute("aria-invalid", "true");
    expect(linksBox()).toHaveAccessibleDescription(new RegExp(NOT_READABLE));
  });

  it("says the links could not be attached when the request fails", async () => {
    vi.mocked(attachStoryboards).mockRejectedValue(new Error("boom"));
    const { onSelect, onClose, user } = renderPicker();

    await paste(user, LINK_A);
    await user.click(attachButton());

    expect(
      await screen.findByText("The links couldn't be attached. Try again."),
    ).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
    expect(onSelect).not.toHaveBeenCalled();
    expect(linksBox()).toHaveValue(LINK_A);
    expect(attachButton()).toBeEnabled();
  });
});

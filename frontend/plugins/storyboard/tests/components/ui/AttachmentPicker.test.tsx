import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { renderWithIntl } from "@/lib/testing/intl";
import AttachmentPicker from "@/plugins/storyboard/src/components/ui/AttachmentPicker";
import { attachStoryboards } from "@/plugins/storyboard/src/client";
import type { AttachStoryboardsResponse } from "@/plugins/storyboard/src/client";
import en from "@/plugins/storyboard/src/i18n/en.json";

vi.mock("@/lib/auth/hooks", () => ({ useAuth: () => ({ token: "tok" }) }));
vi.mock("@/plugins/storyboard/src/client", () => ({
  attachStoryboards: vi.fn(),
}));

const LINK_A = "https://docs.google.com/document/d/a/edit";
const LINK_B = "https://docs.google.com/document/d/b/edit";

const notes = { documentId: 3, name: "notes.pdf" };

beforeEach(() => {
  vi.mocked(attachStoryboards).mockReset();
});

function reply(response: Partial<AttachStoryboardsResponse>) {
  vi.mocked(attachStoryboards).mockResolvedValue({
    documents: [],
    errors: [],
    ...response,
  });
}

function renderPicker(selected = [notes]) {
  const onSelect = vi.fn();
  const onClose = vi.fn();
  renderWithIntl(
    <AttachmentPicker selected={selected} onSelect={onSelect} onClose={onClose} />,
    en,
  );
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
  it("attaches the documents of pasted links beside the ones already attached", async () => {
    reply({ documents: [{ id: 12, name: "Module 1", source: "storyboard" }] });
    const { onSelect, onClose, user } = renderPicker();

    await paste(user, LINK_A);
    await user.click(attachButton());

    await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
    expect(attachStoryboards).toHaveBeenCalledWith("tok", [LINK_A]);
    expect(onSelect).toHaveBeenCalledWith([notes, { documentId: 12, name: "Module 1" }]);
  });

  it("does not attach a document twice when it is already attached", async () => {
    reply({ documents: [{ id: 3, name: "notes.pdf", source: "storyboard" }] });
    const { onSelect, onClose, user } = renderPicker();

    await paste(user, LINK_A);
    await user.click(attachButton());

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(onSelect).toHaveBeenCalledWith([notes]);
  });

  it("sends the trimmed links and ignores blank lines", async () => {
    reply({ documents: [{ id: 12, name: "Module 1", source: "storyboard" }] });
    const { onClose, user } = renderPicker();

    await paste(user, `  ${LINK_A}  \n\n   \n${LINK_B}\n`);
    await user.click(attachButton());

    await waitFor(() => expect(onClose).toHaveBeenCalled());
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

  it("closes without attaching when cancelled", async () => {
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
    const { onClose, user } = renderPicker();

    await paste(user, LINK_A);
    await user.click(attachButton());

    expect(await screen.findByRole("button", { name: "Attaching…" })).toBeDisabled();
    expect(onClose).not.toHaveBeenCalled();
    finish({ documents: [], errors: [] });
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("lists the sources Sparkth can read for a link it does not recognise", async () => {
    const link = "https://contoso.sharepoint.com/x";
    reply({
      errors: [{ link, error: "not_recognised", readers: ["Google Docs", "Notion"] }],
    });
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
        {
          link: LINK_A,
          error: "source_not_connected",
          readers: [],
          source: "Google Drive",
        },
      ],
    });
    const { onClose, user } = renderPicker();

    await paste(user, LINK_A);
    await user.click(attachButton());

    expect(
      await screen.findByText("Connect Google Drive to attach this link."),
    ).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("attaches the links that worked, keeps only the failed ones and says why", async () => {
    reply({
      documents: [{ id: 12, name: "Module 1", source: "storyboard" }],
      errors: [
        {
          link: LINK_B,
          error: "not_readable",
          readers: [],
          source: "Google Docs",
        },
      ],
    });
    const { onSelect, onClose, user } = renderPicker();

    await paste(user, `${LINK_A}\n${LINK_B}`);
    await user.click(attachButton());

    expect(
      await screen.findByText(
        "Sparkth cannot read this link from Google Docs. Check that you have access to it.",
      ),
    ).toBeInTheDocument();
    expect(onSelect).toHaveBeenCalledWith([notes, { documentId: 12, name: "Module 1" }]);
    expect(onClose).not.toHaveBeenCalled();
    expect(linksBox()).toHaveValue(LINK_B);
  });

  it("clears the earlier errors when it attaches again", async () => {
    reply({
      errors: [{ link: LINK_A, error: "not_readable", readers: [], source: null }],
    });
    const { onClose, user } = renderPicker();
    await paste(user, LINK_A);
    await user.click(attachButton());
    await screen.findByText("Sparkth cannot read this link. Check that you have access to it.");

    reply({ documents: [{ id: 12, name: "Module 1", source: "storyboard" }] });
    await user.click(attachButton());

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(
      screen.queryByText("Sparkth cannot read this link. Check that you have access to it."),
    ).not.toBeInTheDocument();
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

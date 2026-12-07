import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach } from "vitest";

import { ApiRequestError } from "@/lib/api";
import { renderWithIntl } from "@/lib/testing/intl";
import { disconnectSlack } from "@/plugins/slack/src/client";
import SlackConnectionCard from "@/plugins/slack/src/components/ui/SlackConnectionCard";
import slackEn from "@/plugins/slack/src/i18n/en.json";

const auth = vi.hoisted(() => ({ token: "test-token" as string | null }));
vi.mock("@/lib/auth/hooks", () => ({
  useAuth: () => ({ token: auth.token }),
}));

const permission = vi.hoisted(() => ({ access: "allowed" as "checking" | "allowed" | "denied" }));
const usePermissionCheck = vi.hoisted(() => vi.fn());
vi.mock("@/lib/permissions/hooks", () => ({ usePermissionCheck }));

vi.mock("@/plugins/slack/src/client", () => ({
  getAuthorizationUrl: vi.fn(),
  disconnectSlack: vi.fn(),
}));

const CONNECTED = { connected: true, team_name: "Biology 101" };

async function confirmDisconnect() {
  const onStatusChange = vi.fn();
  const onError = vi.fn();
  renderWithIntl(
    <SlackConnectionCard status={CONNECTED} onStatusChange={onStatusChange} onError={onError} />,
    slackEn,
  );
  await userEvent.click(screen.getByRole("button", { name: "Disconnect" }));
  await userEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", { name: "Disconnect" }),
  );
  return { onStatusChange, onError };
}

describe("SlackConnectionCard disconnect", () => {
  beforeEach(() => {
    vi.mocked(disconnectSlack).mockReset();
    auth.token = "test-token";
    permission.access = "allowed";
    usePermissionCheck.mockImplementation(() => permission.access);
  });

  it("disconnects after confirming", async () => {
    vi.mocked(disconnectSlack).mockResolvedValue(undefined);

    const { onStatusChange } = await confirmDisconnect();

    expect(disconnectSlack).toHaveBeenCalledWith("test-token");
    expect(onStatusChange).toHaveBeenCalledOnce();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("keeps the dialog open with the reason when disconnecting fails", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.mocked(disconnectSlack).mockRejectedValue(
      new ApiRequestError({ message: "Slack workspace not connected", fieldErrors: {} }, 404),
    );

    const { onStatusChange } = await confirmDisconnect();

    expect(await screen.findByText("Slack workspace not connected")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(onStatusChange).not.toHaveBeenCalled();
  });

  it("keeps the dialog open with an error when signed out", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    auth.token = null;

    const { onStatusChange } = await confirmDisconnect();

    expect(await screen.findByText("Failed to disconnect Slack.")).toBeInTheDocument();
    expect(disconnectSlack).not.toHaveBeenCalled();
    expect(onStatusChange).not.toHaveBeenCalled();
  });
});

describe("SlackConnectionCard connect permission", () => {
  beforeEach(() => {
    auth.token = "test-token";
    usePermissionCheck.mockImplementation(() => permission.access);
  });

  function renderCard(status: { connected: boolean; team_name?: string }) {
    renderWithIntl(
      <SlackConnectionCard status={status} onStatusChange={vi.fn()} onError={vi.fn()} />,
      slackEn,
    );
  }

  it("asks for slack.workspace.connect at the Slack plugin", () => {
    permission.access = "allowed";

    renderCard({ connected: false });

    expect(usePermissionCheck).toHaveBeenCalledWith("test-token", "slack.workspace.connect", {
      scope: "plugin",
      scopeObjectId: "slack",
    });
    expect(screen.getByRole("button", { name: "Connect Slack" })).toBeInTheDocument();
  });

  it("offers no connect button without the permission, and says who can connect", () => {
    permission.access = "denied";

    renderCard({ connected: false });

    expect(screen.queryByRole("button", { name: "Connect Slack" })).not.toBeInTheDocument();
    expect(screen.getByText("Ask your administrator to connect Slack.")).toBeInTheDocument();
  });

  it("offers no disconnect button without the permission", () => {
    permission.access = "denied";

    renderCard(CONNECTED);

    expect(screen.getByText('Connected to "Biology 101"')).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Disconnect" })).not.toBeInTheDocument();
  });

  it("offers no button while the permission is being checked", () => {
    permission.access = "checking";

    renderCard({ connected: false });

    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByText("Ask your administrator to connect Slack.")).not.toBeInTheDocument();
  });
});

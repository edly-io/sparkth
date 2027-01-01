import { act, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { StepElapsedTime } from "@/plugins/compose/src/components/ui/messages/StepElapsedTime";
import composeEn from "@/plugins/compose/src/i18n/en.json";
import { renderWithIntl } from "@/lib/testing/intl";

const MINUTE_MS = 60_000;

function renderElapsedTime() {
  return renderWithIntl(
    <p data-testid="status">
      <StepElapsedTime />
    </p>,
    { compose: composeEn.compose },
  );
}

describe("StepElapsedTime", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows each minute as it passes", () => {
    renderElapsedTime();
    expect(screen.getByTestId("status")).toHaveTextContent(/^$/);

    for (const minutes of [1, 2, 3, 4, 5]) {
      act(() => {
        vi.advanceTimersByTime(MINUTE_MS);
      });
      expect(screen.getByTestId("status")).toHaveTextContent(`${minutes} min`);
    }
  });

  it("catches up at once when the tab shows again", () => {
    renderElapsedTime();

    act(() => {
      vi.setSystemTime(Date.now() + 6 * MINUTE_MS);
      document.dispatchEvent(new Event("visibilitychange"));
    });

    expect(screen.getByTestId("status")).toHaveTextContent("6 min");
  });
});

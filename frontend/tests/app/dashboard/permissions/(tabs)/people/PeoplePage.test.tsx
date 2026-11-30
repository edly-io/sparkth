import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";

import PeoplePage from "@/app/dashboard/permissions/(tabs)/people/PeoplePage";

describe("PeoplePage", () => {
  it("says the list is not shown yet", () => {
    renderWithIntl(<PeoplePage />);

    expect(
      screen.getByText("Who has which role, and where, will be listed here."),
    ).toBeInTheDocument();
  });
});

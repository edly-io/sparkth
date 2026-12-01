import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithIntl } from "@/tests/intl";

import PeoplePage from "@/app/dashboard/permissions/(tabs)/people/PeoplePage";

describe("PeoplePage", () => {
  it("says the list is not shown yet", () => {
    renderWithIntl(<PeoplePage />);

    expect(
      screen.getByText("People and their roles will be listed here once available."),
    ).toBeInTheDocument();
  });
});

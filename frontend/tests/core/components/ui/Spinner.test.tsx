import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PageSpinner, SectionSpinner } from "@/core/components/ui/Spinner";

describe("PageSpinner", () => {
  it("shows a spinner", () => {
    const { container } = render(<PageSpinner />);

    expect(container.querySelector("svg.animate-spin")).not.toBeNull();
  });
});

describe("SectionSpinner", () => {
  it("shows a spinner announced by its label", () => {
    render(<SectionSpinner label="Loading the members" />);

    const status = screen.getByRole("status", { name: "Loading the members" });
    expect(status.querySelector("svg.animate-spin")).not.toBeNull();
  });
});

import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { OptionText } from "@/core/permissions/components/ui/OptionText";

describe("OptionText", () => {
  it("shows the option's name with its detail under it", () => {
    render(<OptionText name="CS staff" detail="Computer science" />);

    expect(screen.getByText("CS staff")).toBeInTheDocument();
    expect(screen.getByText("Computer science")).toBeInTheDocument();
  });

  it("shows the name alone when there is no detail", () => {
    const { container } = render(<OptionText name="Math instructors" detail={null} />);

    expect(container).toHaveTextContent(/^Math instructors$/);
  });
});

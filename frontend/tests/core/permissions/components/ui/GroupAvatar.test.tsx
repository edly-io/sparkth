import { describe, it, expect } from "vitest";
import { render } from "@testing-library/react";
import { GroupAvatar } from "@/core/permissions/components/ui/GroupAvatar";

describe("GroupAvatar", () => {
  it("shows an icon and no text", () => {
    const { container } = render(<GroupAvatar />);

    expect(container).toHaveTextContent(/^$/);
    expect(container.querySelector("svg")).not.toBeNull();
  });

  it("is medium-sized unless given a size", () => {
    const { container } = render(<GroupAvatar />);

    expect(container.firstElementChild).toHaveClass("h-9", "w-9");
  });

  it("takes the size given", () => {
    const { container } = render(<GroupAvatar size="lg" />);

    expect(container.firstElementChild).toHaveClass("h-12", "w-12");
  });
});

import { describe, it, expect } from "vitest";
import { render } from "@testing-library/react";
import { AssigneeAvatar } from "@/core/permissions/components/ui/AssigneeAvatar";

describe("AssigneeAvatar", () => {
  it("shows a person's first initial, in upper case", () => {
    const { container } = render(<AssigneeAvatar name=" sara Ahmed" isGroup={false} />);

    expect(container).toHaveTextContent(/^S$/);
    expect(container.querySelector("svg")).toBeNull();
  });

  it("shows an icon, not an initial, for a group", () => {
    const { container } = render(<AssigneeAvatar name="CS staff" isGroup />);

    expect(container).toHaveTextContent(/^$/);
    expect(container.querySelector("svg")).not.toBeNull();
  });

  it("is hidden from screen readers", () => {
    const { container } = render(<AssigneeAvatar name="Sara Ahmed" isGroup={false} />);

    expect(container.firstElementChild).toHaveAttribute("aria-hidden", "true");
  });
});

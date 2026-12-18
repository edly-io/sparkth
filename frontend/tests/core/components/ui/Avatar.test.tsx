import { describe, it, expect } from "vitest";
import { render } from "@testing-library/react";
import { Users } from "lucide-react";
import { Avatar } from "@/core/components/ui/Avatar";

describe("Avatar", () => {
  it("shows the first initial of a name, in upper case", () => {
    const { container } = render(<Avatar name=" sara Ahmed" />);

    expect(container).toHaveTextContent(/^S$/);
    expect(container.querySelector("svg")).toBeNull();
  });

  it("shows an icon when given one", () => {
    const { container } = render(<Avatar icon={Users} />);

    expect(container).toHaveTextContent(/^$/);
    expect(container.querySelector("svg")).not.toBeNull();
  });

  it("is hidden from screen readers", () => {
    const { container } = render(<Avatar name="Sara Ahmed" />);

    expect(container.firstElementChild).toHaveAttribute("aria-hidden", "true");
  });

  it("is medium-sized unless given a size", () => {
    const { container } = render(<Avatar icon={Users} />);

    expect(container.firstElementChild).toHaveClass("h-9", "w-9");
    expect(container.querySelector("svg")).toHaveClass("h-4", "w-4");
  });

  it("grows, icon included, at the large size", () => {
    const { container } = render(<Avatar icon={Users} size="lg" />);

    expect(container.firstElementChild).toHaveClass("h-12", "w-12");
    expect(container.querySelector("svg")).toHaveClass("h-6", "w-6");
  });

  it("takes extra classes", () => {
    const { container } = render(<Avatar name="Sara Ahmed" className="bg-primary-50" />);

    expect(container.firstElementChild).toHaveClass("bg-primary-50");
  });
});

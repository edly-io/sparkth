import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PageSpinner } from "@/core/components/ui/Spinner";

describe("PageSpinner", () => {
  it("shows a spinner", () => {
    const { container } = render(<PageSpinner />);

    expect(container.querySelector("svg.animate-spin")).not.toBeNull();
  });
});

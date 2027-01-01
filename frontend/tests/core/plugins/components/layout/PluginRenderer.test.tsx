import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import PluginRenderer from "@/core/plugins/components/layout/PluginRenderer";

vi.mock("@/core/plugins/context", () => ({
  usePlugin: () => ({ isUsable: true, config: {}, context: {} }),
  usePluginContext: () => ({ plugins: [], loading: false }),
}));

describe("PluginRenderer", () => {
  it("shows the not-found state for a definition without a page", () => {
    render(<PluginRenderer pluginName="pageless-plugin" pluginDef={{ name: "pageless-plugin" }} />);

    expect(screen.getByText("pageless-plugin")).toBeInTheDocument();
    expect(screen.getByText(/not found/)).toBeInTheDocument();
  });

  it("shows the page of a definition that has one", async () => {
    render(
      <PluginRenderer
        pluginName="paged-plugin"
        pluginDef={{
          name: "paged-plugin",
          loadComponent: () => Promise.resolve({ default: () => <p>the page</p> }),
        }}
      />,
    );

    expect(await screen.findByText("the page")).toBeInTheDocument();
    expect(screen.queryByText(/not found/)).not.toBeInTheDocument();
  });
});

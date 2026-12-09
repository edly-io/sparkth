import { describe, it, expect } from "vitest";
import { renderHook } from "@testing-library/react";

import { usePluginStatusLabels } from "@/core/settings/hooks";
import { IntlTestProvider } from "@/lib/testing/intl";

describe("usePluginStatusLabels", () => {
  it("gives the translated label of each plugin status", () => {
    const { result } = renderHook(() => usePluginStatusLabels(), { wrapper: IntlTestProvider });

    expect(result.current).toEqual({
      enabled: "Enabled",
      disabled: "Disabled",
      blocked: "Switched off by an administrator",
    });
  });
});

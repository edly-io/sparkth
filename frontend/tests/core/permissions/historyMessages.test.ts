import { createTranslator } from "next-intl";
import { describe, it, expect } from "vitest";
import en from "@/core/i18n/catalogs/en";
import { ROLE_HISTORY_EVENTS } from "@/core/permissions/constants";
import {
  getActorName,
  getHistoryMessageKey,
  getUpdateMessage,
} from "@/core/permissions/historyMessages";
import { historyEvent } from "@/tests/audit";

describe("getHistoryMessageKey", () => {
  it.each([
    ["the message listed for the event", { category: "role", action: "unassigned" }, "revoked"],
    [
      "`other` for an event that is not listed",
      { category: "plugin", action: "configured" },
      "other",
    ],
  ])("gives %s", (_case, fields, key) => {
    expect(getHistoryMessageKey(historyEvent(fields), ROLE_HISTORY_EVENTS)).toBe(key);
  });
});

describe("getUpdateMessage", () => {
  it.each([
    [
      "a rename, with the old and new name",
      { old_values: { name: "grader" }, new_values: { name: "marker" } },
      { key: "renamed", values: { from: "grader", to: "marker" } },
    ],
    [
      "a new description",
      {
        old_values: { name: "grader", description: "a" },
        new_values: { name: "grader", description: "b" },
      },
      { key: "described" },
    ],
    [
      "a rename with a new description",
      {
        old_values: { name: "grader", description: "a" },
        new_values: { name: "marker", description: "b" },
      },
      { key: "renamedAndDescribed", values: { from: "grader", to: "marker" } },
    ],
    [
      "an update with no earlier snapshot",
      { old_values: null, new_values: { name: "marker" } },
      { key: "updated" },
    ],
    ["an update with nothing it can read", { old_values: {}, new_values: {} }, { key: "updated" }],
  ])("describes %s", (_case, fields, message) => {
    expect(getUpdateMessage(historyEvent({ action: "updated", ...fields }))).toEqual(message);
  });
});

describe("getActorName", () => {
  const t = createTranslator({ locale: "en", messages: en, namespace: "permissions.history" });

  it.each([
    ["an actor by their label", {}, "Alice"],
    ["a person without a label by their id", { actor_label: null, actor_id: "42" }, "person #42"],
    [
      "a person with neither a label nor an id by their type",
      { actor_label: null, actor_id: null },
      "user",
    ],
    [
      "an actor that is not a person by its id",
      { actor_type: "api_key", actor_label: null, actor_id: "key-3" },
      "key-3",
    ],
    [
      "an actor that is not a person and has no id by its type",
      { actor_type: "system", actor_label: null, actor_id: null },
      "system",
    ],
  ])("names %s", (_case, fields, name) => {
    expect(getActorName(historyEvent(fields), t)).toBe(name);
  });
});

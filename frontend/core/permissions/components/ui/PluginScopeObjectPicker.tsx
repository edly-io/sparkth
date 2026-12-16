"use client";

import { useEffect, useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Spinner } from "@/core/components/ui/Spinner";
import {
  getScopeSearchLabels,
  ScopeObjectSearch,
  UserScopeObjectSearch,
} from "@/core/permissions/components/ui/ScopeObjectSearch";
import {
  useScopeLabel,
  useScopeObjects,
  type ScopeObjectListState,
} from "@/core/permissions/hooks";
import type { ObjectsByScope, ScopeObject } from "@/core/permissions/types";
import type { PluginPermissionScope } from "@/lib/permissions/slots";

/** Selects one object of a plugin's scope: its parent's object first when it has a parent. */
export function PluginScopeObjectPicker({
  pluginScope,
  objects,
  value,
  onChange,
}: {
  pluginScope: PluginPermissionScope;
  /** The objects each core scope can name, which a parent is picked from. */
  objects: ObjectsByScope;
  value: ScopeObject | null;
  onChange: (object: ScopeObject | null) => void;
}) {
  const t = useTranslations("permissions.assign");
  const { token } = useAuth();
  const getScopeLabel = useScopeLabel();
  const [parent, setParent] = useState<ScopeObject | null>(null);
  const parentScope = pluginScope.parent;
  const parentId = parent?.id;
  const list = useScopeObjects(pluginScope, parentId, token);
  const parentLabels = parentScope ? getScopeSearchLabels(parentScope, t) : null;
  const parentOptions = parentScope ? objects[parentScope] : undefined;

  // The page keeps the object across its steps but not the parent, so one without the other is dropped.
  useEffect(() => {
    if (parentScope && !parent && value) onChange(null);
  }, [parentScope, parent, value, onChange]);

  const changeParent = (chosen: ScopeObject | null) => {
    setParent(chosen);
    if (value) onChange(null);
  };

  return (
    <div className="space-y-4">
      {parentScope === "user" && <UserScopeObjectSearch value={parent} onChange={changeParent} />}
      {parentLabels && parentOptions && (
        <ScopeObjectSearch
          labels={parentLabels}
          options={parentOptions}
          value={parent}
          onChange={changeParent}
        />
      )}
      <ScopeObjectList
        list={list}
        label={getScopeLabel(pluginScope.name)}
        value={value}
        onChange={onChange}
      />
    </div>
  );
}

/** The loaded objects as a search, or where loading them stands. */
function ScopeObjectList({
  list,
  label,
  value,
  onChange,
}: {
  list: ScopeObjectListState;
  label: string;
  value: ScopeObject | null;
  onChange: (object: ScopeObject | null) => void;
}) {
  const t = useTranslations("permissions.assign.scope.objects");
  // Memoised so the search keeps its highlight between renders.
  const named = useMemo(
    () =>
      list.status === "loaded"
        ? list.objects.map((object) => ({ ...object, name: object.name || t("untitled") }))
        : [],
    [list, t],
  );

  if (list.status === "idle") return null;
  if (list.status === "loading") {
    return (
      <div role="status" aria-label={t("loading")}>
        <Spinner />
      </div>
    );
  }
  if (list.status === "failed") {
    return (
      <Alert severity="error" className="max-w-xl">
        {t("loadFailed")}
      </Alert>
    );
  }
  if (named.length === 0) {
    return (
      <p role="status" className="max-w-xl text-sm text-muted-foreground">
        {t("none")}
      </p>
    );
  }
  return (
    <ScopeObjectSearch
      labels={{
        label,
        placeholder: t("placeholder"),
        listLabel: t("listLabel"),
        showAllLabel: t("showAll"),
        getEmptyMessage: (search) => t("noMatches", { search }),
      }}
      options={named}
      value={value}
      onChange={onChange}
    />
  );
}

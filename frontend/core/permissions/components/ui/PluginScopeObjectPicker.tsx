"use client";

import { useEffect, useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { useAuth } from "@/core/auth/hooks";
import { Alert } from "@/core/components/ui/Alert";
import { Spinner } from "@/core/components/ui/Spinner";
import {
  getScopeSearchLabels,
  ScopeObjectSearch,
} from "@/core/permissions/components/ui/ScopeObjectSearch";
import { UserPicker } from "@/core/permissions/components/ui/UserPicker";
import { useScopeLabel } from "@/core/permissions/hooks";
import type { ObjectsByScope, ScopeObject } from "@/core/permissions/types";
import { MIN_SEARCH_QUERY_LENGTH } from "@/core/users/constants";
import type { PluginPermissionScope } from "@/lib/permissions/slots";

/** Where loading a plugin scope's objects stands: not asked for yet, in flight, failed, or loaded. */
type ObjectListState =
  | { status: "idle" | "loading" | "failed" }
  | { status: "loaded"; objects: ScopeObject[] };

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
  const [list, setList] = useState<ObjectListState>({ status: "idle" });
  const parentScope = pluginScope.parent;
  const parentId = parent?.id;
  const parentLabels = parentScope ? getScopeSearchLabels(parentScope, t) : null;
  const parentOptions = parentScope ? objects[parentScope] : undefined;

  useEffect(() => {
    if (!token || (parentScope && parentId === undefined)) {
      setList({ status: "idle" });
      return;
    }
    let active = true;
    setList({ status: "loading" });
    pluginScope
      .listObjects(token, parentId)
      .then((loaded) => {
        if (active) setList({ status: "loaded", objects: loaded });
      })
      .catch((error: unknown) => {
        console.error(`Loading the ${pluginScope.name} objects failed:`, error);
        if (active) setList({ status: "failed" });
      });
    return () => {
      active = false;
    };
  }, [token, pluginScope, parentScope, parentId]);

  // Memoised so the search keeps its highlight between renders.
  const named = useMemo(
    () =>
      list.status === "loaded"
        ? list.objects.map((object) => ({
            ...object,
            name: object.name || t("scope.objects.untitled"),
          }))
        : [],
    [list, t],
  );

  const changeParent = (chosen: ScopeObject | null) => {
    setParent(chosen);
    if (value) onChange(null);
  };

  return (
    <div className="space-y-4">
      {parentScope === "user" && (
        <UserPicker
          label={t("scope.users.which")}
          hint={t("scope.users.hint", { min: MIN_SEARCH_QUERY_LENGTH })}
          getNoMatches={(search) => t("scope.users.noMatches", { search })}
          selected={parent ? [{ id: Number(parent.id), name: parent.name }] : []}
          onChange={([user]) =>
            changeParent(user ? { id: String(user.id), name: user.name } : null)
          }
        />
      )}
      {parentLabels && parentOptions && (
        <ScopeObjectSearch
          labels={parentLabels}
          options={parentOptions}
          value={parent}
          onChange={changeParent}
        />
      )}
      {list.status === "loading" && (
        <div role="status" aria-label={t("scope.objects.loading")}>
          <Spinner />
        </div>
      )}
      {list.status === "failed" && (
        <Alert severity="error" className="max-w-xl">
          {t("scope.objects.loadFailed")}
        </Alert>
      )}
      {list.status === "loaded" && named.length === 0 && (
        <p className="max-w-xl text-sm text-muted-foreground">{t("scope.objects.none")}</p>
      )}
      {list.status === "loaded" && named.length > 0 && (
        <ScopeObjectSearch
          key={parentId}
          labels={{
            label: getScopeLabel(pluginScope.name),
            placeholder: t("scope.objects.placeholder"),
            listLabel: t("scope.objects.listLabel"),
            showAllLabel: t("scope.objects.showAll"),
            getEmptyMessage: (search) => t("scope.objects.noMatches", { search }),
          }}
          options={named}
          value={value}
          onChange={onChange}
        />
      )}
    </div>
  );
}

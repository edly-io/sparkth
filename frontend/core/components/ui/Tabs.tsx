"use client";

import * as React from "react";
import * as TabsPrimitive from "@radix-ui/react-tabs";
import { twMerge } from "tailwind-merge";

/** The classes of one tab in a tab bar, marked when it is the open one. */
export function getTabClassName(active: boolean): string {
  return twMerge(
    "-mb-px block whitespace-nowrap border-b-2 px-4 py-3 text-sm transition-colors",
    active
      ? "border-primary-500 font-semibold text-primary-600 dark:text-primary-400"
      : "border-transparent font-medium text-muted-foreground hover:text-foreground",
  );
}

/** The open tab's value, for each tab to tell whether it is the open one. */
const OpenTabContext = React.createContext<string | null>(null);

/** Tabs that switch in place: `value` names the open one, `onValueChange` the one to open. */
function Tabs<Value extends string>({
  value,
  onValueChange,
  ...props
}: Omit<
  React.ComponentPropsWithoutRef<typeof TabsPrimitive.Root>,
  "value" | "defaultValue" | "onValueChange"
> & {
  value: Value;
  onValueChange: (value: Value) => void;
}) {
  return (
    <OpenTabContext.Provider value={value}>
      <TabsPrimitive.Root
        value={value}
        // Only a tab's own value is ever reported, and each tab is given one of `Value`.
        onValueChange={onValueChange as (value: string) => void}
        {...props}
      />
    </OpenTabContext.Provider>
  );
}

const TabsList = React.forwardRef<
  React.ComponentRef<typeof TabsPrimitive.List>,
  React.ComponentPropsWithoutRef<typeof TabsPrimitive.List>
>(({ className, ...props }, ref) => (
  <TabsPrimitive.List
    ref={ref}
    className={twMerge("flex gap-1 overflow-x-auto border-b border-border", className)}
    {...props}
  />
));
TabsList.displayName = TabsPrimitive.List.displayName;

const TabsTrigger = React.forwardRef<
  React.ComponentRef<typeof TabsPrimitive.Trigger>,
  React.ComponentPropsWithoutRef<typeof TabsPrimitive.Trigger>
>(({ className, value, ...props }, ref) => {
  const openTab = React.useContext(OpenTabContext);
  return (
    <TabsPrimitive.Trigger
      ref={ref}
      value={value}
      className={twMerge(getTabClassName(value === openTab), className)}
      {...props}
    />
  );
});
TabsTrigger.displayName = TabsPrimitive.Trigger.displayName;

const TabsContent = TabsPrimitive.Content;

export { Tabs, TabsContent, TabsList, TabsTrigger };

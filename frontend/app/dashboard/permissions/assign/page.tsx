import { Suspense } from "react";
import type { Metadata } from "next";
import { Spinner } from "@/core/components/ui/Spinner";
import AssignRolePage from "./AssignRolePage";

export const metadata: Metadata = {
  title: "Assign role · Access & permissions | Sparkth",
  description: "Give someone a role",
};

export default function Page() {
  // The role or group a link names comes from the query string, which a static export only reads under
  // Suspense; the spinner matches the page's own while it loads, so loading shows as one.
  return (
    <Suspense
      fallback={
        <div className="flex justify-center py-24">
          <Spinner />
        </div>
      }
    >
      <AssignRolePage />
    </Suspense>
  );
}

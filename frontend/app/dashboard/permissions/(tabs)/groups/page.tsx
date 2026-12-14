import { Suspense } from "react";
import type { Metadata } from "next";
import { Spinner } from "@/core/components/ui/Spinner";
import GroupsPage from "./GroupsPage";

export const metadata: Metadata = {
  title: "Groups · Access & permissions | Sparkth",
  description: "The groups you can see",
};

export default function Page() {
  // The open group comes from the query string, which a static export only reads under Suspense;
  // the spinner matches the page's own while the groups load, so loading shows as one.
  return (
    <Suspense
      fallback={
        <div className="flex justify-center py-24">
          <Spinner />
        </div>
      }
    >
      <GroupsPage />
    </Suspense>
  );
}

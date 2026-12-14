import { Suspense } from "react";
import type { Metadata } from "next";
import { Spinner } from "@/core/components/ui/Spinner";
import GroupsPage from "./GroupsPage";

export const metadata: Metadata = {
  title: "Groups · Access & permissions | Sparkth",
  description: "The groups you can see",
};

export default function Page() {
  // useSearchParams needs Suspense in a static export.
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

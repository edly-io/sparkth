import { Suspense } from "react";
import type { Metadata } from "next";
import { Spinner } from "@/core/components/ui/Spinner";
import GroupPage from "./GroupPage";

export const metadata: Metadata = {
  title: "Group · Access & permissions | Sparkth",
  description: "One group, its members and its roles",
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
      <GroupPage />
    </Suspense>
  );
}

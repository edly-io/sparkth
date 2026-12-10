import type { Metadata } from "next";
import AssignRolePage from "./AssignRolePage";

export const metadata: Metadata = {
  title: "Assign role · Access & permissions | Sparkth",
  description: "Give someone a role",
};

export default function Page() {
  return <AssignRolePage />;
}

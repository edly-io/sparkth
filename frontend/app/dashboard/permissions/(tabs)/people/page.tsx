import type { Metadata } from "next";
import PeoplePage from "./PeoplePage";

export const metadata: Metadata = {
  title: "People & access · Access & permissions | Sparkth",
  description: "Who has which role, and where",
};

export default function Page() {
  return <PeoplePage />;
}

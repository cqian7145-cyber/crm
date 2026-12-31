import { redirect } from "next/navigation";

export default function LegacyInboxRedirect() {
  redirect("/outreach?tab=replies");
}

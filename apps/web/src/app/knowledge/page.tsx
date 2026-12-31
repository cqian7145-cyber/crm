import { redirect } from "next/navigation";

export default function LegacyKnowledgeRedirect() {
  redirect("/settings?section=knowledge");
}

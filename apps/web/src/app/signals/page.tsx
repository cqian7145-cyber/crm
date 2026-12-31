import { redirect } from "next/navigation";

export default function LegacySignalsRedirect() {
  redirect("/discover?section=radar");
}

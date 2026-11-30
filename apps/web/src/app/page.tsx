import { redirect } from "next/navigation";

// Personal tool: the dashboard is the home page.
export default function Home() {
  redirect("/dashboard");
}

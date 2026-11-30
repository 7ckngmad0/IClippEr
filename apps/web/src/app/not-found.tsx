import Link from "next/link";
import { Logo } from "@/components/app/bits";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <div className="grid min-h-screen place-items-center px-6">
      <div className="text-center">
        <Logo className="justify-center" />
        <p className="mt-10 font-mono text-sm text-primary">404</p>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight">This page didn&apos;t make the cut</h1>
        <p className="mt-2 text-sm text-muted">The link may be broken, or the page may have moved.</p>
        <Button asChild className="mt-6">
          <Link href="/dashboard">Go to dashboard</Link>
        </Button>
      </div>
    </div>
  );
}

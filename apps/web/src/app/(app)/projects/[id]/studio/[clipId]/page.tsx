import type { Metadata } from "next";
import { Suspense } from "react";
import { Skeleton } from "@/components/ui/primitives";
import { Studio } from "./studio";

export const metadata: Metadata = { title: "Studio" };

export default function StudioPage() {
  return (
    <Suspense fallback={<Skeleton className="h-[70vh]" />}>
      <Studio />
    </Suspense>
  );
}

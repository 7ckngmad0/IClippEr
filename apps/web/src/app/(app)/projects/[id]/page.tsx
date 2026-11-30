import { Suspense } from "react";
import { Skeleton } from "@/components/ui/primitives";
import { ResultsView } from "./results-view";

export default function ProjectResultsPage() {
  return (
    <Suspense fallback={<Skeleton className="h-96" />}>
      <ResultsView />
    </Suspense>
  );
}

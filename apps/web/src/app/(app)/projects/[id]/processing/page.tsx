import { Suspense } from "react";
import { ProcessingView } from "./processing-view";

export default function ProcessingPage() {
  return (
    <Suspense>
      <ProcessingView />
    </Suspense>
  );
}

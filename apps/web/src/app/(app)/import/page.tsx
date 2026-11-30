import type { Metadata } from "next";
import { Suspense } from "react";
import { ImportForm } from "./import-form";

export const metadata: Metadata = { title: "New video" };

export default function ImportPage() {
  return (
    <Suspense>
      <ImportForm />
    </Suspense>
  );
}

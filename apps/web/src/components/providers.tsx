"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Tooltip } from "radix-ui";
import { useState } from "react";
import { Toaster } from "sonner";

export function Providers({ children }: { children: React.ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
      }),
  );
  return (
    <QueryClientProvider client={client}>
      <Tooltip.Provider delayDuration={200}>{children}</Tooltip.Provider>
      <Toaster
        theme="system"
        position="bottom-right"
        toastOptions={{
          style: { background: "var(--surface-2)", border: "1px solid var(--border)", color: "var(--foreground)" },
        }}
      />
    </QueryClientProvider>
  );
}

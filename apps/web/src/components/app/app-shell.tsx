"use client";

import { AnimatePresence, motion } from "framer-motion";
import { FolderKanban, LayoutDashboard, Menu, Plus, Settings, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useState } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { BackendOfflineBanner, DemoBanner, Logo } from "./bits";

const NAV = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/projects", label: "Projects", icon: FolderKanban },
  { href: "/settings", label: "Settings", icon: Settings },
];

function NavItems({ active, onNavigate }: { active?: string; onNavigate?: () => void }) {
  return (
    <>
      {NAV.map(({ href, label, icon: Icon }) => {
        const isActive = !!active && (active === href || active.startsWith(href + "/"));
        return (
          <Link
            key={href}
            href={href}
            onClick={onNavigate}
            className={cn(
              "relative flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm transition-colors",
              isActive ? "bg-surface-2 text-foreground" : "text-muted hover:bg-surface-2/60 hover:text-foreground",
            )}
          >
            {isActive && <motion.span layoutId="nav-active" className="absolute inset-y-1.5 left-0 w-0.5 rounded-full bg-primary" />}
            <Icon className="size-4" />
            {label}
          </Link>
        );
      })}
    </>
  );
}

// Reading the pathname is dynamic, so only the active highlight waits on it.
function ActiveNavItems({ onNavigate }: { onNavigate?: () => void }) {
  return <NavItems active={usePathname()} onNavigate={onNavigate} />;
}

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <div className="flex h-full flex-col gap-6 p-4">
      <Logo href="/dashboard" />
      <Button asChild className="w-full">
        <Link href="/import" onClick={onNavigate}>
          <Plus /> New video
        </Link>
      </Button>
      <nav className="flex flex-col gap-0.5">
        <Suspense fallback={<NavItems onNavigate={onNavigate} />}>
          <ActiveNavItems onNavigate={onNavigate} />
        </Suspense>
      </nav>
      <p className="mt-auto px-2.5 text-[11px] text-subtle">Personal workspace · runs locally</p>
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const [mobileOpen, setMobileOpen] = useState(false);

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 border-r border-border bg-surface/60 lg:block">
        <Sidebar />
      </aside>

      <AnimatePresence>
        {mobileOpen && (
          <>
            <motion.div className="fixed inset-0 z-40 bg-black/60 lg:hidden" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setMobileOpen(false)} />
            <motion.aside
              className="fixed inset-y-0 left-0 z-50 w-64 border-r border-border bg-surface lg:hidden"
              initial={{ x: -280 }}
              animate={{ x: 0 }}
              exit={{ x: -280 }}
              transition={{ type: "spring", stiffness: 400, damping: 40 }}
            >
              <button className="absolute right-3 top-3 rounded-md p-1.5 text-muted hover:bg-surface-2" onClick={() => setMobileOpen(false)} aria-label="Close menu">
                <X className="size-4" />
              </button>
              <Sidebar onNavigate={() => setMobileOpen(false)} />
            </motion.aside>
          </>
        )}
      </AnimatePresence>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-border bg-background/80 px-4 backdrop-blur-xl sm:px-6 lg:hidden">
          <button className="rounded-md p-1.5 text-muted hover:bg-surface-2" onClick={() => setMobileOpen(true)} aria-label="Open menu">
            <Menu className="size-5" />
          </button>
          <Logo href="/dashboard" />
          <Button asChild size="sm" variant="secondary" className="ml-auto">
            <Link href="/import">
              <Plus /> New
            </Link>
          </Button>
        </header>
        {/* The studio (marked data-studio) gets the full width. */}
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 has-[[data-studio]]:max-w-[1600px] sm:px-6 sm:py-8">
          <DemoBanner className="mb-6" />
          <BackendOfflineBanner className="mb-6" />
          {children}
        </main>
      </div>
    </div>
  );
}

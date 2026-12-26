"use client";

import dynamic from "next/dynamic";
import { Suspense, useCallback, useEffect, useState } from "react";
import {
  Category,
  fetchCategories,
  fetchMe,
  fetchReviewSummary,
  User,
} from "@/lib/api";
import Navbar from "@/components/Navbar";
import NavigationProgress from "@/components/NavigationProgress";
import Sidebar from "@/components/Sidebar";
import { TooltipProvider } from "@/components/ui/Tooltip";

const QuickCaptureModal = dynamic(
  () => import("@/components/QuickCaptureModal"),
  { ssr: false },
);

const SIDEBAR_STORAGE_KEY = "cairn-sidebar-collapsed";

export default function AppShell({
  initialTheme,
  children,
}: {
  initialTheme?: string;
  children: React.ReactNode;
}) {
  const [user, setUser] = useState<User | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [categories, setCategories] = useState<Category[]>([]);
  const [dueReviewCount, setDueReviewCount] = useState(0);
  const [quickCaptureOpen, setQuickCaptureOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  const refreshReviewCount = useCallback(() => {
    fetchReviewSummary(true).then((summary) =>
      setDueReviewCount(summary.due_count),
    );
  }, []);

  useEffect(() => {
    try {
      const saved = localStorage.getItem(SIDEBAR_STORAGE_KEY);
      if (saved === "true") setCollapsed(true);
    } catch {
      // Ignore storage errors
    }

    fetchMe()
      .then((res) => {
        if (res.authenticated && res.user) {
          setUser(res.user);
          return Promise.all([
            fetchCategories().then((cats) => setCategories(cats)),
            fetchReviewSummary().then((s) => setDueReviewCount(s.due_count)),
          ]);
        }
      })
      .finally(() => setAuthLoading(false));
  }, []);

  useEffect(() => {
    if (!user) return;
    const onReviewUpdated = () => refreshReviewCount();
    const onKeyDown = (e: KeyboardEvent) => {
      const isCtrlShiftN =
        (e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "n";
      const isAltN =
        e.altKey && !e.ctrlKey && !e.metaKey && e.key.toLowerCase() === "n";
      if (isCtrlShiftN || isAltN) {
        e.preventDefault();
        setQuickCaptureOpen((prev) => !prev);
      }
    };
    window.addEventListener("cairn:review-updated", onReviewUpdated);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("cairn:review-updated", onReviewUpdated);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [user, refreshReviewCount]);

  const handleToggleCollapse = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(SIDEBAR_STORAGE_KEY, String(next));
      } catch {
        // Ignore storage errors
      }
      return next;
    });
  };

  return (
    <TooltipProvider delayDuration={300}>
      <Suspense fallback={null}>
        <NavigationProgress />
      </Suspense>
      <div className="flex min-h-screen flex-col bg-surface-0 text-text-primary">
        <Navbar
          initialTheme={initialTheme}
          user={user}
          authLoading={authLoading}
          onOpenMobileMenu={() => setMobileOpen(true)}
          onOpenQuickCapture={() => setQuickCaptureOpen(true)}
        />

        <div className="flex flex-1">
          <Sidebar
            user={user}
            categories={categories}
            dueReviewCount={dueReviewCount}
            onCategoryCreated={(cat) =>
              setCategories((prev) => [...prev, cat])
            }
            collapsed={collapsed}
            onToggleCollapse={handleToggleCollapse}
            mobileOpen={mobileOpen}
            onMobileOpenChange={setMobileOpen}
          />

          <div className="flex min-w-0 flex-1 flex-col">
            <main
              id="main-content"
              className="flex-1 px-3 py-4 sm:px-6 sm:py-6 lg:px-8 lg:py-8"
            >
              {children}
            </main>

            <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle px-4 py-4 text-xs text-text-tertiary sm:px-8">
              <div>Cairn &middot; Linked notes for developers</div>
              <div className="flex gap-4">
                <a href="/about" className="hover:text-text-primary">
                  About
                </a>
                <a href="/terms" className="hover:text-text-primary">
                  Terms
                </a>
                <a href="/privacy" className="hover:text-text-primary">
                  Privacy
                </a>
              </div>
            </footer>
          </div>
        </div>
      </div>
      {user && quickCaptureOpen && (
        <QuickCaptureModal
          open={quickCaptureOpen}
          onOpenChange={setQuickCaptureOpen}
        />
      )}
    </TooltipProvider>
  );
}

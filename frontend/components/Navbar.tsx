"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useState } from "react";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import {
  ChevronDown,
  LogOut,
  Menu,
  Plus,
  Search,
  Settings,
  User as UserIcon,
  Zap,
} from "lucide-react";
import { logoutUser, User } from "@/lib/api";
import AsciiAvatar from "@/components/AsciiAvatar";
import ThemeToggle from "@/components/ThemeToggle";
import { Button } from "@/components/ui/Button";

const SearchPalette = dynamic(() => import("@/components/SearchPalette"), {
  ssr: false,
});

interface NavbarProps {
  initialTheme?: string;
  user: User | null;
  authLoading: boolean;
  onOpenMobileMenu: () => void;
  onOpenQuickCapture?: () => void;
}

export default function Navbar({
  initialTheme,
  user,
  authLoading,
  onOpenMobileMenu,
  onOpenQuickCapture,
}: NavbarProps) {
  const [searchOpen, setSearchOpen] = useState(false);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const handleLogout = async () => {
    await logoutUser();
    window.location.href = "/";
  };

  return (
    <>
      <header className="sticky top-0 z-40 h-12 border-b border-border-default bg-surface-0">
        <div className="flex h-full items-center justify-between gap-2.5 px-3 sm:px-5">
          {/* Left: Mobile drawer trigger + Cairn Mono Wordmark */}
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onOpenMobileMenu}
              className="inline-flex h-8 w-8 items-center justify-center rounded-sm text-text-secondary transition-colors hover:bg-surface-2 hover:text-text-primary md:hidden"
              aria-label="Open navigation"
            >
              <Menu className="h-4 w-4" />
            </button>

            <Link
              href="/"
              className="group flex items-center gap-2 font-mono text-sm font-semibold tracking-tight text-text-primary hover:no-underline"
            >
              {/* Minimal stacked-stone cairn emblem */}
              <span
                aria-hidden="true"
                className="flex flex-col items-center gap-[2px]"
              >
                <span className="h-[2.5px] w-1.5 rounded-[1px] bg-accent" />
                <span className="h-[2.5px] w-2.5 rounded-[1px] bg-text-primary transition-colors group-hover:bg-accent" />
                <span className="h-[2.5px] w-3.5 rounded-[1px] bg-text-tertiary" />
              </span>
              <span>cairn</span>
            </Link>
          </div>

          {/* Center: Terminal-Inspired Command Trigger */}
          <button
            type="button"
            onClick={() => setSearchOpen(true)}
            aria-label="Search docs, books, and developers"
            className="flex h-8 min-w-0 flex-1 max-w-md items-center justify-between gap-2 rounded-sm border border-border-default bg-surface-1/80 px-2.5 font-mono text-xs text-text-tertiary transition-colors hover:border-border-strong hover:bg-surface-1 hover:text-text-secondary sm:px-3"
          >
            <span className="flex min-w-0 items-center gap-2 truncate">
              <Search className="h-3.5 w-3.5 shrink-0 text-accent/80" />
              <span className="truncate">
                <span className="sm:hidden">search...</span>
                <span className="hidden sm:inline">
                  search books, notes, @devs...
                </span>
              </span>
            </span>
            <kbd className="hidden rounded-[3px] border border-border-default bg-surface-0 px-1.5 py-0.5 font-mono text-[10px] text-text-tertiary sm:inline">
              Ctrl K
            </kbd>
          </button>

          {/* Right: Theme Toggle + Primary Actions */}
          <div className="flex items-center gap-2">
            <ThemeToggle initialTheme={initialTheme} />

            {!authLoading && (
              <>
                {user ? (
                  <>
                    {onOpenQuickCapture && (
                      <Button
                        type="button"
                        size="icon"
                        variant="ghost"
                        onClick={onOpenQuickCapture}
                        title="Quick Capture (Ctrl+Shift+N / Alt+N)"
                        aria-label="Quick Capture"
                        className="h-8 w-8 text-text-secondary hover:text-accent"
                      >
                        <Zap className="h-4 w-4" />
                      </Button>
                    )}
                    <Button asChild size="sm" variant="primary">
                      <Link href="/new" className="hover:no-underline">
                        <Plus className="h-3.5 w-3.5" />
                        <span className="hidden sm:inline">New</span>
                      </Link>
                    </Button>

                    <DropdownMenu.Root>
                      <DropdownMenu.Trigger asChild>
                        <button
                          type="button"
                          className="inline-flex h-8 items-center gap-1.5 rounded-sm px-1 text-xs font-medium text-text-secondary transition-colors hover:bg-surface-2 hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                          aria-label="Account menu"
                        >
                          <AsciiAvatar username={user.username} size="sm" />
                          <ChevronDown className="hidden h-3.5 w-3.5 text-text-tertiary sm:inline" />
                        </button>
                      </DropdownMenu.Trigger>

                      <DropdownMenu.Portal>
                        <DropdownMenu.Content
                          align="end"
                          sideOffset={6}
                          className="z-50 min-w-[196px] rounded-md border border-border-default bg-surface-0 p-1 shadow-lg animate-in fade-in-0 zoom-in-95"
                        >
                          <div className="flex items-center gap-2.5 px-2.5 py-2">
                            <AsciiAvatar username={user.username} size="md" />
                            <div className="min-w-0">
                              <div className="truncate text-xs font-semibold text-text-primary">
                                @{user.username}
                              </div>
                            </div>
                          </div>
                          <DropdownMenu.Separator className="my-1 h-px bg-border-subtle" />

                          <DropdownMenu.Item asChild>
                            <Link
                              href={`/u/${user.username}`}
                              className="flex cursor-pointer items-center gap-2 rounded-sm px-2.5 py-1.5 text-xs font-medium text-text-primary outline-none hover:bg-surface-2 hover:no-underline focus:bg-surface-2"
                            >
                              <UserIcon className="h-3.5 w-3.5 text-text-tertiary" />
                              <span>Profile</span>
                            </Link>
                          </DropdownMenu.Item>

                          <DropdownMenu.Item asChild>
                            <Link
                              href="/settings"
                              className="flex cursor-pointer items-center gap-2 rounded-sm px-2.5 py-1.5 text-xs font-medium text-text-primary outline-none hover:bg-surface-2 hover:no-underline focus:bg-surface-2"
                            >
                              <Settings className="h-3.5 w-3.5 text-text-tertiary" />
                              <span>Settings</span>
                            </Link>
                          </DropdownMenu.Item>

                          <DropdownMenu.Separator className="my-1 h-px bg-border-subtle" />

                          <DropdownMenu.Item
                            onSelect={handleLogout}
                            className="flex cursor-pointer items-center gap-2 rounded-sm px-2.5 py-1.5 text-xs font-medium text-status-danger outline-none hover:bg-surface-2 focus:bg-surface-2"
                          >
                            <LogOut className="h-3.5 w-3.5" />
                            <span>Sign out</span>
                          </DropdownMenu.Item>
                        </DropdownMenu.Content>
                      </DropdownMenu.Portal>
                    </DropdownMenu.Root>
                  </>
                ) : (
                  <Button asChild size="sm" variant="primary">
                    <Link href="/login" className="hover:no-underline">
                      Sign in
                    </Link>
                  </Button>
                )}
              </>
            )}
          </div>
        </div>
      </header>

      {searchOpen && (
        <SearchPalette
          currentUsername={user?.username}
          open={searchOpen}
          onClose={() => setSearchOpen(false)}
        />
      )}
    </>
  );
}

"use client";

import { useEffect, useState } from "react";
import { Moon, Sun } from "lucide-react";

type ThemeMode = "light" | "dark";

export default function ThemeToggle({
  initialTheme,
}: {
  initialTheme?: string;
}) {
  const [theme, setTheme] = useState<ThemeMode>(
    initialTheme === "dark" ? "dark" : "light",
  );

  useEffect(() => {
    const cookieMatch = document.cookie.match(/(?:^|; )theme=(dark|light)/);
    const saved = cookieMatch?.[1] as ThemeMode | undefined;
    if (saved) {
      document.documentElement.setAttribute("data-theme", saved);
      setTheme(saved);
      return;
    }
    const current = document.documentElement.getAttribute("data-theme");
    if (current === "dark" || current === "light") {
      setTheme(current);
    } else if (window.matchMedia("(prefers-color-scheme: dark)").matches) {
      setTheme("dark");
    }
  }, []);

  const toggleTheme = () => {
    const next: ThemeMode = theme === "dark" ? "light" : "dark";
    setTheme(next);
    document.documentElement.setAttribute("data-theme", next);
    document.cookie = `theme=${next}; path=/; max-age=31536000; SameSite=Lax`;
  };

  return (
    <button
      type="button"
      onClick={toggleTheme}
      aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
      title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
      className="inline-flex h-8 w-8 items-center justify-center rounded-sm border border-transparent text-text-secondary transition-colors hover:border-border-default hover:bg-surface-1 hover:text-text-primary"
    >
      {theme === "dark" ? (
        <Sun className="h-3.5 w-3.5" />
      ) : (
        <Moon className="h-3.5 w-3.5" />
      )}
    </button>
  );
}

"use client";

import { useEffect, useState } from "react";
import { AsciiAvatarData, fetchAsciiAvatar } from "@/lib/api";

function detectDarkTheme(): boolean {
  if (typeof document === "undefined") return false;
  const attr = document.documentElement.getAttribute("data-theme");
  if (attr === "dark") return true;
  if (attr === "light") return false;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
}

export default function AsciiAvatar({ username }: { username: string }) {
  const [avatar, setAvatar] = useState<AsciiAvatarData | null>(null);
  const [isDark, setIsDark] = useState(false);

  useEffect(() => {
    setIsDark(detectDarkTheme());

    const observer = new MutationObserver(() => {
      setIsDark(detectDarkTheme());
    });
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });

    const media = window.matchMedia?.("(prefers-color-scheme: dark)");
    const onMediaChange = () => setIsDark(detectDarkTheme());
    media?.addEventListener?.("change", onMediaChange);

    return () => {
      observer.disconnect();
      media?.removeEventListener?.("change", onMediaChange);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetchAsciiAvatar(username).then((data) => {
      if (!cancelled && data?.available) {
        setAvatar(data);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [username]);

  const initials = username.slice(0, 2).toUpperCase();
  const art = avatar?.available ? (isDark ? avatar.dark : avatar.light) : "";

  if (!art) {
    return (
      <div
        role="img"
        aria-label={`@${username}`}
        className="inline-flex h-24 w-24 shrink-0 select-none items-center justify-center rounded-lg border border-border-default bg-accent-light font-mono text-2xl font-semibold text-accent"
      >
        {initials}
      </div>
    );
  }

  return (
    <div
      role="img"
      aria-label={`@${username} ASCII avatar`}
      title={`@${username} (live GitHub ASCII avatar)`}
      className="inline-flex h-24 w-24 shrink-0 select-none items-center justify-center overflow-hidden rounded-lg border border-border-default bg-surface-0 p-1 text-text-primary shadow-sm"
    >
      <pre
        aria-hidden="true"
        className="m-0 overflow-hidden whitespace-pre font-mono"
        style={{
          fontFamily:
            'ui-monospace, "Cascadia Mono", "DejaVu Sans Mono", "Consolas", monospace',
          fontSize: "6.2px",
          lineHeight: "7.2px",
          letterSpacing: "0px",
        }}
      >
        {art}
      </pre>
    </div>
  );
}

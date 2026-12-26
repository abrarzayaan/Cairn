"use client";

import { useEffect, useState } from "react";
import { AsciiAvatarData, fetchAsciiAvatar } from "@/lib/api";

type AvatarSize = "sm" | "md" | "lg";

const SIZE_CONFIG: Record<
  AvatarSize,
  {
    boxClass: string;
    fallbackTextClass: string;
    scale: number;
  }
> = {
  sm: {
    boxClass: "h-7 w-7 rounded-md",
    fallbackTextClass: "text-[11px]",
    scale: 0.29,
  },
  md: {
    boxClass: "h-11 w-11 rounded-md",
    fallbackTextClass: "text-sm",
    scale: 0.46,
  },
  lg: {
    boxClass: "h-24 w-24 rounded-lg p-1 shadow-sm",
    fallbackTextClass: "text-2xl",
    scale: 1,
  },
};

const avatarRequestCache = new Map<string, Promise<AsciiAvatarData | null>>();
const AVATAR_SESSION_TTL_MS = 60 * 60 * 1000; // 1 hour client sessionStorage cache (public art only)

function readSessionAvatar(key: string): AsciiAvatarData | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = sessionStorage.getItem(`cairn-ascii:${key}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { ts: number; data: AsciiAvatarData };
    if (Date.now() - parsed.ts > AVATAR_SESSION_TTL_MS) {
      sessionStorage.removeItem(`cairn-ascii:${key}`);
      return null;
    }
    return parsed.data;
  } catch {
    return null;
  }
}

function writeSessionAvatar(key: string, data: AsciiAvatarData): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.setItem(
      `cairn-ascii:${key}`,
      JSON.stringify({ ts: Date.now(), data }),
    );
  } catch {
    // Ignore storage quota errors
  }
}

function getCachedAsciiAvatar(
  username: string
): Promise<AsciiAvatarData | null> {
  const key = username.toLowerCase();
  const stored = readSessionAvatar(key);
  if (stored?.available) return Promise.resolve(stored);

  const existing = avatarRequestCache.get(key);
  if (existing) return existing;
  const req = fetchAsciiAvatar(username).then((data) => {
    if (!data) {
      avatarRequestCache.delete(key);
    } else if (data.available) {
      writeSessionAvatar(key, data);
    }
    return data;
  });
  avatarRequestCache.set(key, req);
  return req;
}

function detectDarkTheme(): boolean {
  if (typeof document === "undefined") return false;
  const attr = document.documentElement.getAttribute("data-theme");
  if (attr === "dark") return true;
  if (attr === "light") return false;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
}

export default function AsciiAvatar({
  username,
  size = "lg",
}: {
  username: string;
  size?: AvatarSize;
}) {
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
    getCachedAsciiAvatar(username).then((data) => {
      if (!cancelled && data?.available) {
        setAvatar(data);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [username]);

  const cfg = SIZE_CONFIG[size];
  const initials = username.slice(0, 2).toUpperCase();
  const art = avatar?.available ? (isDark ? avatar.dark : avatar.light) : "";

  if (!art) {
    return (
      <div
        role="img"
        aria-label={`@${username}`}
        className={`inline-flex shrink-0 select-none items-center justify-center border border-border-default bg-accent-light font-mono font-semibold text-accent ${cfg.boxClass} ${cfg.fallbackTextClass}`}
      >
        {initials}
      </div>
    );
  }

  return (
    <div
      role="img"
      aria-label={`@${username} ASCII avatar`}
      title={`@${username}`}
      className={`inline-flex shrink-0 select-none items-center justify-center overflow-hidden border border-border-default bg-surface-0 text-text-primary ${cfg.boxClass}`}
    >
      <pre
        aria-hidden="true"
        className="m-0 shrink-0 whitespace-pre font-mono"
        style={{
          fontFamily:
            'ui-monospace, "Cascadia Mono", "DejaVu Sans Mono", "Consolas", monospace',
          fontSize: "6.2px",
          lineHeight: "7.2px",
          letterSpacing: "0px",
          transform: cfg.scale === 1 ? undefined : `scale(${cfg.scale})`,
          transformOrigin: "center center",
        }}
      >
        {art}
      </pre>
    </div>
  );
}

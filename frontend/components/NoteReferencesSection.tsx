import { ExternalLink, Image as ImageIcon, Link2, Video } from "lucide-react";
import { NoteReference, ReferenceType } from "@/lib/api";

const VIDEO_HOSTS = new Set([
  "youtube.com",
  "www.youtube.com",
  "m.youtube.com",
  "youtu.be",
  "vimeo.com",
  "player.vimeo.com",
  "loom.com",
  "www.loom.com",
  "twitch.tv",
  "www.twitch.tv",
]);

const VIDEO_EXTS = [".mp4", ".webm", ".mov", ".m4v"];
const IMAGE_EXTS = [".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif"];

export function isSafeHttpUrl(raw: string): boolean {
  try {
    const parsed = new URL(raw.trim());
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

export function inferReferenceType(raw: string): ReferenceType {
  try {
    const parsed = new URL(raw.trim());
    const host = parsed.hostname.toLowerCase();
    const path = parsed.pathname.toLowerCase();
    if (VIDEO_HOSTS.has(host) || VIDEO_EXTS.some((ext) => path.endsWith(ext))) {
      return "video";
    }
    if (IMAGE_EXTS.some((ext) => path.endsWith(ext))) {
      return "image";
    }
  } catch {
    // Fallback to generic link
  }
  return "link";
}

export function getReferenceDomain(raw: string): string {
  try {
    return new URL(raw).hostname.replace(/^www\./, "");
  } catch {
    return raw;
  }
}

export function ReferenceTypeIcon({
  type,
  className = "h-4 w-4",
}: {
  type: ReferenceType;
  className?: string;
}) {
  if (type === "video") return <Video className={className} />;
  if (type === "image") return <ImageIcon className={className} />;
  return <Link2 className={className} />;
}

export default function NoteReferencesSection({
  references,
}: {
  references: NoteReference[];
}) {
  const safeRefs = references.filter((ref) => isSafeHttpUrl(ref.url));
  if (safeRefs.length === 0) return null;

  return (
    <section
      aria-label="References"
      className="mt-10 border-t border-border-subtle pt-6"
    >
      <h2 className="mb-3 text-[11px] font-semibold uppercase tracking-wider text-text-tertiary">
        References ({safeRefs.length})
      </h2>
      <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        {safeRefs.map((ref) => {
          const domain = getReferenceDomain(ref.url);
          const displayTitle = ref.title.trim() || domain;
          const isBroken = ref.health_status === "broken";
          return (
            <li key={ref.id}>
              <a
                href={ref.url}
                target="_blank"
                rel="noopener noreferrer nofollow ugc"
                className={`group flex items-center justify-between gap-3 rounded-md border bg-surface-0 px-3.5 py-2.5 transition-colors hover:border-border-strong hover:bg-surface-1 hover:no-underline ${
                  isBroken ? "border-status-warning/40" : "border-border-default"
                }`}
              >
                <div className="flex min-w-0 items-center gap-2.5">
                  <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-sm bg-surface-1 text-accent group-hover:bg-surface-2">
                    <ReferenceTypeIcon type={ref.ref_type} className="h-3.5 w-3.5" />
                  </span>
                  <div className="min-w-0">
                    <p className="truncate text-xs font-medium text-text-primary group-hover:text-accent">
                      {displayTitle}
                    </p>
                    <p className="truncate text-[11px] text-text-tertiary">
                      {ref.ref_type === "video"
                        ? "Video"
                        : ref.ref_type === "image"
                        ? "Image"
                        : "Link"}{" "}
                      &middot; {domain}
                      {isBroken && (
                        <span className="ml-1.5 text-status-warning">
                          &middot; Link unavailable
                        </span>
                      )}
                    </p>
                  </div>
                </div>
                <ExternalLink className="h-3.5 w-3.5 shrink-0 text-text-tertiary transition-colors group-hover:text-accent" />
              </a>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

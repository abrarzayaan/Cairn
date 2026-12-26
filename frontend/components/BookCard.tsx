"use client";

import Link from "next/link";
import { FilePlus2, Lock } from "lucide-react";
import { BookSummary } from "@/lib/api";
import { Badge } from "@/components/ui/Badge";
import { Tooltip } from "@/components/ui/Tooltip";

function formatShortDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
}

export default function BookCard({
  book,
  showAuthor = true,
  isOwner = false,
}: {
  book: BookSummary;
  showAuthor?: boolean;
  isOwner?: boolean;
}) {
  const isPrivate = book.visibility === "private";
  const spineClass = isPrivate
    ? "border-l-status-warning"
    : book.is_published
    ? "border-l-accent"
    : "border-l-border-strong";

  return (
    <article
      className={`group relative flex flex-col justify-between rounded-sm border border-border-default border-l-[3px] bg-surface-0 p-4 transition-colors duration-100 hover:border-border-strong hover:bg-surface-1/50 ${spineClass}`}
    >
      <div>
        {/* Catalog Kicker Line */}
        <div className="mb-2.5 flex items-center justify-between gap-2">
          <span className="truncate font-mono text-[10.5px] font-medium uppercase tracking-wider text-text-tertiary">
            {book.category.name}
          </span>

          {isPrivate ? (
            <Badge variant="warning" size="sm">
              <Lock className="h-2.5 w-2.5" />
              <span>private</span>
            </Badge>
          ) : book.is_published ? (
            <Badge variant="info" size="sm">
              <span>published</span>
            </Badge>
          ) : (
            <Badge variant="outline" size="sm">
              <span>desk</span>
            </Badge>
          )}
        </div>

        <Link
          href={`/u/${book.author_username}/books/${book.slug}`}
          className="block font-sans text-[15px] font-semibold leading-snug tracking-tight text-text-primary transition-colors group-hover:text-accent hover:no-underline"
        >
          {book.title}
        </Link>

        {book.description && (
          <p className="mt-1.5 line-clamp-2 text-[13px] leading-relaxed text-text-secondary">
            {book.description}
          </p>
        )}
      </div>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle pt-2.5 font-mono text-[11px] text-text-tertiary">
        <div className="flex items-center gap-2">
          <span className="font-medium text-text-secondary">
            {String(book.chapter_count).padStart(2, "0")}{" "}
            {book.chapter_count === 1 ? "ch" : "chs"}
          </span>
          {showAuthor && (
            <>
              <span className="opacity-40">/</span>
              <Link
                href={`/u/${book.author_username}`}
                className="hover:text-accent hover:no-underline"
              >
                @{book.author_username}
              </Link>
            </>
          )}
        </div>

        <div className="flex items-center gap-2">
          <span>{formatShortDate(book.updated_at)}</span>
          {isOwner && (
            <Tooltip content="Add chapter to this book">
              <Link
                href={`/new?book=${book.id}`}
                className="inline-flex items-center gap-1 rounded-[3px] border border-border-default bg-surface-1 px-1.5 py-0.5 text-[10.5px] font-medium text-text-secondary transition-colors hover:border-border-strong hover:text-accent hover:no-underline"
              >
                <FilePlus2 className="h-3 w-3" />
                <span>+ ch</span>
              </Link>
            </Tooltip>
          )}
        </div>
      </div>
    </article>
  );
}

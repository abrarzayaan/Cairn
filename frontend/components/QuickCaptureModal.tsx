"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { CheckCircle2, ExternalLink, Zap } from "lucide-react";
import { Button } from "@/components/ui/Button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/Dialog";
import {
  BookSummary,
  fetchMyBooks,
  QuickCaptureResult,
  submitQuickCapture,
} from "@/lib/api";

interface QuickCaptureModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export default function QuickCaptureModal({
  open,
  onOpenChange,
}: QuickCaptureModalProps) {
  const [mode, setMode] = useState<"note" | "scratchpad">("scratchpad");
  const [title, setTitle] = useState("");
  const [contentMd, setContentMd] = useState("");
  const [refUrl, setRefUrl] = useState("");
  const [tagsRaw, setTagsRaw] = useState("");
  const [bookId, setBookId] = useState<string>("");
  const [books, setBooks] = useState<BookSummary[]>([]);

  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [savedResult, setSavedResult] = useState<QuickCaptureResult | null>(
    null,
  );

  useEffect(() => {
    if (open) {
      setErrorMsg(null);
      setSavedResult(null);
      fetchMyBooks().then(setBooks);
    }
  }, [open]);

  const handleSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (saving) return;
    if (!title.trim() && !contentMd.trim() && !refUrl.trim()) {
      setErrorMsg("Add a snippet, title, or reference URL.");
      return;
    }

    setSaving(true);
    setErrorMsg(null);
    const parsedTags = tagsRaw
      .split(/[\s,]+/)
      .map((t) => t.trim().replace(/^#/, "").toLowerCase())
      .filter(Boolean)
      .slice(0, 5);

    try {
      const res = await submitQuickCapture({
        mode,
        title: title.trim(),
        content_md: contentMd,
        tags: parsedTags,
        book_id: mode === "note" && bookId ? Number(bookId) : null,
        reference_url: refUrl.trim(),
        visibility: "private",
      });
      setSavedResult(res);
      setTitle("");
      setContentMd("");
      setRefUrl("");
      setTagsRaw("");
      window.dispatchEvent(new Event("cairn:review-updated"));
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Could not save quick capture.",
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Zap className="h-4 w-4 text-accent" />
            Quick Capture
          </DialogTitle>
          <DialogDescription>
            Log a debugging snippet, thought, or link in seconds. Press{" "}
            <kbd className="rounded-sm border border-border-default bg-surface-1 px-1 py-0.5 font-mono text-[10px]">
              Ctrl+Enter
            </kbd>{" "}
            to save.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-3">
          {/* Destination Mode Toggle */}
          <div className="grid grid-cols-2 gap-1 rounded-sm border border-border-default bg-surface-1 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setMode("scratchpad")}
              className={`rounded-[3px] py-1.5 font-medium transition-colors ${
                mode === "scratchpad"
                  ? "bg-surface-0 text-text-primary shadow-sm"
                  : "text-text-tertiary hover:text-text-primary"
              }`}
            >
              Append to Scratchpad
            </button>
            <button
              type="button"
              onClick={() => setMode("note")}
              className={`rounded-[3px] py-1.5 font-medium transition-colors ${
                mode === "note"
                  ? "bg-surface-0 text-text-primary shadow-sm"
                  : "text-text-tertiary hover:text-text-primary"
              }`}
            >
              New Private Note
            </button>
          </div>

          <input
            type="text"
            maxLength={120}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder={
              mode === "scratchpad"
                ? "Heading (optional, e.g. PgBouncer timeout fix)"
                : "Note title (auto-timestamped if empty)"
            }
            autoFocus
            aria-label="Capture title"
            className="h-9 w-full rounded-sm border border-border-default bg-surface-0 px-3 text-sm text-text-primary placeholder:text-text-disabled focus:border-accent focus:outline-none"
          />

          <textarea
            rows={5}
            value={contentMd}
            onChange={(e) => setContentMd(e.target.value)}
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                e.preventDefault();
                handleSubmit();
              }
            }}
            placeholder="Paste command, error root cause, [[prereq:...]] link, or :::recall block..."
            aria-label="Capture Markdown snippet"
            className="w-full rounded-sm border border-border-default bg-surface-0 p-3 font-mono text-xs text-text-primary placeholder:text-text-disabled focus:border-accent focus:outline-none"
          />

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <input
              type="url"
              value={refUrl}
              onChange={(e) => setRefUrl(e.target.value)}
              placeholder="Reference URL (optional)"
              aria-label="Reference URL"
              className="h-8 rounded-sm border border-border-default bg-surface-0 px-2.5 text-xs text-text-primary placeholder:text-text-disabled focus:border-accent focus:outline-none"
            />
            {mode === "note" ? (
              <select
                value={bookId}
                onChange={(e) => setBookId(e.target.value)}
                aria-label="Target book"
                className="h-8 rounded-sm border border-border-default bg-surface-0 px-2.5 text-xs text-text-primary focus:border-accent focus:outline-none"
              >
                <option value="">Standalone note</option>
                {books.map((b) => (
                  <option key={b.id} value={String(b.id)}>
                    {b.title}
                  </option>
                ))}
              </select>
            ) : (
              <input
                type="text"
                value={tagsRaw}
                onChange={(e) => setTagsRaw(e.target.value)}
                placeholder="Tags (optional, e.g. debug sql)"
                aria-label="Tags"
                className="h-8 rounded-sm border border-border-default bg-surface-0 px-2.5 text-xs text-text-primary placeholder:text-text-disabled focus:border-accent focus:outline-none"
              />
            )}
          </div>

          {errorMsg && (
            <p className="text-xs text-status-danger">{errorMsg}</p>
          )}

          {savedResult && (
            <div className="flex items-center justify-between gap-2 rounded-sm border border-status-success/40 bg-surface-1 px-3 py-2 text-xs text-status-success">
              <span className="flex items-center gap-1.5 truncate">
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                Saved to {savedResult.title}
              </span>
              <Link
                href={`/u/${savedResult.author_username}/${savedResult.slug}`}
                onClick={() => onOpenChange(false)}
                className="inline-flex shrink-0 items-center gap-1 font-medium text-accent hover:underline"
              >
                Open
                <ExternalLink className="h-3 w-3" />
              </Link>
            </div>
          )}

          <DialogFooter>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => onOpenChange(false)}
            >
              Close
            </Button>
            <Button type="submit" variant="primary" size="sm" loading={saving}>
              <Zap className="h-3.5 w-3.5" />
              Capture
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  BookOpen,
  Compass,
  FileText,
  FolderPlus,
  GitBranch,
  Plus,
} from "lucide-react";
import BookCard from "@/components/BookCard";
import CreateBookModal from "@/components/CreateBookModal";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import {
  fetchHomeFeed,
  fetchMe,
  HomeFeed,
  User,
  WorkspaceNote,
} from "@/lib/api";

function formatShortDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
}

function ChapterRow({ note }: { note: WorkspaceNote }) {
  return (
    <li className="group flex items-baseline justify-between gap-4 px-3 py-2.5 transition-colors hover:bg-surface-1/80">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5">
          <Link
            href={`/u/${note.author_username}/${note.slug}`}
            className="truncate text-[14px] font-medium text-text-primary group-hover:text-accent hover:no-underline"
          >
            {note.title}
          </Link>
          {note.book_title && note.book_slug && (
            <Link
              href={`/u/${note.author_username}/books/${note.book_slug}`}
              className="truncate font-mono text-[11px] text-text-tertiary hover:text-accent hover:no-underline"
            >
              {note.book_title} · {String(note.sequence || 1).padStart(2, "0")}
            </Link>
          )}
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-3 font-mono text-[11px] text-text-tertiary">
        <Link
          href={`/u/${note.author_username}`}
          className="hidden hover:text-text-primary hover:no-underline sm:inline"
        >
          @{note.author_username}
        </Link>
        <span className="tabular-nums">{formatShortDate(note.updated_at)}</span>
      </div>
    </li>
  );
}

export default function HomePage() {
  const [user, setUser] = useState<User | null>(null);
  const [feed, setFeed] = useState<HomeFeed | null>(null);
  const [loading, setLoading] = useState(true);
  const [bookModalOpen, setBookModalOpen] = useState(false);

  const loadHub = async (force = false) => {
    try {
      const [meRes, homeRes] = await Promise.all([
        fetchMe(force),
        fetchHomeFeed(force),
      ]);
      if (meRes.authenticated && meRes.user) {
        setUser(meRes.user);
      }
      setFeed(homeRes);
    } catch {
      // Fallback empty state handled cleanly
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadHub();
  }, []);

  const publicBooks = feed?.recent_books || [];
  const recentNotes = feed?.recent_public || [];
  const myBooks = feed?.my_books || [];
  const myRecentNotes = (feed?.my_notes || []).slice(0, 6);
  const discoverBooks = publicBooks.filter(
    (b) => !user || b.author_username !== user.username,
  );

  if (loading) {
    return (
      <div className="mx-auto max-w-5xl space-y-6">
        <div className="h-8 w-56 animate-pulse rounded-sm bg-surface-2" />
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {[1, 2, 3].map((n) => (
            <div
              key={n}
              className="h-36 animate-pulse rounded-sm border border-border-subtle bg-surface-1"
            />
          ))}
        </div>
      </div>
    );
  }

  /* Signed-out Editorial Index View (no generic centered SaaS hero) */
  if (!user) {
    return (
      <div className="mx-auto max-w-5xl space-y-10 py-2">
        <section className="flex flex-col justify-between gap-5 border-b border-border-default pb-6 sm:flex-row sm:items-end">
          <div className="space-y-1.5">
            <p className="font-mono text-[11px] font-medium uppercase tracking-widest text-accent">
              Developer Notebook
            </p>
            <h1 className="font-serif text-2xl font-semibold tracking-tight text-text-primary sm:text-3xl">
              Linked notes for developers.
            </h1>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button asChild size="md" variant="primary">
              <Link href="/login" className="hover:no-underline">
                Sign in with GitHub
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </Button>
            <Button asChild size="md" variant="secondary">
              <Link href="/search" className="hover:no-underline">
                <Compass className="h-3.5 w-3.5" />
                Explore
              </Link>
            </Button>
          </div>
        </section>

        {/* Published Handbooks */}
        <section className="space-y-3.5">
          <div className="flex items-baseline justify-between border-b border-border-subtle pb-2">
            <h2 className="font-mono text-[11px] font-semibold uppercase tracking-widest text-text-tertiary">
              Published Handbooks
            </h2>
            <Link
              href="/search?type=books"
              className="font-mono text-[11px] text-accent hover:underline"
            >
              view all &rarr;
            </Link>
          </div>

          {publicBooks.length > 0 ? (
            <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
              {publicBooks.slice(0, 6).map((book) => (
                <BookCard key={book.id} book={book} />
              ))}
            </div>
          ) : (
            <Card variant="ghost" className="p-6 text-center">
              <BookOpen className="mx-auto mb-2 h-4 w-4 text-text-tertiary" />
              <p className="font-mono text-xs text-text-tertiary">
                No published books yet.
              </p>
            </Card>
          )}
        </section>

        {/* Recent Chapters Index */}
        {recentNotes.length > 0 && (
          <section className="space-y-3">
            <div className="border-b border-border-subtle pb-2">
              <h2 className="font-mono text-[11px] font-semibold uppercase tracking-widest text-text-tertiary">
                Recently Updated Chapters
              </h2>
            </div>
            <Card variant="flat" className="overflow-hidden">
              <ul className="divide-y divide-border-subtle">
                {recentNotes.slice(0, 8).map((note) => (
                  <ChapterRow key={note.id} note={note} />
                ))}
              </ul>
            </Card>
          </section>
        )}
      </div>
    );
  }

  /* Signed-in Developer Workbench */
  return (
    <div className="mx-auto max-w-5xl space-y-9">
      {/* Workbench Top Strip */}
      <section className="flex flex-wrap items-end justify-between gap-4 border-b border-border-default pb-4">
        <div className="space-y-1">
          <p className="font-mono text-[10.5px] uppercase tracking-widest text-accent">
            Workbench
          </p>
          <div className="flex flex-wrap items-baseline gap-3">
            <h1 className="font-mono text-xl font-semibold tracking-tight text-text-primary">
              @{user.username}
            </h1>
            {feed && (
              <span className="font-mono text-xs text-text-tertiary">
                {feed.book_stats.total} books &middot; {feed.stats.total} notes
              </span>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button asChild variant="secondary" size="sm">
            <Link
              href={`/u/${user.username}/graph`}
              className="hover:no-underline"
            >
              <GitBranch className="h-3.5 w-3.5" />
              Tree
            </Link>
          </Button>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => setBookModalOpen(true)}
          >
            <FolderPlus className="h-3.5 w-3.5" />
            New Book
          </Button>
          <Button asChild variant="primary" size="sm">
            <Link href="/new" className="hover:no-underline">
              <Plus className="h-3.5 w-3.5" />
              New Note
            </Link>
          </Button>
        </div>
      </section>

      {/* Recent Edits Ledger */}
      <section className="space-y-2.5">
        <div className="flex items-baseline justify-between border-b border-border-subtle pb-1.5">
          <h2 className="font-mono text-[11px] font-semibold uppercase tracking-widest text-text-tertiary">
            Recent Edits
          </h2>
          <Link
            href={`/u/${user.username}`}
            className="font-mono text-[11px] text-accent hover:underline"
          >
            full desk &rarr;
          </Link>
        </div>

        {myRecentNotes.length > 0 ? (
          <Card variant="flat" className="overflow-hidden">
            <ul className="divide-y divide-border-subtle">
              {myRecentNotes.map((note) => (
                <ChapterRow key={note.id} note={note} />
              ))}
            </ul>
          </Card>
        ) : (
          <Card variant="ghost" className="p-5 text-center">
            <FileText className="mx-auto mb-1.5 h-4 w-4 text-text-tertiary" />
            <p className="font-mono text-xs text-text-tertiary">
              No recent edits yet.
            </p>
          </Card>
        )}
      </section>

      {/* Personal Handbook Shelf */}
      <section className="space-y-3">
        <div className="flex items-baseline justify-between border-b border-border-subtle pb-1.5">
          <h2 className="font-mono text-[11px] font-semibold uppercase tracking-widest text-text-tertiary">
            Your Handbooks ({myBooks.length})
          </h2>
          <Link
            href={`/u/${user.username}`}
            className="font-mono text-[11px] text-accent hover:underline"
          >
            manage shelves &rarr;
          </Link>
        </div>

        {myBooks.length > 0 ? (
          <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
            {myBooks.map((book) => (
              <BookCard
                key={book.id}
                book={book}
                showAuthor={false}
                isOwner
              />
            ))}
          </div>
        ) : (
          <Card variant="ghost" className="p-6 text-center">
            <BookOpen className="mx-auto mb-2 h-4 w-4 text-text-tertiary" />
            <p className="font-mono text-xs text-text-tertiary">
              No books on your shelf yet.
            </p>
            <div className="mt-3">
              <Button
                type="button"
                size="sm"
                variant="primary"
                onClick={() => setBookModalOpen(true)}
              >
                <FolderPlus className="h-3.5 w-3.5" />
                New Book
              </Button>
            </div>
          </Card>
        )}
      </section>

      {/* Community Handbooks */}
      {discoverBooks.length > 0 && (
        <section className="space-y-3">
          <div className="flex items-baseline justify-between border-b border-border-subtle pb-1.5">
            <h2 className="font-mono text-[11px] font-semibold uppercase tracking-widest text-text-tertiary">
              From Other Desks
            </h2>
            <Link
              href="/search"
              className="font-mono text-[11px] text-accent hover:underline"
            >
              explore &rarr;
            </Link>
          </div>
          <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
            {discoverBooks.slice(0, 6).map((book) => (
              <BookCard key={book.id} book={book} />
            ))}
          </div>
        </section>
      )}

      <CreateBookModal
        open={bookModalOpen}
        categories={feed?.categories || []}
        onClose={() => setBookModalOpen(false)}
        onCreated={() => {
          setBookModalOpen(false);
          loadHub(true);
        }}
      />
    </div>
  );
}

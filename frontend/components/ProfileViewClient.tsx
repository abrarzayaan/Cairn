"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  ExternalLink,
  Folder,
  FolderPlus,
  GitBranch,
  Plus,
  Settings,
  Trash2,
} from "lucide-react";
import { motion } from "motion/react";
import AsciiAvatar from "@/components/AsciiAvatar";
import BookCard from "@/components/BookCard";
import ContributionHeatmap from "@/components/ContributionHeatmap";
import CreateBookModal from "@/components/CreateBookModal";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Tooltip } from "@/components/ui/Tooltip";
import {
  BookSummary,
  Category,
  createCategory,
  deleteCategory,
  fetchCategories,
  UserProfile,
} from "@/lib/api";

function formatShortDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
}

export default function ProfileViewClient({
  initialProfile,
  initialCategory = "all",
}: {
  initialProfile: UserProfile;
  initialCategory?: string;
}) {
  const router = useRouter();
  const [books, setBooks] = useState<BookSummary[]>(initialProfile.books || []);
  const [selectedCat, setSelectedCat] = useState<string>(initialCategory);

  useEffect(() => {
    setSelectedCat(initialCategory);
  }, [initialCategory]);
  const [allCategories, setAllCategories] = useState<Category[]>(
    initialProfile.categories || [],
  );
  const [bookModalOpen, setBookModalOpen] = useState(false);

  const [addingCat, setAddingCat] = useState(false);
  const [newCatName, setNewCatName] = useState("");
  const [catBusy, setCatBusy] = useState(false);
  const [catError, setCatError] = useState<string | null>(null);

  useEffect(() => {
    if (initialProfile.is_self) {
      fetchCategories().then((cats) => {
        if (cats.length > 0) setAllCategories(cats);
      });
    }
  }, [initialProfile.is_self]);

  const handleCreateCategory = async () => {
    if (!newCatName.trim() || catBusy) return;
    setCatBusy(true);
    setCatError(null);
    try {
      const cat = await createCategory({ name: newCatName.trim() });
      setAllCategories((prev) =>
        [...prev, cat].sort((a, b) => a.name.localeCompare(b.name)),
      );
      setNewCatName("");
      setAddingCat(false);
    } catch (err) {
      setCatError(
        err instanceof Error ? err.message : "Failed to create category",
      );
    } finally {
      setCatBusy(false);
    }
  };

  const handleDeleteCategory = async (catId: number) => {
    if (catBusy) return;
    setCatBusy(true);
    setCatError(null);
    try {
      await deleteCategory(catId);
      setAllCategories((prev) => prev.filter((c) => c.id !== catId));
      if (selectedCat === allCategories.find((c) => c.id === catId)?.slug) {
        setSelectedCat("all");
      }
    } catch (err) {
      setCatError(
        err instanceof Error ? err.message : "Failed to delete category",
      );
    } finally {
      setCatBusy(false);
    }
  };

  const deskCategories = initialProfile.is_self
    ? allCategories
    : initialProfile.categories || [];

  const filteredBooks =
    selectedCat === "all"
      ? books
      : books.filter((b) => b.category.slug === selectedCat);

  return (
    <div className="mx-auto max-w-6xl space-y-8">
      {/* DEVELOPER DOSSIER HEADER */}
      <Card variant="flat" className="bg-surface-1/50 p-4 sm:p-6">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start sm:gap-5">
          <div className="flex items-start gap-3.5 sm:gap-5">
            <div className="sm:hidden">
              <AsciiAvatar username={initialProfile.username} size="md" />
            </div>
            <div className="hidden sm:block">
              <AsciiAvatar username={initialProfile.username} size="lg" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2.5">
                <h1 className="font-mono text-lg font-semibold tracking-tight text-text-primary sm:text-xl">
                  @{initialProfile.username}
                </h1>
                <a
                  href={`https://github.com/${encodeURIComponent(initialProfile.username)}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 rounded-[3px] border border-border-default bg-surface-0 px-2 py-0.5 font-mono text-[11px] text-text-tertiary transition-colors hover:border-border-strong hover:text-accent hover:no-underline"
                >
                  github/{initialProfile.username}
                  <ExternalLink className="h-2.5 w-2.5" />
                </a>
              </div>

              {initialProfile.bio ? (
                <p className="mt-2 max-w-2xl text-sm leading-relaxed text-text-secondary">
                  {initialProfile.bio}
                </p>
              ) : (
                <p className="mt-1.5 font-mono text-xs text-text-tertiary">
                  No bio yet.
                </p>
              )}

              <div className="mt-3 flex flex-wrap items-center gap-3 font-mono text-[11px] text-text-tertiary">
                <span>
                  <strong className="font-semibold text-text-primary">
                    {books.length}
                  </strong>{" "}
                  {books.length === 1 ? "book" : "books"}
                </span>
                <span className="opacity-40">/</span>
                <span>
                  <strong className="font-semibold text-text-primary">
                    {initialProfile.notes.length}
                  </strong>{" "}
                  {initialProfile.notes.length === 1 ? "note" : "notes"}
                </span>
                <span className="opacity-40">/</span>
                <span>
                  since{" "}
                  {new Date(initialProfile.created_at).toLocaleDateString(
                    undefined,
                    { year: "numeric", month: "short" },
                  )}
                </span>
              </div>
            </div>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-2">
            <Button asChild size="sm" variant="secondary">
              <Link
                href={`/u/${initialProfile.username}/graph`}
                className="hover:no-underline"
              >
                <GitBranch className="h-3.5 w-3.5" />
                Graph
              </Link>
            </Button>
            {initialProfile.is_self && (
              <>
                <Button
                  type="button"
                  size="sm"
                  variant="primary"
                  onClick={() => setBookModalOpen(true)}
                >
                  <Plus className="h-3.5 w-3.5" />
                  New Book
                </Button>
                <Button asChild size="sm" variant="secondary">
                  <Link href="/settings" className="hover:no-underline">
                    <Settings className="h-3.5 w-3.5" />
                    Settings
                  </Link>
                </Button>
              </>
            )}
          </div>
        </div>
      </Card>

      {/* CONTRIBUTION HISTORY CALENDAR */}
      <ContributionHeatmap username={initialProfile.username} />

      {/* TWO-COLUMN DESK: LEFT CATEGORY FILTER | RIGHT BOOKS + NOTES */}
      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[220px_minmax(0,1fr)] lg:items-start">
        {/* LEFT FILTER SIDEBAR */}
        <aside className="space-y-6 lg:sticky lg:top-16">
          <section className="space-y-2">
            <div className="flex items-center justify-between px-2">
              <h2 className="text-[11px] font-semibold uppercase tracking-wider text-text-tertiary">
                Desk Categories
              </h2>
              {initialProfile.is_self && (
                <button
                  type="button"
                  onClick={() => setAddingCat((v) => !v)}
                  className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline"
                >
                  <FolderPlus className="h-3.5 w-3.5" />
                  {addingCat ? "Cancel" : "New"}
                </button>
              )}
            </div>

            {catError && (
              <p className="rounded-sm bg-surface-1 px-2.5 py-1.5 text-xs text-status-danger">
                {catError}
              </p>
            )}

            {initialProfile.is_self && addingCat && (
              <div className="flex gap-1.5 px-1 pb-1">
                <input
                  type="text"
                  value={newCatName}
                  onChange={(e) => setNewCatName(e.target.value)}
                  placeholder="Category name..."
                  maxLength={60}
                  className="min-w-0 flex-1 rounded-sm border border-border-default bg-surface-0 px-2.5 py-1 text-xs text-text-primary focus:border-accent focus:outline-none"
                />
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  loading={catBusy}
                  onClick={handleCreateCategory}
                >
                  Add
                </Button>
              </div>
            )}

            <ul className="flex gap-1.5 overflow-x-auto pb-1 lg:block lg:space-y-0.5 lg:overflow-visible lg:pb-0">
              <li className="shrink-0">
                <button
                  type="button"
                  onClick={() => setSelectedCat("all")}
                  className="relative flex w-auto items-center justify-between gap-2 rounded-sm px-2.5 py-1.5 text-left text-sm transition-colors lg:w-full"
                >
                  {selectedCat === "all" && (
                    <motion.span
                      layoutId="profile-cat-active"
                      transition={{ duration: 0.16, ease: "easeOut" }}
                      className="absolute inset-0 rounded-sm bg-surface-2"
                    />
                  )}
                  <span
                    className={`relative z-10 flex items-center gap-2 ${
                      selectedCat === "all"
                        ? "font-medium text-text-primary"
                        : "text-text-secondary hover:text-text-primary"
                    }`}
                  >
                    <Folder className="h-3.5 w-3.5 text-accent" />
                    All books
                  </span>
                  <span className="relative z-10 text-xs text-text-tertiary">
                    {books.length}
                  </span>
                </button>
              </li>

              {deskCategories.map((cat) => {
                const isActive = selectedCat === cat.slug;
                return (
                  <li
                    key={cat.id}
                    className="group relative flex shrink-0 items-center justify-between"
                  >
                    <button
                      type="button"
                      onClick={() => setSelectedCat(cat.slug)}
                      className="relative flex min-w-0 flex-1 items-center justify-between gap-2 rounded-sm px-2.5 py-1.5 text-left text-sm transition-colors"
                    >
                      {isActive && (
                        <motion.span
                          layoutId="profile-cat-active"
                          transition={{ duration: 0.16, ease: "easeOut" }}
                          className="absolute inset-0 rounded-sm bg-surface-2"
                        />
                      )}
                      <span
                        className={`relative z-10 flex min-w-0 items-center gap-2 truncate ${
                          isActive
                            ? "font-medium text-text-primary"
                            : "text-text-secondary hover:text-text-primary"
                        }`}
                      >
                        <Folder className="h-3.5 w-3.5 shrink-0 text-text-tertiary" />
                        <span className="truncate">{cat.name}</span>
                      </span>
                      <span className="relative z-10 ml-2 shrink-0 text-xs text-text-tertiary">
                        {cat.book_count}
                      </span>
                    </button>
                    {initialProfile.is_self && cat.book_count === 0 && (
                      <Tooltip content="Delete empty category" side="right">
                        <button
                          type="button"
                          onClick={() => handleDeleteCategory(cat.id)}
                          disabled={catBusy}
                          className="ml-1 rounded-sm p-1 text-text-tertiary opacity-0 transition-opacity hover:bg-surface-2 hover:text-status-danger group-hover:opacity-100"
                          aria-label={`Delete ${cat.name}`}
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </Tooltip>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>

          {initialProfile.topics.length > 0 && (
            <section className="space-y-2.5 border-t border-border-subtle pt-5">
              <h2 className="px-2 text-[11px] font-semibold uppercase tracking-wider text-text-tertiary">
                Tags
              </h2>
              <div className="flex flex-wrap gap-1.5 px-2">
                {initialProfile.topics.map((t) => (
                  <Link
                    key={t.name}
                    href={`/tags/${encodeURIComponent(t.name)}`}
                    className="rounded-sm bg-surface-1 px-2 py-0.5 font-mono text-xs text-text-secondary transition-colors hover:bg-surface-2 hover:text-accent hover:no-underline"
                  >
                    #{t.name}{" "}
                    <span className="text-text-tertiary">{t.count}</span>
                  </Link>
                ))}
              </div>
            </section>
          )}
        </aside>

        {/* RIGHT MAIN: BOOKS GRID & NOTES */}
        <div className="min-w-0 space-y-10">
          <section className="space-y-4">
            <div className="flex items-baseline justify-between border-b border-border-subtle pb-1.5">
              <h2 className="font-mono text-[11px] font-semibold uppercase tracking-widest text-text-tertiary">
                Handbooks ({filteredBooks.length})
              </h2>
            </div>

            {filteredBooks.length === 0 ? (
              <Card variant="ghost" className="p-8 text-center">
                <p className="text-sm text-text-secondary">
                  No documentation books visible in this category.
                </p>
              </Card>
            ) : (
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {filteredBooks.map((book) => (
                  <BookCard
                    key={book.id}
                    book={book}
                    showAuthor={false}
                    isOwner={initialProfile.is_self}
                  />
                ))}
              </div>
            )}
          </section>

          <section className="space-y-3">
            <div className="border-b border-border-subtle pb-1.5">
              <h2 className="font-mono text-[11px] font-semibold uppercase tracking-widest text-text-tertiary">
                Chapters &amp; Notes ({initialProfile.notes.length})
              </h2>
            </div>

            {initialProfile.notes.length === 0 ? (
              <Card variant="ghost" className="p-8 text-center">
                <p className="text-sm text-text-secondary">
                  No notes visible yet.
                </p>
              </Card>
            ) : (
              <ul className="space-y-2.5">
                {initialProfile.notes.map((note) => (
                  <li key={note.id}>
                    <Card variant="interactive" className="p-4">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <Link
                            href={`/u/${initialProfile.username}/${note.slug}`}
                            className="text-base font-semibold text-text-primary hover:text-accent hover:no-underline"
                          >
                            {note.title}
                          </Link>
                          {note.book_title && note.book_slug && (
                            <Link
                              href={`/u/${initialProfile.username}/books/${note.book_slug}`}
                              className="rounded-sm bg-accent-light px-2 py-0.5 text-xs font-medium text-accent hover:no-underline"
                            >
                              {note.book_title} &middot; Ch.{" "}
                              {String(note.sequence || 1).padStart(2, "0")}
                            </Link>
                          )}
                        </div>
                        <Badge
                          variant={
                            note.visibility === "private"
                              ? "warning"
                              : note.is_published
                              ? "success"
                              : "outline"
                          }
                          size="sm"
                        >
                          {note.visibility === "private"
                            ? "Private"
                            : note.is_published
                            ? "Published"
                            : "Desk only"}
                        </Badge>
                      </div>

                      {note.snippet && (
                        <p className="mt-1.5 line-clamp-2 text-sm text-text-secondary">
                          {note.snippet}
                        </p>
                      )}

                      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-text-tertiary">
                        <div className="flex flex-wrap gap-1.5">
                          {note.tags.map((t) => (
                            <Link
                              key={t}
                              href={`/tags/${encodeURIComponent(t)}`}
                              className="rounded-sm bg-surface-1 px-1.5 py-0.5 font-mono text-[11px] text-text-secondary hover:text-accent hover:no-underline"
                            >
                              #{t}
                            </Link>
                          ))}
                        </div>
                        <span>Updated {formatShortDate(note.updated_at)}</span>
                      </div>
                    </Card>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>

      {initialProfile.is_self && (
        <CreateBookModal
          open={bookModalOpen}
          categories={allCategories}
          onClose={() => setBookModalOpen(false)}
          onCreated={(created) => {
            setBooks((prev) => [created, ...prev]);
            router.refresh();
          }}
        />
      )}
    </div>
  );
}

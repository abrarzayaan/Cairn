"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  BookOpen,
  Brain,
  CheckCircle2,
  ExternalLink,
  GitBranch,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import {
  deleteRecallCard,
  fetchMe,
  fetchReviewQueue,
  rateRecallCard,
  RecallCardItem,
  RecallRating,
  ReviewQueueData,
} from "@/lib/api";

const RATINGS: {
  value: RecallRating;
  keyHint: string;
  label: string;
  hint: string;
  variant: "danger" | "secondary" | "primary";
}[] = [
  { value: "again", keyHint: "1", label: "Again", hint: "Reset · 1d", variant: "danger" },
  { value: "hard", keyHint: "2", label: "Hard", hint: "Shorter", variant: "secondary" },
  { value: "good", keyHint: "3", label: "Good", hint: "Standard", variant: "primary" },
  { value: "easy", keyHint: "4", label: "Easy", hint: "Longer", variant: "secondary" },
];

export default function ReviewPage() {
  const [loading, setLoading] = useState(true);
  const [authenticated, setAuthenticated] = useState(false);
  const [queue, setQueue] = useState<ReviewQueueData | null>(null);
  const [cards, setCards] = useState<RecallCardItem[]>([]);
  const [initialCount, setInitialCount] = useState(0);
  const [completedInSession, setCompletedInSession] = useState(0);
  const [revealed, setRevealed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    const auth = await fetchMe();
    if (!auth.authenticated || !auth.user) {
      setAuthenticated(false);
      setLoading(false);
      return;
    }
    setAuthenticated(true);
    try {
      const data = await fetchReviewQueue(50);
      setQueue(data);
      setCards(data.cards);
      setInitialCount(data.cards.length);
      setCompletedInSession(0);
      setRevealed(false);
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Could not load review queue.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadQueue();
  }, [loadQueue]);

  const currentCard = cards[0] || null;

  const handleRate = useCallback(
    async (rating: RecallRating) => {
      if (!currentCard || submitting) return;
      setSubmitting(true);
      setErrorMsg(null);
      try {
        await rateRecallCard(currentCard.id, rating);
        setCards((prev) => prev.slice(1));
        setCompletedInSession((c) => c + 1);
        setQueue((prev) =>
          prev
            ? {
                ...prev,
                due_count: Math.max(0, prev.due_count - 1),
                reviewed_today: prev.reviewed_today + 1,
              }
            : prev,
        );
        setRevealed(false);
        window.dispatchEvent(new Event("cairn:review-updated"));
      } catch (err) {
        setErrorMsg(
          err instanceof Error ? err.message : "Could not save review rating.",
        );
      } finally {
        setSubmitting(false);
      }
    },
    [currentCard, submitting],
  );

  const handleDeleteCurrent = async () => {
    if (!currentCard || submitting) return;
    if (!window.confirm("Remove this recall card from your review queue?")) return;
    setSubmitting(true);
    try {
      await deleteRecallCard(currentCard.id);
      setCards((prev) => prev.slice(1));
      setQueue((prev) =>
        prev
          ? {
              ...prev,
              due_count: Math.max(0, prev.due_count - 1),
              total_cards: Math.max(0, prev.total_cards - 1),
            }
          : prev,
      );
      setRevealed(false);
      window.dispatchEvent(new Event("cairn:review-updated"));
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Could not delete recall card.",
      );
    } finally {
      setSubmitting(false);
    }
  };

  // Keyboard shortcuts: Space to reveal, 1-4 to rate
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (!currentCard || submitting) return;
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (e.code === "Space" && !revealed) {
        e.preventDefault();
        setRevealed(true);
        return;
      }
      if (revealed) {
        const match = RATINGS.find((r) => r.keyHint === e.key);
        if (match) {
          e.preventDefault();
          handleRate(match.value);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [currentCard, revealed, submitting, handleRate]);

  if (loading) {
    return (
      <div className="py-16 text-center text-sm text-text-tertiary">
        Loading daily review queue...
      </div>
    );
  }

  if (!authenticated) {
    return (
      <Card variant="ghost" className="mx-auto my-12 max-w-md p-6 text-center">
        <p className="mb-4 text-sm text-text-secondary">
          Sign in to review your spaced-repetition recall queue.
        </p>
        <Button asChild variant="primary" size="sm">
          <Link href="/login" className="hover:no-underline">
            Sign in with GitHub
          </Link>
        </Button>
      </Card>
    );
  }

  const progressPct =
    initialCount > 0 ? Math.round((completedInSession / initialCount) * 100) : 100;

  return (
    <div className="mx-auto max-w-2xl space-y-6 py-2">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight text-text-primary">
            <Brain className="h-5 w-5 text-accent" />
            Daily Review
          </h1>
          <p className="mt-1 text-xs text-text-secondary">
            Prerequisite concepts appear first so foundational mental models stay sharp.
          </p>
        </div>

        <Button
          type="button"
          size="sm"
          variant="secondary"
          onClick={loadQueue}
          disabled={submitting}
        >
          <RotateCcw className="h-3.5 w-3.5" />
          Refresh
        </Button>
      </div>

      {/* Stats Strip */}
      <div className="grid grid-cols-3 gap-3">
        <Card variant="ghost" className="p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-text-tertiary">
            Due now
          </div>
          <div className="mt-1 font-mono text-xl font-semibold text-text-primary">
            {queue?.due_count ?? 0}
          </div>
        </Card>
        <Card variant="ghost" className="p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-text-tertiary">
            Reviewed today
          </div>
          <div className="mt-1 font-mono text-xl font-semibold text-status-success">
            {queue?.reviewed_today ?? 0}
          </div>
        </Card>
        <Card variant="ghost" className="p-3.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-text-tertiary">
            Total cards
          </div>
          <div className="mt-1 font-mono text-xl font-semibold text-text-primary">
            {queue?.total_cards ?? 0}
          </div>
        </Card>
      </div>

      {errorMsg && (
        <div className="rounded-md border border-status-danger/30 bg-surface-1 px-4 py-2.5 text-xs text-status-danger">
          {errorMsg}
        </div>
      )}

      {/* Session Progress */}
      {initialCount > 0 && (
        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-xs text-text-tertiary">
            <span>
              Session progress: {completedInSession} / {initialCount}
            </span>
            <span className="font-mono">{progressPct}%</span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-2">
            <div
              className="h-full bg-accent transition-[width] duration-150"
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </div>
      )}

      {/* Active Card or Empty State */}
      {!currentCard ? (
        <Card variant="flat" className="space-y-4 p-8 text-center">
          <CheckCircle2 className="mx-auto h-8 w-8 text-status-success" />
          <div className="space-y-1">
            <h2 className="text-base font-semibold text-text-primary">
              {queue && queue.total_cards > 0
                ? "All due cards reviewed"
                : "No recall cards yet"}
            </h2>
            <p className="mx-auto max-w-md text-xs leading-relaxed text-text-secondary">
              {queue && queue.total_cards > 0
                ? "You are caught up for now. Add :::recall blocks inside notes or use Draft 3 cards in the editor inspector to build your deck."
                : "Add inline :::recall Q&A blocks inside any note, or click Draft 3 cards in the note editor inspector to generate grounded cards."}
            </p>
          </div>
          <pre className="mx-auto max-w-md rounded-sm border border-border-subtle bg-surface-1 p-3 text-left font-mono text-[11px] text-text-secondary">
{`:::recall
Q: Why does PgBouncer transaction pooling need CONN_MAX_AGE=0?
A: Persistent Django connections hold server slots across transactions.
:::`}
          </pre>
          <div>
            <Button asChild size="sm" variant="primary">
              <Link href="/new" className="hover:no-underline">
                Write a note
              </Link>
            </Button>
          </div>
        </Card>
      ) : (
        <Card variant="flat" className="space-y-5 p-6">
          {/* Card Source Context */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border-subtle pb-3">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Link
                href={`/u/${currentCard.author_username}/${currentCard.note_slug}`}
                className="inline-flex items-center gap-1 font-medium text-accent hover:underline"
              >
                {currentCard.note_title}
                <ExternalLink className="h-3 w-3" />
              </Link>
              {currentCard.book_title && (
                <Badge variant="outline" size="sm">
                  <BookOpen className="mr-1 h-3 w-3" />
                  {currentCard.book_title}
                </Badge>
              )}
              <Badge variant="outline" size="sm">
                {currentCard.origin}
              </Badge>
            </div>

            <div className="flex items-center gap-2 text-[11px] text-text-tertiary">
              <span className="font-mono">
                EF {currentCard.ease_factor.toFixed(2)} · {currentCard.interval_days}d
              </span>
              {currentCard.origin !== "markdown" && (
                <button
                  type="button"
                  onClick={handleDeleteCurrent}
                  aria-label="Delete recall card"
                  className="rounded-sm p-1 text-text-tertiary hover:bg-surface-2 hover:text-status-danger"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>

          {currentCard.unlocks_titles.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 rounded-sm bg-surface-1 px-3 py-1.5 text-xs text-text-secondary">
              <GitBranch className="h-3.5 w-3.5 text-accent" />
              <span>Prerequisite for:</span>
              <span className="font-medium text-text-primary">
                {currentCard.unlocks_titles.join(", ")}
              </span>
            </div>
          )}

          {/* Question */}
          <div className="space-y-2">
            <div className="font-mono text-[11px] font-semibold uppercase tracking-wider text-text-tertiary">
              Question
            </div>
            <p className="whitespace-pre-wrap text-base font-medium leading-relaxed text-text-primary">
              {currentCard.prompt}
            </p>
          </div>

          {/* Answer Reveal */}
          {!revealed ? (
            <div className="border-t border-border-subtle pt-4">
              <Button
                type="button"
                variant="primary"
                size="md"
                onClick={() => setRevealed(true)}
                className="w-full"
              >
                Show answer (Space)
              </Button>
            </div>
          ) : (
            <div className="space-y-5 border-t border-border-subtle pt-4">
              <div className="space-y-2">
                <div className="font-mono text-[11px] font-semibold uppercase tracking-wider text-accent">
                  Answer
                </div>
                <p className="whitespace-pre-wrap rounded-sm bg-surface-1 p-4 text-sm leading-relaxed text-text-secondary">
                  {currentCard.answer}
                </p>
              </div>

              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {RATINGS.map((r) => (
                  <Button
                    key={r.value}
                    type="button"
                    variant={r.variant}
                    size="sm"
                    disabled={submitting}
                    onClick={() => handleRate(r.value)}
                    className="flex h-auto flex-col gap-0.5 py-2"
                  >
                    <span>
                      [{r.keyHint}] {r.label}
                    </span>
                    <span className="text-[10px] opacity-80">{r.hint}</span>
                  </Button>
                ))}
              </div>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}

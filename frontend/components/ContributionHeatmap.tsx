"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  BookOpen,
  Brain,
  CalendarDays,
  FileText,
  PenLine,
  X,
} from "lucide-react";
import { Card } from "@/components/ui/Card";
import {
  ActivityDay,
  ActivityItem,
  fetchUserActivity,
  UserActivityData,
} from "@/lib/api";

interface DayCell {
  date: string; // YYYY-MM-DD
  inRange: boolean;
  active: boolean;
  items: ActivityItem[];
}

function toIsoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function parseIsoLocal(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, (m || 1) - 1, d || 1);
}

function formatReadableDate(iso: string): string {
  const dt = parseIsoLocal(iso);
  return dt.toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

function KindIcon({ kind }: { kind: string }) {
  if (kind === "book_created") {
    return <BookOpen className="h-3 w-3 shrink-0 text-accent" />;
  }
  if (kind === "review") {
    return <Brain className="h-3 w-3 shrink-0 text-status-success" />;
  }
  if (kind === "note_updated") {
    return <PenLine className="h-3 w-3 shrink-0 text-text-tertiary" />;
  }
  return <FileText className="h-3 w-3 shrink-0 text-accent" />;
}

export default function ContributionHeatmap({
  username,
}: {
  username: string;
}) {
  const [activity, setActivity] = useState<UserActivityData | null>(null);
  const [loading, setLoading] = useState(true);
  const [hovered, setHovered] = useState<{
    cell: DayCell;
    left: number;
    top: number;
  } | null>(null);
  const [pinnedCell, setPinnedCell] = useState<DayCell | null>(null);
  const wrapperRef = useRef<HTMLDivElement | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    fetchUserActivity(username, 365)
      .then((res) => {
        if (!cancelled) setActivity(res);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [username]);

  const { weeks, monthLabels } = useMemo(() => {
    const endDt = activity?.end_date
      ? parseIsoLocal(activity.end_date)
      : new Date();
    const startDt = activity?.start_date
      ? parseIsoLocal(activity.start_date)
      : new Date(endDt.getFullYear(), endDt.getMonth(), endDt.getDate() - 364);

    const activeMap = new Map<string, ActivityDay>();
    for (const day of activity?.active_days || []) {
      activeMap.set(day.date, day);
    }

    // Align grid start to the Sunday on or before startDt (classic GitHub 7-row layout)
    const gridStart = new Date(startDt);
    gridStart.setDate(gridStart.getDate() - gridStart.getDay());

    const weeksArr: DayCell[][] = [];
    const months: { colIndex: number; label: string }[] = [];
    let lastMonth = -1;

    const cursor = new Date(gridStart);
    let col = 0;
    while (cursor <= endDt) {
      const week: DayCell[] = [];
      for (let row = 0; row < 7; row++) {
        const iso = toIsoDate(cursor);
        const inRange = cursor >= startDt && cursor <= endDt;
        const hit = activeMap.get(iso);

        if (inRange && row === 0) {
          const m = cursor.getMonth();
          if (m !== lastMonth) {
            months.push({
              colIndex: col,
              label: cursor.toLocaleDateString(undefined, { month: "short" }),
            });
            lastMonth = m;
          }
        }

        week.push({
          date: iso,
          inRange,
          active: Boolean(inRange && hit && hit.items.length > 0),
          items: hit?.items || [],
        });
        cursor.setDate(cursor.getDate() + 1);
      }
      weeksArr.push(week);
      col += 1;
    }

    return { weeks: weeksArr, monthLabels: months };
  }, [activity]);

  // Auto-scroll horizontally to the latest (rightmost) weeks on mobile/narrow viewports
  useEffect(() => {
    if (!loading && scrollRef.current) {
      scrollRef.current.scrollLeft = scrollRef.current.scrollWidth;
    }
  }, [loading, activity]);

  const handleCellEnter = (
    e: React.MouseEvent<HTMLButtonElement>,
    cell: DayCell,
  ) => {
    if (!cell.inRange || !wrapperRef.current) return;
    const wrapRect = wrapperRef.current.getBoundingClientRect();
    const cellRect = e.currentTarget.getBoundingClientRect();
    const halfPop = Math.min(128, wrapRect.width / 2 - 8);
    const rawLeft = cellRect.left - wrapRect.left + cellRect.width / 2;
    const clampedLeft = Math.max(
      halfPop,
      Math.min(wrapRect.width - halfPop, rawLeft),
    );
    setHovered({
      cell,
      left: clampedLeft,
      top: cellRect.top - wrapRect.top,
    });
  };

  if (loading) {
    return (
      <Card variant="flat" className="p-4">
        <div className="h-[118px] animate-pulse rounded-sm bg-surface-1" />
      </Card>
    );
  }

  return (
    <Card variant="flat" className="p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-text-tertiary">
          <CalendarDays className="h-3.5 w-3.5 text-status-success" />
          Contribution History
        </h2>

        {/* Minimal binary legend (no count scale) */}
        <div className="flex items-center gap-3 text-[11px] text-text-tertiary">
          <span className="inline-flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-[2px] border border-border-subtle bg-surface-2" />
            <span>No activity</span>
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-[2px] bg-status-success" />
            <span>Contributed</span>
          </span>
        </div>
      </div>

      {/* Calendar Grid */}
      <div
        ref={wrapperRef}
        className="relative"
        onMouseLeave={() => setHovered(null)}
      >
        <div
          ref={scrollRef}
          className="overflow-x-auto pb-1 [-webkit-overflow-scrolling:touch]"
        >
          <div className="inline-block min-w-max">
            {/* Month Labels */}
            <div className="mb-1.5 ml-7 flex h-3.5 text-[10px] text-text-tertiary">
              {weeks.map((_, colIdx) => {
                const match = monthLabels.find((m) => m.colIndex === colIdx);
                return (
                  <div
                    key={colIdx}
                    className="w-[14px] shrink-0 overflow-visible whitespace-nowrap"
                  >
                    {match ? match.label : ""}
                  </div>
                );
              })}
            </div>

            <div className="flex gap-1.5">
              {/* Day-of-week Labels */}
              <div className="flex w-5 shrink-0 flex-col justify-between py-[1px] font-mono text-[9px] text-text-tertiary">
                <span className="h-[11px] leading-[11px]">&nbsp;</span>
                <span className="h-[11px] leading-[11px]">Mon</span>
                <span className="h-[11px] leading-[11px]">&nbsp;</span>
                <span className="h-[11px] leading-[11px]">Wed</span>
                <span className="h-[11px] leading-[11px]">&nbsp;</span>
                <span className="h-[11px] leading-[11px]">Fri</span>
                <span className="h-[11px] leading-[11px]">&nbsp;</span>
              </div>

              {/* 53 Weeks × 7 Days */}
              <div className="flex gap-[3px]">
                {weeks.map((week, wIdx) => (
                  <div key={wIdx} className="flex flex-col gap-[3px]">
                    {week.map((cell) => {
                      if (!cell.inRange) {
                        return (
                          <span
                            key={cell.date}
                            className="h-[11px] w-[11px]"
                            aria-hidden="true"
                          />
                        );
                      }
                      const isPinned = pinnedCell?.date === cell.date;
                      return (
                        <button
                          key={cell.date}
                          type="button"
                          onMouseEnter={(e) => handleCellEnter(e, cell)}
                          onFocus={(e) =>
                            handleCellEnter(
                              e as unknown as React.MouseEvent<HTMLButtonElement>,
                              cell,
                            )
                          }
                          onClick={() =>
                            setPinnedCell((prev) =>
                              prev?.date === cell.date ? null : cell,
                            )
                          }
                          aria-label={
                            cell.active
                              ? `${formatReadableDate(cell.date)}: Contributed`
                              : `${formatReadableDate(cell.date)}: No activity`
                          }
                          className={`h-[11px] w-[11px] rounded-[2px] transition-transform duration-75 hover:scale-125 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent ${
                            cell.active
                              ? "bg-status-success"
                              : "border border-border-subtle bg-surface-2/80"
                          } ${isPinned ? "ring-2 ring-text-primary ring-offset-1 ring-offset-surface-0" : ""}`}
                        />
                      );
                    })}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>

        {/* Hover Mini Contribution Note Popover */}
        {hovered && (
          <div
            style={{
              left: hovered.left,
              top: Math.max(0, hovered.top - 8),
            }}
            className="pointer-events-none absolute z-30 w-[220px] max-w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-full rounded-sm border border-border-strong bg-surface-0 px-3 py-2 shadow-md sm:w-64"
          >
            <div className="font-mono text-[10px] font-semibold text-text-primary">
              {formatReadableDate(hovered.cell.date)}
            </div>
            {!hovered.cell.active ? (
              <p className="mt-1 text-[11px] text-text-tertiary">
                No contribution on this day.
              </p>
            ) : (
              <ul className="mt-1.5 space-y-1">
                {hovered.cell.items.slice(0, 4).map((item, idx) => (
                  <li
                    key={`${item.kind}-${item.title}-${idx}`}
                    className="flex items-start gap-1.5 text-[11px] leading-snug text-text-secondary"
                  >
                    <span className="mt-0.5">
                      <KindIcon kind={item.kind} />
                    </span>
                    <span className="min-w-0 truncate">
                      <span className="text-text-tertiary">{item.label}:</span>{" "}
                      <span className="font-medium text-text-primary">
                        {item.title}
                      </span>
                    </span>
                  </li>
                ))}
                {hovered.cell.items.length > 4 && (
                  <li className="text-[10px] text-text-tertiary">
                    +{hovered.cell.items.length - 4} more (click date to view)
                  </li>
                )}
              </ul>
            )}
          </div>
        )}
      </div>

      {/* Pinned Day History Note (appears when user clicks a day square) */}
      {pinnedCell && (
        <div className="mt-3 rounded-sm border border-border-subtle bg-surface-1 px-3 py-2.5 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono text-[11px] font-semibold text-text-primary">
              {formatReadableDate(pinnedCell.date)}
            </span>
            <button
              type="button"
              onClick={() => setPinnedCell(null)}
              aria-label="Close day history"
              className="rounded-sm p-0.5 text-text-tertiary hover:bg-surface-2 hover:text-text-primary"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          {!pinnedCell.active ? (
            <p className="mt-1 text-xs text-text-tertiary">
              No contribution recorded on this day.
            </p>
          ) : (
            <ul className="mt-2 space-y-1.5">
              {pinnedCell.items.map((item, idx) => (
                <li
                  key={`${item.kind}-${item.href}-${idx}`}
                  className="flex items-center gap-2"
                >
                  <KindIcon kind={item.kind} />
                  <span className="text-text-tertiary">{item.label}</span>
                  <Link
                    href={item.href}
                    className="truncate font-medium text-accent hover:underline"
                  >
                    {item.title}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Card>
  );
}

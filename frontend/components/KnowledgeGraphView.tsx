"use client";

import Link from "next/link";
import { useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  BookOpen,
  Box,
  ChevronRight,
  ExternalLink,
  Folder,
  GitBranch,
  Maximize2,
  Pause,
  Play,
  Plus,
  Search,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import GraphCanvas3D from "@/components/GraphCanvas3D";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { UserGraphData } from "@/lib/api";
import {
  buildDeskHierarchyTree,
  computeDeskHighlight,
  HierarchyNode,
} from "@/lib/graphTree";

type QuickFilter = "all" | "missing" | "orphans";
type GraphViewMode = "3d" | "2d";

interface Positioned2D {
  node: HierarchyNode;
  x: number;
  y: number;
  w: number;
  h: number;
}

const CARD_W: Record<HierarchyNode["kind"], number> = {
  desk: 176,
  category: 168,
  book: 184,
  note: 180,
  missing: 172,
};
const CARD_H: Record<HierarchyNode["kind"], number> = {
  desk: 46,
  category: 48,
  book: 52,
  note: 52,
  missing: 48,
};
const LEAF_STEP = 198;
const TIER_Y_2D: Record<0 | 1 | 2 | 3, number> = {
  0: 36,
  1: 148,
  2: 266,
  3: 392,
};
const LEFT_RAIL_W = 104;

function truncateLabel(text: string, maxLen = 21): string {
  return text.length > maxLen ? `${text.slice(0, maxLen - 1)}…` : text;
}

export default function KnowledgeGraphView({
  initialGraph,
}: {
  initialGraph: UserGraphData;
}) {
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<GraphViewMode>("3d");
  const [autoOrbit, setAutoOrbit] = useState(true);
  const [showWikilinks, setShowWikilinks] = useState(true);
  const [resetSignal, setResetSignal] = useState(0);
  const [collapsedKeys, setCollapsedKeys] = useState<Set<string>>(new Set());

  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [bookFilter, setBookFilter] = useState<string>("all");
  const [tagFilter, setTagFilter] = useState<string>("all");
  const [quickFilter, setQuickFilter] = useState<QuickFilter>("all");
  const [query, setQuery] = useState("");

  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const dragRef = useRef({
    active: false,
    startX: 0,
    startY: 0,
    origX: 0,
    origY: 0,
  });

  // Collect all unique categories from initial graph for dropdown
  const allCategories = useMemo(() => {
    const map = new Map<string, string>();
    for (const n of initialGraph.nodes) {
      if (n.status === "ok" && n.category_slug && n.category_name) {
        map.set(n.category_slug, n.category_name);
      }
    }
    return Array.from(map.entries())
      .map(([slug, name]) => ({ slug, name }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [initialGraph.nodes]);

  const { visibleNodes, visibleEdges } = useMemo(() => {
    const q = query.trim().toLowerCase();
    const matchedKeys = new Set<string>();

    for (const node of initialGraph.nodes) {
      if (categoryFilter !== "all") {
        if (categoryFilter === "__standalone__") {
          if (node.status !== "ok" || node.book_slug) continue;
        } else if (
          node.status !== "ok" ||
          node.category_slug !== categoryFilter
        ) {
          continue;
        }
      }
      if (
        bookFilter !== "all" &&
        node.status === "ok" &&
        node.book_slug !== bookFilter
      ) {
        continue;
      }
      if (
        tagFilter !== "all" &&
        node.status === "ok" &&
        !node.tags.includes(tagFilter)
      ) {
        continue;
      }
      if (
        quickFilter === "missing" &&
        !(node.status === "missing" || node.has_missing_links)
      ) {
        continue;
      }
      if (
        quickFilter === "orphans" &&
        !(node.status === "ok" && node.is_orphan)
      ) {
        continue;
      }
      if (
        q &&
        !node.title.toLowerCase().includes(q) &&
        !(node.book_title || "").toLowerCase().includes(q) &&
        !(node.category_name || "").toLowerCase().includes(q)
      ) {
        continue;
      }
      matchedKeys.add(node.key);
    }

    const keptEdges = initialGraph.edges.filter(
      (e) => matchedKeys.has(e.source) && matchedKeys.has(e.target),
    );
    const keptNodes = initialGraph.nodes.filter((n) => matchedKeys.has(n.key));
    return { visibleNodes: keptNodes, visibleEdges: keptEdges };
  }, [
    initialGraph,
    categoryFilter,
    bookFilter,
    tagFilter,
    quickFilter,
    query,
  ]);

  // Unified 4-Tier Desk Hierarchy Tree (Desk -> Category -> Book -> Note)
  const tree = useMemo(
    () =>
      buildDeskHierarchyTree(
        initialGraph.username,
        visibleNodes,
        visibleEdges,
        collapsedKeys,
      ),
    [initialGraph.username, visibleNodes, visibleEdges, collapsedKeys],
  );

  const highlight = useMemo(
    () => computeDeskHighlight(tree, selectedKey),
    [tree, selectedKey],
  );

  // Reingold-Tilford bottom-up exact subtree width allocation for 2D Tree (zero overlaps!)
  const layout2D = useMemo(() => {
    const posMap = new Map<string, Positioned2D>();
    const list: Positioned2D[] = [];
    const root = tree.nodeMap.get(tree.rootKey);
    if (!root) return { list, posMap, width: 900, height: 520 };

    const subtreeWidth = new Map<string, number>();
    const measure = (key: string): number => {
      const n = tree.nodeMap.get(key);
      if (!n || n.childrenKeys.length === 0) {
        subtreeWidth.set(key, LEAF_STEP);
        return LEAF_STEP;
      }
      let sum = 0;
      for (const c of n.childrenKeys) sum += measure(c);
      const w = Math.max(LEAF_STEP, sum);
      subtreeWidth.set(key, w);
      return w;
    };
    const totalW = measure(root.key);

    const place = (key: string, leftEdge: number) => {
      const n = tree.nodeMap.get(key);
      if (!n) return;
      const span = subtreeWidth.get(key) || LEAF_STEP;
      const w = CARD_W[n.kind];
      const h = CARD_H[n.kind];
      const centerX = leftEdge + span / 2;
      const entry: Positioned2D = {
        node: n,
        x: centerX - w / 2,
        y: TIER_Y_2D[n.tier],
        w,
        h,
      };
      posMap.set(key, entry);
      list.push(entry);

      let childLeft = leftEdge;
      for (const cKey of n.childrenKeys) {
        const cw = subtreeWidth.get(cKey) || LEAF_STEP;
        place(cKey, childLeft);
        childLeft += cw;
      }
    };

    place(root.key, LEFT_RAIL_W + 24);
    return {
      list,
      posMap,
      width: Math.max(920, LEFT_RAIL_W + totalW + 64),
      height: 520,
    };
  }, [tree]);

  const selectedNode = selectedKey ? tree.nodeMap.get(selectedKey) || null : null;

  const toggleCollapse = (key: string) => {
    setCollapsedKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const handlePointerDown2D = (e: React.PointerEvent<SVGSVGElement>) => {
    if ((e.target as Element).closest("[data-graph-node]")) return;
    dragRef.current = {
      active: true,
      startX: e.clientX,
      startY: e.clientY,
      origX: pan.x,
      origY: pan.y,
    };
  };

  const handlePointerMove2D = (e: React.PointerEvent<SVGSVGElement>) => {
    if (!dragRef.current.active) return;
    setPan({
      x: dragRef.current.origX + (e.clientX - dragRef.current.startX),
      y: dragRef.current.origY + (e.clientY - dragRef.current.startY),
    });
  };

  const handlePointerUp2D = () => {
    dragRef.current.active = false;
  };

  const resetView = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
    setSelectedKey(null);
    setResetSignal((s) => s + 1);
  };

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-2 text-xs text-text-tertiary">
            <Link
              href={`/u/${initialGraph.username}`}
              className="inline-flex items-center gap-1 text-text-secondary hover:text-accent hover:no-underline"
            >
              <ArrowLeft className="h-3.5 w-3.5" />@{initialGraph.username}
            </Link>
            <span>/</span>
            <span>Knowledge Tree</span>
          </div>
          <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight text-text-primary">
            <GitBranch className="h-5 w-5 text-accent" />
            Desk Knowledge Tree
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs text-text-secondary">
          <Badge variant="outline" size="sm">
            {tree.categories.length} shelves
          </Badge>
          <Badge variant="outline" size="sm">
            {initialGraph.books.length} books
          </Badge>
          <Badge variant="outline" size="sm">
            {initialGraph.stats.total_notes} notes
          </Badge>
          {initialGraph.stats.missing_links > 0 && (
            <Badge variant="warning" size="sm">
              {initialGraph.stats.missing_links} missing
            </Badge>
          )}
        </div>
      </div>

      {/* Category Color Legend Pills (click to quick-filter!) */}
      {tree.categories.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => {
              setCategoryFilter("all");
              setBookFilter("all");
            }}
            className={`rounded-sm border px-2 py-0.5 text-xs transition-colors ${
              categoryFilter === "all"
                ? "border-accent bg-accent-light font-medium text-accent"
                : "border-border-default bg-surface-0 text-text-secondary hover:text-text-primary"
            }`}
          >
            All categories
          </button>
          {tree.categories.map((c) => {
            const active = categoryFilter === c.slug;
            return (
              <button
                key={c.slug}
                type="button"
                onClick={() => {
                  setCategoryFilter((prev) =>
                    prev === c.slug ? "all" : c.slug,
                  );
                  setBookFilter("all");
                }}
                className={`inline-flex items-center gap-1.5 rounded-sm border px-2 py-0.5 text-xs transition-colors ${
                  active
                    ? "border-text-primary bg-surface-2 font-medium text-text-primary"
                    : "border-border-subtle bg-surface-0 text-text-secondary hover:border-border-strong hover:text-text-primary"
                }`}
              >
                <span
                  className="h-2 w-2 rounded-full"
                  style={{ backgroundColor: c.color }}
                />
                <span>{c.name}</span>
                <span className="font-mono text-[10px] text-text-tertiary">
                  {c.count}
                </span>
              </button>
            );
          })}
        </div>
      )}

      {/* Controls Bar */}
      <Card variant="flat" className="p-3">
        <div className="flex flex-wrap items-center gap-2.5">
          {/* 3D Tree / 2D Tree Switcher */}
          <div className="flex items-center rounded-sm border border-border-default bg-surface-0 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setViewMode("3d")}
              className={`inline-flex items-center gap-1 rounded-[3px] px-2.5 py-1 text-xs transition-colors ${
                viewMode === "3d"
                  ? "bg-accent font-medium text-white"
                  : "text-text-tertiary hover:text-text-primary"
              }`}
            >
              <Box className="h-3.5 w-3.5" />
              3D Tree
            </button>
            <button
              type="button"
              onClick={() => setViewMode("2d")}
              className={`inline-flex items-center gap-1 rounded-[3px] px-2.5 py-1 text-xs transition-colors ${
                viewMode === "2d"
                  ? "bg-accent font-medium text-white"
                  : "text-text-tertiary hover:text-text-primary"
              }`}
            >
              <GitBranch className="h-3.5 w-3.5" />
              2D Tree
            </button>
          </div>

          <div className="relative min-w-[170px] flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-text-tertiary" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search category, book, or note..."
              aria-label="Filter desk tree"
              className="h-8 w-full rounded-sm border border-border-default bg-surface-0 pl-8 pr-2.5 text-xs text-text-primary focus:border-accent focus:outline-none"
            />
          </div>

          <select
            value={categoryFilter}
            onChange={(e) => {
              setCategoryFilter(e.target.value);
              setBookFilter("all");
            }}
            aria-label="Filter by category"
            className="h-8 rounded-sm border border-border-default bg-surface-0 px-2.5 text-xs text-text-primary focus:border-accent focus:outline-none"
          >
            <option value="all">All categories</option>
            {allCategories.map((c) => (
              <option key={c.slug} value={c.slug}>
                {c.name}
              </option>
            ))}
            <option value="__standalone__">Standalone notes</option>
          </select>

          <select
            value={bookFilter}
            onChange={(e) => setBookFilter(e.target.value)}
            aria-label="Filter by book"
            className="h-8 rounded-sm border border-border-default bg-surface-0 px-2.5 text-xs text-text-primary focus:border-accent focus:outline-none"
          >
            <option value="all">All books</option>
            {initialGraph.books.map((b) => (
              <option key={b.slug} value={b.slug}>
                {b.title}
              </option>
            ))}
          </select>

          <select
            value={tagFilter}
            onChange={(e) => setTagFilter(e.target.value)}
            aria-label="Filter by tag"
            className="h-8 rounded-sm border border-border-default bg-surface-0 px-2.5 text-xs text-text-primary focus:border-accent focus:outline-none"
          >
            <option value="all">All tags</option>
            {initialGraph.tags.map((t) => (
              <option key={t} value={t}>
                #{t}
              </option>
            ))}
          </select>

          <div className="flex items-center rounded-sm border border-border-default bg-surface-0 p-0.5 text-xs">
            {(
              [
                ["all", "All"],
                ["missing", "Missing"],
                ["orphans", "Orphans"],
              ] as [QuickFilter, string][]
            ).map(([val, label]) => (
              <button
                key={val}
                type="button"
                onClick={() => setQuickFilter(val)}
                className={`rounded-[3px] px-2 py-1 text-xs transition-colors ${
                  quickFilter === val
                    ? "bg-surface-2 font-medium text-text-primary"
                    : "text-text-tertiary hover:text-text-primary"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <label className="inline-flex items-center gap-1.5 text-xs text-text-secondary">
            <input
              type="checkbox"
              checked={showWikilinks}
              onChange={(e) => setShowWikilinks(e.target.checked)}
              className="accent-accent"
            />
            <span>Wikilinks</span>
          </label>

          <div className="ml-auto flex items-center gap-1">
            {viewMode === "3d" && (
              <Button
                type="button"
                size="icon"
                variant={autoOrbit ? "secondary" : "ghost"}
                onClick={() => setAutoOrbit((v) => !v)}
                title={autoOrbit ? "Pause 3D orbit" : "Resume 3D orbit"}
                aria-label={autoOrbit ? "Pause 3D orbit" : "Resume 3D orbit"}
                className="h-7 w-7"
              >
                {autoOrbit ? (
                  <Pause className="h-3.5 w-3.5" />
                ) : (
                  <Play className="h-3.5 w-3.5" />
                )}
              </Button>
            )}
            <Button
              type="button"
              size="icon"
              variant="secondary"
              onClick={() =>
                setZoom((z) => Math.max(0.45, Number((z - 0.15).toFixed(2))))
              }
              aria-label="Zoom out"
              className="h-7 w-7"
            >
              <ZoomOut className="h-3.5 w-3.5" />
            </Button>
            <span className="w-10 text-center font-mono text-[11px] text-text-tertiary">
              {Math.round(zoom * 100)}%
            </span>
            <Button
              type="button"
              size="icon"
              variant="secondary"
              onClick={() =>
                setZoom((z) => Math.min(2, Number((z + 0.15).toFixed(2))))
              }
              aria-label="Zoom in"
              className="h-7 w-7"
            >
              <ZoomIn className="h-3.5 w-3.5" />
            </Button>
            <Button
              type="button"
              size="icon"
              variant="ghost"
              onClick={resetView}
              title="Reset camera & selection"
              aria-label="Reset view"
              className="h-7 w-7"
            >
              <Maximize2 className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
      </Card>

      {/* Main Canvas + Tree Inspector */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_290px]">
        <Card variant="flat" className="relative overflow-hidden bg-surface-1">
          {visibleNodes.length === 0 ? (
            <div className="flex h-[380px] flex-col items-center justify-center gap-2 p-8 text-center sm:h-[480px] lg:h-[580px]">
              <p className="text-sm font-medium text-text-primary">
                No notes match the current filter.
              </p>
              <p className="text-xs text-text-secondary">
                Clear filters or create a Book and Chapter to grow your Desk Tree.
              </p>
            </div>
          ) : viewMode === "3d" ? (
            <GraphCanvas3D
              tree={tree}
              selectedKey={selectedKey}
              highlight={highlight}
              showWikilinks={showWikilinks}
              autoOrbit={autoOrbit}
              zoom={zoom}
              resetSignal={resetSignal}
              onSelectNode={setSelectedKey}
              onZoomChange={setZoom}
            />
          ) : (
            <svg
              className="h-[380px] w-full cursor-grab select-none active:cursor-grabbing sm:h-[480px] lg:h-[580px]"
              onPointerDown={handlePointerDown2D}
              onPointerMove={handlePointerMove2D}
              onPointerUp={handlePointerUp2D}
              onPointerLeave={handlePointerUp2D}
              onClick={(e) => {
                if (!(e.target as Element).closest("[data-graph-node]")) {
                  setSelectedKey(null);
                }
              }}
              role="img"
              aria-label={`2D Desk Hierarchy Tree for @${initialGraph.username}`}
            >
              <defs>
                <marker
                  id="cairn-wl-prereq"
                  viewBox="0 0 10 10"
                  refX="8"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="var(--accent)" />
                </marker>
              </defs>

              <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
                {/* 4 Horizontal Hierarchy Guides */}
                {(
                  [
                    [0, "DESK · ROOT"],
                    [1, "CATEGORY"],
                    [2, "BOOK"],
                    [3, "NOTE"],
                  ] as [0 | 1 | 2 | 3, string][]
                ).map(([tier, label]) => {
                  const y = TIER_Y_2D[tier] + 24;
                  return (
                    <g key={tier}>
                      <line
                        x1={LEFT_RAIL_W}
                        y1={y}
                        x2={layout2D.width}
                        y2={y}
                        stroke={
                          tier === 0 ? "var(--accent)" : "var(--border-subtle)"
                        }
                        strokeWidth={1}
                        strokeDasharray={tier === 0 ? "none" : "4 4"}
                        opacity={tier === 0 ? 0.25 : 0.75}
                      />
                      <text
                        x={14}
                        y={y + 3}
                        fill={
                          tier === 0 ? "var(--accent)" : "var(--text-tertiary)"
                        }
                        fontSize={10}
                        fontWeight={600}
                        fontFamily="var(--font-mono)"
                      >
                        {label}
                      </text>
                    </g>
                  );
                })}

                {/* Structural Top -> Down Hierarchy Branches */}
                {tree.treeEdges.map((edge) => {
                  const p = layout2D.posMap.get(edge.parentKey);
                  const c = layout2D.posMap.get(edge.childKey);
                  if (!p || !c) return null;

                  const x1 = p.x + p.w / 2;
                  const y1 = p.y + p.h;
                  const x2 = c.x + c.w / 2;
                  const y2 = c.y;
                  const midY = (y1 + y2) / 2;
                  const d = `M ${x1} ${y1} C ${x1} ${midY}, ${x2} ${midY}, ${x2} ${y2}`;

                  const isActive =
                    !highlight ||
                    (highlight.activeKeys.has(edge.parentKey) &&
                      highlight.activeKeys.has(edge.childKey));
                  const isBreadcrumb =
                    highlight &&
                    highlight.breadcrumb.some((b) => b.key === edge.parentKey) &&
                    highlight.breadcrumb.some((b) => b.key === edge.childKey);

                  return (
                    <path
                      key={`tree-${edge.parentKey}-${edge.childKey}`}
                      d={d}
                      fill="none"
                      stroke={edge.color}
                      strokeWidth={isBreadcrumb ? 2.4 : 1.5}
                      opacity={isActive ? (isBreadcrumb ? 1 : 0.7) : 0.12}
                    />
                  );
                })}

                {/* Optional Wikilink Cross-Arcs below Tier 3 Notes */}
                {(showWikilinks ||
                  selectedNode?.kind === "note" ||
                  selectedNode?.kind === "missing") &&
                  tree.wikilinks.map((wl) => {
                    const isPrereq = wl.link_type === "prereq";
                    const fromP = layout2D.posMap.get(
                      isPrereq ? wl.target : wl.source,
                    );
                    const toP = layout2D.posMap.get(
                      isPrereq ? wl.source : wl.target,
                    );
                    if (!fromP || !toP) return null;

                    const isSelectedRel =
                      highlight &&
                      (selectedNode?.kind === "note" ||
                        selectedNode?.kind === "missing") &&
                      highlight.activeKeys.has(wl.source) &&
                      highlight.activeKeys.has(wl.target);

                    if (
                      (selectedNode?.kind === "note" ||
                        selectedNode?.kind === "missing") &&
                      !isSelectedRel
                    ) {
                      return null;
                    }

                    const x1 = fromP.x + fromP.w / 2;
                    const y1 = fromP.y + fromP.h;
                    const x2 = toP.x + toP.w / 2;
                    const y2 = toP.y + toP.h;
                    const dist = Math.abs(x2 - x1);
                    const sag = Math.min(115, 28 + dist * 0.14);
                    const d = `M ${x1} ${y1} Q ${(x1 + x2) / 2} ${
                      Math.max(y1, y2) + sag
                    }, ${x2} ${y2}`;

                    return (
                      <path
                        key={`wl-${wl.source}-${wl.target}-${wl.link_type}`}
                        d={d}
                        fill="none"
                        stroke={
                          isSelectedRel ? "var(--accent)" : "var(--text-tertiary)"
                        }
                        strokeWidth={isSelectedRel ? 1.9 : 1}
                        strokeDasharray={isPrereq ? "5 3" : "2 3"}
                        opacity={isSelectedRel ? 0.92 : 0.28}
                        markerEnd={
                          isPrereq && isSelectedRel
                            ? "url(#cairn-wl-prereq)"
                            : undefined
                        }
                      />
                    );
                  })}

                {/* 2D Hierarchy Cards */}
                {layout2D.list.map((entry) => {
                  const { node, x, y, w, h } = entry;
                  const isSel = selectedKey === node.key;
                  const isActive = !highlight || highlight.activeKeys.has(node.key);
                  const isCollapsed = collapsedKeys.has(node.key);
                  const canCollapse =
                    node.kind === "category" || node.kind === "book";

                  return (
                    <g
                      key={node.key}
                      data-graph-node="true"
                      transform={`translate(${x}, ${y})`}
                      onClick={() =>
                        setSelectedKey((prev) =>
                          prev === node.key ? null : node.key,
                        )
                      }
                      style={{ cursor: "pointer", opacity: isActive ? 1 : 0.18 }}
                    >
                      <rect
                        width={w}
                        height={h}
                        rx={node.kind === "desk" ? 6 : 3}
                        fill={
                          node.kind === "desk"
                            ? "var(--accent)"
                            : "var(--surface-0)"
                        }
                        stroke={
                          isSel
                            ? node.color
                            : node.kind === "desk"
                            ? "var(--accent)"
                            : node.kind === "missing"
                            ? "var(--warn)"
                            : "var(--border-default)"
                        }
                        strokeWidth={isSel ? 2.2 : 1.1}
                        strokeDasharray={
                          node.kind === "missing" ? "4 3" : undefined
                        }
                      />
                      {/* Top color stripe matching Category family */}
                      {node.kind !== "desk" && (
                        <rect
                          x={0}
                          y={0}
                          width={w}
                          height={3}
                          rx={1}
                          fill={node.color}
                        />
                      )}
                      <text
                        x={11}
                        y={node.kind === "desk" ? 20 : 22}
                        fill={
                          node.kind === "desk"
                            ? "#ffffff"
                            : "var(--text-primary)"
                        }
                        fontSize={12}
                        fontWeight={node.kind === "note" ? 500 : 600}
                        fontFamily="var(--font-sans)"
                      >
                        {truncateLabel(node.title, canCollapse ? 18 : 21)}
                      </text>
                      <text
                        x={11}
                        y={node.kind === "desk" ? 36 : 39}
                        fill={
                          node.kind === "desk"
                            ? "rgba(255,255,255,0.85)"
                            : node.kind === "missing"
                            ? "var(--warn)"
                            : "var(--text-tertiary)"
                        }
                        fontSize={10}
                        fontFamily="var(--font-mono)"
                      >
                        {truncateLabel(node.subtitle, 24)}
                      </text>

                      {/* Expand / Collapse +/- pill on Category & Book nodes */}
                      {canCollapse && (
                        <g
                          transform={`translate(${w - 22}, 10)`}
                          onClick={(ev) => {
                            ev.stopPropagation();
                            toggleCollapse(node.key);
                          }}
                        >
                          <rect
                            width={14}
                            height={14}
                            rx={2}
                            fill="var(--surface-2)"
                          />
                          <text
                            x={7}
                            y={10.5}
                            textAnchor="middle"
                            fill="var(--text-primary)"
                            fontSize={10}
                            fontWeight={700}
                            fontFamily="var(--font-mono)"
                          >
                            {isCollapsed ? "+" : "−"}
                          </text>
                        </g>
                      )}
                    </g>
                  );
                })}
              </g>
            </svg>
          )}

          {/* Legend */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle bg-surface-0 px-3 py-2 text-[11px] text-text-tertiary">
            <div className="flex flex-wrap items-center gap-3">
              <span>
                Hierarchy: <strong>@Desk</strong> → <strong>Category</strong> →{" "}
                <strong>Book</strong> → <strong>Note</strong>
              </span>
              <span>Click any Category, Book, or Note to trace its branch</span>
            </div>
            {collapsedKeys.size > 0 && (
              <button
                type="button"
                onClick={() => setCollapsedKeys(new Set())}
                className="font-medium text-accent hover:underline"
              >
                Expand all ({collapsedKeys.size} collapsed)
              </button>
            )}
          </div>
        </Card>

        {/* Tree Inspector */}
        <aside className="space-y-4">
          <Card variant="ghost" className="p-4">
            {!selectedNode ? (
              <div className="space-y-3">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-text-tertiary">
                  Desk Tree Inspector
                </h2>
                <p className="text-xs leading-relaxed text-text-secondary">
                  Every note follows your exact Desk structure:{" "}
                  <strong className="text-text-primary">
                    @{initialGraph.username} → Category → Book → Chapter
                  </strong>
                  . Click any node in 3D or 2D to zoom into its branch and see
                  connected prerequisites.
                </p>
                <div className="space-y-1 border-t border-border-subtle pt-3">
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-text-tertiary">
                    Jump to Category
                  </div>
                  <ul className="space-y-1">
                    {tree.categories.map((c) => (
                      <li key={c.slug}>
                        <button
                          type="button"
                          onClick={() => setSelectedKey(`cat:${c.slug}`)}
                          className="flex w-full items-center justify-between gap-2 rounded-sm bg-surface-0 px-2 py-1.5 text-left text-xs text-text-primary hover:bg-surface-2"
                        >
                          <span className="flex items-center gap-2 truncate">
                            <span
                              className="h-2 w-2 shrink-0 rounded-full"
                              style={{ backgroundColor: c.color }}
                            />
                            <span className="truncate">{c.name}</span>
                          </span>
                          <span className="font-mono text-[10px] text-text-tertiary">
                            {c.count}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            ) : (
              <div className="space-y-4">
                {/* Structural Breadcrumb straight from @username Root */}
                {highlight && highlight.breadcrumb.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1 text-[11px] text-text-tertiary">
                    {highlight.breadcrumb.map((b, idx) => (
                      <span
                        key={b.key}
                        className="inline-flex items-center gap-1"
                      >
                        {idx > 0 && <ChevronRight className="h-3 w-3" />}
                        <button
                          type="button"
                          onClick={() => setSelectedKey(b.key)}
                          className={`hover:text-accent hover:underline ${
                            b.key === selectedNode.key
                              ? "font-semibold text-text-primary"
                              : ""
                          }`}
                        >
                          {b.title}
                        </button>
                      </span>
                    ))}
                  </div>
                )}

                <div className="space-y-1.5">
                  <div className="flex items-start justify-between gap-2">
                    <h2 className="flex items-center gap-2 text-sm font-semibold text-text-primary">
                      <span
                        className="h-2.5 w-2.5 shrink-0 rounded-full"
                        style={{ backgroundColor: selectedNode.color }}
                      />
                      <span>{selectedNode.title}</span>
                    </h2>
                    <Badge variant="outline" size="sm">
                      {selectedNode.kind}
                    </Badge>
                  </div>
                  <p className="text-xs text-text-secondary">
                    {selectedNode.subtitle}
                  </p>
                </div>

                {/* Action button depending on kind */}
                {selectedNode.kind === "note" &&
                  selectedNode.noteData?.slug &&
                  selectedNode.authorUsername && (
                    <Button
                      asChild
                      size="sm"
                      variant="primary"
                      className="w-full"
                    >
                      <Link
                        href={`/u/${selectedNode.authorUsername}/${selectedNode.noteData.slug}`}
                        className="hover:no-underline"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                        Open note
                      </Link>
                    </Button>
                  )}

                {selectedNode.kind === "book" &&
                  selectedNode.bookSlug &&
                  selectedNode.authorUsername && (
                    <Button
                      asChild
                      size="sm"
                      variant="primary"
                      className="w-full"
                    >
                      <Link
                        href={`/u/${selectedNode.authorUsername}/books/${selectedNode.bookSlug}`}
                        className="hover:no-underline"
                      >
                        <BookOpen className="h-3.5 w-3.5" />
                        Open book
                      </Link>
                    </Button>
                  )}

                {selectedNode.kind === "missing" && initialGraph.is_self && (
                  <Button asChild size="sm" variant="primary" className="w-full">
                    <Link
                      href={`/new?title=${encodeURIComponent(
                        selectedNode.title,
                      )}`}
                      className="hover:no-underline"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      Create missing note
                    </Link>
                  </Button>
                )}

                {selectedNode.noteData?.has_missing_links && (
                  <p className="flex items-center gap-1.5 rounded-sm border border-status-warning/30 bg-surface-0 px-2.5 py-1.5 text-xs text-status-warning">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    Contains unresolved wikilinks
                  </p>
                )}

                {/* Direct Children inside Hierarchy (for Desk / Category / Book) */}
                {selectedNode.childrenKeys.length > 0 && (
                  <div className="space-y-1.5 border-t border-border-subtle pt-3">
                    <h3 className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-text-tertiary">
                      <Folder className="h-3 w-3" />
                      Contains ({selectedNode.childrenKeys.length})
                    </h3>
                    <ul className="max-h-48 space-y-1 overflow-y-auto">
                      {selectedNode.childrenKeys.map((ck) => {
                        const child = tree.nodeMap.get(ck);
                        if (!child) return null;
                        return (
                          <li key={ck}>
                            <button
                              type="button"
                              onClick={() => setSelectedKey(ck)}
                              className="flex w-full items-center justify-between gap-2 rounded-sm bg-surface-0 px-2 py-1 text-left text-xs text-text-primary hover:bg-surface-2"
                            >
                              <span className="truncate">{child.title}</span>
                              <span className="shrink-0 font-mono text-[10px] text-text-tertiary">
                                {child.kind === "note"
                                  ? child.subtitle.split(" · ")[0]
                                  : child.count}
                              </span>
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                )}

                {/* Wikilink Prerequisites & Dependents (when a Note is selected) */}
                {selectedNode.kind === "note" && (
                  <>
                    <div className="space-y-1.5 border-t border-border-subtle pt-3">
                      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-text-tertiary">
                        Prerequisites — Read first (
                        {highlight?.upstreamNotes.size || 0})
                      </h3>
                      {!highlight || highlight.upstreamNotes.size === 0 ? (
                        <p className="text-xs text-text-tertiary">
                          No prerequisite wikilinks.
                        </p>
                      ) : (
                        <ul className="space-y-1">
                          {Array.from(highlight.upstreamNotes).map((k) => {
                            const n = tree.nodeMap.get(k);
                            if (!n) return null;
                            return (
                              <li key={k}>
                                <button
                                  type="button"
                                  onClick={() => setSelectedKey(k)}
                                  className="w-full truncate rounded-sm bg-surface-0 px-2 py-1 text-left text-xs text-accent hover:bg-surface-2"
                                >
                                  {n.title}
                                </button>
                              </li>
                            );
                          })}
                        </ul>
                      )}
                    </div>

                    <div className="space-y-1.5 border-t border-border-subtle pt-3">
                      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-text-tertiary">
                        Unlocks ({highlight?.downstreamNotes.size || 0})
                      </h3>
                      {!highlight || highlight.downstreamNotes.size === 0 ? (
                        <p className="text-xs text-text-tertiary">
                          No notes list this as a prerequisite yet.
                        </p>
                      ) : (
                        <ul className="space-y-1">
                          {Array.from(highlight.downstreamNotes).map((k) => {
                            const n = tree.nodeMap.get(k);
                            if (!n) return null;
                            return (
                              <li key={k}>
                                <button
                                  type="button"
                                  onClick={() => setSelectedKey(k)}
                                  className="w-full truncate rounded-sm bg-surface-0 px-2 py-1 text-left text-xs text-text-primary hover:bg-surface-2"
                                >
                                  {n.title}
                                </button>
                              </li>
                            );
                          })}
                        </ul>
                      )}
                    </div>
                  </>
                )}
              </div>
            )}
          </Card>
        </aside>
      </div>
    </div>
  );
}

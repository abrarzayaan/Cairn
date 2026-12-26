"use client";

import Link from "next/link";
import { useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  BookOpen,
  ExternalLink,
  GitBranch,
  Maximize2,
  Plus,
  Search,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { GraphEdge, GraphNode, UserGraphData } from "@/lib/api";

type QuickFilter = "all" | "missing" | "orphans";

interface PositionedNode extends GraphNode {
  x: number;
  y: number;
}

const NODE_W = 196;
const NODE_H = 54;
const COL_GAP = 84;
const ROW_GAP = 22;
const PAD_X = 40;
const PAD_Y = 36;

function truncateLabel(text: string, maxLen = 24): string {
  return text.length > maxLen ? `${text.slice(0, maxLen - 1)}…` : text;
}

export default function KnowledgeGraphView({
  initialGraph,
}: {
  initialGraph: UserGraphData;
}) {
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [bookFilter, setBookFilter] = useState<string>("all");
  const [tagFilter, setTagFilter] = useState<string>("all");
  const [quickFilter, setQuickFilter] = useState<QuickFilter>("all");
  const [query, setQuery] = useState("");
  const [showPrereq, setShowPrereq] = useState(true);
  const [showDeep, setShowDeep] = useState(true);
  const [showRelated, setShowRelated] = useState(true);

  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const dragRef = useRef<{
    active: boolean;
    startX: number;
    startY: number;
    origX: number;
    origY: number;
  }>({ active: false, startX: 0, startY: 0, origX: 0, origY: 0 });

  const { visibleNodes, visibleEdges } = useMemo(() => {
    const q = query.trim().toLowerCase();
    const matchedKeys = new Set<string>();

    for (const node of initialGraph.nodes) {
      if (bookFilter !== "all" && node.status === "ok" && node.book_slug !== bookFilter) {
        continue;
      }
      if (tagFilter !== "all" && node.status === "ok" && !node.tags.includes(tagFilter)) {
        continue;
      }
      if (quickFilter === "missing" && !(node.status === "missing" || node.has_missing_links)) {
        continue;
      }
      if (quickFilter === "orphans" && !(node.status === "ok" && node.is_orphan)) {
        continue;
      }
      if (q && !node.title.toLowerCase().includes(q)) {
        continue;
      }
      matchedKeys.add(node.key);
    }

    // Keep missing/private endpoints connected to matching notes when book/tag/query filtered
    const allowedTypes = new Set<string>();
    if (showPrereq) allowedTypes.add("prereq");
    if (showDeep) allowedTypes.add("deep");
    if (showRelated) allowedTypes.add("related");

    const keptEdges = initialGraph.edges.filter(
      (e) =>
        allowedTypes.has(e.link_type) &&
        matchedKeys.has(e.source) &&
        matchedKeys.has(e.target),
    );

    const keptNodes = initialGraph.nodes.filter((n) => matchedKeys.has(n.key));
    return { visibleNodes: keptNodes, visibleEdges: keptEdges };
  }, [
    initialGraph,
    bookFilter,
    tagFilter,
    quickFilter,
    query,
    showPrereq,
    showDeep,
    showRelated,
  ]);

  // Deterministic layered DAG layout (prerequisites on left -> dependents on right)
  const layout = useMemo(() => {
    const byLayer = new Map<number, GraphNode[]>();
    for (const node of visibleNodes) {
      const list = byLayer.get(node.layer) || [];
      list.push(node);
      byLayer.set(node.layer, list);
    }

    const sortedLayers = Array.from(byLayer.keys()).sort((a, b) => a - b);
    const positioned: PositionedNode[] = [];
    const posMap = new Map<string, PositionedNode>();
    let maxRows = 1;

    sortedLayers.forEach((layerNum, colIdx) => {
      const colNodes = byLayer.get(layerNum) || [];
      if (colNodes.length > maxRows) maxRows = colNodes.length;
      colNodes.forEach((node, rowIdx) => {
        const p: PositionedNode = {
          ...node,
          x: PAD_X + colIdx * (NODE_W + COL_GAP),
          y: PAD_Y + rowIdx * (NODE_H + ROW_GAP),
        };
        positioned.push(p);
        posMap.set(p.key, p);
      });
    });

    const width = Math.max(760, PAD_X * 2 + Math.max(1, sortedLayers.length) * (NODE_W + COL_GAP));
    const height = Math.max(460, PAD_Y * 2 + maxRows * (NODE_H + ROW_GAP));
    return { nodes: positioned, posMap, width, height };
  }, [visibleNodes]);

  // Upstream (prerequisites to read first) and downstream (dependents unlocked)
  const highlight = useMemo(() => {
    if (!selectedKey || !layout.posMap.has(selectedKey)) {
      return null;
    }

    // In NoteLink: source -> target (prereq) means source requires target.
    // Upstream of X = prerequisites of X (follow source -> target for prereq)
    // Downstream of X = notes requiring X (follow target -> source for prereq)
    const prereqOut = new Map<string, string[]>();
    const prereqIn = new Map<string, string[]>();
    for (const e of visibleEdges) {
      if (e.link_type !== "prereq") continue;
      prereqOut.set(e.source, [...(prereqOut.get(e.source) || []), e.target]);
      prereqIn.set(e.target, [...(prereqIn.get(e.target) || []), e.source]);
    }

    const bfs = (start: string, adj: Map<string, string[]>): Set<string> => {
      const visited = new Set<string>();
      const queue = [start];
      while (queue.length > 0) {
        const curr = queue.shift()!;
        for (const nxt of adj.get(curr) || []) {
          if (!visited.has(nxt) && nxt !== start) {
            visited.add(nxt);
            queue.push(nxt);
          }
        }
      }
      return visited;
    };

    const upstream = bfs(selectedKey, prereqOut);
    const downstream = bfs(selectedKey, prereqIn);
    const relatedDirect = new Set<string>();
    for (const e of visibleEdges) {
      if (e.link_type === "prereq") continue;
      if (e.source === selectedKey) relatedDirect.add(e.target);
      if (e.target === selectedKey) relatedDirect.add(e.source);
    }

    const active = new Set<string>([
      selectedKey,
      ...upstream,
      ...downstream,
      ...relatedDirect,
    ]);
    return { upstream, downstream, relatedDirect, active };
  }, [selectedKey, visibleEdges, layout.posMap]);

  const selectedNode = selectedKey ? layout.posMap.get(selectedKey) || null : null;

  const handlePointerDown = (e: React.PointerEvent<SVGSVGElement>) => {
    if ((e.target as Element).closest("[data-graph-node]")) return;
    dragRef.current = {
      active: true,
      startX: e.clientX,
      startY: e.clientY,
      origX: pan.x,
      origY: pan.y,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (!dragRef.current.active) return;
    setPan({
      x: dragRef.current.origX + (e.clientX - dragRef.current.startX),
      y: dragRef.current.origY + (e.clientY - dragRef.current.startY),
    });
  };

  const handlePointerUp = () => {
    dragRef.current.active = false;
  };

  const resetView = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  };

  const renderEdgePath = (edge: GraphEdge) => {
    // Visual flow: for prereq (source requires target), draw arrow target -> source (left to right)
    const isPrereq = edge.link_type === "prereq";
    const fromNode = layout.posMap.get(isPrereq ? edge.target : edge.source);
    const toNode = layout.posMap.get(isPrereq ? edge.source : edge.target);
    if (!fromNode || !toNode) return null;

    const x1 = fromNode.x + NODE_W;
    const y1 = fromNode.y + NODE_H / 2;
    const x2 = toNode.x;
    const y2 = toNode.y + NODE_H / 2;
    const dx = Math.max(40, Math.abs(x2 - x1) * 0.45);
    const d =
      x2 >= x1
        ? `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`
        : `M ${fromNode.x + NODE_W / 2} ${fromNode.y} C ${fromNode.x + NODE_W / 2} ${fromNode.y - 44}, ${toNode.x + NODE_W / 2} ${toNode.y - 44}, ${toNode.x + NODE_W / 2} ${toNode.y}`;

    const isHighlighted =
      !highlight ||
      (highlight.active.has(edge.source) && highlight.active.has(edge.target));

    const strokeColor =
      edge.link_type === "prereq"
        ? "var(--accent)"
        : edge.link_type === "deep"
        ? "var(--text-secondary)"
        : "var(--border-strong)";

    return (
      <path
        key={`${edge.source}-${edge.target}-${edge.link_type}`}
        d={d}
        fill="none"
        stroke={strokeColor}
        strokeWidth={isPrereq ? (highlight && isHighlighted ? 2 : 1.5) : 1.1}
        strokeDasharray={
          edge.link_type === "deep"
            ? "5 4"
            : edge.link_type === "related"
            ? "2 3"
            : undefined
        }
        opacity={isHighlighted ? 0.88 : 0.14}
        markerEnd={isPrereq ? "url(#cairn-arrow-prereq)" : "url(#cairn-arrow-muted)"}
      />
    );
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
              <ArrowLeft className="h-3.5 w-3.5" />
              @{initialGraph.username}
            </Link>
            <span>/</span>
            <span>Knowledge Graph</span>
          </div>
          <h1 className="flex items-center gap-2 text-xl font-semibold tracking-tight text-text-primary">
            <GitBranch className="h-5 w-5 text-accent" />
            Prerequisite Graph
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs text-text-secondary">
          <Badge variant="outline" size="sm">
            {initialGraph.stats.total_notes} notes
          </Badge>
          <Badge variant="outline" size="sm">
            {initialGraph.stats.total_edges} links
          </Badge>
          {initialGraph.stats.missing_links > 0 && (
            <Badge variant="warning" size="sm">
              {initialGraph.stats.missing_links} missing
            </Badge>
          )}
          <Badge variant="outline" size="sm">
            {initialGraph.stats.orphan_notes} orphans
          </Badge>
        </div>
      </div>

      {/* Controls Bar */}
      <Card variant="flat" className="p-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative min-w-[180px] flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-text-tertiary" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter nodes by title..."
              aria-label="Filter graph nodes"
              className="h-8 w-full rounded-sm border border-border-default bg-surface-0 pl-8 pr-2.5 text-xs text-text-primary focus:border-accent focus:outline-none"
            />
          </div>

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
                ["missing", "Missing links"],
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

          <div className="flex items-center gap-2 text-xs text-text-secondary">
            <label className="inline-flex items-center gap-1">
              <input
                type="checkbox"
                checked={showPrereq}
                onChange={(e) => setShowPrereq(e.target.checked)}
                className="accent-accent"
              />
              <span>prereq</span>
            </label>
            <label className="inline-flex items-center gap-1">
              <input
                type="checkbox"
                checked={showDeep}
                onChange={(e) => setShowDeep(e.target.checked)}
                className="accent-accent"
              />
              <span>deep</span>
            </label>
            <label className="inline-flex items-center gap-1">
              <input
                type="checkbox"
                checked={showRelated}
                onChange={(e) => setShowRelated(e.target.checked)}
                className="accent-accent"
              />
              <span>related</span>
            </label>
          </div>

          <div className="ml-auto flex items-center gap-1">
            <Button
              type="button"
              size="icon"
              variant="secondary"
              onClick={() => setZoom((z) => Math.max(0.45, Number((z - 0.15).toFixed(2))))}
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
              onClick={() => setZoom((z) => Math.min(2, Number((z + 0.15).toFixed(2))))}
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
              aria-label="Reset view"
              className="h-7 w-7"
            >
              <Maximize2 className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
      </Card>

      {/* Main Graph Canvas + Side Inspector */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_280px]">
        <Card variant="flat" className="relative overflow-hidden bg-surface-1">
          {layout.nodes.length === 0 ? (
            <div className="flex h-[460px] flex-col items-center justify-center gap-2 p-8 text-center">
              <p className="text-sm font-medium text-text-primary">
                No notes match the current filter.
              </p>
              <p className="text-xs text-text-secondary">
                Link notes with <code className="font-mono">[[prereq:Title]]</code> to build a reading graph.
              </p>
            </div>
          ) : (
            <svg
              className="h-[540px] w-full cursor-grab select-none active:cursor-grabbing"
              onPointerDown={handlePointerDown}
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
              onPointerLeave={handlePointerUp}
              onClick={(e) => {
                if (!(e.target as Element).closest("[data-graph-node]")) {
                  setSelectedKey(null);
                }
              }}
              role="img"
              aria-label={`Knowledge graph for @${initialGraph.username}`}
            >
              <defs>
                <marker
                  id="cairn-arrow-prereq"
                  viewBox="0 0 10 10"
                  refX="8"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="var(--accent)" />
                </marker>
                <marker
                  id="cairn-arrow-muted"
                  viewBox="0 0 10 10"
                  refX="8"
                  refY="5"
                  markerWidth="5"
                  markerHeight="5"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 2 L 8 5 L 0 8 z" fill="var(--border-strong)" />
                </marker>
              </defs>

              <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
                {visibleEdges.map(renderEdgePath)}

                {layout.nodes.map((node) => {
                  const isSelected = selectedKey === node.key;
                  const isUpstream = highlight?.upstream.has(node.key) ?? false;
                  const isDownstream = highlight?.downstream.has(node.key) ?? false;
                  const isDimmed = Boolean(highlight && !highlight.active.has(node.key));

                  let borderStroke = "var(--border-default)";
                  let fillBg = "var(--surface-0)";
                  if (isSelected) {
                    borderStroke = "var(--accent)";
                    fillBg = "var(--surface-0)";
                  } else if (isUpstream) {
                    borderStroke = "var(--accent)";
                  } else if (isDownstream) {
                    borderStroke = "var(--text-primary)";
                  } else if (node.status === "missing") {
                    borderStroke = "var(--warn)";
                  }

                  const subLabel =
                    node.status === "missing"
                      ? "Missing link"
                      : node.status === "private"
                      ? "Private note"
                      : node.book_title
                      ? truncateLabel(node.book_title, 26)
                      : `Layer ${node.layer + 1}`;

                  return (
                    <g
                      key={node.key}
                      data-graph-node="true"
                      transform={`translate(${node.x}, ${node.y})`}
                      onClick={() =>
                        setSelectedKey((prev) => (prev === node.key ? null : node.key))
                      }
                      style={{ cursor: "pointer", opacity: isDimmed ? 0.22 : 1 }}
                    >
                      <rect
                        width={NODE_W}
                        height={NODE_H}
                        rx={3}
                        fill={fillBg}
                        stroke={borderStroke}
                        strokeWidth={isSelected || isUpstream ? 2 : 1}
                        strokeDasharray={node.status === "missing" ? "4 3" : undefined}
                      />
                      {isSelected && (
                        <rect
                          x={0}
                          y={0}
                          width={4}
                          height={NODE_H}
                          rx={1}
                          fill="var(--accent)"
                        />
                      )}
                      <text
                        x={12}
                        y={22}
                        fill="var(--text-primary)"
                        fontSize={12}
                        fontWeight={isSelected ? 600 : 500}
                        fontFamily="var(--font-sans)"
                      >
                        {truncateLabel(node.title, 23)}
                      </text>
                      <text
                        x={12}
                        y={40}
                        fill={
                          node.status === "missing"
                            ? "var(--warn)"
                            : isUpstream
                            ? "var(--accent)"
                            : "var(--text-tertiary)"
                        }
                        fontSize={10}
                        fontFamily="var(--font-mono)"
                      >
                        {isUpstream
                          ? "Read first · " + truncateLabel(subLabel, 14)
                          : isDownstream
                          ? "Unlocks · " + truncateLabel(subLabel, 16)
                          : subLabel}
                      </text>
                    </g>
                  );
                })}
              </g>
            </svg>
          )}

          {/* Legend */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border-subtle bg-surface-0 px-3 py-2 text-[11px] text-text-tertiary">
            <div className="flex flex-wrap items-center gap-3">
              <span>Flow: Prerequisites (left) → Dependents (right)</span>
              <span>Click any node to highlight upstream &amp; downstream path</span>
            </div>
            {initialGraph.truncated && (
              <span className="text-status-warning">
                Showing top 250 notes (filter by book or tag to narrow)
              </span>
            )}
          </div>
        </Card>

        {/* Inspector Panel */}
        <aside className="space-y-4">
          <Card variant="ghost" className="p-4">
            {!selectedNode ? (
              <div className="space-y-2">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-text-tertiary">
                  Node Inspector
                </h2>
                <p className="text-xs leading-relaxed text-text-secondary">
                  Select a node on the canvas to inspect its upstream
                  prerequisites (<strong className="text-text-primary">Read first</strong>)
                  and downstream notes (<strong className="text-text-primary">Unlocks</strong>).
                </p>
              </div>
            ) : (
              <div className="space-y-4">
                <div className="space-y-1.5">
                  <div className="flex items-start justify-between gap-2">
                    <h2 className="text-sm font-semibold text-text-primary">
                      {selectedNode.title}
                    </h2>
                    <Badge
                      variant={
                        selectedNode.status === "missing"
                          ? "warning"
                          : selectedNode.visibility === "private"
                          ? "outline"
                          : "success"
                      }
                      size="sm"
                    >
                      {selectedNode.status === "missing"
                        ? "Missing"
                        : selectedNode.visibility}
                    </Badge>
                  </div>

                  {selectedNode.book_title && (
                    <p className="flex items-center gap-1.5 text-xs text-text-secondary">
                      <BookOpen className="h-3.5 w-3.5 text-accent" />
                      {selectedNode.book_title}
                    </p>
                  )}

                  {selectedNode.tags.length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-1">
                      {selectedNode.tags.map((t) => (
                        <span
                          key={t}
                          className="rounded-sm bg-surface-0 px-1.5 py-0.5 font-mono text-[10px] text-text-secondary"
                        >
                          #{t}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                {selectedNode.status === "ok" &&
                  selectedNode.slug &&
                  selectedNode.author_username && (
                    <Button asChild size="sm" variant="primary" className="w-full">
                      <Link
                        href={`/u/${selectedNode.author_username}/${selectedNode.slug}`}
                        className="hover:no-underline"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                        Open note
                      </Link>
                    </Button>
                  )}

                {selectedNode.status === "missing" && initialGraph.is_self && (
                  <Button asChild size="sm" variant="primary" className="w-full">
                    <Link
                      href={`/new?title=${encodeURIComponent(selectedNode.title)}`}
                      className="hover:no-underline"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      Create missing note
                    </Link>
                  </Button>
                )}

                {selectedNode.has_missing_links && (
                  <p className="flex items-center gap-1.5 rounded-sm border border-status-warning/30 bg-surface-0 px-2.5 py-1.5 text-xs text-status-warning">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    Contains unresolved wikilinks
                  </p>
                )}

                {/* Upstream prerequisites */}
                <div className="space-y-1.5 border-t border-border-subtle pt-3">
                  <h3 className="text-[11px] font-semibold uppercase tracking-wider text-text-tertiary">
                    Read first ({highlight?.upstream.size || 0})
                  </h3>
                  {!highlight || highlight.upstream.size === 0 ? (
                    <p className="text-xs text-text-tertiary">
                      Foundational concept (no prerequisites).
                    </p>
                  ) : (
                    <ul className="space-y-1">
                      {Array.from(highlight.upstream).map((k) => {
                        const n = layout.posMap.get(k);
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

                {/* Downstream dependents */}
                <div className="space-y-1.5 border-t border-border-subtle pt-3">
                  <h3 className="text-[11px] font-semibold uppercase tracking-wider text-text-tertiary">
                    Unlocks ({highlight?.downstream.size || 0})
                  </h3>
                  {!highlight || highlight.downstream.size === 0 ? (
                    <p className="text-xs text-text-tertiary">
                      No downstream notes depend on this yet.
                    </p>
                  ) : (
                    <ul className="space-y-1">
                      {Array.from(highlight.downstream).map((k) => {
                        const n = layout.posMap.get(k);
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
              </div>
            )}
          </Card>
        </aside>
      </div>
    </div>
  );
}

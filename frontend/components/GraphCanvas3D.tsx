"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  DeskTreeHighlight,
  DeskTreeModel,
  HierarchyNode,
} from "@/lib/graphTree";

interface GraphCanvas3DProps {
  tree: DeskTreeModel;
  selectedKey: string | null;
  highlight: DeskTreeHighlight | null;
  showWikilinks: boolean;
  autoOrbit: boolean;
  zoom: number;
  resetSignal: number;
  onSelectNode: (key: string | null) => void;
  onZoomChange: (nextZoom: number) => void;
}

interface Node3D {
  node: HierarchyNode;
  x: number;
  y: number;
  z: number;
  angle: number;
  baseRadius: number;
}

interface Projected3D {
  item: Node3D;
  sx: number;
  sy: number;
  depth: number;
  scale: number;
  r: number;
}

interface ThemePalette {
  bg: string;
  surface0: string;
  accent: string;
  textPrimary: string;
  textSecondary: string;
  textTertiary: string;
  border: string;
  warn: string;
  ok: string;
  isDark: boolean;
}

// 4 crystal-clear vertical floors: Desk -> Category -> Book -> Note
const TIER_Y: Record<0 | 1 | 2 | 3, number> = {
  0: -195,
  1: -72,
  2: 64,
  3: 196,
};

function readThemePalette(): ThemePalette {
  if (typeof window === "undefined") {
    return {
      bg: "#111317",
      surface0: "#0b0d11",
      accent: "#3b82f6",
      textPrimary: "#f3f4f6",
      textSecondary: "#9ca3af",
      textTertiary: "#6b7280",
      border: "#2a2f3a",
      warn: "#d97706",
      ok: "#16a34a",
      isDark: true,
    };
  }
  const style = getComputedStyle(document.documentElement);
  const pick = (v: string, fb: string) => style.getPropertyValue(v).trim() || fb;
  const themeAttr = document.documentElement.getAttribute("data-theme");
  const isDark =
    themeAttr === "dark" ||
    (themeAttr !== "light" &&
      window.matchMedia?.("(prefers-color-scheme: dark)").matches);

  return {
    bg: pick("--surface-1", isDark ? "#13161b" : "#f7f7f5"),
    surface0: pick("--surface-0", isDark ? "#0d1014" : "#ffffff"),
    accent: pick("--accent", isDark ? "#60a5fa" : "#2563eb"),
    textPrimary: pick("--text-primary", isDark ? "#f3f4f6" : "#111827"),
    textSecondary: pick("--text-secondary", isDark ? "#a1a1aa" : "#4b5563"),
    textTertiary: pick("--text-tertiary", isDark ? "#71717a" : "#6b7280"),
    border: pick("--border-strong", isDark ? "#333946" : "#d1d5db"),
    warn: pick("--warn", "#d97706"),
    ok: pick("--ok", "#16a34a"),
    isDark,
  };
}

function truncateLabel(text: string, maxLen = 20): string {
  return text.length > maxLen ? `${text.slice(0, maxLen - 1)}…` : text;
}

function drawRoundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number,
) {
  const rad = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rad, y);
  ctx.lineTo(x + w - rad, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
  ctx.lineTo(x + w, y + h - rad);
  ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
  ctx.lineTo(x + rad, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
  ctx.lineTo(x, y + rad);
  ctx.quadraticCurveTo(x, y, x + rad, y);
  ctx.closePath();
}

/**
 * Compute a deterministic, non-crossing 4-tier 3D Architectural Tree:
 *  - Tier 0 (Desk Root): peak center (0, -195, 0)
 *  - Tier 1 (Categories): proportional angular sectors on an upper ring (R=155)
 *  - Tier 2 (Books): centered neatly below their Category on middle ring (R=245)
 *  - Tier 3 (Notes/Chapters): tidy ordered mini-arc directly below their Book/Category (R=330)
 */
function buildDeterministic3DPositions(tree: DeskTreeModel): {
  list: Node3D[];
  map: Map<string, Node3D>;
} {
  const map = new Map<string, Node3D>();
  const root = tree.nodeMap.get(tree.rootKey);
  if (!root) return { list: [], map };

  // Compute leaf weight per node so larger categories get wider angular slices (zero crowding!)
  const leafWeight = new Map<string, number>();
  const calcWeight = (key: string): number => {
    const n = tree.nodeMap.get(key);
    if (!n || n.childrenKeys.length === 0) {
      leafWeight.set(key, 1);
      return 1;
    }
    let sum = 0;
    for (const c of n.childrenKeys) sum += calcWeight(c);
    const w = Math.max(1.2, sum);
    leafWeight.set(key, w);
    return w;
  };
  calcWeight(root.key);

  const placeNode = (
    key: string,
    x: number,
    z: number,
    angle: number,
  ) => {
    const node = tree.nodeMap.get(key);
    if (!node) return;
    const baseRadius =
      node.kind === "desk"
        ? 16
        : node.kind === "category"
        ? 11.5
        : node.kind === "book"
        ? 9.5
        : node.kind === "missing"
        ? 5.5
        : 6.2;
    map.set(key, {
      node,
      x,
      y: TIER_Y[node.tier],
      z,
      angle,
      baseRadius,
    });
  };

  // Tier 0: Desk Root at top center
  placeNode(root.key, 0, 0, 0);

  const catKeys = root.childrenKeys;
  const totalWeight = catKeys.reduce(
    (s, k) => s + (leafWeight.get(k) || 1),
    0,
  );
  const fullCircle = Math.PI * 2;
  let cursorAngle = -Math.PI / 2;

  const rCat = catKeys.length <= 1 ? 0 : Math.min(180, 115 + catKeys.length * 10);
  const rBook = catKeys.length <= 1 ? 95 : 245;
  const rNote = catKeys.length <= 1 ? 190 : 340;

  for (const catKey of catKeys) {
    const catW = leafWeight.get(catKey) || 1;
    const catSpan = (catW / Math.max(1, totalWeight)) * fullCircle;
    const catMid = cursorAngle + catSpan / 2;

    placeNode(catKey, Math.cos(catMid) * rCat, Math.sin(catMid) * rCat, catMid);

    const catNode = tree.nodeMap.get(catKey);
    if (!catNode) {
      cursorAngle += catSpan;
      continue;
    }

    const childKeys = catNode.childrenKeys;
    const padSpan = catSpan * 0.84;
    let subCursor = catMid - padSpan / 2;
    const childTotalW = childKeys.reduce(
      (s, k) => s + (leafWeight.get(k) || 1),
      0,
    );

    for (const cKey of childKeys) {
      const cNode = tree.nodeMap.get(cKey);
      if (!cNode) continue;
      const cw = leafWeight.get(cKey) || 1;
      const cSpan = (cw / Math.max(1, childTotalW)) * padSpan;
      const cMid = subCursor + cSpan / 2;

      if (cNode.kind === "book") {
        placeNode(
          cKey,
          Math.cos(cMid) * rBook,
          Math.sin(cMid) * rBook,
          cMid,
        );

        // Fan chapters in exact sequence order neatly beneath their parent Book
        const chKeys = cNode.childrenKeys;
        const chCount = chKeys.length;
        const chArc = Math.max(cSpan * 0.88, Math.min(0.45, chCount * 0.085));
        chKeys.forEach((nKey, idx) => {
          const frac = chCount <= 1 ? 0 : idx / (chCount - 1) - 0.5;
          const a = cMid + frac * chArc;
          // Stagger radius slightly on dense books so chapter labels never collide
          const radialStagger = chCount > 4 ? (idx % 2 === 0 ? -18 : 20) : 0;
          const r = rNote + radialStagger;
          placeNode(nKey, Math.cos(a) * r, Math.sin(a) * r, a);
        });
      } else {
        // Standalone note / missing link directly under its Category at Tier 3
        const radialStagger = childKeys.length > 3 ? (childKeys.indexOf(cKey) % 2 === 0 ? -16 : 18) : 0;
        const r = rNote - 28 + radialStagger;
        placeNode(cKey, Math.cos(cMid) * r, Math.sin(cMid) * r, cMid);
      }

      subCursor += cSpan;
    }

    cursorAngle += catSpan;
  }

  return { list: Array.from(map.values()), map };
}

function normalizeAngleDelta(target: number, current: number): number {
  let diff = (target - current) % (Math.PI * 2);
  if (diff > Math.PI) diff -= Math.PI * 2;
  if (diff < -Math.PI) diff += Math.PI * 2;
  return diff;
}

export default function GraphCanvas3D({
  tree,
  selectedKey,
  highlight,
  showWikilinks,
  autoOrbit,
  zoom,
  resetSignal,
  onSelectNode,
  onZoomChange,
}: GraphCanvas3DProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [hoveredNode, setHoveredNode] = useState<HierarchyNode | null>(null);

  const layout3D = useMemo(() => buildDeterministic3DPositions(tree), [tree]);

  const layoutRef = useRef(layout3D);
  const treeRef = useRef(tree);
  const selectedRef = useRef<string | null>(selectedKey);
  const highlightRef = useRef<DeskTreeHighlight | null>(highlight);
  const showWikilinksRef = useRef(showWikilinks);
  const autoOrbitRef = useRef(autoOrbit);
  const hoveredKeyRef = useRef<string | null>(null);
  const projectedRef = useRef<Projected3D[]>([]);
  const paletteRef = useRef<ThemePalette>(readThemePalette());

  // Clean slightly elevated architectural viewing angle
  const camRef = useRef({
    yaw: 0.4,
    pitch: 0.28,
    targetYaw: null as number | null,
    targetPitch: null as number | null,
    vYaw: 0,
    vPitch: 0,
    dist: 760,
    targetDist: 760,
  });

  const dragRef = useRef({
    active: false,
    startX: 0,
    startY: 0,
    lastX: 0,
    lastY: 0,
    moved: false,
  });

  useEffect(() => {
    layoutRef.current = layout3D;
    treeRef.current = tree;
  }, [layout3D, tree]);

  useEffect(() => {
    selectedRef.current = selectedKey;
    highlightRef.current = highlight;
    // Smoothly rotate camera to face the clicked Category / Book / Note branch!
    if (selectedKey) {
      const targetItem = layoutRef.current.map.get(selectedKey);
      if (targetItem && targetItem.node.kind !== "desk") {
        // Bring target node's angle to the front (+Z camera facing)
        camRef.current.targetYaw = targetItem.angle - Math.PI / 2;
        camRef.current.targetPitch =
          targetItem.node.kind === "note" ? 0.22 : 0.3;
        camRef.current.vYaw = 0;
        camRef.current.vPitch = 0;
      }
    } else {
      camRef.current.targetYaw = null;
      camRef.current.targetPitch = null;
    }
  }, [selectedKey, highlight]);

  useEffect(() => {
    showWikilinksRef.current = showWikilinks;
  }, [showWikilinks]);

  useEffect(() => {
    autoOrbitRef.current = autoOrbit;
  }, [autoOrbit]);

  useEffect(() => {
    camRef.current.targetDist = Math.max(300, Math.min(1400, 760 / zoom));
  }, [zoom]);

  useEffect(() => {
    camRef.current.yaw = 0.4;
    camRef.current.pitch = 0.28;
    camRef.current.targetYaw = null;
    camRef.current.targetPitch = null;
    camRef.current.vYaw = 0;
    camRef.current.vPitch = 0;
    camRef.current.targetDist = 760;
  }, [resetSignal]);

  useEffect(() => {
    paletteRef.current = readThemePalette();
    const obs = new MutationObserver(() => {
      paletteRef.current = readThemePalette();
    });
    obs.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme", "class"],
    });
    return () => obs.disconnect();
  }, []);

  // Main 60fps 3D Architectural Tree Renderer
  useEffect(() => {
    const canvas = canvasRef.current;
    const container = containerRef.current;
    if (!canvas || !container) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const reducedMotion =
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

    let width = container.clientWidth || 840;
    let height = container.clientHeight || 520;
    let isInViewport = true;

    const syncSize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = container.clientWidth || 840;
      height = container.clientHeight || 520;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    syncSize();
    const ro = new ResizeObserver(syncSize);
    ro.observe(container);

    const io = new IntersectionObserver(
      (entries) => {
        isInViewport = entries[0]?.isIntersecting ?? true;
      },
      { threshold: 0.01 },
    );
    io.observe(container);

    let rafId = 0;
    let lastTime = performance.now();

    const renderFrame = (now: number) => {
      // Skip all canvas math & GPU draws while tab is hidden or canvas is offscreen
      if (document.hidden || !isInViewport) {
        lastTime = now;
        rafId = requestAnimationFrame(renderFrame);
        return;
      }
      const dtMs = Math.min(40, now - lastTime);
      lastTime = now;
      const dtScale = dtMs / 16.67;

      const cam = camRef.current;
      if (!dragRef.current.active) {
        if (cam.targetYaw !== null) {
          const diff = normalizeAngleDelta(cam.targetYaw, cam.yaw);
          if (Math.abs(diff) < 0.004) {
            cam.yaw = cam.targetYaw;
            cam.targetYaw = null;
          } else {
            cam.yaw += diff * 0.1 * dtScale;
          }
        } else {
          cam.yaw += cam.vYaw * dtScale;
          cam.vYaw *= 0.92;
          if (autoOrbitRef.current && !reducedMotion && !selectedRef.current) {
            cam.yaw += 0.0018 * dtScale;
          }
        }

        if (cam.targetPitch !== null) {
          const pdiff = cam.targetPitch - cam.pitch;
          if (Math.abs(pdiff) < 0.004) {
            cam.pitch = cam.targetPitch;
            cam.targetPitch = null;
          } else {
            cam.pitch += pdiff * 0.1 * dtScale;
          }
        } else {
          cam.pitch = Math.max(
            -0.55,
            Math.min(1.05, cam.pitch + cam.vPitch * dtScale),
          );
          cam.vPitch *= 0.92;
        }
      }
      cam.dist += (cam.targetDist - cam.dist) * 0.14;

      const pal = paletteRef.current;
      ctx.clearRect(0, 0, width, height);

      const cx = width / 2;
      const cy = height / 2 + 8;
      const fov = 620;
      const cosY = Math.cos(cam.yaw);
      const sinY = Math.sin(cam.yaw);
      const cosP = Math.cos(cam.pitch);
      const sinP = Math.sin(cam.pitch);

      const project = (x: number, y: number, z: number) => {
        const x1 = x * cosY - z * sinY;
        const z1 = x * sinY + z * cosY;
        const y2 = y * cosP - z1 * sinP;
        const z2 = y * sinP + z1 * cosP;
        const depth = cam.dist + z2;
        const safeDepth = Math.max(80, depth);
        const scale = fov / safeDepth;
        return {
          sx: cx + x1 * scale,
          sy: cy + y2 * scale,
          depth,
          scale,
        };
      };

      // 1. Subtle 4-Tier Architectural Floor Rings (gives unmistakable 3D hierarchy clarity)
      const tierDefs: { tier: 0 | 1 | 2 | 3; radius: number; label: string }[] =
        [
          { tier: 1, radius: 175, label: "CATEGORIES" },
          { tier: 2, radius: 255, label: "BOOKS" },
          { tier: 3, radius: 350, label: "NOTES" },
        ];

      for (const td of tierDefs) {
        const y = TIER_Y[td.tier];
        ctx.save();
        ctx.beginPath();
        const segs = 56;
        for (let i = 0; i <= segs; i++) {
          const theta = (i / segs) * Math.PI * 2;
          const pt = project(
            Math.cos(theta) * td.radius,
            y,
            Math.sin(theta) * td.radius,
          );
          if (i === 0) ctx.moveTo(pt.sx, pt.sy);
          else ctx.lineTo(pt.sx, pt.sy);
        }
        ctx.strokeStyle = pal.border;
        ctx.globalAlpha = pal.isDark ? 0.18 : 0.26;
        ctx.lineWidth = 1;
        if (td.tier === 3) ctx.setLineDash([4, 4]);
        ctx.stroke();

        // Crisp unobtrusive tier legend on left rim
        const lp = project(-td.radius - 14, y, 0);
        ctx.setLineDash([]);
        ctx.font = `600 9.5px var(--font-mono), ui-monospace, monospace`;
        ctx.fillStyle = pal.textTertiary;
        ctx.globalAlpha = 0.72;
        ctx.fillText(
          td.label,
          Math.max(12, Math.min(width - 80, lp.sx - 56)),
          lp.sy + 3,
        );
        ctx.restore();
      }

      // 2. Project all hierarchy nodes
      const curLayout = layoutRef.current;
      const curTree = treeRef.current;
      const projMap = new Map<string, Projected3D>();
      const projList: Projected3D[] = [];
      const breath = reducedMotion ? 0 : now * 0.0008;

      for (let i = 0; i < curLayout.list.length; i++) {
        const item = curLayout.list[i];
        const sway =
          item.node.kind === "note" && !reducedMotion
            ? Math.sin(breath + i * 0.5) * 2
            : 0;
        const p = project(item.x, item.y + sway, item.z);
        const r = Math.max(4, item.baseRadius * p.scale);
        const entry: Projected3D = {
          item,
          sx: p.sx,
          sy: p.sy,
          depth: p.depth,
          scale: p.scale,
          r,
        };
        projMap.set(item.node.key, entry);
        projList.push(entry);
      }

      projList.sort((a, b) => b.depth - a.depth);
      projectedRef.current = projList;

      const sel = selectedRef.current;
      const hl = highlightRef.current;
      const hov = hoveredKeyRef.current;
      const pulseT = (now * 0.00042) % 1;

      // 3. Draw Structural Hierarchy Branches (Desk -> Category -> Book -> Note)
      for (const edge of curTree.treeEdges) {
        const parentP = projMap.get(edge.parentKey);
        const childP = projMap.get(edge.childKey);
        if (!parentP || !childP) continue;

        const isActive =
          !hl ||
          (hl.activeKeys.has(edge.parentKey) &&
            hl.activeKeys.has(edge.childKey));
        const isBreadcrumbEdge =
          hl &&
          hl.breadcrumb.some((b) => b.key === edge.parentKey) &&
          hl.breadcrumb.some((b) => b.key === edge.childKey);

        const midY = (parentP.sy + childP.sy) * 0.52;
        const depthFade = Math.max(
          0.32,
          Math.min(1, 1 - ((parentP.depth + childP.depth) * 0.5 - 300) / 1450),
        );

        ctx.save();
        ctx.beginPath();
        ctx.moveTo(parentP.sx, parentP.sy);
        ctx.bezierCurveTo(
          parentP.sx,
          midY,
          childP.sx,
          midY,
          childP.sx,
          childP.sy,
        );
        ctx.strokeStyle = edge.color;
        ctx.lineWidth = isBreadcrumbEdge
          ? 2.8
          : parentP.item.node.kind === "desk"
          ? 2.0
          : parentP.item.node.kind === "category"
          ? 1.55
          : 1.15;
        ctx.globalAlpha = isActive
          ? (isBreadcrumbEdge ? 0.96 : 0.62) * depthFade
          : 0.07;
        ctx.stroke();

        // Subtle pulse flowing Top -> Down along highlighted hierarchy breadcrumb
        if (isBreadcrumbEdge && !reducedMotion) {
          const t = pulseT;
          const inv = 1 - t;
          const px =
            inv * inv * inv * parentP.sx +
            3 * inv * inv * t * parentP.sx +
            3 * inv * t * t * childP.sx +
            t * t * t * childP.sx;
          const py =
            inv * inv * inv * parentP.sy +
            3 * inv * inv * t * midY +
            3 * inv * t * t * midY +
            t * t * t * childP.sy;
          ctx.beginPath();
          ctx.arc(px, py, 3, 0, Math.PI * 2);
          ctx.fillStyle = edge.color;
          ctx.globalAlpha = 0.95;
          ctx.fill();
        }
        ctx.restore();
      }

      // 4. Draw Wikilink Cross-Arcs between Notes (subtle by default, glowing when a Note is selected!)
      const selectedNodeObj = sel ? curTree.nodeMap.get(sel) : null;
      const isNoteSelected =
        selectedNodeObj?.kind === "note" || selectedNodeObj?.kind === "missing";

      if (showWikilinksRef.current || isNoteSelected) {
        for (let i = 0; i < curTree.wikilinks.length; i++) {
          const wl = curTree.wikilinks[i];
          const isPrereq = wl.link_type === "prereq";
          // Prerequisite flow: prerequisite target -> dependent source
          const fromP = projMap.get(isPrereq ? wl.target : wl.source);
          const toP = projMap.get(isPrereq ? wl.source : wl.target);
          if (!fromP || !toP) continue;

          const touchesSelected =
            isNoteSelected &&
            hl &&
            hl.activeKeys.has(wl.source) &&
            hl.activeKeys.has(wl.target) &&
            (wl.source === sel ||
              wl.target === sel ||
              hl.upstreamNotes.has(wl.source) ||
              hl.downstreamNotes.has(wl.target));

          if (!touchesSelected && !showWikilinksRef.current) continue;
          if (isNoteSelected && !touchesSelected) continue;

          const mx = (fromP.sx + toP.sx) * 0.5;
          const my = Math.max(fromP.sy, toP.sy) + 26;

          ctx.save();
          ctx.beginPath();
          ctx.moveTo(fromP.sx, fromP.sy);
          ctx.quadraticCurveTo(mx, my, toP.sx, toP.sy);
          ctx.strokeStyle = touchesSelected
            ? isPrereq
              ? pal.accent
              : pal.ok
            : pal.textTertiary;
          ctx.lineWidth = touchesSelected ? 2.1 : 0.95;
          ctx.setLineDash(isPrereq ? [6, 3] : [2, 3]);
          ctx.globalAlpha = touchesSelected ? 0.92 : 0.24;
          ctx.stroke();

          if (touchesSelected && isPrereq && !reducedMotion) {
            const t = (pulseT + (i % 5) * 0.19) % 1;
            const inv = 1 - t;
            const px =
              inv * inv * fromP.sx + 2 * inv * t * mx + t * t * toP.sx;
            const py =
              inv * inv * fromP.sy + 2 * inv * t * my + t * t * toP.sy;
            ctx.setLineDash([]);
            ctx.beginPath();
            ctx.arc(px, py, 2.8, 0, Math.PI * 2);
            ctx.fillStyle = pal.accent;
            ctx.globalAlpha = 1;
            ctx.fill();
          }
          ctx.restore();
        }
      }

      // 5. Draw Nodes Back-to-Front with Distinct Shapes per Tier (instant human readability!)
      const totalNotesCount = curLayout.list.filter(
        (x) => x.node.kind === "note",
      ).length;

      for (const p of projList) {
        const node = p.item.node;
        const isSel = sel === node.key;
        const isHov = hov === node.key;
        const isActive = !hl || hl.activeKeys.has(node.key);
        const isUpNote = hl?.upstreamNotes.has(node.key) ?? false;
        const isDownNote = hl?.downstreamNotes.has(node.key) ?? false;

        const depthFade = Math.max(
          0.38,
          Math.min(1, 1 - (p.depth - 280) / 1450),
        );
        const alpha = isActive ? depthFade : 0.14;

        ctx.save();
        ctx.globalAlpha = alpha;

        if (node.kind === "desk" || node.kind === "category" || node.kind === "book") {
          // Tier 0 (Desk), Tier 1 (Category), Tier 2 (Book): Crisp 3D Pill Cards!
          const fontSize =
            node.kind === "desk"
              ? Math.max(12, Math.round(13.5 * Math.min(1.15, p.scale)))
              : node.kind === "category"
              ? Math.max(10.5, Math.round(11.5 * Math.min(1.12, p.scale)))
              : Math.max(9.5, Math.round(10.5 * Math.min(1.08, p.scale)));

          const label =
            node.kind === "desk"
              ? `${node.title} · DESK`
              : truncateLabel(node.title, node.kind === "category" ? 20 : 22);

          ctx.font = `${
            node.kind === "book" ? 500 : 600
          } ${fontSize}px var(--font-sans), Inter, system-ui, sans-serif`;
          const textW = ctx.measureText(label).width;
          const padX = node.kind === "desk" ? 14 : 10;
          const pillW = textW + padX * 2 + (node.kind === "desk" ? 0 : 10);
          const pillH =
            node.kind === "desk" ? 30 : node.kind === "category" ? 25 : 22;
          const x0 = p.sx - pillW / 2;
          const y0 = p.sy - pillH / 2;

          // Subtle shadow/glow ring when selected or hovered
          if (isSel || isHov) {
            drawRoundedRect(ctx, x0 - 3, y0 - 3, pillW + 6, pillH + 6, 7);
            ctx.strokeStyle = node.color;
            ctx.lineWidth = 2;
            ctx.globalAlpha = 0.85;
            ctx.stroke();
            ctx.globalAlpha = alpha;
          }

          drawRoundedRect(ctx, x0, y0, pillW, pillH, node.kind === "desk" ? 6 : 4);
          ctx.fillStyle =
            node.kind === "desk" ? pal.accent : pal.surface0;
          ctx.fill();
          ctx.lineWidth = isSel ? 2 : node.kind === "category" ? 1.5 : 1;
          ctx.strokeStyle =
            node.kind === "desk"
              ? pal.textPrimary
              : isSel || isHov
              ? node.color
              : node.color;
          ctx.globalAlpha = isActive
            ? node.kind === "book" && !isSel && !isHov
              ? 0.78 * depthFade
              : Math.min(1, depthFade + 0.15)
            : 0.16;
          ctx.stroke();

          // Category color dot inside Category & Book pills
          if (node.kind !== "desk") {
            ctx.beginPath();
            ctx.arc(x0 + 9, p.sy, node.kind === "category" ? 3.5 : 2.8, 0, Math.PI * 2);
            ctx.fillStyle = node.color;
            ctx.fill();
          }

          ctx.fillStyle =
            node.kind === "desk" ? "#ffffff" : pal.textPrimary;
          ctx.textBaseline = "middle";
          ctx.fillText(
            label,
            node.kind === "desk" ? x0 + padX : x0 + 18,
            p.sy + 0.5,
          );
        } else {
          // Tier 3 (Notes & Missing stubs): Tactile 3D Spheres colored by their parent Category!
          const nodeColor =
            node.kind === "missing"
              ? pal.warn
              : isUpNote
              ? pal.accent
              : isDownNote
              ? pal.ok
              : node.color;

          if (isSel || isHov || isUpNote || isDownNote) {
            ctx.beginPath();
            ctx.arc(p.sx, p.sy, p.r + (isSel ? 5.5 : 3.5), 0, Math.PI * 2);
            ctx.strokeStyle = isDownNote ? pal.ok : nodeColor;
            ctx.lineWidth = isSel ? 2.2 : 1.5;
            ctx.stroke();
          }

          const grad = ctx.createRadialGradient(
            p.sx - p.r * 0.3,
            p.sy - p.r * 0.3,
            p.r * 0.12,
            p.sx,
            p.sy,
            p.r,
          );
          grad.addColorStop(0, "#ffffff");
          grad.addColorStop(0.38, nodeColor);
          grad.addColorStop(1, pal.isDark ? "#0b0d11" : pal.textSecondary);

          ctx.beginPath();
          ctx.arc(p.sx, p.sy, p.r, 0, Math.PI * 2);
          if (node.kind === "missing") {
            ctx.fillStyle = pal.surface0;
            ctx.fill();
            ctx.setLineDash([3, 2]);
            ctx.strokeStyle = pal.warn;
            ctx.lineWidth = 1.6;
            ctx.stroke();
          } else {
            ctx.fillStyle = grad;
            ctx.fill();
            ctx.lineWidth = isSel ? 1.6 : 0.8;
            ctx.strokeStyle = isSel ? pal.textPrimary : pal.border;
            ctx.stroke();
          }

          // Clean, non-cluttered Note labels: show when selected/hovered/in active branch/front-facing
          const showNoteLabel =
            isSel ||
            isHov ||
            isUpNote ||
            isDownNote ||
            (hl !== null && hl.subtreeKeys.has(node.key)) ||
            (!hl && (totalNotesCount <= 16 || p.scale > 0.96));

          if (showNoteLabel && isActive) {
            const label = truncateLabel(node.title, isSel || isHov ? 32 : 20);
            const fontSize = Math.max(9.5, Math.min(12, Math.round(10.5 * p.scale)));
            ctx.font = `${
              isSel || isHov ? 600 : 500
            } ${fontSize}px var(--font-sans), Inter, system-ui, sans-serif`;
            const tw = ctx.measureText(label).width;
            const lx = p.sx - tw / 2;
            const ly = p.sy + p.r + fontSize + 4;

            ctx.fillStyle = pal.bg;
            ctx.globalAlpha = isSel || isHov ? 0.94 : 0.78 * depthFade;
            ctx.fillRect(lx - 4, ly - fontSize + 1, tw + 8, fontSize + 4);

            ctx.fillStyle =
              node.kind === "missing"
                ? pal.warn
                : isSel || isHov
                ? pal.textPrimary
                : isUpNote
                ? pal.accent
                : isDownNote
                ? pal.ok
                : pal.textSecondary;
            ctx.globalAlpha = isSel || isHov ? 1 : 0.92 * depthFade;
            ctx.fillText(label, lx, ly + 1);
          }
        }

        ctx.restore();
      }

      rafId = requestAnimationFrame(renderFrame);
    };

    rafId = requestAnimationFrame(renderFrame);
    return () => {
      cancelAnimationFrame(rafId);
      ro.disconnect();
      io.disconnect();
    };
  }, []);

  const hitTest = (clientX: number, clientY: number): Projected3D | null => {
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    const mx = clientX - rect.left;
    const my = clientY - rect.top;
    const list = projectedRef.current;
    for (let i = list.length - 1; i >= 0; i--) {
      const p = list[i];
      const kind = p.item.node.kind;
      if (kind === "desk" || kind === "category" || kind === "book") {
        const halfW = kind === "desk" ? 72 : 64;
        const halfH = kind === "desk" ? 18 : 15;
        if (Math.abs(mx - p.sx) <= halfW && Math.abs(my - p.sy) <= halfH) {
          return p;
        }
      } else {
        const hitR = Math.max(12, p.r + 6);
        const dx = mx - p.sx;
        const dy = my - p.sy;
        if (dx * dx + dy * dy <= hitR * hitR) {
          return p;
        }
      }
    }
    return null;
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    camRef.current.targetYaw = null;
    camRef.current.targetPitch = null;
    dragRef.current = {
      active: true,
      startX: e.clientX,
      startY: e.clientY,
      lastX: e.clientX,
      lastY: e.clientY,
      moved: false,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!dragRef.current.active) {
      const hit = hitTest(e.clientX, e.clientY);
      const nextKey = hit ? hit.item.node.key : null;
      if (hoveredKeyRef.current !== nextKey) {
        hoveredKeyRef.current = nextKey;
        setHoveredNode(hit ? hit.item.node : null);
      }
      return;
    }

    const dx = e.clientX - dragRef.current.lastX;
    const dy = e.clientY - dragRef.current.lastY;
    dragRef.current.lastX = e.clientX;
    dragRef.current.lastY = e.clientY;
    if (
      Math.abs(e.clientX - dragRef.current.startX) > 4 ||
      Math.abs(e.clientY - dragRef.current.startY) > 4
    ) {
      dragRef.current.moved = true;
    }

    const cam = camRef.current;
    cam.yaw += dx * 0.007;
    cam.pitch = Math.max(-0.55, Math.min(1.05, cam.pitch + dy * 0.007));
    cam.vYaw = dx * 0.0028;
    cam.vPitch = dy * 0.0028;
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!dragRef.current.moved) {
      const hit = hitTest(e.clientX, e.clientY);
      if (hit) {
        const key = hit.item.node.key;
        onSelectNode(selectedRef.current === key ? null : key);
      } else {
        onSelectNode(null);
      }
    }
    dragRef.current.active = false;
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // Ignore if capture already released
    }
  };

  const handleWheel = (e: React.WheelEvent<HTMLCanvasElement>) => {
    e.preventDefault();
    const delta = e.deltaY > 0 ? -0.1 : 0.1;
    const next = Math.max(
      0.45,
      Math.min(2.2, Number((zoom + delta).toFixed(2))),
    );
    onZoomChange(next);
  };

  // Build hover HUD breadcrumb string
  const hoverBreadcrumb = useMemo(() => {
    if (!hoveredNode) return "";
    const parts: string[] = [];
    let cur: HierarchyNode | undefined = hoveredNode;
    while (cur) {
      parts.unshift(cur.title);
      cur = cur.parentKey ? tree.nodeMap.get(cur.parentKey) : undefined;
    }
    return parts.join(" › ");
  }, [hoveredNode, tree.nodeMap]);

  return (
    <div
      ref={containerRef}
      className="relative h-[380px] w-full sm:h-[480px] lg:h-[580px]"
    >
      <canvas
        ref={canvasRef}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        onWheel={handleWheel}
        className={`h-full w-full touch-none select-none ${
          hoveredNode ? "cursor-pointer" : "cursor-grab active:cursor-grabbing"
        }`}
        aria-label="Interactive 3D Desk Hierarchy Tree"
      />

      {/* Top-left subtle interaction guide */}
      <div className="pointer-events-none absolute left-2.5 top-2.5 hidden rounded-sm border border-border-subtle bg-surface-0/85 px-2.5 py-1 font-mono text-[10px] text-text-tertiary sm:block">
        Desk → Category → Book → Note · Drag to orbit · Click any node to focus
      </div>

      {/* Hover Breadcrumb HUD (zero text overlap!) */}
      {hoveredNode && (
        <div className="pointer-events-none absolute right-3 top-3 max-w-xs rounded-sm border border-border-default bg-surface-0/95 px-3 py-2 shadow-sm">
          <div className="truncate font-mono text-[10px] text-text-tertiary">
            {hoverBreadcrumb}
          </div>
          <div className="mt-0.5 flex items-center gap-2">
            <span
              className="h-2 w-2 shrink-0 rounded-full"
              style={{ backgroundColor: hoveredNode.color }}
            />
            <span className="truncate text-xs font-semibold text-text-primary">
              {hoveredNode.title}
            </span>
          </div>
          <div className="mt-0.5 text-[11px] text-text-secondary">
            {hoveredNode.subtitle}
          </div>
        </div>
      )}
    </div>
  );
}

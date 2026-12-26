import { GraphEdge, GraphNode } from "@/lib/api";

export type HierarchyKind = "desk" | "category" | "book" | "note" | "missing";

export interface HierarchyNode {
  key: string;
  kind: HierarchyKind;
  tier: 0 | 1 | 2 | 3;
  title: string;
  subtitle: string;
  parentKey: string | null;
  childrenKeys: string[];
  color: string;
  count: number;
  categorySlug?: string | null;
  bookSlug?: string | null;
  authorUsername?: string | null;
  noteData?: GraphNode;
}

export interface HierarchyEdge {
  parentKey: string;
  childKey: string;
  color: string;
}

export interface DeskTreeModel {
  rootKey: string;
  nodes: HierarchyNode[];
  nodeMap: Map<string, HierarchyNode>;
  treeEdges: HierarchyEdge[];
  wikilinks: GraphEdge[];
  categories: { slug: string; name: string; color: string; count: number }[];
}

export interface DeskTreeHighlight {
  breadcrumb: HierarchyNode[];
  activeKeys: Set<string>;
  subtreeKeys: Set<string>;
  upstreamNotes: Set<string>;
  downstreamNotes: Set<string>;
  relatedNotes: Set<string>;
}

const KNOWN_CATEGORY_COLORS: Record<string, string> = {
  database: "#3b82f6",
  backend: "#f59e0b",
  systems: "#10b981",
  "ai-ml": "#8b5cf6",
  frontend: "#06b6d4",
  "cs-fundamentals": "#ec4899",
  devops: "#f97316",
  general: "#64748b",
  __standalone__: "#64748b",
  __missing__: "#d97706",
};

const FALLBACK_COLORS = [
  "#3b82f6",
  "#10b981",
  "#f59e0b",
  "#8b5cf6",
  "#06b6d4",
  "#ec4899",
  "#f97316",
];

export function getCategoryColor(slug: string): string {
  const clean = slug.toLowerCase();
  if (KNOWN_CATEGORY_COLORS[clean]) return KNOWN_CATEGORY_COLORS[clean];
  let hash = 0;
  for (let i = 0; i < clean.length; i++) {
    hash = (hash * 31 + clean.charCodeAt(i)) >>> 0;
  }
  return FALLBACK_COLORS[hash % FALLBACK_COLORS.length];
}

export function buildDeskHierarchyTree(
  username: string,
  visibleNodes: GraphNode[],
  visibleEdges: GraphEdge[],
  collapsedKeys?: Set<string>,
): DeskTreeModel {
  const rootKey = `desk:${username}`;
  const nodeMap = new Map<string, HierarchyNode>();
  const treeEdges: HierarchyEdge[] = [];

  const rootNode: HierarchyNode = {
    key: rootKey,
    kind: "desk",
    tier: 0,
    title: `@${username}`,
    subtitle: "Desk Root",
    parentKey: null,
    childrenKeys: [],
    color: "#3b82f6",
    count: visibleNodes.filter((n) => n.status === "ok").length,
    authorUsername: username,
  };
  nodeMap.set(rootKey, rootNode);

  // Separate real notes vs missing-link stubs
  const realNotes = visibleNodes.filter((n) => n.status === "ok");
  const missingStubs = visibleNodes.filter((n) => n.status === "missing");

  // Group notes into Category -> Book -> Note[] and Standalone -> Note[]
  const catGroups = new Map<
    string,
    {
      slug: string;
      name: string;
      color: string;
      books: Map<
        string,
        { slug: string; title: string; notes: GraphNode[] }
      >;
      standaloneNotes: GraphNode[];
    }
  >();

  const ensureCategory = (slug: string, name: string) => {
    let g = catGroups.get(slug);
    if (!g) {
      g = {
        slug,
        name,
        color: getCategoryColor(slug),
        books: new Map(),
        standaloneNotes: [],
      };
      catGroups.set(slug, g);
    }
    return g;
  };

  for (const note of realNotes) {
    if (note.book_slug && note.book_title) {
      const cSlug = note.category_slug || "general";
      const cName = note.category_name || "General";
      const cat = ensureCategory(cSlug, cName);
      let book = cat.books.get(note.book_slug);
      if (!book) {
        book = { slug: note.book_slug, title: note.book_title, notes: [] };
        cat.books.set(note.book_slug, book);
      }
      book.notes.push(note);
    } else {
      const cat = ensureCategory("__standalone__", "Standalone");
      cat.standaloneNotes.push(note);
    }
  }

  // Missing link stubs live neatly under a dedicated "Missing Links" shelf if present
  if (missingStubs.length > 0) {
    const cat = ensureCategory("__missing__", "Missing Links");
    for (const stub of missingStubs) {
      cat.standaloneNotes.push(stub);
    }
  }

  // Sort categories: real categories alphabetically, then Standalone, then Missing Links
  const sortedCategories = Array.from(catGroups.values()).sort((a, b) => {
    const rank = (slug: string) =>
      slug === "__missing__" ? 2 : slug === "__standalone__" ? 1 : 0;
    if (rank(a.slug) !== rank(b.slug)) return rank(a.slug) - rank(b.slug);
    return a.name.localeCompare(b.name);
  });

  const categoryFacets: {
    slug: string;
    name: string;
    color: string;
    count: number;
  }[] = [];

  for (const cat of sortedCategories) {
    const catKey = `cat:${cat.slug}`;
    const totalNotesInCat =
      cat.standaloneNotes.length +
      Array.from(cat.books.values()).reduce((s, b) => s + b.notes.length, 0);

    categoryFacets.push({
      slug: cat.slug,
      name: cat.name,
      color: cat.color,
      count: totalNotesInCat,
    });

    const catNode: HierarchyNode = {
      key: catKey,
      kind: "category",
      tier: 1,
      title: cat.name,
      subtitle:
        cat.books.size > 0
          ? `${cat.books.size} ${cat.books.size === 1 ? "book" : "books"} · ${totalNotesInCat} notes`
          : `${totalNotesInCat} ${totalNotesInCat === 1 ? "note" : "notes"}`,
      parentKey: rootKey,
      childrenKeys: [],
      color: cat.color,
      count: totalNotesInCat,
      categorySlug: cat.slug,
    };
    nodeMap.set(catKey, catNode);
    rootNode.childrenKeys.push(catKey);
    treeEdges.push({ parentKey: rootKey, childKey: catKey, color: cat.color });

    if (collapsedKeys?.has(catKey)) {
      continue;
    }

    // Books under this Category
    const sortedBooks = Array.from(cat.books.values()).sort((a, b) =>
      a.title.localeCompare(b.title),
    );
    for (const book of sortedBooks) {
      const bookKey = `book:${book.slug}`;
      const sortedChapters = book.notes
        .slice()
        .sort(
          (a, b) =>
            (a.sequence ?? 1) - (b.sequence ?? 1) ||
            a.title.localeCompare(b.title),
        );

      const bookNode: HierarchyNode = {
        key: bookKey,
        kind: "book",
        tier: 2,
        title: book.title,
        subtitle: `${sortedChapters.length} ${sortedChapters.length === 1 ? "chapter" : "chapters"}`,
        parentKey: catKey,
        childrenKeys: [],
        color: cat.color,
        count: sortedChapters.length,
        categorySlug: cat.slug,
        bookSlug: book.slug,
        authorUsername: username,
      };
      nodeMap.set(bookKey, bookNode);
      catNode.childrenKeys.push(bookKey);
      treeEdges.push({ parentKey: catKey, childKey: bookKey, color: cat.color });

      if (collapsedKeys?.has(bookKey)) {
        continue;
      }

      for (const note of sortedChapters) {
        const chNum = String(note.sequence ?? 1).padStart(2, "0");
        const noteNode: HierarchyNode = {
          key: note.key,
          kind: "note",
          tier: 3,
          title: note.title,
          subtitle: `Ch. ${chNum}${note.visibility === "private" ? " · Private" : ""}`,
          parentKey: bookKey,
          childrenKeys: [],
          color: cat.color,
          count: note.in_degree + note.out_degree,
          categorySlug: cat.slug,
          bookSlug: book.slug,
          authorUsername: note.author_username || username,
          noteData: note,
        };
        nodeMap.set(note.key, noteNode);
        bookNode.childrenKeys.push(note.key);
        treeEdges.push({
          parentKey: bookKey,
          childKey: note.key,
          color: cat.color,
        });
      }
    }

    // Standalone notes / Missing stubs directly under their Category -> Tier 3
    const sortedStandalone = cat.standaloneNotes
      .slice()
      .sort((a, b) => a.title.localeCompare(b.title));
    for (const note of sortedStandalone) {
      const isMissing = note.status === "missing";
      const noteNode: HierarchyNode = {
        key: note.key,
        kind: isMissing ? "missing" : "note",
        tier: 3,
        title: note.title,
        subtitle: isMissing
          ? "Missing wikilink"
          : note.visibility === "private"
          ? "Standalone · Private"
          : "Standalone note",
        parentKey: catKey,
        childrenKeys: [],
        color: cat.color,
        count: note.in_degree + note.out_degree,
        categorySlug: cat.slug,
        authorUsername: note.author_username || username,
        noteData: note,
      };
      nodeMap.set(note.key, noteNode);
      catNode.childrenKeys.push(note.key);
      treeEdges.push({
        parentKey: catKey,
        childKey: note.key,
        color: cat.color,
      });
    }
  }

  // Keep only wikilinks whose endpoints exist in the current visible tree
  const activeWikilinks = visibleEdges.filter(
    (e) => nodeMap.has(e.source) && nodeMap.has(e.target),
  );

  return {
    rootKey,
    nodes: Array.from(nodeMap.values()),
    nodeMap,
    treeEdges,
    wikilinks: activeWikilinks,
    categories: categoryFacets,
  };
}

export function computeDeskHighlight(
  tree: DeskTreeModel,
  selectedKey: string | null,
): DeskTreeHighlight | null {
  if (!selectedKey) return null;
  const startNode = tree.nodeMap.get(selectedKey);
  if (!startNode) return null;

  // 1. Breadcrumb path straight up to @username Desk Root
  const breadcrumb: HierarchyNode[] = [];
  let curr: HierarchyNode | undefined = startNode;
  while (curr) {
    breadcrumb.unshift(curr);
    curr = curr.parentKey ? tree.nodeMap.get(curr.parentKey) : undefined;
  }

  // 2. Full structural subtree underneath selected node
  const subtreeKeys = new Set<string>();
  const q: string[] = [selectedKey];
  while (q.length > 0) {
    const k = q.shift()!;
    subtreeKeys.add(k);
    const n = tree.nodeMap.get(k);
    if (n) {
      for (const child of n.childrenKeys) {
        if (!subtreeKeys.has(child)) q.push(child);
      }
    }
  }

  // 3. Wikilink prerequisite upstream/downstream (when a note is selected)
  const upstreamNotes = new Set<string>();
  const downstreamNotes = new Set<string>();
  const relatedNotes = new Set<string>();

  if (startNode.kind === "note" || startNode.kind === "missing") {
    const prereqOut = new Map<string, string[]>();
    const prereqIn = new Map<string, string[]>();
    for (const e of tree.wikilinks) {
      if (e.link_type === "prereq") {
        prereqOut.set(e.source, [...(prereqOut.get(e.source) || []), e.target]);
        prereqIn.set(e.target, [...(prereqIn.get(e.target) || []), e.source]);
      } else {
        if (e.source === selectedKey) relatedNotes.add(e.target);
        if (e.target === selectedKey) relatedNotes.add(e.source);
      }
    }

    const bfs = (adj: Map<string, string[]>, out: Set<string>) => {
      const queue = [selectedKey];
      while (queue.length > 0) {
        const u = queue.shift()!;
        for (const v of adj.get(u) || []) {
          if (v !== selectedKey && !out.has(v)) {
            out.add(v);
            queue.push(v);
          }
        }
      }
    };
    bfs(prereqOut, upstreamNotes);
    bfs(prereqIn, downstreamNotes);
  }

  const activeKeys = new Set<string>([
    ...breadcrumb.map((b) => b.key),
    ...subtreeKeys,
    ...upstreamNotes,
    ...downstreamNotes,
    ...relatedNotes,
  ]);

  return {
    breadcrumb,
    activeKeys,
    subtreeKeys,
    upstreamNotes,
    downstreamNotes,
    relatedNotes,
  };
}

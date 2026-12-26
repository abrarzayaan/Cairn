export interface User {
  id: number;
  username: string;
  bio: string;
}

export interface AuthStatus {
  authenticated: boolean;
  user: User | null;
}

// Lightweight in-memory GET deduplication & short-TTL cache (invalidated on mutations)
const _cacheData = new Map<string, { value: unknown; expiresAt: number }>();
const _inFlight = new Map<string, Promise<unknown>>();

function cachedFetch<T>(
  key: string,
  ttlMs: number,
  fetcher: () => Promise<T>,
  shouldCache: (val: T) => boolean = () => true,
): Promise<T> {
  const now = Date.now();
  const hit = _cacheData.get(key);
  if (hit && hit.expiresAt > now) {
    return Promise.resolve(hit.value as T);
  }
  const pending = _inFlight.get(key);
  if (pending) {
    return pending as Promise<T>;
  }
  const req = fetcher()
    .then((val) => {
      if (shouldCache(val)) {
        _cacheData.set(key, { value: val, expiresAt: Date.now() + ttlMs });
      }
      return val;
    })
    .finally(() => {
      _inFlight.delete(key);
    });
  _inFlight.set(key, req);
  return req;
}

export function invalidateClientCache(prefixes?: string[]): void {
  if (!prefixes || prefixes.length === 0) {
    _cacheData.clear();
    return;
  }
  for (const key of Array.from(_cacheData.keys())) {
    if (prefixes.some((p) => key.startsWith(p))) {
      _cacheData.delete(key);
    }
  }
}

export async function fetchMe(force = false): Promise<AuthStatus> {
  if (force) invalidateClientCache(["me"]);
  return cachedFetch(
    "me",
    30_000,
    async () => {
      try {
        const res = await fetch("/api/v1/auth/me", {
          cache: "no-store",
          credentials: "include",
        });
        if (!res.ok) {
          return { authenticated: false, user: null };
        }
        return await res.json();
      } catch {
        return { authenticated: false, user: null };
      }
    },
  );
}

export async function updateBio(bio: string): Promise<User> {
  const csrf = await ensureCsrfToken();
  const res = await fetch("/api/v1/auth/bio", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify({ bio }),
  });
  if (!res.ok) {
    const err = await res.json();
    throw new Error(err?.detail?.error?.message || err?.detail?.[0]?.msg || "Failed to update bio");
  }
  invalidateClientCache(["me"]);
  return await res.json();
}

export async function logoutUser(): Promise<void> {
  const csrf = await ensureCsrfToken();
  await fetch("/api/v1/auth/logout", {
    method: "POST",
    headers: {
      "X-CSRFToken": csrf,
    },
    credentials: "include",
  });
  invalidateClientCache();
}

export async function logoutAllDevices(): Promise<{ ok: boolean; revoked: number }> {
  const csrf = await ensureCsrfToken();
  const res = await fetch("/api/v1/auth/logout-all", {
    method: "POST",
    headers: {
      "X-CSRFToken": csrf,
    },
    credentials: "include",
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Could not sign out all sessions"));
  }
  invalidateClientCache();
  return await res.json();
}

export async function exportMyNotesZip(): Promise<Blob> {
  const res = await fetch("/api/v1/auth/export", {
    method: "GET",
    cache: "no-store",
    credentials: "include",
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Could not export notes"));
  }
  return await res.blob();
}

export async function deleteMyAccount(confirmUsername: string): Promise<void> {
  const csrf = await ensureCsrfToken();
  const res = await fetch("/api/v1/auth/delete-account", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify({ confirm_username: confirmUsername }),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Could not delete account"));
  }
}

function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

async function ensureCsrfToken(): Promise<string> {
  let token = readCookie("csrftoken");
  if (!token) {
    await fetchMe();
    token = readCookie("csrftoken");
  }
  return token || "";
}

async function extractErrorMessage(res: Response, fallback: string): Promise<string> {
  try {
    const err = await res.json();
    return (
      err?.detail?.error?.message ||
      err?.detail?.[0]?.msg ||
      (typeof err?.detail === "string" ? err.detail : null) ||
      fallback
    );
  } catch {
    return fallback;
  }
}

export interface Category {
  id: number;
  name: string;
  slug: string;
  description: string;
  book_count: number;
}

export interface BookSummary {
  id: number;
  title: string;
  slug: string;
  description: string;
  visibility: "public" | "private";
  is_published: boolean;
  moderation: string;
  moderation_note?: string;
  author_username: string;
  category: Category;
  chapter_count: number;
  created_at: string;
  updated_at: string;
}

export interface ChapterRef {
  id: number;
  title: string;
  slug: string;
  sequence: number;
  visibility: "public" | "private";
  is_published: boolean;
  summary: string;
  updated_at: string;
}

export interface BookDetail {
  book: BookSummary;
  chapters: ChapterRef[];
}

export interface RenderLink {
  target_ref: string;
  link_type: string;
  status: "resolved" | "missing" | "private" | string;
}

export type ReferenceType = "video" | "image" | "link";

export interface NoteReferenceInput {
  title: string;
  url: string;
  ref_type?: ReferenceType;
}

export interface NoteReference {
  id: number;
  title: string;
  url: string;
  ref_type: ReferenceType;
  health_status?: "unchecked" | "ok" | "broken";
  last_checked_at?: string | null;
  position: number;
}

export interface NoteOut {
  id: number;
  title: string;
  slug: string;
  content_md: string;
  content_html: string;
  visibility: "public" | "private";
  is_published: boolean;
  moderation: string;
  moderation_note?: string;
  tags: string[];
  author_username: string;
  book: BookSummary | null;
  sequence: number;
  version?: number;
  created_at: string;
  updated_at: string;
  links: RenderLink[];
  references: NoteReference[];
  cycle_warnings: string[];
}

export interface TitleSuggestion {
  id: number;
  title: string;
  slug: string;
  visibility: string;
}

export interface NoteRevisionItem {
  id: number;
  created_at: string;
}

export interface NoteRevisionDetail {
  id: number;
  content_md: string;
  created_at: string;
}

export async function fetchNoteForEdit(noteId: number): Promise<NoteOut> {
  const res = await fetch(`/api/v1/notes/${noteId}`, {
    cache: "no-store",
    credentials: "include",
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Note not found"));
  }
  return await res.json();
}

export async function fetchNoteIdBySlug(username: string, slug: string): Promise<number> {
  const res = await fetch(
    `/api/v1/notes/by-slug/${encodeURIComponent(username)}/${encodeURIComponent(slug)}`,
    { cache: "no-store", credentials: "include" }
  );
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Note not found"));
  }
  const data = await res.json();
  return data.note.id;
}

export async function fetchCategories(username?: string): Promise<Category[]> {
  const key = `categories:${username || "self"}`;
  return cachedFetch(key, 30_000, async () => {
    const sp = new URLSearchParams();
    if (username) sp.set("username", username);
    const url = `/api/v1/categories${sp.toString() ? `?${sp.toString()}` : ""}`;
    const res = await fetch(url, {
      cache: "no-store",
      credentials: "include",
    });
    if (!res.ok) return [];
    return await res.json();
  });
}

export async function fetchSuggestedCategories(): Promise<Category[]> {
  const res = await fetch("/api/v1/categories/suggested", {
    cache: "no-store",
    credentials: "include",
  });
  if (!res.ok) return [];
  return await res.json();
}

export async function createCategory(payload: {
  name: string;
  description?: string;
}): Promise<Category> {
  const csrf = await ensureCsrfToken();
  const res = await fetch("/api/v1/categories", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Failed to create category"));
  }
  invalidateClientCache(["categories:", "home"]);
  return await res.json();
}

export async function updateCategory(
  categoryId: number,
  payload: {
    name?: string;
    description?: string;
  }
): Promise<Category> {
  const csrf = await ensureCsrfToken();
  const res = await fetch(`/api/v1/categories/${categoryId}`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Failed to update category"));
  }
  return await res.json();
}

export async function deleteCategory(categoryId: number): Promise<void> {
  const csrf = await ensureCsrfToken();
  const res = await fetch(`/api/v1/categories/${categoryId}`, {
    method: "DELETE",
    headers: {
      "X-CSRFToken": csrf,
    },
    credentials: "include",
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Failed to delete category"));
  }
  invalidateClientCache(["categories:", "home"]);
}

export async function fetchMyBooks(): Promise<BookSummary[]> {
  return cachedFetch("my-books", 25_000, async () => {
    const res = await fetch("/api/v1/books/mine", {
      cache: "no-store",
      credentials: "include",
    });
    if (!res.ok) return [];
    return await res.json();
  });
}

export async function fetchBooks(params?: {
  category?: string;
  username?: string;
  limit?: number;
  offset?: number;
}): Promise<BookSummary[]> {
  const sp = new URLSearchParams();
  if (params?.category) sp.set("category", params.category);
  if (params?.username) sp.set("username", params.username);
  if (params?.limit !== undefined) sp.set("limit", String(params.limit));
  if (params?.offset !== undefined) sp.set("offset", String(params.offset));
  const res = await fetch(`/api/v1/books?${sp.toString()}`, {
    cache: "no-store",
    credentials: "include",
  });
  if (!res.ok) return [];
  return await res.json();
}

export async function fetchBookBySlug(username: string, slug: string): Promise<BookDetail> {
  const res = await fetch(
    `/api/v1/books/by-slug/${encodeURIComponent(username)}/${encodeURIComponent(slug)}`,
    { cache: "no-store", credentials: "include" }
  );
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Book not found"));
  }
  return await res.json();
}

export async function createBook(payload: {
  title: string;
  category_id?: number | null;
  description?: string;
  visibility: "public" | "private";
  is_published?: boolean;
  slug?: string;
}): Promise<BookSummary> {
  const csrf = await ensureCsrfToken();
  const res = await fetch("/api/v1/books", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Failed to create book"));
  }
  invalidateClientCache(["my-books", "categories:", "home", "activity:"]);
  return await res.json();
}

export async function updateBook(
  bookId: number,
  payload: {
    title?: string;
    category_id?: number;
    description?: string;
    visibility?: "public" | "private";
    is_published?: boolean;
    slug?: string;
  }
): Promise<BookSummary> {
  const csrf = await ensureCsrfToken();
  const res = await fetch(`/api/v1/books/${bookId}`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Failed to update book"));
  }
  return await res.json();
}

export async function deleteBook(bookId: number): Promise<void> {
  const csrf = await ensureCsrfToken();
  const res = await fetch(`/api/v1/books/${bookId}`, {
    method: "DELETE",
    headers: {
      "X-CSRFToken": csrf,
    },
    credentials: "include",
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Failed to delete book"));
  }
}

export async function reorderBookChapters(
  bookId: number,
  ordered_note_ids: number[]
): Promise<ChapterRef[]> {
  const csrf = await ensureCsrfToken();
  const res = await fetch(`/api/v1/books/${bookId}/reorder`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify({ ordered_note_ids }),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Failed to reorder chapters"));
  }
  return await res.json();
}

export async function createNote(payload: {
  title: string;
  content_md: string;
  tags: string[];
  visibility: "public" | "private";
  is_published?: boolean;
  slug?: string;
  book_id?: number | null;
  sequence?: number | null;
  references?: NoteReferenceInput[];
}): Promise<NoteOut> {
  const csrf = await ensureCsrfToken();
  const res = await fetch("/api/v1/notes", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Failed to create note"));
  }
  invalidateClientCache(["home", "my-books", "review-summary", "activity:"]);
  return await res.json();
}

export async function updateNote(
  noteId: number,
  payload: {
    title?: string;
    content_md?: string;
    tags?: string[];
    visibility?: "public" | "private";
    is_published?: boolean;
    slug?: string;
    book_id?: number | null;
    sequence?: number;
    references?: NoteReferenceInput[];
    expected_version?: number;
  }
): Promise<NoteOut> {
  const csrf = await ensureCsrfToken();
  const res = await fetch(`/api/v1/notes/${noteId}`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Failed to save note"));
  }
  invalidateClientCache(["home", "my-books", "review-summary", "activity:"]);
  return await res.json();
}

export async function deleteNote(noteId: number): Promise<void> {
  const csrf = await ensureCsrfToken();
  const res = await fetch(`/api/v1/notes/${noteId}`, {
    method: "DELETE",
    headers: {
      "X-CSRFToken": csrf,
    },
    credentials: "include",
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Failed to delete note"));
  }
  invalidateClientCache(["home", "my-books", "review-summary", "activity:"]);
}

export async function renderMarkdownPreview(content_md: string): Promise<{
  html: string;
  links: RenderLink[];
}> {
  const csrf = await ensureCsrfToken();
  const res = await fetch("/api/v1/render", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify({ content_md }),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Failed to render preview"));
  }
  return await res.json();
}

export async function fetchTitleSuggestions(q: string): Promise<TitleSuggestion[]> {
  const res = await fetch(`/api/v1/titles?q=${encodeURIComponent(q)}`, {
    cache: "no-store",
    credentials: "include",
  });
  if (!res.ok) {
    return [];
  }
  return await res.json();
}

export async function fetchNoteRevisions(noteId: number): Promise<NoteRevisionItem[]> {
  const res = await fetch(`/api/v1/notes/${noteId}/revisions`, {
    cache: "no-store",
    credentials: "include",
  });
  if (!res.ok) {
    return [];
  }
  return await res.json();
}

export async function fetchNoteRevisionDetail(
  noteId: number,
  revisionId: number
): Promise<NoteRevisionDetail> {
  const res = await fetch(`/api/v1/notes/${noteId}/revisions/${revisionId}`, {
    cache: "no-store",
    credentials: "include",
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Failed to load revision"));
  }
  return await res.json();
}

export interface SearchHit {
  id: number;
  title: string;
  slug: string;
  author_username: string;
  visibility: "public" | "private";
  is_published: boolean;
  tags: string[];
  snippet: string;
  book_id?: number | null;
  book_title?: string | null;
  book_slug?: string | null;
  category_name?: string | null;
  sequence?: number;
  updated_at: string;
}

export interface UserSearchHit {
  username: string;
  bio: string;
  published_book_count: number;
  published_note_count: number;
  public_book_count: number;
  public_note_count: number;
}

export interface SearchResponse {
  total: number;
  limit: number;
  offset: number;
  results: SearchHit[];
  books: BookSummary[];
  categories: Category[];
  users: UserSearchHit[];
}

export async function searchNotes(params: {
  q?: string;
  tag?: string;
  category?: string;
  author?: string;
  scope?: "all" | "mine";
  type?: "all" | "notes" | "books" | "categories" | "users";
  limit?: number;
  offset?: number;
}): Promise<SearchResponse> {
  const sp = new URLSearchParams();
  if (params.q) sp.set("q", params.q);
  if (params.tag) sp.set("tag", params.tag);
  if (params.category) sp.set("category", params.category);
  if (params.author) sp.set("author", params.author);
  if (params.scope) sp.set("scope", params.scope);
  if (params.type) sp.set("type", params.type);
  if (params.limit !== undefined) sp.set("limit", String(params.limit));
  if (params.offset !== undefined) sp.set("offset", String(params.offset));

  const res = await fetch(`/api/v1/search?${sp.toString()}`, {
    cache: "no-store",
    credentials: "include",
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Search failed"));
  }
  return await res.json();
}

export async function submitReport(payload: {
  note_id: number;
  reason: "spam" | "abuse" | "copyright" | "other";
  details: string;
}): Promise<{ id: number; status: string }> {
  const csrf = await ensureCsrfToken();
  const res = await fetch("/api/v1/reports", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Failed to submit report"));
  }
  return await res.json();
}

export interface WorkspaceNote extends SearchHit {
  prereq_count: number;
}

export interface TopicCount {
  name: string;
  count: number;
}

export interface HomeFeed {
  recent_public: WorkspaceNote[];
  recent_books: BookSummary[];
  categories: Category[];
  topics: TopicCount[];
  my_notes: WorkspaceNote[];
  my_books: BookSummary[];
  stats: {
    total: number;
    public: number;
    private: number;
  };
  book_stats: {
    total: number;
    public: number;
    private: number;
  };
}

export interface UserProfile {
  username: string;
  bio: string;
  created_at: string;
  books: BookSummary[];
  categories: Category[];
  notes: WorkspaceNote[];
  topics: TopicCount[];
  is_self: boolean;
}

export async function fetchHomeFeed(force = false): Promise<HomeFeed> {
  if (force) invalidateClientCache(["home"]);
  return cachedFetch("home", 15_000, async () => {
    const res = await fetch("/api/v1/home", {
      cache: "no-store",
      credentials: "include",
    });
    if (!res.ok) {
      throw new Error("Failed to load workspace feed");
    }
    return await res.json();
  });
}

export interface AsciiAvatarData {
  available: boolean;
  light: string;
  dark: string;
  cols: number;
  rows: number;
}

export async function fetchAsciiAvatar(
  username: string
): Promise<AsciiAvatarData | null> {
  try {
    const res = await fetch(
      `/api/v1/users/${encodeURIComponent(username)}/ascii-avatar`,
      { credentials: "include" }
    );
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export interface SuggestedLink {
  id: number;
  title: string;
  slug: string;
  link_type: "prereq" | "related" | "deep" | string;
  visibility: string;
  score: number;
  source: "hybrid" | "semantic" | "keyword" | string;
}

export async function suggestLinksForDraft(payload: {
  title: string;
  content_md: string;
  exclude_note_id?: number | null;
  limit?: number;
}): Promise<SuggestedLink[]> {
  const csrf = await ensureCsrfToken();
  const res = await fetch("/api/v1/notes/suggest-links", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) return [];
  return await res.json();
}

export type TokenScope = "read:notes" | "read:search" | "write:notes";

export interface ApiTokenItem {
  id: number;
  name: string;
  token_prefix: string;
  scopes: TokenScope[];
  expires_at: string | null;
  revoked_at: string | null;
  last_used_at: string | null;
  created_at: string;
}

export interface ApiTokenCreated extends ApiTokenItem {
  token: string;
}

export async function fetchApiTokens(): Promise<ApiTokenItem[]> {
  const res = await fetch("/api/v1/auth/tokens", {
    cache: "no-store",
    credentials: "include",
  });
  if (!res.ok) return [];
  return await res.json();
}

export async function createApiToken(payload: {
  name: string;
  scopes: TokenScope[];
  expires_in_days?: number | null;
}): Promise<ApiTokenCreated> {
  const csrf = await ensureCsrfToken();
  const res = await fetch("/api/v1/auth/tokens", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Could not create token"));
  }
  return await res.json();
}

export async function revokeApiToken(tokenId: number): Promise<void> {
  const csrf = await ensureCsrfToken();
  const res = await fetch(`/api/v1/auth/tokens/${tokenId}`, {
    method: "DELETE",
    headers: {
      "X-CSRFToken": csrf,
    },
    credentials: "include",
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Could not revoke token"));
  }
}

export interface GraphBookFacet {
  id: number;
  title: string;
  slug: string;
  category_name?: string | null;
  category_slug?: string | null;
}

export interface GraphNode {
  key: string;
  id: number | null;
  title: string;
  slug: string | null;
  author_username: string | null;
  book_id: number | null;
  book_title: string | null;
  book_slug: string | null;
  category_name?: string | null;
  category_slug?: string | null;
  sequence?: number;
  visibility: string;
  is_published: boolean;
  tags: string[];
  status: "ok" | "missing" | "private";
  layer: number;
  in_degree: number;
  out_degree: number;
  has_missing_links: boolean;
  is_orphan: boolean;
}

export interface GraphEdge {
  source: string;
  target: string;
  link_type: "prereq" | "deep" | "related" | string;
}

export interface UserGraphData {
  username: string;
  is_self: boolean;
  nodes: GraphNode[];
  edges: GraphEdge[];
  books: GraphBookFacet[];
  tags: string[];
  stats: {
    total_notes: number;
    total_edges: number;
    missing_links: number;
    orphan_notes: number;
  };
  truncated: boolean;
}

export async function fetchUserGraph(
  username: string,
  params?: { book?: string; tag?: string; broken_only?: boolean }
): Promise<UserGraphData> {
  const sp = new URLSearchParams();
  if (params?.book) sp.set("book", params.book);
  if (params?.tag) sp.set("tag", params.tag);
  if (params?.broken_only) sp.set("broken_only", "true");
  const qs = sp.toString();
  const res = await fetch(
    `/api/v1/users/${encodeURIComponent(username)}/graph${qs ? `?${qs}` : ""}`,
    { cache: "no-store", credentials: "include" }
  );
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Could not load knowledge graph"));
  }
  return await res.json();
}

export interface ReviewSummary {
  due_count: number;
  total_cards: number;
  reviewed_today: number;
}

export interface RecallCardItem {
  id: number;
  note_id: number;
  note_title: string;
  note_slug: string;
  author_username: string;
  book_title: string | null;
  origin: "markdown" | "manual" | "ai" | string;
  prompt: string;
  answer: string;
  ease_factor: number;
  interval_days: number;
  repetitions: number;
  lapses: number;
  due_at: string;
  last_reviewed_at: string | null;
  unlocks_titles: string[];
}

export interface ReviewQueueData extends ReviewSummary {
  cards: RecallCardItem[];
}

export type RecallRating = "again" | "hard" | "good" | "easy";

export async function fetchReviewSummary(force = false): Promise<ReviewSummary> {
  if (force) invalidateClientCache(["review-summary"]);
  return cachedFetch("review-summary", 20_000, async () => {
    try {
      const res = await fetch("/api/v1/review/summary", {
        cache: "no-store",
        credentials: "include",
      });
      if (!res.ok) return { due_count: 0, total_cards: 0, reviewed_today: 0 };
      return await res.json();
    } catch {
      return { due_count: 0, total_cards: 0, reviewed_today: 0 };
    }
  });
}

export async function fetchReviewQueue(limit = 30): Promise<ReviewQueueData> {
  const res = await fetch(`/api/v1/review/queue?limit=${limit}`, {
    cache: "no-store",
    credentials: "include",
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Could not load review queue"));
  }
  return await res.json();
}

export async function rateRecallCard(
  cardId: number,
  rating: RecallRating
): Promise<RecallCardItem> {
  const csrf = await ensureCsrfToken();
  const res = await fetch(`/api/v1/review/cards/${cardId}/rate`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify({ rating }),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Could not submit review rating"));
  }
  invalidateClientCache(["review-summary", "activity:"]);
  return await res.json();
}

export async function fetchNoteRecallCards(noteId: number): Promise<RecallCardItem[]> {
  const res = await fetch(`/api/v1/notes/${noteId}/recall-cards`, {
    cache: "no-store",
    credentials: "include",
  });
  if (!res.ok) return [];
  return await res.json();
}

export async function createNoteRecallCard(
  noteId: number,
  payload: { prompt: string; answer: string; origin?: "manual" | "ai" }
): Promise<RecallCardItem> {
  const csrf = await ensureCsrfToken();
  const res = await fetch(`/api/v1/notes/${noteId}/recall-cards`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Could not save recall card"));
  }
  return await res.json();
}

export async function deleteRecallCard(cardId: number): Promise<void> {
  const csrf = await ensureCsrfToken();
  const res = await fetch(`/api/v1/review/cards/${cardId}`, {
    method: "DELETE",
    headers: {
      "X-CSRFToken": csrf,
    },
    credentials: "include",
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Could not delete recall card"));
  }
}

export interface DraftRecallCard {
  prompt: string;
  answer: string;
}

export async function draftRecallCards(payload: {
  title: string;
  content_md: string;
  count?: number;
}): Promise<{ provider: string; cards: DraftRecallCard[] }> {
  const csrf = await ensureCsrfToken();
  const res = await fetch("/api/v1/notes/draft-recall-cards", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Could not draft recall cards"));
  }
  return await res.json();
}

export interface ImportNotePreview {
  path: string;
  title: string;
  book_title: string | null;
  sequence: number | null;
  tags: string[];
  visibility: string;
  action: "create" | "skip";
  link_count: number;
  resolved_link_count: number;
  slug: string | null;
  note_id: number | null;
}

export interface MarkdownImportResult {
  dry_run: boolean;
  books_to_create: string[];
  books_created: { id: number; title: string; slug: string }[];
  notes: ImportNotePreview[];
  created_count: number;
  skipped_count: number;
  total_links: number;
  resolved_links: number;
  warnings: string[];
}

export async function importMarkdownBundle(payload: {
  zip_base64?: string | null;
  files?: { path: string; content: string }[] | null;
  dry_run: boolean;
  default_visibility: "private" | "public";
  create_books: boolean;
  on_conflict: "rename" | "skip";
}): Promise<MarkdownImportResult> {
  const csrf = await ensureCsrfToken();
  const res = await fetch("/api/v1/import/markdown", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Markdown import failed"));
  }
  return await res.json();
}

export interface QuickCaptureResult {
  id: number;
  title: string;
  slug: string;
  author_username: string;
  visibility: string;
  mode: string;
  updated_at: string;
}

export async function submitQuickCapture(payload: {
  mode: "note" | "scratchpad";
  title?: string;
  content_md?: string;
  tags?: string[];
  book_id?: number | null;
  reference_url?: string;
  reference_title?: string;
  visibility?: "private" | "public";
}): Promise<QuickCaptureResult> {
  const csrf = await ensureCsrfToken();
  const res = await fetch("/api/v1/notes/quick-capture", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res, "Quick capture failed"));
  }
  invalidateClientCache(["home", "my-books", "review-summary", "activity:"]);
  return await res.json();
}

export interface ActivityItem {
  kind: "note_created" | "note_updated" | "book_created" | "review" | string;
  label: string;
  title: string;
  href: string;
}

export interface ActivityDay {
  date: string;
  items: ActivityItem[];
}

export interface UserActivityData {
  username: string;
  start_date: string;
  end_date: string;
  active_days: ActivityDay[];
}

export async function fetchUserActivity(
  username: string,
  days = 365
): Promise<UserActivityData | null> {
  const key = `activity:${username.toLowerCase()}:${days}`;
  return cachedFetch(
    key,
    60_000,
    async () => {
      try {
        const res = await fetch(
          `/api/v1/users/${encodeURIComponent(username)}/activity?days=${days}`,
          { cache: "no-store", credentials: "include" }
        );
        if (!res.ok) return null;
        return await res.json();
      } catch {
        return null;
      }
    },
    (val) => val !== null,
  );
}




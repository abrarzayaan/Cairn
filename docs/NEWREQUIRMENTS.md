# Cairn V2 — 1M-User Scale Architecture, Database Hardening & AI-Era Product Requirements

> **Purpose:** Transform Cairn from a solid V1 developer notebook into a **production-hardened, 1M-user-scalable knowledge engineering platform** and **AI-era daily developer tool**—backed by verifiable load-test benchmarks, observability, and zero-compromise security.
>
> **Status:** Planning / Requirements Specification (builds on completed V1 milestones M0–M10 + Note References + Live Braille ASCII Avatars).
>
> **Invariants (Inherited from `RULES.md` & `SECURITY_CHECK.md`):**
> - Private means private (`404`, never `403`, to non-owners across REST, Search, Graph, MCP, and AI contexts).
> - Zero embedded user images (`<img>` forbidden; external links & Braille ASCII avatars only).
> - Every derived/denormalized field (`search_vector`, `content_html`, counters, embeddings) must be rebuildable via management commands.
> - Every list endpoint is bounded and paginated; zero N+1 queries (enforced in CI via query-count assertions).

---

## 1. Target Scale & Production SLOs ("1M-User Readiness")

Real-world traffic modeling for **1,000,000 registered developers**:

| Metric | Target Capacity |
| --- | --- |
| Registered users | 1,000,000 |
| Daily active users (DAU) | 50,000 – 150,000 |
| Stored notes | 10,000,000 – 20,000,000 |
| Stored wikilinks (`note_links`) | 30,000,000 – 50,000,000 |
| Read / Write ratio | ~92% Read / ~8% Write |
| Sustained / Peak throughput | 500 RPS sustained / 2,000+ RPS peak |
| Note read latency (`GET /notes/by-slug/...`) | p50 < 20ms · p95 < 60ms · p99 < 150ms |
| Hybrid / FTS search latency (`GET /search`) | p50 < 40ms · p95 < 120ms · p99 < 250ms |
| Note write latency (`PATCH /notes/{id}`) | p50 < 50ms · p95 < 150ms (heavy tasks async) |
| Error rate (5xx) under peak load | < 0.05% |
| DB query ceiling per hot read request | ≤ 5 queries (0 N+1s) |

---

## 2. Target V2 System Architecture

```mermaid
flowchart TB
    Client["Browser / Next.js SSR / CLI / AI IDE (MCP)"]
    Caddy["Caddy Reverse Proxy (TLS, HTTP/3, Gzip/Zstd, Security Headers)"]
    Next["Next.js 15 Frontend (SSR/RSC + Static Assets)"]
    API["Gunicorn + Uvicorn ASGI Pool (--proxy-headers)\nDjango Auth/Admin + FastAPI /api/v1 + /metrics"]
    MCP["Cairn MCP Server (PAT-Authenticated Tools & Resources)"]
    Worker["ARQ Async Workers (Embeddings, Link Health, Exports, Cleanup)"]
    PgBouncer["PgBouncer (Transaction Pooling)"]
    PGPrimary["PostgreSQL 16 Primary\n(FTS GIN + pg_trgm + pgvector HNSW + Partitioned Revisions)"]
    PGReplica["PostgreSQL Read Replica (Optional / Router-Ready)"]
    Redis["Redis 7\n(Sessions, Multi-Layer Cache, Rate Limits, ARQ Job Queue)"]
    Obs["Prometheus + Grafana / OpenTelemetry"]

    Client --> Caddy
    Client -->|MCP over HTTP/SSE or stdio| MCP
    Caddy -->|Web Routes| Next
    Caddy -->|/api/*, /accounts/*, /admin| API
    Next -->|Internal API| API
    MCP --> API

    API --> PgBouncer
    API --> Redis
    Worker --> PgBouncer
    Worker --> Redis
    PgBouncer -->|Writes| PGPrimary
    PgBouncer -->|Reads| PGReplica
    PGPrimary -.->|Replication| PGReplica
    API --> Obs
    Worker --> Obs
```

---

## 3. Current Bottlenecks Diagnosed (Baseline Audit)

Verified directly from the current V1 codebase before V2 work begins:

| # | Severity | Bottleneck | Current Location | Impact at Scale |
| --- | --- | --- | --- | --- |
| B1 | **Critical** | FastAPI `/api/*` bypasses Django ASGI signals; `close_old_connections()` never runs and `CONN_MAX_AGE` / `PgBouncer` are missing | `backend/config/asgi.py`, `backend/api/main.py`, `backend/config/settings/base.py` | 120 worker threads exhaust PostgreSQL `max_connections` (100) or crash on dropped idle connections |
| B2 | **Critical** | `Note.search_vector` is never populated (`NULL` on every row) and has no `GIN` index; `Note.title` has no `gin_trgm_ops` index | `backend/apps/notes/models.py`, `backend/apps/notes/services/notes.py`, `backend/apps/search/services.py` | Body full-text search returns 0 hits in Postgres; trigram/icontains triggers full `Seq Scan` |
| B3 | **Critical** | `resolve_pending_links_for` queries `target_id IS NULL AND LOWER(target_ref) = ...` with **no partial index** | `backend/apps/notes/services/links.py`, `backend/apps/notes/models.py` | Every note create/rename performs a full scan over 30M+ `note_links` rows |
| B4 | **Critical** | Behind reverse proxy, `request.client.host` is the proxy IP (missing `--proxy-headers` / trusted forwarded IP handling) | `backend/api/main.py`, `backend/api/routers/search.py`, `docker/Dockerfile` | All users share a single 300 req/min rate-limit bucket → global 429 lockout |
| B5 | **High** | Per-row N+1 queries in `_redact_private_wikilinks` (every search/home/profile note) and `POST /render` (`get_link_status` loop) | `backend/apps/search/services.py`, `backend/api/routers/render.py` | 100+ extra SQL queries on a single profile/search request |
| B6 | **High** | Unbounded list queries loading fat `content_md`/`content_html` (no `.defer()`, no pagination on `get_user_profile`, `OFFSET` pagination on search) | `backend/apps/search/services.py`, `backend/api/routers/notes.py` | Multi-megabyte RAM spikes per profile load; slow deep pagination |
| B7 | **High** | `_search_users` joins `users → notes` with `content_md__icontains` + 4 live `COUNT(DISTINCT)` aggregations on every global search | `backend/apps/search/services.py` | Multi-second full table scans on every `Ctrl+K` keystroke |
| B8 | **High** | Live `COUNT(DISTINCT ...)` for `chapter_count`, `prereq_count`, `book_count`, and 6 separate `COUNT(*)` calls in `get_home_feed` | `backend/apps/search/services.py`, `backend/api/routers/books.py` | Heavy aggregate scans on every home/profile load |
| B9 | **Medium** | Sync Redis rate-limiter blocks Uvicorn `async def` middleware event loop; zero Django `CACHES` (`cached_db` sessions) | `backend/api/main.py`, `backend/api/deps.py`, `backend/config/settings/base.py` | Event loop stalls under concurrency; 2 DB queries per authenticated API call |
| B10 | **Medium** | `note_revisions` grows unbounded; no optimistic locking (`Note.version`); `asgi.py` defaults to `config.settings.dev`; incomplete prod Docker stack | `backend/apps/notes/models.py`, `backend/config/asgi.py`, `docker/` | Disk bloat, silent multi-tab overwrites, accidental dev settings in prod |

---

## 4. Detailed Functional & Non-Functional Requirements

### Track A — Database & Backend 1M-Scale Hardening (Must-Have Foundation)

#### DB-1: Connection Lifecycle, Pooling & Replica Readiness
- Add FastAPI sync-thread DB lifecycle cleanup (`django.db.close_old_connections()` before & after request handling).
- Configure `CONN_MAX_AGE` (env-driven; `0` with PgBouncer transaction pooling, `60` without) and `CONN_HEALTH_CHECKS = True`.
- Add **PgBouncer** (`transaction` pool mode) to `docker/docker-compose.yml` between `web`/`worker` and `db`.
- Add optional `REPLICA_DATABASE_URL` support with a read/write Django `DATABASE_ROUTER` (writes & read-after-write auth stay on `default`; read-heavy feeds/search route to `replica` when configured).

#### DB-2: Full-Text Search, Trigram & Missing Partial Indexes
- Populate `Note.search_vector` reliably on every `create_note` / `update_note` (weighted: `title` weight `A`, tags/summary weight `B`, `content_md` weight `C`, `config="simple"`), plus a PostgreSQL trigger or atomic update so DB and ORM stay consistent.
- Add migrations with PostgreSQL indexes:
  - `GinIndex(fields=["search_vector"], name="notes_search_vector_gin_idx")` on `notes`.
  - `GinIndex(fields=["title"], opclasses=["gin_trgm_ops"], name="notes_title_trgm_idx")` on `notes`.
  - `GinIndex(fields=["title"], opclasses=["gin_trgm_ops"], name="books_title_trgm_idx")` on `books`.
  - Partial index on `note_links`: `(Lower("target_ref")) WHERE target_id IS NULL` (`note_links_pending_ref_idx`) to turn 30M-row pending link resolution into an instant index lookup.
  - Partial index on `users`: `GinIndex(fields=["username"], opclasses=["gin_trgm_ops"])` for fast `@username` search.
- Remove the `notes__content_md__icontains` join from `_search_users`; match users strictly on indexed `username`, `bio`, or a dedicated indexed `User.published_topics` / pre-aggregated stats.

#### DB-3: Denormalized Counters & Zero-N+1 Queries
- Add denormalized integer counters (all rebuildable via management command):
  - `Book.chapter_count`, `Book.published_chapter_count`
  - `Note.prereq_count`, `Note.has_private_links` (boolean)
  - `User.public_note_count`, `User.published_note_count`, `User.public_book_count`, `User.published_book_count`
- Maintain counters atomically via `F()` updates inside `transaction.atomic()` whenever notes/books are created, deleted, moved, hidden, or change visibility/publish status.
- Eliminate all N+1 queries:
  - Replace per-note `_redact_private_wikilinks` queries with **one batched query** over all returned note IDs (`source_id__in=note_ids`).
  - Batch `get_link_status` inside `POST /api/v1/render` into at most 2 queries regardless of how many wikilinks exist.
  - Combine the 6 `COUNT(*)` calls in `get_home_feed` into 2 single-pass conditional `aggregate()` queries.
  - Strictly apply `.defer("content_md", "content_html")` on `list_my_notes`, `get_home_feed`, `get_user_profile`, and `search_notes` (use precomputed `Note.summary` for non-query snippets, only fetch snippet window when a search query is present).

#### DB-4: Cursor / Keyset Pagination & Revision Retention
- Implement **cursor pagination** (`cursor` opaque base64 token encoding `(updated_at, id)`) across `/api/v1/search`, `/api/v1/books`, `/api/v1/notes/mine`, and `/api/v1/users/{username}/profile` (keep `offset` backwards-compatible for existing clients while migrating UI to cursor).
- Cap `NoteRevision` retention per note (default last `30` revisions, configurable via env) and optionally gzip-compress archived revisions (`content_compressed`) or prune via scheduled background worker.
- Add `Note.version` (`PositiveIntegerField(default=1)`) for **optimistic concurrency control** (`expected_version` in `PATCH /api/v1/notes/{id}` → returns `409 Conflict` on stale multi-tab/MCP edits instead of silent data loss).
- Add management command `manage.py rebuild_derived_data` (`--search-vectors`, `--counters`, `--links`, `--html`, `--embeddings`) per `RULES.md` section 6.

#### DB-5: Multi-Layer Caching, Non-Blocking Middleware & Proxy Safety
- Configure Django `CACHES` with `django.core.cache.backends.redis.RedisCache` (fallback `LocMemCache` in dev/test).
- Switch `SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"` to eliminate the per-request `django_session` DB query.
- Offload sync `global_ip_rate_limiter.check` inside `async def security_and_logging_middleware` via `anyio.to_thread.run_sync` (or async `redis.asyncio`) so the Uvicorn event loop is never blocked.
- Add cache layer with single-flight / stampede protection:
  - Public `GET /api/v1/home` (anonymous): cached `60s` in Redis.
  - `GET /api/v1/seo/sitemap`: cached `300s` in Redis.
  - Public notes & profiles: emit weak `ETag` (`W/"note-{id}-v{version}"`) + `304 Not Modified` support.
- Fix reverse-proxy client IP extraction:
  - Configure Gunicorn/Uvicorn with `--forwarded-allow-ips` (env `TRUSTED_PROXY_IPS`) + helper `get_client_ip(request)` so every real user gets their own rate-limit bucket behind Caddy/Cloudflare/Next.js.
- Fix production defaults:
  - Default `config/asgi.py` to `config.settings.prod` (dev explicitly sets `DJANGO_SETTINGS_MODULE=config.settings.dev` in `.env` / `manage.py`).
  - Run `collectstatic --noinput` during `docker/Dockerfile` build; wire full production `docker-compose.prod.yml` (`caddy`, `frontend`, `web`, `worker`, `pgbouncer`, `db`, `redis`).

---

### Track B — Proof of Scale, Load Testing & Observability (Recruiter Credibility)

#### OBS-1: Synthetic 100k-Scale Dataset Seeder
- Management command `manage.py seed_scale_data --users 10000 --notes 100000 --links 300000` using bulk inserts (`bulk_create` / Postgres `COPY`) to benchmark realistic table sizes locally and in CI/staging.

#### OBS-2: Automated `k6` Load Test Suite (`benchmarks/k6/`)
- Realistic weighted traffic mix script (`mixed_workload.js`):
  - 45% Public note reads (`/u/{user}/{slug}`)
  - 20% Home feed & book TOC reads
  - 15% Full-text + trigram + hybrid search queries
  - 10% Reading path BFS & profile loads
  - 10% Authenticated note writes & live previews
- Dedicated stress scripts: `search_burst.js`, `path_graph_stress.js`, `rate_limit_verify.js`.
- Publish reproducible before/after results (`EXPLAIN ANALYZE`, p50/p95/p99 latency, RPS, DB CPU, cache hit ratio) in `docs/BENCHMARKS.md` and summarize in `README.md`.

#### OBS-3: Observability & Regression Guards
- Expose Prometheus `/metrics` (internal-only / bearer-protected) tracking HTTP request latency histograms, status codes, Redis cache hit/miss counters, rate-limit drops, and ARQ queue depth.
- Add strict `pytest` **query-count regression tests** (`django_assert_max_num_queries`) on:
  - Note detail (`<= 5` queries)
  - Home feed (`<= 6` queries)
  - User profile (`<= 5` queries)
  - Search (`<= 5` queries)
  - Render preview with 20 wikilinks (`<= 3` queries)

---

### Track C — Async Worker Architecture (Distributed Backend Backbone)

#### WRK-1: Redis-Backed Async Worker (`ARQ`)
- Add lightweight async Python worker (`arq` + existing `redis`) as a separate `worker` service in Docker Compose.
- Background jobs (all idempotent with exponential retry & dead-letter logging):
  1. `generate_note_embeddings(note_id)` — chunks & embeds note text only when `content_hash` changes.
  2. `check_note_references_health(batch_size)` — periodic background HEAD/GET check on `NoteReference` URLs; marks `status` (`ok` / `broken` / `unchecked`) and `last_checked_at` so stale video/doc links are flagged gracefully.
  3. `generate_async_export(user_id)` — builds Markdown ZIP off the HTTP thread for power users with hundreds of notes.
  4. `prune_old_revisions_and_sessions()` — scheduled maintenance cron job.

---

### Track D — AI-Era Standout & Daily-Use Developer Features

> **Design Philosophy:** No generic "ChatGPT wrapper" widgets. Every AI-era feature enhances Cairn's core primitives—**prerequisite graphs, books, structured Markdown, privacy boundaries, and developer tooling**.

#### AI-1: Hybrid Search (`pgvector` Semantic + Postgres FTS + RRF)
- Enable `pgvector` extension via Django migration (`vector` column on new `NoteChunkEmbedding` table with HNSW cosine index).
- **Pluggable, Privacy-First Embedding Provider:**
  - `EMBEDDING_PROVIDER=local` (default/offline-safe via lightweight ONNX/FastEmbed `BAAI/bge-small-en-v1.5`, 384-dim — **private notes never leave the server**).
  - Optional `ollama`, `gemini`, or `openai` provider via env vars.
  - Graceful fallback: if disabled or unavailable, search seamlessly runs Postgres FTS + Trigram.
- **Hybrid Ranking (Reciprocal Rank Fusion — RRF):**
  - Combines top-K keyword/trigram matches (exact code symbols, error codes) + top-K semantic vector matches (conceptual intent) using `RRF(d) = Σ 1 / (k + rank_i(d))`.
  - Strict visibility enforcement: vector similarity runs strictly filtered by `published_notes_q()` (`scope=all`) or `author=viewer` (`scope=mine`).

#### AI-2: First-Class MCP Server (`cairn-mcp`) + Scoped Personal Access Tokens
- **Scoped Personal Access Tokens (`ApiToken` model):**
  - Users can mint revocable tokens in `/settings` (stored as `sha256` hash + visible prefix `crn_...`, scopes: `read:notes`, `write:notes`, `read:search`, optional expiry).
  - Never reuses or exposes session cookies; supports per-token rate limiting and audit `last_used_at`.
- **Cairn MCP Server (`mcp/` package, stdio + Streamable HTTP transport):**
  - Lets developers connect **Cursor, Claude Code, Antigravity, or Gemini CLI** directly to their Cairn desk:
    - Tools: `search_cairn`, `get_note`, `get_reading_path`, `list_books`, `save_note`, `add_reference`
    - Resources: `cairn://desk/books`, `cairn://note/{username}/{slug}`
  - Enforces exact same ownership, visibility, validation, and optimistic locking rules as the web app.

#### AI-3: Smart Prerequisite & Link Suggester (In-Editor Copilot)
- Endpoint `GET /api/v1/notes/{id}/suggested-links` (or `POST /api/v1/notes/suggest-links` for drafts):
  - Uses `pgvector` cosine similarity (or FTS fallback) strictly over the author's own notes (and optionally public notes) to find top 5 conceptually related notes not yet linked in the current draft.
  - In `NoteEditor.tsx` inspector rail: shows subtle one-click chips (`+ [[prereq:TCP Handshake]]`, `+ [[deep:Congestion Control]]`).

#### DEV-1: Interactive Visual Prerequisite Graph (`/u/<user>/graph`)
- Dedicated visual knowledge graph page showing notes as nodes, books as subtle cluster filters, and `prereq` / `deep` / `related` edges.
- Features:
  - Click any node to highlight its **upstream prerequisites** (what to read first) and **downstream dependents** (what this unlocks).
  - Filter by book, tag, or "orphan / missing links" to spot gaps in documentation.
  - Strictly restrained Cairn visual design (monochrome + single accent, crisp SVG/Canvas, zero neon clutter).

#### DEV-2: Daily Active Recall / Spaced Repetition Queue (`/review`)
- **Daily-use retention hook:** Developers don't just write notes—they revise them before interviews or complex work.
- Lightweight `RecallCard` model (`note`, `author`, `prompt`, `answer`, `ease_factor`, `interval_days`, `repetitions`, `due_at` — SM-2 / FSRS algorithm).
- Two card creation modes:
  1. **Zero-AI Markdown syntax:** Author writes inline `:::recall` Q&A blocks inside any note (automatically synced on save).
  2. **Optional AI Assist:** "Suggest 3 recall cards from this note" (strictly grounded in the note text, user reviews & edits before saving).
- Review queue prioritizes cards in **topological prerequisite order** (foundational concepts due first) and shows a minimal daily review badge (`Review (5)`) in the sidebar.

#### DEV-3: Frictionless Daily Capture & Obsidian/Markdown Importer
- **Quick Capture (`Ctrl+Shift+N` or CLI `cairn capture`):** Instant modal/CLI command to jot a debugging snippet or reference link straight to a `Scratchpad` or chosen book without leaving flow.
- **Markdown / Obsidian ZIP Import (`POST /api/v1/import/markdown`):**
  - Upload a ZIP of `.md` files (with YAML frontmatter + `[[wikilinks]]`), preview mapping into Books/Notes, and import atomically—automatically resolving internal wikilinks!
- **Reference Health Indicators:** On `NoteReferencesSection`, display a subtle muted badge if the background worker detected a broken/404 external link (`Link unavailable`) so authors can update dead tutorial URLs.

---

## 5. Phased Execution Roadmap (Milestones M11 – M16)

Follows `TASK.md` discipline—each milestone finishes with passing tests and a verifiable demo before starting the next.

### M11. Database & Runtime Scale Hardening (Critical Path)
- [x] T11.1 FastAPI DB connection lifecycle (`close_old_connections`) + `CONN_MAX_AGE` + `CONN_HEALTH_CHECKS`
- [x] T11.2 Populate `Note.search_vector` on save + add migrations for `GIN` (`search_vector`, `title` trigram, `books.title` trigram, `users.username` trigram) and `note_links` pending partial index
- [x] T11.3 Fix reverse-proxy client IP handling (`--forwarded-allow-ips` + `get_client_ip`) and offload sync rate-limiter off async middleware loop
- [x] T11.4 Add denormalized counters (`Book.chapter_count`, `Note.prereq_count`, `User.*_count`) + atomic updates + `manage.py rebuild_derived_data`
- [x] T11.5 Eliminate N+1 queries (batch `_redact_private_wikilinks`, batch `POST /render` link checks, single-pass home feed aggregates, `.defer("content_md", "content_html")` on list endpoints)
- [x] T11.6 Implement cursor pagination on `/search`, `/books`, `/notes/mine`, `/users/{u}/profile` + `Note.version` optimistic locking + `NoteRevision` retention cap
- [x] T11.7 Configure Redis `CACHES`, `cached_db` sessions, public home/sitemap caching (single-flight), and `ETag`/`304` on public notes
- [x] T11.8 Query-count regression test suite (`assert_max_num_queries`) across all hot endpoints

**Done when:** Every hot endpoint runs ≤ 5 SQL queries, Postgres `EXPLAIN ANALYZE` shows index scans (zero seq scans on search/pending links), and full pytest suite passes.

---

### M12. Production Infrastructure, Load Benchmarks & Observability
- [x] T12.1 Production `Dockerfile` (with `collectstatic`, default `config.settings.prod`, `--proxy-headers`, Render Free Tier `render.yaml`) + `docker-compose.prod.yml` (`caddy`, `frontend`, `web`, `pgbouncer`, `db`, `redis`, `prometheus`)
- [x] T12.2 Read-replica Django `DATABASE_ROUTER` support (`REPLICA_DATABASE_URL`)
- [x] T12.3 Prometheus `/metrics` endpoint + structured latency/cache/queue metrics (`docker/prometheus.yml`)
- [x] T12.4 `manage.py seed_scale_data` (100k notes / 10k users / 300k links synthetic benchmark dataset)
- [x] T12.5 `benchmarks/k6/` workload suite + `docs/BENCHMARKS.md` runbook (`EXPLAIN ANALYZE` + reproducible load-test template)

**Done when:** Running `k6` against 100k seeded notes sustains target RPS with p95 < 120ms and 0% 5xx errors, documented in `docs/BENCHMARKS.md`.

---

### M13. Async Worker Queue (`ARQ`) & Reference Health
- [x] T13.1 `ARQ` Redis worker service + job registry + retry/dead-letter handling
- [x] T13.2 Move heavy account ZIP export (`>50` notes) & periodic revision/session pruning to async jobs
- [x] T13.3 Add `NoteReference` health fields (`health_status`, `last_checked_at`) + background link checker job + subtle reader UI indicator

**Done when:** Worker processes queued jobs reliably, dead reference URLs are flagged asynchronously, and HTTP write endpoints stay < 50ms p50.

---

### M14. Hybrid Semantic Search (`pgvector`) & Smart Prerequisite Suggester
- [ ] T14.1 Enable `pgvector` extension + `NoteChunkEmbedding` model (HNSW index, `content_hash`)
- [ ] T14.2 Pluggable privacy-first embedding provider (`local` FastEmbed/ONNX default, optional `ollama`/`gemini`/`openai`)
- [ ] T14.3 Async embedding generation job triggered on note create/update + `rebuild_derived_data --embeddings`
- [ ] T14.4 Hybrid Search (FTS + Trigram + `pgvector` cosine via Reciprocal Rank Fusion) respecting `published_notes_q` / `author=viewer`
- [ ] T14.5 Editor "Suggested Prerequisites" panel (`POST /api/v1/notes/suggest-links`) with one-click `[[prereq:...]]` insertion

**Done when:** Conceptual queries match semantically relevant notes without exact keywords, private notes never leak across users, and editor suggests accurate prerequisites.

---

### M15. Cairn MCP Server & Scoped API Tokens (AI-Era Developer Ecosystem)
- [ ] T15.1 `ApiToken` model (SHA-256 hashed, scoped `read:notes`/`write:notes`/`read:search`, expiry, `last_used_at`) + `/settings` token management UI
- [ ] T15.2 FastAPI PAT auth support alongside session cookies (read/write scope checks, no CSRF needed for Bearer PAT)
- [ ] T15.3 `cairn-mcp` package (Python MCP server supporting `stdio` & Streamable HTTP) exposing search, read, reading path, save note, and add reference tools
- [ ] T15.4 Security tests verifying PAT scope isolation, revoked token rejection, and private note 404 enforcement over MCP

**Done when:** Cursor / Claude Code / Antigravity can query your Cairn reading paths and save a debugging note directly via MCP using a scoped PAT.

---

### M16. Daily-Use Power Features (Visual Graph, Spaced Repetition & Importer)
- [ ] T16.1 Interactive Prerequisite Knowledge Graph (`/u/<user>/graph`) with upstream/downstream path highlighting and broken-link filter
- [ ] T16.2 `RecallCard` model + SM-2/FSRS scheduler + `:::recall` Markdown block parser + `/review` daily revision queue ordered by prerequisites
- [ ] T16.3 Optional grounded AI flashcard generator ("Draft 3 recall cards from this note")
- [ ] T16.4 Obsidian / Markdown ZIP Importer (`POST /api/v1/import/markdown`) with wikilink resolution & preview
- [ ] T16.5 Quick Capture modal (`Ctrl+Shift+N`) for sub-3-second snippet/reference logging

**Done when:** A developer can import existing Markdown notes, explore their knowledge graph, capture daily snippets in seconds, and complete a 5-minute prerequisite-ordered daily review session.

---

## 6. Recruiter Pitch Summary (Once V2 Ships)

With V2 complete, Cairn demonstrates **four senior-level engineering pillars** rarely seen together in one showcase project:
1. **Verified Scale Engineering:** PgBouncer, PostgreSQL GIN/trigram/partial indexes, denormalized counters, cursor pagination, multi-layer Redis caching, async ARQ workers, and reproducible **100k-note `k6` + `EXPLAIN ANALYZE` benchmarks**.
2. **Production Correctness & Security:** Optimistic concurrency (`Note.version`), query-count CI gates, zero-scope PKCE OAuth, scoped hashed PATs, strict CSP, and single-source-of-truth privacy predicates.
3. **AI-Native Systems Design (Not a Wrapper):** Local-first `pgvector` Hybrid Search (RRF), prerequisite auto-discovery, and a real **Model Context Protocol (MCP) server** connecting Cairn directly to modern AI coding agents.
4. **Thoughtful Craft & Daily Utility:** Interactive DAG visualization, spaced-repetition revision along prerequisite paths, Markdown/Obsidian import, structured external references, and zero-image live GitHub Braille ASCII avatars.

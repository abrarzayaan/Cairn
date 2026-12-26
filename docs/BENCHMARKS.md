# Cairn Benchmarks & Deployment Runbook

> **Note:** Never commit fabricated benchmark numbers. Run the reproducible commands below against your local **PostgreSQL 16 + PgBouncer + Redis** production stack and record the real measured outputs in the table below.

---

## 1. Free-Tier Cloud Deployment (`Vercel` + `Render` + `Neon`)

Recommended **$0/month** architecture (no 30-day DB expiry, minimal cold starts):

| Layer | Provider | Key Configuration |
| --- | --- | --- |
| Frontend (`Next.js 15`) | **Vercel** Free | Set `BACKEND_INTERNAL_URL=https://<render-app>.onrender.com` so `/api/*` & `/accounts/*` remain same-origin (cookies + CSRF work with zero CORS) |
| Backend (`Django + FastAPI`) | **Render** Free Docker (`render.yaml`) | `WEB_CONCURRENCY=1` (fits 512 MB RAM), `USE_PGBOUNCER=1`, `RUN_MIGRATIONS=1`, `DJANGO_SETTINGS_MODULE=config.settings.prod` |
| Database (`PostgreSQL 16`) | **Neon** Free | Use the **pooled** (`-pooler`) `DATABASE_URL` (built-in PgBouncer, `pg_trgm` supported, no 30-day expiration) |
| Cache / Rate Limits (Optional) | **Upstash** Free Redis | Set `REDIS_URL=rediss://...`; Cairn falls back cleanly to `LocMemCache` + in-memory rate limits if omitted |

**GitHub OAuth Callback URL:** set to `https://<your-vercel-domain>/accounts/github/login/callback/`.

---

## 2. Local Production Stack (`docker-compose.prod.yml`)

Start the full self-hosted stack (**Caddy + Next.js + Gunicorn/Uvicorn + PgBouncer + PostgreSQL 16 + Redis**):

```bash
docker compose -f docker/docker-compose.prod.yml --env-file .env up --build -d
```

Optional Prometheus monitoring:

```bash
echo "your-secret-metrics-token" > docker/metrics_token
docker compose -f docker/docker-compose.prod.yml --env-file .env --profile monitoring up --build -d
```

Verify health:

```bash
curl -fsS http://localhost/api/v1/health
```

---

## 3. Seed 100k Synthetic Notes for Realistic Benchmarking

```bash
docker compose -f docker/docker-compose.prod.yml exec web \
  python backend/manage.py seed_scale_data --users 10000 --notes 100000 --links 300000 --batch-size 1000
```

Cleanup synthetic rows afterwards:

```bash
docker compose -f docker/docker-compose.prod.yml exec web \
  python backend/manage.py seed_scale_data --cleanup
```

---

## 4. Verify PostgreSQL Index Plans (`EXPLAIN ANALYZE`)

```sql
-- 1. Weighted Full-Text Search (expects Bitmap Index Scan on notes_search_vector_gin_idx)
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, title, ts_rank(search_vector, websearch_to_tsquery('simple', 'postgresql indexing')) AS rank
FROM notes
WHERE visibility = 'public' AND is_published = true AND moderation = 'ok'
  AND search_vector @@ websearch_to_tsquery('simple', 'postgresql indexing')
ORDER BY rank DESC
LIMIT 20;

-- 2. Pending Wikilink Auto-Resolution (expects Index Scan on note_links_pending_ref_idx)
EXPLAIN (ANALYZE, BUFFERS)
SELECT id FROM note_links
WHERE target_id IS NULL AND LOWER(target_ref) = 'missing concept 42';

-- 3. Trigram Title Search (expects Bitmap Index Scan on notes_title_trgm_idx)
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, title, similarity(title, 'postgrs') AS sim
FROM notes
WHERE visibility = 'public' AND is_published = true AND moderation = 'ok'
  AND title % 'postgrs'
ORDER BY sim DESC
LIMIT 20;
```

---

## 5. Run `k6` Load Tests

```bash
k6 run -e BASE_URL=http://localhost -e SAMPLE_USER=scale_u_000001 benchmarks/k6/mixed_workload.js
k6 run -e BASE_URL=http://localhost benchmarks/k6/search_burst.js
k6 run -e BASE_URL=http://localhost -e NOTE_ID=1 benchmarks/k6/path_graph_stress.js
k6 run -e BASE_URL=http://localhost benchmarks/k6/rate_limit_verify.js
```

---

## 6. Recorded Benchmark Results (Fill After Running)

| Workload | Dataset | VUs | RPS | p50 | p95 | p99 | Error Rate | Notes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `mixed_workload.js` | 100k notes / 300k links | 200 | _pending_ | _pending_ | _pending_ | _pending_ | _pending_ | Local Docker stack |
| `search_burst.js` | 100k notes / 300k links | 50 | _pending_ | _pending_ | _pending_ | _pending_ | _pending_ | GIN + `pg_trgm` |
| `path_graph_stress.js` | 100k notes / 300k links | 30 | _pending_ | _pending_ | _pending_ | _pending_ | _pending_ | Batched BFS + Kahn |

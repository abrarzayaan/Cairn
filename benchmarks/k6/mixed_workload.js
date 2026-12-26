import http from "k6/http";
import { check, sleep } from "k6";

// Run locally against docker-compose.prod.yml after `seed_scale_data`:
//   k6 run -e BASE_URL=http://localhost benchmarks/k6/mixed_workload.js

const BASE_URL = __ENV.BASE_URL || "http://localhost";
const SAMPLE_USER = __ENV.SAMPLE_USER || "scale_u_000001";
const SAMPLE_SLUG = __ENV.SAMPLE_SLUG || "";
const TERMS = ["postgresql", "indexing", "redis", "fastapi", "distributed", "caching", "raft", "oauth"];

export const options = {
  stages: [
    { duration: "20s", target: 25 },
    { duration: "60s", target: 100 },
    { duration: "30s", target: 200 },
    { duration: "20s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.005"],
    http_req_duration: ["p(95)<120", "p(99)<250"],
  },
};

export default function () {
  const roll = Math.random();

  if (roll < 0.25) {
    // Home feed (hits Redis cache for anonymous traffic)
    const res = http.get(`${BASE_URL}/api/v1/home`, { tags: { endpoint: "home" } });
    check(res, { "home 200": (r) => r.status === 200 });
  } else if (roll < 0.55) {
    // Search (Postgres weighted FTS + trigram)
    const term = TERMS[Math.floor(Math.random() * TERMS.length)];
    const res = http.get(`${BASE_URL}/api/v1/search?q=${term}&limit=20`, {
      tags: { endpoint: "search" },
    });
    check(res, { "search 200": (r) => r.status === 200 });
  } else if (roll < 0.75) {
    // Profile (cursor-paginated, batched wikilink redaction)
    const res = http.get(`${BASE_URL}/api/v1/users/${SAMPLE_USER}/profile?limit=20`, {
      tags: { endpoint: "profile" },
    });
    check(res, { "profile 200|404": (r) => r.status === 200 || r.status === 404 });
  } else if (roll < 0.90 && SAMPLE_SLUG) {
    // Public note read (with ETag support)
    const res = http.get(`${BASE_URL}/api/v1/notes/by-slug/${SAMPLE_USER}/${SAMPLE_SLUG}`, {
      tags: { endpoint: "note_read" },
    });
    check(res, { "note 200|304": (r) => r.status === 200 || r.status === 304 });
  } else {
    // Books listing (keyset pagination)
    const res = http.get(`${BASE_URL}/api/v1/books?limit=20`, {
      tags: { endpoint: "books" },
    });
    check(res, { "books 200": (r) => r.status === 200 });
  }

  sleep(0.1);
}

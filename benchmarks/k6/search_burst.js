import http from "k6/http";
import { check } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://localhost";
const QUERIES = [
  "postgresql indexing",
  "postgrs",
  "redis cache",
  "fastapi oauth",
  "distributed raft",
  "kubernetes networking",
  "concurrency rust",
  "btree gin",
];

export const options = {
  vus: 50,
  duration: "45s",
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<150", "p(99)<300"],
  },
};

export default function () {
  const q = encodeURIComponent(QUERIES[Math.floor(Math.random() * QUERIES.length)]);
  const res = http.get(`${BASE_URL}/api/v1/search?q=${q}&limit=20`);
  check(res, { "search 200 or 429": (r) => r.status === 200 || r.status === 429 });
}

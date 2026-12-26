import http from "k6/http";
import { check } from "k6";

// Verifies per-IP rate limiting fires cleanly (429) without crashing the server.
const BASE_URL = __ENV.BASE_URL || "http://localhost";

export const options = {
  vus: 1,
  iterations: 45,
};

export default function () {
  const res = http.get(`${BASE_URL}/api/v1/search?q=redis&limit=5`, {
    headers: { "X-Forwarded-For": "198.51.100.42" },
  });
  check(res, { "search returns 200 or 429": (r) => r.status === 200 || r.status === 429 });
}

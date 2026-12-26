import http from "k6/http";
import { check, sleep } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://localhost";
const NOTE_ID = __ENV.NOTE_ID || "1";

export const options = {
  vus: 30,
  duration: "30s",
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<120"],
  },
};

export default function () {
  const res = http.get(`${BASE_URL}/api/v1/notes/${NOTE_ID}/path`);
  check(res, { "path 200|404": (r) => r.status === 200 || r.status === 404 });
  sleep(0.1);
}

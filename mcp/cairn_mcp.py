#!/usr/bin/env python3
"""Cairn MCP Server (JSON-RPC 2.0 over stdio).

Connects Cursor, Claude Code, Antigravity, or Gemini CLI directly to Cairn's
REST API using a scoped Personal Access Token (`crn_...`).

Required env vars:
  CAIRN_API_URL    e.g. http://localhost:8000 or https://cairn-api.onrender.com
  CAIRN_API_TOKEN  scoped token created in Cairn /settings
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any
from urllib.parse import quote

import requests

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "cairn-mcp"
SERVER_VERSION = "1.0.0"
REQUEST_TIMEOUT = (3.0, 15.0)

TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_cairn",
        "description": "Search Cairn notes, books, and topics (respects token scopes and privacy).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query text."},
                "scope": {
                    "type": "string",
                    "enum": ["mine", "all"],
                    "default": "mine",
                    "description": "'mine' searches your desk; 'all' searches published notes.",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_note",
        "description": "Retrieve a single Cairn note by username and slug (includes Markdown & references).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "username": {"type": "string"},
                "slug": {"type": "string"},
            },
            "required": ["username", "slug"],
        },
    },
    {
        "name": "get_reading_path",
        "description": "Compute the topological prerequisite reading order for a Cairn note.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "username": {"type": "string"},
                "slug": {"type": "string"},
            },
            "required": ["username", "slug"],
        },
    },
    {
        "name": "list_books",
        "description": "List books on your Cairn desk or globally published books.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "enum": ["mine", "all"], "default": "mine"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            },
        },
    },
    {
        "name": "save_note",
        "description": "Create or update a Cairn note (requires write:notes scope).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "note_id": {
                    "type": "integer",
                    "description": "Provide to update an existing note.",
                },
                "title": {"type": "string"},
                "content_md": {"type": "string"},
                "visibility": {
                    "type": "string",
                    "enum": ["private", "public"],
                    "default": "private",
                },
                "is_published": {"type": "boolean", "default": False},
                "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
                "book_id": {"type": "integer"},
                "expected_version": {
                    "type": "integer",
                    "description": "Optimistic locking version when updating an existing note.",
                },
            },
            "required": ["title", "content_md"],
        },
    },
    {
        "name": "add_reference",
        "description": "Attach an external video, image, or documentation reference URL to an owned note.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "note_id": {"type": "integer"},
                "url": {"type": "string"},
                "title": {"type": "string", "default": ""},
                "ref_type": {"type": "string", "enum": ["video", "image", "link"]},
            },
            "required": ["note_id", "url"],
        },
    },
]

RESOURCES: list[dict[str, Any]] = [
    {
        "uri": "cairn://desk/books",
        "name": "My Cairn Books",
        "description": "List of documentation books on your authenticated Cairn desk.",
        "mimeType": "application/json",
    }
]

RESOURCE_TEMPLATES: list[dict[str, Any]] = [
    {
        "uriTemplate": "cairn://note/{username}/{slug}",
        "name": "Cairn Note",
        "description": "Read a visible Cairn note in Markdown format.",
        "mimeType": "application/json",
    }
]


class CairnApiClient:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.token = token.strip()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        resp = requests.request(
            method,
            f"{self.base_url}{path}",
            headers=self._headers(),
            params=params,
            json=payload,
            timeout=REQUEST_TIMEOUT,
        )
        if not resp.ok:
            try:
                body = resp.json()
                err = body.get("detail", body)
                msg = err.get("error", {}).get("message") if isinstance(err, dict) else str(err)
            except Exception:
                msg = resp.text[:300]
            raise RuntimeError(f"Cairn API {resp.status_code}: {msg}")
        return resp.json()

    def call_tool(self, name: str, args: dict[str, Any]) -> Any:
        if name == "search_cairn":
            return self.request(
                "GET",
                "/api/v1/search",
                params={
                    "q": args.get("query", ""),
                    "scope": args.get("scope", "mine"),
                    "limit": args.get("limit", 10),
                },
            )
        if name == "get_note":
            u = quote(str(args["username"]), safe="")
            s = quote(str(args["slug"]), safe="")
            return self.request("GET", f"/api/v1/notes/by-slug/{u}/{s}")
        if name == "get_reading_path":
            u = quote(str(args["username"]), safe="")
            s = quote(str(args["slug"]), safe="")
            return self.request("GET", f"/api/v1/notes/by-slug/{u}/{s}/path")
        if name == "list_books":
            if args.get("scope", "mine") == "mine":
                return self.request("GET", "/api/v1/books/mine")
            return self.request("GET", "/api/v1/books", params={"limit": args.get("limit", 20)})
        if name == "save_note":
            body: dict[str, Any] = {
                "title": args["title"],
                "content_md": args["content_md"],
                "visibility": args.get("visibility", "private"),
                "is_published": bool(args.get("is_published", False)),
                "tags": args.get("tags", []),
            }
            if "book_id" in args and args["book_id"] is not None:
                body["book_id"] = int(args["book_id"])
            if args.get("note_id") is not None:
                if args.get("expected_version") is not None:
                    body["expected_version"] = int(args["expected_version"])
                return self.request("PATCH", f"/api/v1/notes/{int(args['note_id'])}", payload=body)
            return self.request("POST", "/api/v1/notes", payload=body)
        if name == "add_reference":
            note_id = int(args["note_id"])
            current = self.request("GET", f"/api/v1/notes/{note_id}")
            refs = [
                {"title": r.get("title", ""), "url": r["url"], "ref_type": r.get("ref_type")}
                for r in current.get("references", [])
            ]
            new_ref: dict[str, Any] = {"title": args.get("title", ""), "url": args["url"]}
            if args.get("ref_type"):
                new_ref["ref_type"] = args["ref_type"]
            refs.append(new_ref)
            return self.request(
                "PATCH",
                f"/api/v1/notes/{note_id}",
                payload={"references": refs, "expected_version": current.get("version")},
            )
        raise ValueError(f"Unknown tool: {name}")

    def read_resource(self, uri: str) -> Any:
        if uri == "cairn://desk/books":
            return self.request("GET", "/api/v1/books/mine")
        if uri.startswith("cairn://note/"):
            rest = uri[len("cairn://note/") :]
            parts = rest.split("/", 1)
            if len(parts) != 2 or not parts[0] or not parts[1]:
                raise ValueError(f"Invalid note URI: {uri}")
            u = quote(parts[0], safe="")
            s = quote(parts[1], safe="")
            return self.request("GET", f"/api/v1/notes/by-slug/{u}/{s}")
        raise ValueError(f"Unknown resource URI: {uri}")


def handle_jsonrpc(msg: dict[str, Any], client: CairnApiClient) -> dict[str, Any] | None:
    """Process one MCP JSON-RPC 2.0 request and return a response dict (None for notifications)."""
    method = msg.get("method", "")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None

    try:
        if method == "initialize":
            result: Any = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            data = client.call_tool(params.get("name", ""), params.get("arguments") or {})
            result = {
                "content": [{"type": "text", "text": json.dumps(data, indent=2, default=str)}],
                "isError": False,
            }
        elif method == "resources/list":
            result = {"resources": RESOURCES}
        elif method == "resources/templates/list":
            result = {"resourceTemplates": RESOURCE_TEMPLATES}
        elif method == "resources/read":
            uri = str(params.get("uri", ""))
            data = client.read_resource(uri)
            result = {
                "contents": [
                    {
                        "uri": uri,
                        "mimeType": "application/json",
                        "text": json.dumps(data, indent=2, default=str),
                    }
                ]
            }
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as exc:
        if method == "tools/call":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32000, "message": str(exc)},
        }


def main() -> None:
    base_url = os.environ.get("CAIRN_API_URL", "http://localhost:8000").strip()
    token = os.environ.get("CAIRN_API_TOKEN", "").strip()
    if not token:
        print("CAIRN_API_TOKEN is required (create one in Cairn /settings).", file=sys.stderr)
        sys.exit(1)

    client = CairnApiClient(base_url, token)
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            continue
        response = handle_jsonrpc(msg, client)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()

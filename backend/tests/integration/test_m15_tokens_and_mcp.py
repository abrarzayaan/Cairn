import importlib.util
import json
from datetime import timedelta
from pathlib import Path

import pytest
from django.db import connection
from django.utils import timezone

from apps.accounts.models import ApiToken, User
from apps.accounts.tokens import create_api_token, hash_raw_token
from apps.notes.services.notes import create_note


def _login(api_client, client, user) -> str:
    client.force_login(user)
    session_cookie = client.cookies["sessionid"].value
    connection.close()
    api_client.cookies.set("sessionid", session_cookie)
    me_res = api_client.get("/api/v1/auth/me")
    assert me_res.status_code == 200
    csrf = api_client.cookies.get("csrftoken")
    assert csrf
    return csrf


def _load_mcp_module():
    mcp_path = Path(__file__).resolve().parents[3] / "mcp" / "cairn_mcp.py"
    spec = importlib.util.spec_from_file_location("cairn_mcp", mcp_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.django_db(transaction=True)
def test_api_token_crud_hashing_and_session_only(api_client, client):
    """Raw tokens are shown once, hashed in DB, and token management forbids PAT auth."""
    alice = User.objects.create_user(username="pat_alice", github_id=9801)
    csrf = _login(api_client, client, alice)

    create_res = api_client.post(
        "/api/v1/auth/tokens",
        headers={"X-CSRFToken": csrf},
        json={"name": "Cursor", "scopes": ["read:notes", "read:search"], "expires_in_days": 30},
    )
    assert create_res.status_code == 201
    data = create_res.json()
    raw_token = data["token"]
    assert raw_token.startswith("crn_")

    # DB stores SHA-256 hash only, never raw token
    db_tok = ApiToken.objects.get(pk=data["id"])
    assert db_tok.token_hash == hash_raw_token(raw_token)
    assert db_tok.token_hash != raw_token

    # List never exposes token or hash
    list_res = api_client.get("/api/v1/auth/tokens")
    assert list_res.status_code == 200
    assert len(list_res.json()) == 1
    assert "token" not in list_res.json()[0]
    assert "token_hash" not in list_res.json()[0]

    # Clear cookies; PAT cannot manage tokens or sensitive account endpoints (session_required 403)
    api_client.cookies.clear()
    pat_headers = {"Authorization": f"Bearer {raw_token}"}
    assert api_client.get("/api/v1/auth/tokens", headers=pat_headers).status_code == 403
    assert (
        api_client.post(
            "/api/v1/auth/tokens",
            headers=pat_headers,
            json={"name": "Escalated", "scopes": ["write:notes"]},
        ).status_code
        == 403
    )
    assert (
        api_client.post(
            "/api/v1/auth/bio", headers=pat_headers, json={"bio": "PAT bio"}
        ).status_code
        == 403
    )
    assert api_client.post("/api/v1/auth/logout-all", headers=pat_headers).status_code == 403
    assert api_client.get("/api/v1/auth/export", headers=pat_headers).status_code == 403
    assert api_client.post("/api/v1/auth/export/jobs", headers=pat_headers).status_code == 403

    # Browser session revokes token -> immediate 401
    csrf = _login(api_client, client, alice)
    rev_res = api_client.delete(f"/api/v1/auth/tokens/{data['id']}", headers={"X-CSRFToken": csrf})
    assert rev_res.status_code == 200

    api_client.cookies.clear()
    assert api_client.get("/api/v1/notes/mine", headers=pat_headers).status_code == 401


@pytest.mark.django_db(transaction=True)
def test_pat_scope_isolation_expiry_and_private_404(api_client):
    """PAT enforces scopes, expiry, zero-CSRF writes, and private note 404 boundaries."""
    alice = User.objects.create_user(username="scope_alice", github_id=9802)
    bob = User.objects.create_user(username="scope_bob", github_id=9803)
    bob_priv = create_note(bob, title="Bob Secret", content_md="Hidden", visibility="private")
    create_note(
        alice, title="Alice Public", content_md="Visible", visibility="public", is_published=True
    )

    ro_tok, ro_raw = create_api_token(alice, name="RO", scopes=["read:notes"])
    rw_tok, rw_raw = create_api_token(
        alice, name="RW", scopes=["read:notes", "read:search", "write:notes"]
    )
    exp_tok, exp_raw = create_api_token(alice, name="EXP", scopes=["read:notes"])
    ApiToken.objects.filter(pk=exp_tok.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    connection.close()

    ro_headers = {"Authorization": f"Bearer {ro_raw}"}
    rw_headers = {"Authorization": f"Bearer {rw_raw}"}

    # Read-only token can read own notes, forbidden on search and write
    assert api_client.get("/api/v1/notes/mine", headers=ro_headers).status_code == 200
    assert api_client.get("/api/v1/search?q=Alice", headers=ro_headers).status_code == 403
    assert (
        api_client.post("/api/v1/notes", headers=ro_headers, json={"title": "Denied"}).status_code
        == 403
    )

    # Write-scoped PAT creates note cleanly WITHOUT CSRF cookie or header
    created = api_client.post(
        "/api/v1/notes",
        headers=rw_headers,
        json={"title": "MCP Note", "content_md": "Created via PAT", "visibility": "private"},
    )
    assert created.status_code == 201

    # Private note of another user strictly returns 404 even with full PAT scopes
    assert (
        api_client.get(
            f"/api/v1/notes/by-slug/{bob.username}/{bob_priv.slug}", headers=rw_headers
        ).status_code
        == 404
    )

    # Expired & invalid tokens return 401
    assert (
        api_client.get(
            "/api/v1/notes/mine", headers={"Authorization": f"Bearer {exp_raw}"}
        ).status_code
        == 401
    )
    assert (
        api_client.get(
            "/api/v1/notes/mine", headers={"Authorization": "Bearer crn_invalid_token_xyz"}
        ).status_code
        == 401
    )


@pytest.mark.django_db(transaction=True)
def test_cairn_mcp_jsonrpc_tools_and_resources(api_client):
    """cairn-mcp JSON-RPC handler executes tools/resources against Cairn API with PAT auth."""
    alice = User.objects.create_user(username="mcp_alice", github_id=9804)
    bob = User.objects.create_user(username="mcp_bob", github_id=9805)
    bob_priv = create_note(bob, title="Bob Hidden", content_md="Secret", visibility="private")
    _, raw_token = create_api_token(
        alice,
        name="MCP Test",
        scopes=["read:notes", "read:search", "write:notes"],
    )
    connection.close()

    mcp = _load_mcp_module()

    class _TestBridge(mcp.CairnApiClient):
        def request(self, method, path, *, params=None, payload=None):
            res = api_client.request(
                method, path, headers=self._headers(), params=params, json=payload
            )
            if not res.ok if hasattr(res, "ok") else res.status_code >= 400:
                raise RuntimeError(f"Cairn API {res.status_code}: {res.text}")
            return res.json()

    bridge = _TestBridge("http://testserver", raw_token)

    init_res = mcp.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, bridge)
    assert init_res["result"]["serverInfo"]["name"] == "cairn-mcp"

    tools_res = mcp.handle_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, bridge)
    tool_names = {t["name"] for t in tools_res["result"]["tools"]}
    assert {
        "search_cairn",
        "get_note",
        "get_reading_path",
        "list_books",
        "save_note",
        "add_reference",
    } == tool_names

    save_res = mcp.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "save_note",
                "arguments": {
                    "title": "Docker Fix",
                    "content_md": "Remember --forwarded-allow-ips",
                    "visibility": "private",
                    "tags": ["docker"],
                },
            },
        },
        bridge,
    )
    assert save_res["result"]["isError"] is False
    saved = json.loads(save_res["result"]["content"][0]["text"])

    ref_res = mcp.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "add_reference",
                "arguments": {
                    "note_id": saved["id"],
                    "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    "title": "Docker Deep Dive",
                },
            },
        },
        bridge,
    )
    assert ref_res["result"]["isError"] is False
    updated = json.loads(ref_res["result"]["content"][0]["text"])
    assert len(updated["references"]) == 1
    assert updated["references"][0]["ref_type"] == "video"

    # Reading Bob's private note over MCP fails with 404
    leak_res = mcp.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "get_note",
                "arguments": {"username": bob.username, "slug": bob_priv.slug},
            },
        },
        bridge,
    )
    assert leak_res["result"]["isError"] is True
    assert "404" in leak_res["result"]["content"][0]["text"]

    # Resource read works for own note
    res_read = mcp.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "resources/read",
            "params": {"uri": f"cairn://note/{alice.username}/{saved['slug']}"},
        },
        bridge,
    )
    assert "Docker Fix" in res_read["result"]["contents"][0]["text"]

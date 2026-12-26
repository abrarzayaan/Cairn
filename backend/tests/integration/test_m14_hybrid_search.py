import pytest
from django.db import connection

from apps.accounts.models import User
from apps.notes.models import NoteChunkEmbedding
from apps.notes.services.notes import create_note, update_note
from apps.search import embeddings, services
from apps.search.services import reciprocal_rank_fusion, search_notes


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


def test_chunk_note_text_cosine_and_rrf():
    """Chunking strips code fences & anchors title/tags; cosine and RRF rank accurately."""
    chunks = embeddings.chunk_note_text(
        "Postgres GIN",
        ["database", "indexing"],
        "Intro text.\n```sql\nSELECT 1;\n```\n" + ("word " * 400),
        max_chars=500,
        overlap=100,
    )
    assert len(chunks) >= 2
    assert "Postgres GIN" in chunks[0]
    assert "database, indexing" in chunks[0]
    assert "SELECT 1;" not in chunks[0]

    assert embeddings.cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert embeddings.cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert embeddings.cosine_similarity([1.0, 0.0], []) == 0.0

    fused = reciprocal_rank_fusion([[10, 20, 30], [20, 10, 40]], k=60)
    top_ids = [nid for nid, _ in fused]
    assert set(top_ids[:2]) == {10, 20}
    assert fused[0][1] == pytest.approx(fused[1][1])


@pytest.mark.django_db
def test_sync_note_embeddings_skips_unchanged_content(monkeypatch):
    """sync_note_embeddings caches by content_hash and avoids re-embedding unchanged notes."""
    alice = User.objects.create_user(username="emb_alice", github_id=9701)
    note = create_note(alice, title="Distributed Locks", content_md="Lease based locking.")

    calls = 0

    def fake_embed(texts: list[str]):
        nonlocal calls
        calls += 1
        return "mock", [[1.0, 0.0, 0.0] for _ in texts]

    monkeypatch.setenv("EMBEDDING_PROVIDER", "mock")
    monkeypatch.setattr(embeddings, "embed_texts", fake_embed)

    assert embeddings.sync_note_embeddings(note.id) == 1
    assert calls == 1
    assert NoteChunkEmbedding.objects.filter(note=note).count() == 1

    # Re-running with unchanged content skips embed_texts completely
    assert embeddings.sync_note_embeddings(note.id) == 0
    assert calls == 1

    # Editing content invalidates content_hash and triggers recomputation
    update_note(alice, note.id, content_md="Updated fencing token explanation.")
    assert embeddings.sync_note_embeddings(note.id) == 1
    assert calls == 2


@pytest.mark.django_db
def test_hybrid_search_rrf_and_private_vector_isolation(monkeypatch):
    """Hybrid vector search fuses semantic hits via RRF and never leaks private notes."""
    alice = User.objects.create_user(username="hyb_alice", github_id=9702)
    bob = User.objects.create_user(username="hyb_bob", github_id=9703)

    pub_semantic = create_note(
        alice,
        title="Redis Redlock",
        content_md="Lease expiry across independent nodes.",
        visibility="public",
        is_published=True,
    )
    pub_keyword = create_note(
        alice,
        title="Mutex Basics",
        content_md="Simple mutex lock primitive.",
        visibility="public",
        is_published=True,
    )
    priv_semantic = create_note(
        alice,
        title="Secret Fencing Note",
        content_md="Internal production token strategy.",
        visibility="private",
    )

    # Pre-seed embeddings directly: pub_semantic & priv_semantic match query vector [1,0]
    NoteChunkEmbedding.objects.create(
        note=pub_semantic,
        chunk_index=0,
        content_hash="h1",
        provider="mock",
        embedding_json=[0.95, 0.1],
    )
    NoteChunkEmbedding.objects.create(
        note=pub_keyword,
        chunk_index=0,
        content_hash="h2",
        provider="mock",
        embedding_json=[0.0, 1.0],
    )
    NoteChunkEmbedding.objects.create(
        note=priv_semantic,
        chunk_index=0,
        content_hash="h3",
        provider="mock",
        embedding_json=[1.0, 0.0],
    )

    monkeypatch.setattr(services, "embed_texts", lambda _texts: ("mock", [[1.0, 0.0]]))

    # Anonymous & Bob see published semantic + keyword hits, NEVER priv_semantic
    for viewer in (None, bob):
        res = search_notes(viewer, q="mutex")
        titles = [r["title"] for r in res["results"]]
        assert "Redis Redlock" in titles
        assert "Mutex Basics" in titles
        assert "Secret Fencing Note" not in titles

    # Owner searching scope=mine DOES see her private semantic match
    mine = search_notes(alice, q="mutex", scope="mine")
    mine_titles = [r["title"] for r in mine["results"]]
    assert "Secret Fencing Note" in mine_titles
    assert "Redis Redlock" in mine_titles


@pytest.mark.django_db(transaction=True)
def test_suggest_links_api_auth_csrf_and_privacy(api_client, client):
    """POST /api/v1/notes/suggest-links suggests only own unlinked notes."""
    alice = User.objects.create_user(username="sug_alice", github_id=9704)
    bob = User.objects.create_user(username="sug_bob", github_id=9705)

    create_note(
        alice,
        title="TCP Handshake",
        content_md="Three-way SYN SYN-ACK ACK networking basics.",
        tags=["networking"],
        visibility="public",
    )
    create_note(
        alice,
        title="Already Linked Topic",
        content_md="TCP networking sockets.",
        tags=["networking"],
        visibility="private",
    )
    create_note(
        bob,
        title="Bob Networking Secret",
        content_md="TCP handshake internals.",
        tags=["networking"],
        visibility="public",
        is_published=True,
    )
    connection.close()

    # Unauthenticated -> 401
    assert api_client.post("/api/v1/notes/suggest-links", json={"title": "HTTP"}).status_code == 401

    csrf = _login(api_client, client, alice)
    # Missing CSRF -> 403
    assert api_client.post("/api/v1/notes/suggest-links", json={"title": "HTTP"}).status_code == 403

    res = api_client.post(
        "/api/v1/notes/suggest-links",
        headers={"X-CSRFToken": csrf},
        json={
            "title": "HTTP/2 Networking",
            "content_md": "Builds over TCP sockets. See [[Already Linked Topic]].",
        },
    )
    assert res.status_code == 200
    items = res.json()
    titles = [item["title"] for item in items]
    assert "TCP Handshake" in titles
    assert "Already Linked Topic" not in titles
    assert "Bob Networking Secret" not in titles
    assert items[0]["link_type"] == "prereq"

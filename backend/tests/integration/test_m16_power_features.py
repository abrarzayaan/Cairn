import base64
import io
import zipfile

import pytest
from django.db import connection
from django.utils import timezone

from apps.accounts.models import User
from apps.notes.markdown import extract_recall_blocks, render_markdown
from apps.notes.models import Book, Note, NoteLink, RecallCard
from apps.notes.services.notes import create_note, update_note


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


def _make_zip_b64(entries: dict[str, bytes | str]) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.mark.django_db(transaction=True)
def test_knowledge_graph_privacy_layers_and_broken_links(api_client, client):
    """Graph enforces visible_notes_q, computes DAG layers, and redacts private targets."""
    alice = User.objects.create_user(username="graph_alice", github_id=9901)
    bob = User.objects.create_user(username="graph_bob", github_id=9902)
    banned = User.objects.create_user(username="graph_banned", github_id=9903, is_banned=True)

    tcp = create_note(
        alice, title="TCP", content_md="Transport", visibility="public", is_published=True
    )
    create_note(
        alice,
        title="HTTP",
        content_md="Requires [[prereq:TCP]] and [[Missing RFC]].",
        visibility="public",
        is_published=True,
    )
    secret = create_note(
        alice, title="Secret Vault Key", content_md="Top secret", visibility="private"
    )
    create_note(
        alice,
        title="TLS",
        content_md="Builds on [[prereq:Secret Vault Key]].",
        visibility="public",
        is_published=True,
    )
    connection.close()

    # Anonymous viewer: private note never leaks title, slug, or DB ID
    anon_res = api_client.get(f"/api/v1/users/{alice.username}/graph")
    assert anon_res.status_code == 200
    anon_data = anon_res.json()
    titles = {n["title"] for n in anon_data["nodes"]}
    assert "TCP" in titles
    assert "HTTP" in titles
    assert "TLS" in titles
    assert "Missing RFC" in titles
    assert "Secret Vault Key" not in titles
    assert secret.id not in {n["id"] for n in anon_data["nodes"]}
    assert secret.slug not in str(anon_data)
    assert f"note:{secret.id}" not in str(anon_data)
    assert f"private:{secret.id}" not in str(anon_data)

    by_title = {n["title"]: n for n in anon_data["nodes"]}
    assert by_title["TCP"]["layer"] == 0
    assert by_title["HTTP"]["layer"] >= 1
    assert anon_data["stats"]["missing_links"] == 1

    # Broken-link filter returns only HTTP + Missing RFC
    broken_res = api_client.get(f"/api/v1/users/{alice.username}/graph?broken_only=true")
    assert broken_res.status_code == 200
    broken_titles = {n["title"] for n in broken_res.json()["nodes"]}
    assert broken_titles == {"HTTP", "Missing RFC"}

    # Other signed-in user (Bob) still cannot see Alice's private note
    _login(api_client, client, bob)
    bob_res = api_client.get(f"/api/v1/users/{alice.username}/graph")
    assert bob_res.status_code == 200
    assert "Secret Vault Key" not in {n["title"] for n in bob_res.json()["nodes"]}

    # Owner (Alice) sees her own private note
    api_client.cookies.clear()
    _login(api_client, client, alice)
    owner_res = api_client.get(f"/api/v1/users/{alice.username}/graph")
    assert owner_res.status_code == 200
    assert owner_res.json()["is_self"] is True
    assert "Secret Vault Key" in {n["title"] for n in owner_res.json()["nodes"]}
    assert tcp.id in {n["id"] for n in owner_res.json()["nodes"]}

    # Banned / missing user returns 404
    assert api_client.get(f"/api/v1/users/{banned.username}/graph").status_code == 404
    assert api_client.get("/api/v1/users/nobody_exists_999/graph").status_code == 404


@pytest.mark.django_db(transaction=True)
def test_recall_markdown_parser_xss_sm2_and_prereq_queue_order(api_client, client):
    """Test :::recall sanitization, prerequisite-ordered queue, SM-2 scheduling, and 404 isolation."""
    # Fenced code examples must not be parsed as recall cards, and XSS must be escaped
    sample_md = (
        "```markdown\n"
        ":::recall\n"
        "Q: Inside code fence\n"
        "A: Should stay literal\n"
        ":::\n"
        "```\n\n"
        ":::recall\n"
        "Q: What is <script>alert(1)</script>?\n"
        "A: Escaped <img src=x onerror=alert(1)> safely.\n"
        ":::\n"
    )
    html, _ = render_markdown(sample_md)
    assert "<script>" not in html.lower()
    assert "<img" not in html.lower()
    assert "recall-block" in html
    extracted = extract_recall_blocks(sample_md)
    assert len(extracted) == 1
    assert "Inside code fence" not in extracted[0][0]

    alice = User.objects.create_user(username="rev_alice", github_id=9904)
    bob = User.objects.create_user(username="rev_bob", github_id=9905)

    # Create dependent note first, prerequisite second (reverse ID order) to verify topological sort
    advanced = create_note(
        alice,
        title="B-Tree Internals",
        content_md=(
            "Requires [[prereq:Disk Pages]].\n\n"
            ":::recall\nQ: Why do B-Trees minimize disk seeks?\nA: High branching factor keeps height low.\n:::"
        ),
        visibility="private",
    )
    foundations = create_note(
        alice,
        title="Disk Pages",
        content_md=(":::recall\nQ: Default PostgreSQL page size?\nA: 8 KB.\n:::"),
        visibility="private",
    )
    connection.close()

    csrf = _login(api_client, client, alice)
    summary = api_client.get("/api/v1/review/summary")
    assert summary.status_code == 200
    assert summary.json()["due_count"] == 2

    queue_res = api_client.get("/api/v1/review/queue")
    assert queue_res.status_code == 200
    cards = queue_res.json()["cards"]
    assert len(cards) == 2
    # Foundational prerequisite ("Disk Pages") MUST appear before dependent ("B-Tree Internals")
    assert cards[0]["note_id"] == foundations.id
    assert cards[1]["note_id"] == advanced.id
    assert "B-Tree Internals" in cards[0]["unlocks_titles"]

    first_card_id = cards[0]["id"]
    # Rate "good" -> rep=1, interval=1d; then make due again and rate "good" -> rep=2, interval=6d
    rate1 = api_client.post(
        f"/api/v1/review/cards/{first_card_id}/rate",
        headers={"X-CSRFToken": csrf},
        json={"rating": "good"},
    )
    assert rate1.status_code == 200
    assert rate1.json()["repetitions"] == 1
    assert rate1.json()["interval_days"] == 1

    RecallCard.objects.filter(pk=first_card_id).update(due_at=timezone.now())
    connection.close()
    rate2 = api_client.post(
        f"/api/v1/review/cards/{first_card_id}/rate",
        headers={"X-CSRFToken": csrf},
        json={"rating": "good"},
    )
    assert rate2.status_code == 200
    assert rate2.json()["repetitions"] == 2
    assert rate2.json()["interval_days"] == 6

    # Editing note keeps SM-2 progress for unchanged prompt
    update_note(
        alice,
        foundations.id,
        content_md="Updated prose.\n\n:::recall\nQ: Default PostgreSQL page size?\nA: 8 KB (8192 bytes).\n:::",
    )
    preserved = RecallCard.objects.get(pk=first_card_id)
    assert preserved.repetitions == 2
    assert preserved.interval_days == 6
    assert "8192" in preserved.answer

    # Rating "again" resets reps and increments lapses
    rate3 = api_client.post(
        f"/api/v1/review/cards/{first_card_id}/rate",
        headers={"X-CSRFToken": csrf},
        json={"rating": "again"},
    )
    assert rate3.status_code == 200
    assert rate3.json()["repetitions"] == 0
    assert rate3.json()["lapses"] == 1

    # Bob cannot access, rate, create, or delete Alice's recall cards (404 strictly)
    api_client.cookies.clear()
    bob_csrf = _login(api_client, client, bob)
    assert api_client.get(f"/api/v1/notes/{foundations.id}/recall-cards").status_code == 404
    assert (
        api_client.post(
            f"/api/v1/notes/{foundations.id}/recall-cards",
            headers={"X-CSRFToken": bob_csrf},
            json={"prompt": "Steal", "answer": "Nope"},
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            f"/api/v1/review/cards/{first_card_id}/rate",
            headers={"X-CSRFToken": bob_csrf},
            json={"rating": "good"},
        ).status_code
        == 404
    )
    assert (
        api_client.delete(
            f"/api/v1/review/cards/{first_card_id}",
            headers={"X-CSRFToken": bob_csrf},
        ).status_code
        == 404
    )


@pytest.mark.django_db(transaction=True)
def test_grounded_recall_card_drafting_never_autosaves(api_client, client):
    """Drafting cards extracts grounded Q&A from note text without mutating DB."""
    alice = User.objects.create_user(username="draft_alice", github_id=9906)
    csrf = _login(api_client, client, alice)

    res = api_client.post(
        "/api/v1/notes/draft-recall-cards",
        headers={"X-CSRFToken": csrf},
        json={
            "title": "PostgreSQL MVCC",
            "content_md": (
                "- **MVCC**: Multi-Version Concurrency Control lets readers see a consistent snapshot without blocking writers.\n\n"
                "## Why VACUUM matters\n"
                "Dead tuple versions remain on disk until VACUUM reclaims space and prevents transaction ID wraparound.\n"
            ),
            "count": 3,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["provider"] == "grounded-extract"
    assert len(body["cards"]) >= 2
    assert RecallCard.objects.filter(author=alice).count() == 0


@pytest.mark.django_db(transaction=True)
def test_markdown_zip_importer_preview_commit_and_wikilinks(api_client, client):
    """ZIP importer previews safely, blocks traversal/images, and resolves batch wikilinks."""
    alice = User.objects.create_user(username="imp_alice", github_id=9907)
    csrf = _login(api_client, client, alice)

    zip_b64 = _make_zip_b64(
        {
            "Distributed Systems/01-raft.md": (
                "---\n"
                "title: Raft Consensus\n"
                "tags: [distributed, consensus]\n"
                "---\n\n"
                "Compare with [[02-paxos]] and see ![[diagram.png]].\n"
            ),
            "Distributed Systems/02-paxos.md": (
                "---\n"
                "title: Paxos Basics\n"
                "---\n\n"
                "Read [[prereq:01-raft]] first.\n\n"
                ":::recall\nQ: What does a Paxos quorum guarantee?\nA: Any two quorums intersect in at least one acceptor.\n:::\n"
            ),
            "../escape.md": "# Should be rejected",
            "assets/photo.png": b"\x89PNG\r\n\x1a\n",
        }
    )

    # 1. Dry-run preview must not touch database
    preview_res = api_client.post(
        "/api/v1/import/markdown",
        headers={"X-CSRFToken": csrf},
        json={
            "zip_base64": zip_b64,
            "dry_run": True,
            "default_visibility": "private",
            "create_books": True,
            "on_conflict": "rename",
        },
    )
    assert preview_res.status_code == 200
    p_data = preview_res.json()
    assert p_data["dry_run"] is True
    assert p_data["created_count"] == 2
    assert p_data["books_to_create"] == ["Distributed Systems"]
    assert p_data["resolved_links"] == 2
    assert Note.objects.filter(author=alice).count() == 0
    assert Book.objects.filter(author=alice).count() == 0

    # 2. Commit import atomically
    commit_res = api_client.post(
        "/api/v1/import/markdown",
        headers={"X-CSRFToken": csrf},
        json={
            "zip_base64": zip_b64,
            "dry_run": False,
            "default_visibility": "private",
            "create_books": True,
            "on_conflict": "rename",
        },
    )
    assert commit_res.status_code == 200
    c_data = commit_res.json()
    assert c_data["dry_run"] is False
    assert c_data["created_count"] == 2
    assert len(c_data["books_created"]) == 1

    raft = Note.objects.get(author=alice, title="Raft Consensus")
    paxos = Note.objects.get(author=alice, title="Paxos Basics")
    assert raft.book is not None and raft.book.title == "Distributed Systems"
    assert paxos.book_id == raft.book_id
    assert "<img" not in raft.content_html.lower()
    assert "[attachment: diagram.png]" in raft.content_md

    # Both forward (raft -> paxos) and prerequisite (paxos -> raft) links resolved in DB
    assert NoteLink.objects.filter(source=raft, target=paxos).exists()
    assert NoteLink.objects.filter(source=paxos, target=raft, link_type="prereq").exists()
    assert RecallCard.objects.filter(note=paxos, author=alice).count() == 1

    # 3. Re-importing with on_conflict="skip" skips both existing titles cleanly
    skip_res = api_client.post(
        "/api/v1/import/markdown",
        headers={"X-CSRFToken": csrf},
        json={
            "zip_base64": zip_b64,
            "dry_run": False,
            "default_visibility": "private",
            "create_books": True,
            "on_conflict": "skip",
        },
    )
    assert skip_res.status_code == 200
    assert skip_res.json()["created_count"] == 0
    assert Note.objects.filter(author=alice).count() == 2


@pytest.mark.django_db(transaction=True)
def test_quick_capture_new_note_and_scratchpad_append(api_client, client):
    """Quick capture supports new private notes and atomic Scratchpad appending with refs."""
    # Unauthenticated -> 401
    assert (
        api_client.post(
            "/api/v1/notes/quick-capture",
            json={"mode": "scratchpad", "content_md": "anon"},
        ).status_code
        == 401
    )

    alice = User.objects.create_user(username="cap_alice", github_id=9908)
    csrf = _login(api_client, client, alice)

    # Missing CSRF -> 403
    assert (
        api_client.post(
            "/api/v1/notes/quick-capture",
            json={"mode": "scratchpad", "content_md": "no csrf"},
        ).status_code
        == 403
    )

    # First scratchpad capture creates "Scratchpad" with reference
    res1 = api_client.post(
        "/api/v1/notes/quick-capture",
        headers={"X-CSRFToken": csrf},
        json={
            "mode": "scratchpad",
            "title": "Nginx timeout",
            "content_md": "Set proxy_read_timeout 120s;",
            "reference_url": "https://nginx.org/en/docs/",
            "reference_title": "Nginx Docs",
        },
    )
    assert res1.status_code == 201
    assert res1.json()["title"] == "Scratchpad"

    # Second scratchpad capture appends to the SAME note and preserves earlier ref
    res2 = api_client.post(
        "/api/v1/notes/quick-capture",
        headers={"X-CSRFToken": csrf},
        json={
            "mode": "scratchpad",
            "title": "Second snippet",
            "content_md": "Check ulimit -n",
        },
    )
    assert res2.status_code == 201
    assert res2.json()["id"] == res1.json()["id"]
    scratchpad = Note.objects.prefetch_related("references").get(pk=res1.json()["id"])
    assert "Nginx timeout" in scratchpad.content_md
    assert "Second snippet" in scratchpad.content_md
    assert scratchpad.references.count() == 1

    # New private note capture
    res3 = api_client.post(
        "/api/v1/notes/quick-capture",
        headers={"X-CSRFToken": csrf},
        json={
            "mode": "note",
            "title": "Redis Eviction Policy",
            "content_md": "Use allkeys-lru for pure caches.",
            "tags": ["redis"],
        },
    )
    assert res3.status_code == 201
    assert res3.json()["visibility"] == "private"
    assert res3.json()["title"] == "Redis Eviction Policy"


@pytest.mark.django_db(transaction=True)
def test_user_activity_calendar_privacy_and_history(api_client, client):
    """Activity history exposes binary active dates and never leaks private-only dates."""
    from datetime import timedelta

    alice = User.objects.create_user(username="act_alice", github_id=9909)
    bob = User.objects.create_user(username="act_bob", github_id=9910)
    banned = User.objects.create_user(username="act_banned", github_id=9911, is_banned=True)

    pub_note = create_note(
        alice,
        title="Public Architecture",
        content_md="Shared design note",
        visibility="public",
        is_published=True,
    )
    priv_note = create_note(
        alice,
        title="Private Diary",
        content_md="Secret thoughts",
        visibility="private",
    )

    # Put private note on a distinct past date so we can verify zero date-oracle leak
    past_dt = timezone.now() - timedelta(days=5)
    Note.objects.filter(pk=priv_note.pk).update(created_at=past_dt, updated_at=past_dt)
    priv_note.revisions.update(created_at=past_dt)
    priv_date_str = timezone.localdate(past_dt).isoformat()
    pub_date_str = timezone.localdate(pub_note.created_at).isoformat()
    connection.close()

    # Anonymous viewer sees public date, NEVER private-only date or private title
    anon_res = api_client.get(f"/api/v1/users/{alice.username}/activity")
    assert anon_res.status_code == 200
    anon_days = {d["date"]: d["items"] for d in anon_res.json()["active_days"]}
    assert pub_date_str in anon_days
    assert priv_date_str not in anon_days
    assert "Private Diary" not in str(anon_res.json())

    # Bob also cannot see Alice's private-only active day
    _login(api_client, client, bob)
    bob_res = api_client.get(f"/api/v1/users/{alice.username}/activity")
    assert bob_res.status_code == 200
    assert priv_date_str not in {d["date"] for d in bob_res.json()["active_days"]}

    # Owner Alice sees BOTH dates with their per-day history notes
    api_client.cookies.clear()
    _login(api_client, client, alice)
    owner_res = api_client.get(f"/api/v1/users/{alice.username}/activity")
    assert owner_res.status_code == 200
    owner_days = {d["date"]: d["items"] for d in owner_res.json()["active_days"]}
    assert pub_date_str in owner_days
    assert priv_date_str in owner_days
    assert any(i["title"] == "Private Diary" for i in owner_days[priv_date_str])

    # Banned / missing user -> 404
    assert api_client.get(f"/api/v1/users/{banned.username}/activity").status_code == 404
    assert api_client.get("/api/v1/users/no_such_user_999/activity").status_code == 404

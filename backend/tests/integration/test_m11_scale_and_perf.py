import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import override_settings
from starlette.requests import Request

from api.rate_limit import get_client_ip, search_rate_limiter
from apps.accounts.models import User
from apps.moderation.services import hide_note, unhide_note
from apps.notes.models import Book, Note, NoteRevision
from apps.notes.services.books import create_book, create_category
from apps.notes.services.links import get_link_statuses
from apps.notes.services.notes import create_note, delete_note, update_note
from apps.search.services import get_home_feed, get_user_profile, search_notes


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


@pytest.mark.django_db
def test_query_count_ceilings_zero_n_plus_one(django_assert_max_num_queries):
    """Hot read paths stay bounded and avoid per-note N+1 queries."""
    cache.clear()
    alice = User.objects.create_user(username="scale_alice", github_id=9501)
    cat = create_category(alice, name="Systems")
    book = create_book(
        alice,
        title="Kernel Internals",
        category_id=cat.id,
        visibility="public",
        is_published=True,
    )
    create_note(alice, title="Private Secret Target", content_md="Secret", visibility="private")
    create_note(
        alice,
        title="Public Target",
        content_md="Public",
        visibility="public",
        is_published=True,
    )

    for i in range(12):
        create_note(
            alice,
            title=f"Chapter Note {i}",
            content_md="See [[prereq:Public Target]] and [[Private Secret Target]]",
            tags=["systems", "linux"],
            visibility="public",
            is_published=True,
            book_id=book.id,
            sequence=i + 1,
        )

    cache.clear()

    # 1. Cold home feed bounded queries; warm cache hit uses 0 DB queries
    with django_assert_max_num_queries(10):
        feed_cold = get_home_feed(None)
    assert len(feed_cold["recent_public"]) == 12
    assert "Private Secret Target" not in feed_cold["recent_public"][0]["snippet"]

    with django_assert_max_num_queries(0):
        feed_warm = get_home_feed(None)
    assert feed_warm["recent_public"][0]["id"] == feed_cold["recent_public"][0]["id"]

    # 2. Profile with 12 notes containing [[wikilinks]] uses batched redaction (no N+1)
    with django_assert_max_num_queries(9):
        profile = get_user_profile(None, alice.username)
    assert profile is not None
    assert len(profile["notes"]) == 13
    assert "Private Secret Target" not in profile["notes"][0]["snippet"]

    # 3. Search with 12+ notes containing [[wikilinks]] uses batched redaction
    with django_assert_max_num_queries(10):
        search_res = search_notes(None, q="")
    assert len(search_res["results"]) == 13

    # 4. Batched wikilink resolution for 15 refs in /render stays constant-query
    refs = [f"Chapter Note {i}" for i in range(12)] + [
        "Public Target",
        "Private Secret Target",
        f"{alice.username}/public-target",
    ]
    with django_assert_max_num_queries(4):
        statuses = get_link_statuses(alice, refs)
    assert statuses["Public Target"] == "resolved"
    assert statuses["Private Secret Target"] == "private"
    assert statuses[f"{alice.username}/public-target"] == "resolved"


@pytest.mark.django_db(transaction=True)
def test_optimistic_locking_version_conflict(api_client, client):
    """PATCH /api/v1/notes/{id} enforces expected_version and returns 409 on stale writes."""
    alice = User.objects.create_user(username="lock_alice", github_id=9502)
    csrf = _login(api_client, client, alice)

    create_res = api_client.post(
        "/api/v1/notes",
        headers={"X-CSRFToken": csrf},
        json={"title": "Concurrent Note", "content_md": "v1", "visibility": "private"},
    )
    assert create_res.status_code == 201
    note_data = create_res.json()
    assert note_data["version"] == 1

    # Valid expected_version=1 increments to 2
    ok_patch = api_client.patch(
        f"/api/v1/notes/{note_data['id']}",
        headers={"X-CSRFToken": csrf},
        json={"content_md": "v2", "expected_version": 1},
    )
    assert ok_patch.status_code == 200
    assert ok_patch.json()["version"] == 2

    # Stale expected_version=1 returns 409 Conflict and preserves v2
    conflict_patch = api_client.patch(
        f"/api/v1/notes/{note_data['id']}",
        headers={"X-CSRFToken": csrf},
        json={"content_md": "stale overwrite", "expected_version": 1},
    )
    assert conflict_patch.status_code == 409
    assert conflict_patch.json()["detail"]["error"]["code"] == "version_conflict"

    fresh = api_client.get(f"/api/v1/notes/{note_data['id']}")
    assert fresh.status_code == 200
    assert fresh.json()["content_md"] == "v2"


@pytest.mark.django_db(transaction=True)
def test_cursor_pagination_across_endpoints(api_client, client):
    """Keyset cursor pagination traverses all items cleanly without duplicates or skips."""
    search_rate_limiter.reset()
    alice = User.objects.create_user(username="cursor_alice", github_id=9503)
    cat = create_category(alice, name="Backend")
    for i in range(5):
        create_book(
            alice,
            title=f"Book {i}",
            category_id=cat.id,
            visibility="public",
            is_published=True,
        )
        create_note(
            alice,
            title=f"Note {i}",
            content_md=f"Body {i}",
            visibility="public",
            is_published=True,
        )
    connection.close()

    # Search cursor pagination
    s1 = api_client.get("/api/v1/search?limit=2").json()
    assert len(s1["results"]) == 2
    assert s1["next_cursor"]
    s2 = api_client.get(f"/api/v1/search?limit=2&cursor={s1['next_cursor']}").json()
    assert len(s2["results"]) == 2
    assert s2["next_cursor"]
    s3 = api_client.get(f"/api/v1/search?limit=2&cursor={s2['next_cursor']}").json()
    assert len(s3["results"]) == 1
    assert s3["next_cursor"] is None
    seen_ids = [r["id"] for page in (s1, s2, s3) for r in page["results"]]
    assert len(seen_ids) == len(set(seen_ids)) == 5

    # Profile cursor pagination
    p1 = api_client.get(f"/api/v1/users/{alice.username}/profile?limit=3").json()
    assert len(p1["notes"]) == 3
    assert p1["next_cursor"]
    p2 = api_client.get(
        f"/api/v1/users/{alice.username}/profile?limit=3&cursor={p1['next_cursor']}"
    ).json()
    assert len(p2["notes"]) == 2
    assert p2["next_cursor"] is None

    # Books X-Next-Cursor pagination
    b1 = api_client.get("/api/v1/books?limit=3")
    assert b1.status_code == 200
    assert len(b1.json()) == 3
    b_cursor = b1.headers.get("x-next-cursor")
    assert b_cursor
    b2 = api_client.get(f"/api/v1/books?limit=3&cursor={b_cursor}")
    assert b2.status_code == 200
    assert len(b2.json()) == 2
    assert "x-next-cursor" not in b2.headers

    # /notes/mine X-Next-Cursor pagination
    _login(api_client, client, alice)
    m1 = api_client.get("/api/v1/notes/mine?limit=3")
    assert m1.status_code == 200
    assert len(m1.json()) == 3
    m_cursor = m1.headers.get("x-next-cursor")
    assert m_cursor
    m2 = api_client.get(f"/api/v1/notes/mine?limit=3&cursor={m_cursor}")
    assert m2.status_code == 200
    assert len(m2.json()) == 2

    # Invalid cursor returns 400
    assert api_client.get("/api/v1/search?cursor=not-valid-cursor").status_code == 400
    assert api_client.get("/api/v1/books?cursor=not-valid-cursor").status_code == 400


@pytest.mark.django_db
def test_note_revision_retention_cap():
    """Updating content repeatedly caps stored NoteRevision rows at MAX_NOTE_REVISIONS."""
    alice = User.objects.create_user(username="rev_cap_alice", github_id=9504)
    with override_settings(MAX_NOTE_REVISIONS=3):
        note = create_note(alice, title="Capped Note", content_md="v1")
        for i in range(2, 7):
            update_note(alice, note.id, content_md=f"v{i}")

        revs = list(
            NoteRevision.objects.filter(note=note)
            .order_by("-created_at", "-id")
            .values_list("content_md", flat=True)
        )
        assert len(revs) == 3
        assert revs == ["v6", "v5", "v4"]


@pytest.mark.django_db
def test_denormalized_counters_and_rebuild_command():
    """Counters stay synchronized across operations and rebuild_derived_data restores drift."""
    alice = User.objects.create_user(username="cnt_alice", github_id=9505)
    cat = create_category(alice, name="Database")
    book = create_book(
        alice,
        title="Postgres Scaling",
        category_id=cat.id,
        visibility="public",
        is_published=True,
    )
    prereq = create_note(
        alice,
        title="B-Tree Basics",
        content_md="Foundation",
        visibility="public",
        is_published=True,
        book_id=book.id,
    )
    ch = create_note(
        alice,
        title="GIN Indexes",
        content_md="Needs [[prereq:B-Tree Basics]]",
        visibility="public",
        is_published=True,
        book_id=book.id,
    )

    book.refresh_from_db()
    ch.refresh_from_db()
    alice.refresh_from_db()
    assert book.chapter_count == 2
    assert book.published_chapter_count == 2
    assert ch.prereq_count == 1
    assert alice.public_note_count == 2
    assert alice.published_note_count == 2
    assert alice.public_book_count == 1
    assert alice.published_book_count == 1

    # Hiding a note updates counters immediately
    hide_note(ch, "Outdated")
    book.refresh_from_db()
    alice.refresh_from_db()
    assert book.chapter_count == 1
    assert alice.published_note_count == 1
    unhide_note(ch)

    # Deleting a note updates counters
    delete_note(alice, prereq.id)
    book.refresh_from_db()
    assert book.chapter_count == 1

    # Simulate counter drift, then run rebuild_derived_data
    Book.objects.filter(pk=book.id).update(chapter_count=99, published_chapter_count=99)
    Note.objects.filter(pk=ch.id).update(prereq_count=99)
    User.objects.filter(pk=alice.id).update(published_note_count=99, public_book_count=99)

    call_command("rebuild_derived_data", "--counters")
    book.refresh_from_db()
    ch.refresh_from_db()
    alice.refresh_from_db()
    assert book.chapter_count == 1
    assert book.published_chapter_count == 1
    assert ch.prereq_count == 1
    assert alice.published_note_count == 1
    assert alice.public_book_count == 1


@pytest.mark.django_db(transaction=True)
def test_etag_304_and_immediate_cache_invalidation(api_client):
    """Anonymous public notes emit ETag/304, but flipping private returns 404 even with ETag."""
    cache.clear()
    alice = User.objects.create_user(username="etag_alice", github_id=9506)
    note = create_note(
        alice,
        title="Cacheable Note",
        content_md="Public body",
        visibility="public",
        is_published=True,
    )
    connection.close()

    # Home feed cached
    assert len(get_home_feed(None)["recent_public"]) == 1

    res1 = api_client.get(f"/api/v1/notes/by-slug/{alice.username}/{note.slug}")
    assert res1.status_code == 200
    etag = res1.headers.get("etag")
    assert etag

    res304 = api_client.get(
        f"/api/v1/notes/by-slug/{alice.username}/{note.slug}",
        headers={"If-None-Match": etag},
    )
    assert res304.status_code == 304

    # Flip to private -> immediate 404 even with matching If-None-Match, and home cache invalidated
    update_note(alice, note.id, visibility="private")
    connection.close()

    res_priv = api_client.get(
        f"/api/v1/notes/by-slug/{alice.username}/{note.slug}",
        headers={"If-None-Match": etag},
    )
    assert res_priv.status_code == 404
    assert get_home_feed(None)["recent_public"] == []


def test_trusted_proxy_client_ip_extraction():
    """Trusted proxy extracts real client IP; untrusted peer cannot spoof X-Forwarded-For."""

    def _make_req(client_host: str, xff: str = "") -> Request:
        headers = [(b"x-forwarded-for", xff.encode("ascii"))] if xff else []
        return Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/api/v1/search",
                "headers": headers,
                "client": (client_host, 12345),
            }
        )

    # Trusted local proxy (127.0.0.1) + internal Docker hop (10.0.0.5) -> real client IP
    assert get_client_ip(_make_req("127.0.0.1", "203.0.113.10, 10.0.0.5")) == "203.0.113.10"

    # Untrusted direct client trying to spoof X-Forwarded-For -> ignored
    assert get_client_ip(_make_req("198.51.100.7", "1.2.3.4")) == "198.51.100.7"

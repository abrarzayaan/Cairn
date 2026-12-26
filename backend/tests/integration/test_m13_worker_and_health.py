import io
import zipfile
from datetime import timedelta

import pytest
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.db import connection
from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import User
from apps.core.worker import build_worker_settings
from apps.notes.models import NoteReference, NoteRevision
from apps.notes.services import reference_health
from apps.notes.services.maintenance import prune_old_revisions_and_sessions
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


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/metrics",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/internal",
        "http://192.168.1.10/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "ftp://93.184.216.34/file",
        "file:///etc/passwd",
        "javascript:alert(1)",
    ],
)
def test_validate_outbound_url_blocks_ssrf(url):
    """Reference health checker strictly blocks loopback, private, metadata, and non-HTTP URLs."""
    assert reference_health.validate_outbound_url(url) is False


def test_validate_outbound_url_allows_public_ip():
    assert reference_health.validate_outbound_url("https://93.184.216.34/guide") is True


def test_check_reference_url_health_statuses_and_redirect_ssrf(monkeypatch):
    """Handles 200, 405->GET fallback, 403/429 unchecked, 404 broken, and blocks SSRF redirects."""

    class _FakeResp:
        def __init__(self, status_code: int, location: str = ""):
            self.status_code = status_code
            self.headers = {"Location": location} if location else {}

        def close(self):
            pass

    monkeypatch.setattr(
        reference_health,
        "validate_outbound_url",
        lambda u: not u.startswith("http://127.0.0.1"),
    )

    # 405 HEAD falls back to GET 200 -> ok
    monkeypatch.setattr(reference_health.requests, "head", lambda *a, **kw: _FakeResp(405))
    monkeypatch.setattr(reference_health.requests, "get", lambda *a, **kw: _FakeResp(200))
    assert reference_health.check_reference_url_health("https://example.com/ok") == ("ok", 200)

    # 403 bot-block -> unchecked (avoids false broken badge)
    monkeypatch.setattr(reference_health.requests, "head", lambda *a, **kw: _FakeResp(403))
    assert reference_health.check_reference_url_health("https://example.com/waf") == (
        "unchecked",
        403,
    )

    # 404 -> broken
    monkeypatch.setattr(reference_health.requests, "head", lambda *a, **kw: _FakeResp(404))
    assert reference_health.check_reference_url_health("https://example.com/gone") == (
        "broken",
        404,
    )

    # Redirect to loopback -> blocked as unchecked
    monkeypatch.setattr(
        reference_health.requests,
        "head",
        lambda *a, **kw: _FakeResp(302, "http://127.0.0.1:8000/metrics"),
    )
    assert reference_health.check_reference_url_health("https://example.com/redir") == (
        "unchecked",
        None,
    )


@pytest.mark.django_db
def test_check_stale_references_dedup_and_preserve_on_update(monkeypatch):
    """Stale checker deduplicates URLs and update_note preserves health state for unchanged URLs."""
    alice = User.objects.create_user(username="ref_alice", github_id=9601)
    n1 = create_note(
        alice,
        title="Note One",
        references=[
            {"title": "Good", "url": "https://example.com/good"},
            {"title": "Dead", "url": "https://example.com/dead"},
        ],
    )
    create_note(
        alice,
        title="Note Two",
        references=[{"title": "Same Good", "url": "https://example.com/good"}],
    )

    checked_urls: list[str] = []

    def fake_check(url: str):
        checked_urls.append(url)
        if url.endswith("/dead"):
            return "broken", 404
        return "ok", 200

    monkeypatch.setattr(reference_health, "check_reference_url_health", fake_check)

    summary = reference_health.check_stale_references(batch_size=10)
    assert summary == {"checked": 3, "ok": 2, "broken": 1, "unchecked": 0}
    assert sorted(checked_urls) == ["https://example.com/dead", "https://example.com/good"]

    # Updating Note One keeping same URL preserves health_status
    update_note(
        alice,
        n1.id,
        references=[
            {"title": "Good Renamed", "url": "https://example.com/good"},
            {"title": "Dead", "url": "https://example.com/dead"},
            {"title": "New", "url": "https://example.com/new"},
        ],
    )
    statuses = dict(NoteReference.objects.filter(note=n1).values_list("url", "health_status"))
    assert statuses["https://example.com/good"] == "ok"
    assert statuses["https://example.com/dead"] == "broken"
    assert statuses["https://example.com/new"] == "unchecked"


@pytest.mark.django_db(transaction=True)
def test_async_export_jobs_owner_isolation_and_csrf(api_client, client):
    """Export jobs require auth+CSRF, return valid ZIP for owner, and return 404 to other users."""
    cache.clear()
    alice = User.objects.create_user(username="exp_job_alice", github_id=9602)
    bob = User.objects.create_user(username="exp_job_bob", github_id=9603)
    create_note(alice, title="Alice Secret", content_md="Top secret body", visibility="private")
    connection.close()

    # Unauthenticated -> 401
    assert api_client.post("/api/v1/auth/export/jobs").status_code == 401

    csrf = _login(api_client, client, alice)
    # Missing CSRF -> 403
    assert api_client.post("/api/v1/auth/export/jobs").status_code == 403

    # Owner creates job -> 202 ready (inline fallback when ENABLE_ARQ_WORKER=0)
    create_res = api_client.post("/api/v1/auth/export/jobs", headers={"X-CSRFToken": csrf})
    assert create_res.status_code == 202
    job = create_res.json()
    assert job["status"] == "ready"
    job_id = job["job_id"]

    status_res = api_client.get(f"/api/v1/auth/export/jobs/{job_id}")
    assert status_res.status_code == 200
    assert status_res.json()["status"] == "ready"

    dl_res = api_client.get(f"/api/v1/auth/export/jobs/{job_id}/download")
    assert dl_res.status_code == 200
    assert dl_res.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(dl_res.content), "r") as zf:
        assert "notes/alice-secret.md" in zf.namelist()

    # Non-owner gets 404 on both status and download
    _login(api_client, client, bob)
    assert api_client.get(f"/api/v1/auth/export/jobs/{job_id}").status_code == 404
    assert api_client.get(f"/api/v1/auth/export/jobs/{job_id}/download").status_code == 404


@pytest.mark.django_db
def test_prune_maintenance_and_worker_settings():
    """Maintenance task deletes expired sessions and trims excess revisions; ARQ config loads cleanly."""
    alice = User.objects.create_user(username="maint_alice", github_id=9604)
    note = create_note(alice, title="Many Revs", content_md="v0")
    for i in range(1, 6):
        NoteRevision.objects.create(note=note, title="Many Revs", content_md=f"v{i}")

    Session.objects.create(
        session_key="expired_key_1",
        session_data="abc",
        expire_date=timezone.now() - timedelta(days=1),
    )
    Session.objects.create(
        session_key="active_key_1",
        session_data="xyz",
        expire_date=timezone.now() + timedelta(days=7),
    )

    with override_settings(MAX_NOTE_REVISIONS=2):
        res = prune_old_revisions_and_sessions()

    assert res["expired_sessions_deleted"] == 1
    assert res["revisions_pruned"] == 4
    assert not Session.objects.filter(session_key="expired_key_1").exists()
    assert Session.objects.filter(session_key="active_key_1").exists()
    assert NoteRevision.objects.filter(note=note).count() == 2

    worker_cls = build_worker_settings()
    fn_names = {fn.__name__ for fn in worker_cls.functions}
    assert {
        "job_check_references_health",
        "job_generate_export_zip",
        "job_prune_maintenance",
        "job_generate_note_embeddings",
    }.issubset(fn_names)
    assert len(worker_cls.cron_jobs) == 2

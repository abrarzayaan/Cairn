import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.test import override_settings

from apps.accounts.models import User
from apps.core.metrics import metrics, normalize_route_label
from apps.notes.models import Note, NoteLink
from apps.search.services import get_home_feed
from config.db_router import PrimaryReplicaRouter, using_replica


def test_metrics_route_normalization():
    """Dynamic route segments collapse to low-cardinality Prometheus labels."""
    assert normalize_route_label("/api/v1/notes/42") == "/api/v1/notes/{id}"
    assert (
        normalize_route_label("/api/v1/notes/by-slug/alice/postgres-gin")
        == "/api/v1/notes/by-slug/{u}/{s}"
    )
    assert normalize_route_label("/api/v1/users/alice/profile") == "/api/v1/users/{u}/profile"
    assert (
        normalize_route_label("/api/v1/users/alice/ascii-avatar")
        == "/api/v1/users/{u}/ascii-avatar"
    )
    assert normalize_route_label("/api/v1/books/7/reorder") == "/api/v1/books/{id}/reorder"
    assert normalize_route_label("/api/v1/health") == "/api/v1/health"


@pytest.mark.django_db
def test_metrics_endpoint_auth_and_exposition(api_client):
    """GET /metrics enforces bearer token in production and exports Prometheus text format."""
    metrics.reset()
    cache.clear()

    # Trigger traffic + cache miss/hit
    api_client.get("/api/v1/health")
    get_home_feed(None)
    get_home_feed(None)

    # 1. Hidden (404) when DEBUG=False and METRICS_TOKEN is unset
    with override_settings(DEBUG=False, METRICS_TOKEN=""):
        assert api_client.get("/metrics").status_code == 404

    # 2. Protected (401) when METRICS_TOKEN is set and missing/invalid
    with override_settings(DEBUG=False, METRICS_TOKEN="secret-prom-token"):
        assert api_client.get("/metrics").status_code == 401
        bad = api_client.get("/metrics", headers={"Authorization": "Bearer wrong"})
        assert bad.status_code == 401

        ok = api_client.get("/metrics", headers={"Authorization": "Bearer secret-prom-token"})
        assert ok.status_code == 200
        assert "text/plain" in ok.headers["content-type"]
        body = ok.text
        assert "cairn_http_requests_total" in body
        assert 'path="/api/v1/health"' in body
        assert "cairn_http_request_duration_seconds_bucket" in body
        assert 'cairn_cache_misses_total{cache="home_feed"} 1' in body
        assert 'cairn_cache_hits_total{cache="home_feed"} 1' in body


def test_primary_replica_router_safety():
    """Writes and auth/session models stay on primary; only opt-in content reads use replica."""
    router = PrimaryReplicaRouter()

    # Without replica configured, everything uses default
    assert router.db_for_read(Note) == "default"
    with using_replica():
        assert router.db_for_read(Note) == "default"

    fake_dbs = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}, "replica": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
    with override_settings(DATABASES=fake_dbs):
        # Default outside context stays on primary
        assert router.db_for_read(Note) == "default"
        assert router.db_for_write(Note) == "default"
        assert router.allow_migrate("replica", "notes") is False
        assert router.allow_migrate("default", "notes") is True

        # Inside using_replica(), Note reads go to replica, User stays on primary
        with using_replica():
            assert router.db_for_read(Note) == "replica"
            assert router.db_for_write(Note) == "default"
            assert router.db_for_read(User) == "default"


@pytest.mark.django_db
def test_seed_scale_data_and_cleanup():
    """seed_scale_data creates synthetic users/notes/links cleanly and --cleanup removes them."""
    call_command(
        "seed_scale_data",
        "--users",
        "4",
        "--notes",
        "12",
        "--links",
        "20",
        "--books-per-user",
        "1",
        "--seed",
        "7",
    )
    assert User.objects.filter(username__startswith="scale_u_").count() == 4
    assert Note.objects.filter(author__username__startswith="scale_u_").count() == 12
    assert NoteLink.objects.filter(source__author__username__startswith="scale_u_").count() == 20

    call_command("seed_scale_data", "--cleanup")
    assert User.objects.filter(username__startswith="scale_u_").count() == 0
    assert Note.objects.filter(author__username__startswith="scale_u_").count() == 0

import asyncio
import json
import logging
import os
import sys
import uuid
from pathlib import Path
from typing import Any

from django.core.cache import cache

logger = logging.getLogger("cairn.worker")

EXPORT_JOB_TTL_SECONDS = 3600  # 1 hour
EXPORT_ZIP_MAX_BYTES = 25 * 1024 * 1024  # 25 MB safety cap
ASYNC_EXPORT_NOTE_THRESHOLD = 50
JOB_MAX_TRIES = 3


def _export_meta_key(user_id: int, job_id: str) -> str:
    return f"cairn:export_job:meta:{user_id}:{job_id}"


def _export_blob_key(user_id: int, job_id: str) -> str:
    return f"cairn:export_job:blob:{user_id}:{job_id}"


def get_export_job_meta(user_id: int, job_id: str) -> dict[str, Any] | None:
    """Fetch owner-scoped export job metadata from cache."""
    meta = cache.get(_export_meta_key(user_id, job_id))
    if not meta or meta.get("user_id") != user_id:
        return None
    return meta


def get_export_job_blob(user_id: int, job_id: str) -> bytes | None:
    """Fetch owner-scoped export ZIP bytes from cache."""
    meta = get_export_job_meta(user_id, job_id)
    if not meta or meta.get("status") != "ready":
        return None
    return cache.get(_export_blob_key(user_id, job_id))


def run_export_job_sync(user_id: int, job_id: str) -> dict[str, Any]:
    """Generate a Markdown ZIP export and store it in cache with TTL."""
    from apps.accounts.models import User
    from apps.accounts.services import export_user_notes_zip

    try:
        user = User.objects.get(pk=user_id, is_banned=False)
        zip_bytes = export_user_notes_zip(user)
        if len(zip_bytes) > EXPORT_ZIP_MAX_BYTES:
            raise ValueError("Export archive exceeds 25 MB limit.")

        filename = f"cairn-{user.username}-export.zip"
        meta = {
            "job_id": job_id,
            "user_id": user_id,
            "status": "ready",
            "filename": filename,
            "size_bytes": len(zip_bytes),
            "error": "",
        }
        cache.set(_export_blob_key(user_id, job_id), zip_bytes, EXPORT_JOB_TTL_SECONDS)
        cache.set(_export_meta_key(user_id, job_id), meta, EXPORT_JOB_TTL_SECONDS)
        return meta
    except Exception as exc:
        meta = {
            "job_id": job_id,
            "user_id": user_id,
            "status": "failed",
            "filename": "",
            "size_bytes": 0,
            "error": "Export generation failed.",
        }
        cache.set(_export_meta_key(user_id, job_id), meta, EXPORT_JOB_TTL_SECONDS)
        logger.error(json.dumps({"event": "export_job_failed", "job_id": job_id, "error": str(exc)}))
        raise


def _log_dead_letter(job_name: str, job_try: int, exc: Exception) -> None:
    logger.error(
        json.dumps(
            {
                "event": "worker_dead_letter",
                "job": job_name,
                "attempt": job_try,
                "error_type": type(exc).__name__,
                "error": str(exc)[:300],
            }
        )
    )


def _ensure_django_setup() -> None:
    backend_dir = Path(__file__).resolve().parent.parent.parent
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")
    import django

    if not django.apps.apps.ready:
        django.setup()


async def job_check_references_health(
    ctx: dict[str, Any],
    batch_size: int = 50,
    recheck_after_hours: int = 24,
) -> dict[str, int]:
    """ARQ task: periodically check NoteReference URL health safely."""
    from apps.notes.services.reference_health import check_stale_references

    job_try = int(ctx.get("job_try", 1))
    try:
        return await asyncio.to_thread(
            check_stale_references,
            batch_size=batch_size,
            recheck_after_hours=recheck_after_hours,
        )
    except Exception as exc:
        if job_try >= JOB_MAX_TRIES:
            _log_dead_letter("job_check_references_health", job_try, exc)
        raise


async def job_generate_export_zip(
    ctx: dict[str, Any],
    user_id: int,
    job_id: str,
) -> dict[str, Any]:
    """ARQ task: generate a user's Markdown ZIP export off the HTTP thread."""
    job_try = int(ctx.get("job_try", 1))
    try:
        return await asyncio.to_thread(run_export_job_sync, user_id, job_id)
    except Exception as exc:
        if job_try >= JOB_MAX_TRIES:
            _log_dead_letter("job_generate_export_zip", job_try, exc)
        raise


async def job_prune_maintenance(ctx: dict[str, Any]) -> dict[str, int]:
    """ARQ cron task: prune expired Django sessions and excess NoteRevision rows."""
    from apps.notes.services.maintenance import prune_old_revisions_and_sessions

    job_try = int(ctx.get("job_try", 1))
    try:
        return await asyncio.to_thread(prune_old_revisions_and_sessions)
    except Exception as exc:
        if job_try >= JOB_MAX_TRIES:
            _log_dead_letter("job_prune_maintenance", job_try, exc)
        raise


async def job_generate_note_embeddings(ctx: dict[str, Any], note_id: int) -> int:
    """ARQ task: generate/refresh vector embeddings for a single note asynchronously."""
    from apps.search.embeddings import sync_note_embeddings

    job_try = int(ctx.get("job_try", 1))
    try:
        return await asyncio.to_thread(sync_note_embeddings, note_id)
    except Exception as exc:
        if job_try >= JOB_MAX_TRIES:
            _log_dead_letter("job_generate_note_embeddings", job_try, exc)
        raise


def enqueue_note_embedding(note_id: int) -> None:
    """Best-effort enqueue of async embedding generation (never slows or fails note save)."""
    from apps.search.embeddings import get_embedding_provider

    if get_embedding_provider() in ("", "disabled", "none"):
        return
    redis_url = os.environ.get("REDIS_URL", "").strip()
    if not redis_url or os.environ.get("ENABLE_ARQ_WORKER", "0") != "1":
        return

    try:
        from arq import create_pool
        from arq.connections import RedisSettings

        async def _enqueue():
            pool = await create_pool(RedisSettings.from_dsn(redis_url))
            try:
                await pool.enqueue_job("job_generate_note_embeddings", note_id)
            finally:
                await pool.close()

        asyncio.run(_enqueue())
    except Exception as exc:
        logger.warning(
            json.dumps(
                {
                    "event": "arq_embedding_enqueue_skipped",
                    "note_id": note_id,
                    "error_type": type(exc).__name__,
                }
            )
        )


def create_export_job(user_id: int) -> dict[str, Any]:
    """Create an export job: enqueue onto ARQ when Redis worker queue is active, else run inline."""
    job_id = uuid.uuid4().hex
    pending_meta = {
        "job_id": job_id,
        "user_id": user_id,
        "status": "pending",
        "filename": "",
        "size_bytes": 0,
        "error": "",
    }
    cache.set(_export_meta_key(user_id, job_id), pending_meta, EXPORT_JOB_TTL_SECONDS)

    redis_url = os.environ.get("REDIS_URL", "").strip()
    use_arq = bool(redis_url) and os.environ.get("ENABLE_ARQ_WORKER", "0") == "1"
    if use_arq:
        try:
            from arq import create_pool
            from arq.connections import RedisSettings

            async def _enqueue():
                pool = await create_pool(RedisSettings.from_dsn(redis_url))
                try:
                    await pool.enqueue_job("job_generate_export_zip", user_id, job_id)
                finally:
                    await pool.close()

            asyncio.run(_enqueue())
            return pending_meta
        except Exception as exc:
            logger.warning(
                json.dumps(
                    {
                        "event": "arq_enqueue_fallback_inline",
                        "job": "job_generate_export_zip",
                        "error_type": type(exc).__name__,
                    }
                )
            )

    return run_export_job_sync(user_id, job_id)


def build_worker_settings():
    """Return ARQ WorkerSettings class when running `arq apps.core.worker.WorkerSettings`."""
    from arq import cron
    from arq.connections import RedisSettings

    _ensure_django_setup()
    redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

    class _WorkerSettings:
        functions = [
            job_check_references_health,
            job_generate_export_zip,
            job_prune_maintenance,
            job_generate_note_embeddings,
        ]
        cron_jobs = [
            cron(job_check_references_health, minute={0, 30}),
            cron(job_prune_maintenance, hour=3, minute=15),
        ]
        max_tries = JOB_MAX_TRIES
        job_timeout = 120
        redis_settings = RedisSettings.from_dsn(redis_url)

    return _WorkerSettings


# ARQ entrypoint (`arq apps.core.worker.WorkerSettings`) loaded lazily when ARQ is installed
try:
    import arq as _arq_pkg  # noqa: F401
except ImportError:  # pragma: no cover
    WorkerSettings = None
else:
    if os.environ.get("ARQ_WORKER_BOOT", "0") == "1":
        WorkerSettings = build_worker_settings()
    else:
        WorkerSettings = None

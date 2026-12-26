from django.contrib.sessions.backends.db import SessionStore as DbSessionStore
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.accounts.models import User
from apps.moderation.models import Report
from apps.notes.models import Book, Note
from apps.notes.services.cache import invalidate_public_discovery_caches
from apps.notes.services.counters import sync_book_counters, sync_user_counters

VALID_REPORT_REASONS = {"spam", "abuse", "copyright", "other"}


def create_report(
    *,
    reporter: User,
    note_id: int,
    reason: str,
    details: str = "",
) -> Report:
    """Create a moderation report against a public note."""
    clean_reason = (reason or "").strip().lower()
    if clean_reason not in VALID_REPORT_REASONS:
        raise ValidationError("Invalid report reason.")

    clean_details = (details or "").strip()
    if len(clean_details) > 500:
        raise ValidationError("Report details must be at most 500 characters.")

    note = Note.objects.select_related("author").get(
        pk=note_id,
        visibility="public",
        moderation="ok",
        author__is_banned=False,
    )

    if Report.objects.filter(note=note, reporter=reporter, status="open").exists():
        raise ValidationError("You have already reported this note.")

    return Report.objects.create(
        note=note,
        reporter=reporter,
        reason=clean_reason,
        details=clean_details,
    )


def hide_note(note: Note, reason: str) -> Note:
    """Hide a note from public surfaces with a moderation reason."""
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ValidationError("A reason is required to hide a note.")
    note.moderation = "hidden"
    note.moderation_note = clean_reason
    note.version = (note.version or 1) + 1
    note.save(update_fields=["moderation", "moderation_note", "version"])
    sync_book_counters(note.book_id)
    sync_user_counters(note.author_id)
    invalidate_public_discovery_caches()
    return note


def unhide_note(note: Note) -> Note:
    """Restore a hidden note to 'ok'."""
    note.moderation = "ok"
    note.moderation_note = ""
    note.version = (note.version or 1) + 1
    note.save(update_fields=["moderation", "moderation_note", "version"])
    sync_book_counters(note.book_id)
    sync_user_counters(note.author_id)
    invalidate_public_discovery_caches()
    return note


def hide_book(book: Book, reason: str) -> Book:
    """Hide a book and its chapters from public surfaces with a moderation reason."""
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ValidationError("A reason is required to hide a book.")
    book.moderation = "hidden"
    book.moderation_note = clean_reason
    book.save(update_fields=["moderation", "moderation_note"])
    sync_book_counters(book.id)
    sync_user_counters(book.author_id)
    invalidate_public_discovery_caches()
    return book


def unhide_book(book: Book) -> Book:
    """Restore a hidden book to 'ok'."""
    book.moderation = "ok"
    book.moderation_note = ""
    book.save(update_fields=["moderation", "moderation_note"])
    sync_book_counters(book.id)
    sync_user_counters(book.author_id)
    invalidate_public_discovery_caches()
    return book


def invalidate_user_sessions(user: User) -> int:
    """Delete all active Django sessions (both DB and cache) belonging to `user`."""
    from importlib import import_module

    from django.conf import settings
    from django.contrib.sessions.models import Session

    engine_mod = import_module(settings.SESSION_ENGINE)
    store_cls = getattr(engine_mod, "SessionStore", DbSessionStore)

    target_id = str(user.pk)
    deleted = 0
    for session in Session.objects.iterator():
        try:
            data = session.get_decoded()
        except Exception:
            continue
        if str(data.get("_auth_user_id")) == target_id:
            store_cls(session_key=session.session_key).delete()
            deleted += 1
    return deleted


@transaction.atomic
def ban_user(user: User, reason: str) -> User:
    """Ban a user with a reason and invalidate all of their active sessions."""
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ValidationError("A reason is required to ban a user.")
    user.is_banned = True
    user.banned_reason = clean_reason
    user.save(update_fields=["is_banned", "banned_reason"])
    invalidate_user_sessions(user)
    invalidate_public_discovery_caches()
    return user


def unban_user(user: User) -> User:
    """Unban a previously banned user."""
    user.is_banned = False
    user.banned_reason = ""
    user.save(update_fields=["is_banned", "banned_reason"])
    sync_user_counters(user.id)
    invalidate_public_discovery_caches()
    return user


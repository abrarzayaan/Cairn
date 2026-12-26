from collections import defaultdict
from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import User
from apps.notes.models import Book, Note, NoteRevision, RecallCard
from apps.notes.services.notes import visible_books_q, visible_notes_q

MAX_ACTIVITY_DAYS = 365
MAX_ITEMS_PER_DAY = 6


def get_user_activity_history(
    username: str,
    viewer,
    *,
    days: int = MAX_ACTIVITY_DAYS,
) -> dict | None:
    """Return binary daily contribution calendar and compact per-day history notes.

    Strictly enforces `visible_notes_q(viewer)` and `visible_books_q(viewer)` so
    non-owners never see private notes, private books, or recall reviews (not even
    as an active colored day cell).
    """
    target_user = User.objects.filter(username__iexact=username, is_banned=False).first()
    if not target_user:
        return None

    is_self = bool(viewer and viewer.is_authenticated and viewer.id == target_user.id)
    capped_days = max(30, min(int(days), MAX_ACTIVITY_DAYS))
    today = timezone.localdate()
    start_date = today - timedelta(days=capped_days - 1)
    since_dt = timezone.now() - timedelta(days=capped_days)

    # Map YYYY-MM-DD -> list of (sort_ts, dedup_key, item_dict)
    day_events: dict[str, list[tuple[str, str, dict]]] = defaultdict(list)

    # 1. Visible notes created or updated in window (deferred body, indexed by author)
    notes_qs = (
        Note.objects.filter(visible_notes_q(viewer))
        .filter(author=target_user)
        .filter(updated_at__gte=since_dt)
        .only("id", "title", "slug", "created_at", "updated_at")
        .order_by("-updated_at")[:600]
    )
    visible_note_ids: list[int] = []
    for note in notes_qs:
        visible_note_ids.append(note.id)
        created_day = timezone.localdate(note.created_at)
        updated_day = timezone.localdate(note.updated_at)

        if created_day >= start_date:
            d_str = created_day.isoformat()
            day_events[d_str].append(
                (
                    note.created_at.isoformat(),
                    f"note-create:{note.id}",
                    {
                        "kind": "note_created",
                        "label": "Created note",
                        "title": note.title,
                        "href": f"/u/{target_user.username}/{note.slug}",
                    },
                )
            )
        if updated_day >= start_date and updated_day != created_day:
            d_str = updated_day.isoformat()
            day_events[d_str].append(
                (
                    note.updated_at.isoformat(),
                    f"note-update:{note.id}",
                    {
                        "kind": "note_updated",
                        "label": "Updated note",
                        "title": note.title,
                        "href": f"/u/{target_user.username}/{note.slug}",
                    },
                )
            )

    # 2. Visible note revisions in window (captures multi-day editing history)
    if visible_note_ids:
        revs = (
            NoteRevision.objects.filter(
                note_id__in=visible_note_ids,
                created_at__gte=since_dt,
            )
            .select_related("note")
            .only("id", "created_at", "note_id", "note__title", "note__slug")
            .order_by("-created_at")[:600]
        )
        for rev in revs:
            rev_day = timezone.localdate(rev.created_at)
            if rev_day < start_date:
                continue
            d_str = rev_day.isoformat()
            day_events[d_str].append(
                (
                    rev.created_at.isoformat(),
                    f"note-update:{rev.note_id}",
                    {
                        "kind": "note_updated",
                        "label": "Edited note",
                        "title": rev.note.title,
                        "href": f"/u/{target_user.username}/{rev.note.slug}",
                    },
                )
            )

    # 3. Visible books created in window
    books = (
        Book.objects.filter(visible_books_q(viewer))
        .filter(author=target_user, created_at__gte=since_dt)
        .only("id", "title", "slug", "created_at")
        .order_by("-created_at")[:200]
    )
    for book in books:
        b_day = timezone.localdate(book.created_at)
        if b_day < start_date:
            continue
        d_str = b_day.isoformat()
        day_events[d_str].append(
            (
                book.created_at.isoformat(),
                f"book-create:{book.id}",
                {
                    "kind": "book_created",
                    "label": "Created book",
                    "title": book.title,
                    "href": f"/u/{target_user.username}/books/{book.slug}",
                },
            )
        )

    # 4. Owner-only: spaced repetition review sessions (never visible to non-owners)
    if is_self:
        reviewed_dates = RecallCard.objects.filter(
            author=target_user,
            last_reviewed_at__isnull=False,
            last_reviewed_at__gte=since_dt,
        ).values_list("last_reviewed_at", flat=True)[:300]
        for ts in reviewed_dates:
            r_day = timezone.localdate(ts)
            if r_day < start_date:
                continue
            d_str = r_day.isoformat()
            day_events[d_str].append(
                (
                    ts.isoformat(),
                    "recall-review",
                    {
                        "kind": "review",
                        "label": "Daily review",
                        "title": "Completed spaced-repetition recall",
                        "href": "/review",
                    },
                )
            )

    # Build deduplicated active days payload (binary presence + short per-day history notes)
    active_days: list[dict] = []
    for d_str in sorted(day_events.keys()):
        raw_list = sorted(day_events[d_str], key=lambda x: x[0], reverse=True)
        seen_keys: set[str] = set()
        items: list[dict] = []
        for _ts, dedup_key, payload in raw_list:
            # Prefer note-create over note-update for the same note on the same day
            if dedup_key.startswith("note-update:"):
                nid = dedup_key.split(":", 1)[1]
                if f"note-create:{nid}" in seen_keys:
                    continue
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            items.append(payload)
            if len(items) >= MAX_ITEMS_PER_DAY:
                break
        if items:
            active_days.append({"date": d_str, "items": items})

    return {
        "username": target_user.username,
        "start_date": start_date.isoformat(),
        "end_date": today.isoformat(),
        "active_days": active_days,
    }

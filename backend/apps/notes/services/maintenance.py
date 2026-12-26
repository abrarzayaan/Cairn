from django.conf import settings
from django.contrib.sessions.models import Session
from django.db.models import Count
from django.utils import timezone

from apps.notes.models import NoteRevision


def prune_old_revisions_and_sessions() -> dict[str, int]:
    """Delete expired Django sessions and enforce MAX_NOTE_REVISIONS across all notes."""
    now = timezone.now()
    expired_sessions, _ = Session.objects.filter(expire_date__lt=now).delete()

    max_revs = max(1, getattr(settings, "MAX_NOTE_REVISIONS", 30))
    over_limit_note_ids = list(
        NoteRevision.objects.values("note_id")
        .annotate(cnt=Count("id"))
        .filter(cnt__gt=max_revs)
        .values_list("note_id", flat=True)
    )

    pruned_revisions = 0
    for note_id in over_limit_note_ids:
        stale_ids = list(
            NoteRevision.objects.filter(note_id=note_id)
            .order_by("-created_at", "-id")
            .values_list("id", flat=True)[max_revs:]
        )
        if stale_ids:
            deleted, _ = NoteRevision.objects.filter(id__in=stale_ids).delete()
            pruned_revisions += deleted

    return {
        "expired_sessions_deleted": expired_sessions,
        "revisions_pruned": pruned_revisions,
    }

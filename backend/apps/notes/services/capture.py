from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.notes.models import Note
from apps.notes.services.notes import create_note, update_note

SCRATCHPAD_TITLE = "Scratchpad"


def quick_capture(
    author,
    *,
    mode: str = "note",
    title: str = "",
    content_md: str = "",
    tags: list[str] | None = None,
    book_id: int | None = None,
    reference_url: str = "",
    reference_title: str = "",
    visibility: str = "private",
) -> Note:
    """Sub-3-second snippet/reference capture (creates new note or appends to Scratchpad)."""
    clean_mode = (mode or "note").strip().lower()
    if clean_mode not in ("note", "scratchpad"):
        raise ValidationError("Capture mode must be 'note' or 'scratchpad'.")

    body = (content_md or "").strip()
    ref_url = (reference_url or "").strip()
    ref_title = (reference_title or "").strip()
    clean_title = (title or "").strip()

    if not body and not ref_url and not clean_title:
        raise ValidationError("Enter a title, snippet, or reference URL to capture.")

    refs_payload = [{"url": ref_url, "title": ref_title}] if ref_url else []

    if clean_mode == "scratchpad":
        ts = timezone.now().strftime("%Y-%m-%d %H:%M UTC")
        heading = f"### {clean_title} ({ts})" if clean_title else f"### {ts}"
        chunk_parts = [heading]
        if body:
            chunk_parts.append(body)
        if ref_url and not body:
            chunk_parts.append(f"- Reference: [{ref_title or ref_url}]({ref_url})")
        entry_md = "\n\n".join(chunk_parts)

        existing = (
            Note.objects.filter(author=author, title__iexact=SCRATCHPAD_TITLE)
            .prefetch_related("references", "tags")
            .first()
        )
        if existing is None:
            return create_note(
                author=author,
                title=SCRATCHPAD_TITLE,
                content_md=entry_md,
                tags=tags or ["scratchpad"],
                visibility="private",
                is_published=False,
                book_id=book_id,
                references=refs_payload or None,
            )

        merged_md = (
            f"{existing.content_md.rstrip()}\n\n---\n\n{entry_md}"
            if existing.content_md.strip()
            else entry_md
        )
        if refs_payload:
            merged_refs = [
                {"title": r.title, "url": r.url, "ref_type": r.ref_type}
                for r in existing.references.all()
            ]
            merged_refs.extend(refs_payload)
            return update_note(
                author=author,
                note_id=existing.id,
                content_md=merged_md,
                references=merged_refs,
            )

        return update_note(
            author=author,
            note_id=existing.id,
            content_md=merged_md,
        )

    if not clean_title:
        clean_title = f"Quick Note {timezone.now().strftime('%Y-%m-%d %H:%M')}"

    # Avoid title collision on rapid auto-titled captures
    if Note.objects.filter(author=author, title__iexact=clean_title).exists():
        clean_title = f"{clean_title[:105]} ({timezone.now().strftime('%H%M%S')})"

    return create_note(
        author=author,
        title=clean_title,
        content_md=body,
        tags=tags or [],
        visibility=visibility if visibility in ("private", "public") else "private",
        is_published=False,
        book_id=book_id,
        references=refs_payload or None,
    )

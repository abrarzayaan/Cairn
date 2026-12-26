import re
from typing import Any
from urllib.parse import urlparse

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max, Q
from django.utils.text import slugify
from selectolax.parser import HTMLParser

from apps.notes.markdown import render_markdown
from apps.notes.models import Book, Note, NoteReference, NoteRevision, NoteTag, SlugHistory, Tag
from apps.notes.services.cache import invalidate_public_discovery_caches
from apps.notes.services.counters import (
    sync_book_counters,
    sync_user_counters,
    update_note_search_vector,
)

_UNSET: Any = object()


class NoteConflictError(Exception):
    """Raised when optimistic version check fails during concurrent note update."""


def _extract_summary(content_html: str) -> str:
    """Extract up to 200 chars of clean plain text from rendered HTML."""
    if not content_html:
        return ""
    text = HTMLParser(content_html).text(separator=" ", strip=True)
    collapsed = " ".join(text.split())
    return collapsed[:200]


TAG_REGEX = re.compile(r"^[a-z0-9-]+$")
MAX_NOTE_REFERENCES = 20
VALID_REFERENCE_TYPES = ("video", "image", "link")
_VIDEO_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be",
    "vimeo.com",
    "player.vimeo.com",
    "loom.com",
    "www.loom.com",
    "twitch.tv",
    "www.twitch.tv",
}
_VIDEO_EXTS = (".mp4", ".webm", ".mov", ".m4v")
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif")


def visible_books_q(viewer) -> Q:
    """Single source of truth for book visibility across direct viewing and profile pages.

    A book is visible if:
    1. It is public, moderation is 'ok', and its author is not banned, OR
    2. The viewer is authenticated and is the author of the book.
    """
    public_q = Q(
        visibility="public",
        moderation="ok",
        author__is_banned=False,
    )
    if viewer and viewer.is_authenticated:
        return public_q | Q(author_id=viewer.id)
    return public_q


def visible_notes_q(viewer) -> Q:
    """Single source of truth for note visibility across direct viewing and profile pages.

    A note is visible if:
    1. It is public, moderation is 'ok', its author is not banned, AND
       (if assigned to a book) that book is public and moderation is 'ok', OR
    2. The viewer is authenticated and is the author of the note.
    """
    public_q = Q(
        visibility="public",
        moderation="ok",
        author__is_banned=False,
    ) & (Q(book__isnull=True) | Q(book__visibility="public", book__moderation="ok"))
    if viewer and viewer.is_authenticated:
        return public_q | Q(author_id=viewer.id)
    return public_q


def published_books_q() -> Q:
    """Single source of truth for globally discoverable published books.

    A book is published if:
    - visibility = 'public'
    - is_published = True
    - moderation = 'ok'
    - author is not banned
    """
    return Q(
        visibility="public",
        is_published=True,
        moderation="ok",
        author__is_banned=False,
    )


def published_notes_q() -> Q:
    """Single source of truth for globally discoverable published notes/chapters.

    A note is published if:
    - visibility = 'public'
    - is_published = True
    - moderation = 'ok'
    - author is not banned
    - (if assigned to a book) that book is public, published, and not hidden
    """
    return Q(
        visibility="public",
        is_published=True,
        moderation="ok",
        author__is_banned=False,
    ) & (
        Q(book__isnull=True)
        | Q(book__visibility="public", book__is_published=True, book__moderation="ok")
    )


def normalize_tag(name: str) -> str:
    """Validate and normalize tag to lowercase a-z0-9-, max 30 chars."""
    cleaned = name.strip().lower()
    if cleaned.startswith("#"):
        cleaned = cleaned[1:]
    if not cleaned or len(cleaned) > 30 or not TAG_REGEX.match(cleaned):
        raise ValidationError(f"Invalid tag '{name}'. Tags must be a-z0-9- and max 30 characters.")
    return cleaned


def generate_unique_slug(
    author,
    title: str,
    current_note_id: int | None = None,
    custom_slug: str | None = None,
) -> str:
    """Generate a slug unique to the author, max 140 chars."""
    raw = custom_slug.strip() if custom_slug and custom_slug.strip() else title
    base = slugify(raw)[:130]
    if not base:
        base = "note"

    candidate = base
    counter = 1
    query = Note.objects.filter(author=author)
    if current_note_id:
        query = query.exclude(pk=current_note_id)

    while query.filter(slug=candidate).exists():
        suffix = f"-{counter}"
        candidate = f"{base[: 140 - len(suffix)]}{suffix}"
        counter += 1

    return candidate


def _sync_tags(note: Note, raw_tags: list[str]) -> list[str]:
    """Validate up to 5 tags, assign them with positions, and return normalized names."""
    if len(raw_tags) > 5:
        raise ValidationError("A note can have at most 5 tags.")

    cleaned_names = [normalize_tag(t) for t in raw_tags]
    # Remove duplicates while preserving order
    unique_names = list(dict.fromkeys(cleaned_names))

    # Clear existing tags
    NoteTag.objects.filter(note=note).delete()

    for idx, name in enumerate(unique_names):
        tag, _ = Tag.objects.get_or_create(name=name)
        NoteTag.objects.create(note=note, tag=tag, position=idx)

    return unique_names


def _prune_note_revisions(note: Note) -> None:
    """Keep only the latest MAX_NOTE_REVISIONS rows per note to bound table growth."""
    max_revisions = getattr(settings, "MAX_NOTE_REVISIONS", 30)
    stale_ids = list(
        NoteRevision.objects.filter(note=note)
        .order_by("-created_at", "-id")
        .values_list("id", flat=True)[max_revisions:]
    )
    if stale_ids:
        NoteRevision.objects.filter(id__in=stale_ids).delete()


def _infer_reference_type(url: str) -> str:
    """Infer reference type ('video', 'image', or 'link') from URL host or extension."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower()
    if host in _VIDEO_HOSTS or path.endswith(_VIDEO_EXTS):
        return "video"
    if path.endswith(_IMAGE_EXTS):
        return "image"
    return "link"


def _normalize_reference(raw: dict[str, Any]) -> dict[str, str]:
    """Validate and normalize a reference entry; only http/https URLs are allowed."""
    url = str(raw.get("url") or "").strip()
    if not url or len(url) > 500:
        raise ValidationError("Reference URL is required and must be 500 characters or fewer.")

    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValidationError("Reference URL must start with http:// or https://.")

    title = str(raw.get("title") or "").strip()
    if len(title) > 120:
        raise ValidationError("Reference title must be 120 characters or fewer.")

    raw_type = str(raw.get("ref_type") or "").strip().lower()
    if raw_type:
        if raw_type not in VALID_REFERENCE_TYPES:
            raise ValidationError("Reference type must be 'video', 'image', or 'link'.")
        ref_type = raw_type
    else:
        ref_type = _infer_reference_type(url)

    return {"title": title, "url": url, "ref_type": ref_type}


def _sync_references(note: Note, raw_references: list[dict[str, Any]]) -> None:
    """Validate up to 20 references, deduplicate by URL, and replace note references."""
    if len(raw_references) > MAX_NOTE_REFERENCES:
        raise ValidationError(f"A note can have at most {MAX_NOTE_REFERENCES} references.")

    seen_urls: set[str] = set()
    cleaned: list[dict[str, str]] = []
    for raw in raw_references:
        item = _normalize_reference(raw)
        if item["url"] not in seen_urls:
            seen_urls.add(item["url"])
            cleaned.append(item)

    existing_health = {
        row["url"]: (row["health_status"], row["http_status"], row["last_checked_at"])
        for row in NoteReference.objects.filter(note=note).values(
            "url", "health_status", "http_status", "last_checked_at"
        )
    }

    NoteReference.objects.filter(note=note).delete()
    if cleaned:
        NoteReference.objects.bulk_create(
            [
                NoteReference(
                    note=note,
                    title=item["title"],
                    url=item["url"],
                    ref_type=item["ref_type"],
                    health_status=existing_health.get(item["url"], ("unchecked", None, None))[0],
                    http_status=existing_health.get(item["url"], ("unchecked", None, None))[1],
                    last_checked_at=existing_health.get(item["url"], ("unchecked", None, None))[2],
                    position=idx,
                )
                for idx, item in enumerate(cleaned)
            ]
        )


def create_note(
    author,
    title: str,
    content_md: str = "",
    tags: list[str] | None = None,
    visibility: str = "private",
    is_published: bool = False,
    custom_slug: str | None = None,
    book_id: int | None = None,
    sequence: int | None = None,
    references: list[dict[str, Any]] | None = None,
) -> Note:
    """Create a new note with slug, optional book/sequence, publish state, and initial revision."""
    title_clean = title.strip()
    if not title_clean or len(title_clean) > 120:
        raise ValidationError("Title is required and must be 120 characters or fewer.")

    if len(content_md) > 100000:
        raise ValidationError("Content must be 100,000 characters or fewer.")

    if visibility not in ("public", "private"):
        raise ValidationError("Visibility must be 'public' or 'private'.")

    if visibility == "private" and is_published:
        raise ValidationError("Private notes cannot be published.")

    resolved_published = is_published if visibility == "public" else False

    if sequence is not None and sequence < 1:
        raise ValidationError("Sequence must be 1 or greater.")

    book = None
    if book_id is not None:
        book = (
            Book.objects.select_related("author", "category")
            .filter(id=book_id, author=author)
            .first()
        )
        if not book:
            raise ValidationError("Book not found or not owned by you.")

    if Note.objects.filter(author=author, title__iexact=title_clean).exists():
        raise ValidationError("A note with this title already exists.")

    slug = generate_unique_slug(author, title_clean, custom_slug=custom_slug)
    content_html, extracted_links = render_markdown(content_md)
    summary = _extract_summary(content_html)

    with transaction.atomic():
        from apps.notes.services.links import resolve_pending_links_for, sync_note_links
        from apps.notes.services.recall import sync_markdown_recall_cards

        if sequence is not None:
            resolved_seq = sequence
        elif book is not None:
            max_seq = Note.objects.filter(book=book).aggregate(m=Max("sequence"))["m"] or 0
            resolved_seq = max_seq + 1
        else:
            resolved_seq = 1

        note = Note.objects.create(
            author=author,
            book=book,
            sequence=resolved_seq,
            title=title_clean,
            slug=slug,
            content_md=content_md,
            content_html=content_html,
            summary=summary,
            visibility=visibility,
            is_published=resolved_published,
        )

        tag_names: list[str] = []
        if tags:
            tag_names = _sync_tags(note, tags)

        if references:
            _sync_references(note, references)

        if content_md:
            NoteRevision.objects.create(
                note=note,
                title=note.title,
                content_md=content_md,
            )

        sync_note_links(note, extracted_links)
        resolve_pending_links_for(note)
        sync_markdown_recall_cards(note)
        update_note_search_vector(note, tag_names=tag_names)
        sync_book_counters(note.book_id)
        sync_user_counters(author.id)

    invalidate_public_discovery_caches()
    from apps.core.worker import enqueue_note_embedding

    enqueue_note_embedding(note.id)
    return note


def update_note(
    author,
    note_id: int,
    title: str | None = None,
    content_md: str | None = None,
    tags: list[str] | None = None,
    visibility: str | None = None,
    is_published: bool | None = None,
    custom_slug: str | None = None,
    book_id: Any = _UNSET,
    sequence: int | None = None,
    references: Any = _UNSET,
    expected_version: int | None = None,
) -> Note:
    """Update note fields, slug history if slug changes, publish state, and revision if content changes."""
    if sequence is not None and sequence < 1:
        raise ValidationError("Sequence must be 1 or greater.")

    with transaction.atomic():
        from apps.notes.services.links import resolve_pending_links_for, sync_note_links
        from apps.notes.services.recall import sync_markdown_recall_cards

        note = (
            Note.objects.select_for_update()
            .select_related("author", "book", "book__category")
            .get(id=note_id, author=author)
        )
        if expected_version is not None and note.version != expected_version:
            raise NoteConflictError(
                "This note was modified elsewhere. Reload the latest version before saving."
            )

        old_book_id = note.book_id
        extracted_links = None
        if book_id is not _UNSET:
            if book_id is None:
                note.book = None
            else:
                target_book = (
                    Book.objects.select_related("author", "category")
                    .filter(id=book_id, author=author)
                    .first()
                )
                if not target_book:
                    raise ValidationError("Book not found or not owned by you.")
                book_changed = note.book_id != target_book.id
                note.book = target_book
                if book_changed and sequence is None:
                    max_seq = (
                        Note.objects.filter(book=target_book)
                        .exclude(id=note.id)
                        .aggregate(m=Max("sequence"))["m"]
                        or 0
                    )
                    note.sequence = max_seq + 1

        if sequence is not None:
            note.sequence = sequence

        if title is not None:
            title_clean = title.strip()
            if not title_clean or len(title_clean) > 120:
                raise ValidationError("Title is required and must be 120 characters or fewer.")
            if (
                Note.objects.filter(author=author, title__iexact=title_clean)
                .exclude(id=note.id)
                .exists()
            ):
                raise ValidationError("A note with this title already exists.")
            note.title = title_clean

        if custom_slug is not None or (title is not None and custom_slug is None and not note.slug):
            new_slug = generate_unique_slug(
                author,
                note.title,
                current_note_id=note.id,
                custom_slug=custom_slug,
            )
            if new_slug != note.slug:
                SlugHistory.objects.update_or_create(
                    author=author,
                    old_slug=note.slug,
                    defaults={"note": note},
                )
                note.slug = new_slug

        if visibility is not None:
            if visibility not in ("public", "private"):
                raise ValidationError("Visibility must be 'public' or 'private'.")
            note.visibility = visibility

        if is_published is not None:
            if is_published and note.visibility != "public":
                raise ValidationError("Private notes cannot be published.")
            note.is_published = bool(is_published)

        # Enforce invariant: private notes can NEVER be published
        if note.visibility == "private":
            note.is_published = False

        if content_md is not None:
            if len(content_md) > 100000:
                raise ValidationError("Content must be 100,000 characters or fewer.")
            if content_md != note.content_md or not note.content_html:
                if content_md != note.content_md:
                    NoteRevision.objects.create(
                        note=note,
                        title=note.title,
                        content_md=content_md,
                    )
                    _prune_note_revisions(note)
                content_html, extracted_links = render_markdown(content_md)
                note.content_md = content_md
                note.content_html = content_html
                note.summary = _extract_summary(content_html)

        note.version = (note.version or 1) + 1
        note.save()

        if extracted_links is not None:
            sync_note_links(note, extracted_links)
            sync_markdown_recall_cards(note)

        if title is not None or custom_slug is not None or visibility is not None:
            resolve_pending_links_for(note)

        tag_names: list[str] | None = None
        if tags is not None:
            tag_names = _sync_tags(note, tags)

        if references is not _UNSET:
            _sync_references(note, references or [])

        if title is not None or content_md is not None or tags is not None:
            update_note_search_vector(note, tag_names=tag_names)

        if old_book_id and old_book_id != note.book_id:
            sync_book_counters(old_book_id)
        sync_book_counters(note.book_id)
        sync_user_counters(author.id)

    invalidate_public_discovery_caches()
    if title is not None or content_md is not None or tags is not None:
        from apps.core.worker import enqueue_note_embedding

        enqueue_note_embedding(note.id)
    return note


def delete_note(author, note_id: int) -> bool:
    """Permanently delete note owned by author."""
    with transaction.atomic():
        note = Note.objects.get(id=note_id, author=author)
        book_id = note.book_id
        note.delete()
        sync_book_counters(book_id)
        sync_user_counters(author.id)
    invalidate_public_discovery_caches()
    return True


def get_visible_note(viewer, username: str, slug: str) -> tuple[Note | None, bool]:
    """Retrieve note visible to viewer. Handles slug history redirect.

    Returns:
        (note, redirected) where redirected is True if matched an old slug.
    """
    # 1. Direct match on current slug
    note = (
        Note.objects.filter(visible_notes_q(viewer))
        .filter(author__username__iexact=username, slug=slug)
        .select_related("author", "book", "book__category")
        .prefetch_related("tags", "references")
        .first()
    )
    if note:
        return note, False

    # 2. Check slug history
    history = (
        SlugHistory.objects.filter(author__username__iexact=username, old_slug=slug)
        .select_related("note")
        .first()
    )
    if history and history.note_id:
        target = (
            Note.objects.filter(visible_notes_q(viewer))
            .filter(pk=history.note_id)
            .select_related("author", "book", "book__category")
            .prefetch_related("tags", "references")
            .first()
        )
        if target:
            return target, True

    return None, False

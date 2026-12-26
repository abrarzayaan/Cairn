from django.contrib.postgres.search import SearchVector
from django.db import connection, transaction
from django.db.models import Count, Q, Value

from apps.accounts.models import User
from apps.notes.models import Book, Note, NoteLink


def sync_book_counters(book_id: int | None) -> None:
    """Recompute denormalized chapter counters for a single Book."""
    if not book_id:
        return
    agg = Note.objects.filter(book_id=book_id).aggregate(
        vis=Count(
            "id",
            filter=Q(visibility="public", moderation="ok", author__is_banned=False),
        ),
        pub=Count(
            "id",
            filter=Q(
                visibility="public",
                is_published=True,
                moderation="ok",
                author__is_banned=False,
            ),
        ),
    )
    Book.objects.filter(pk=book_id).update(
        chapter_count=agg["vis"] or 0,
        published_chapter_count=agg["pub"] or 0,
    )


def sync_user_counters(user_id: int | None) -> None:
    """Recompute denormalized public/published note & book counters for a single User."""
    if not user_id:
        return
    note_agg = Note.objects.filter(author_id=user_id).aggregate(
        pub_vis=Count(
            "id",
            filter=Q(visibility="public", moderation="ok")
            & (Q(book__isnull=True) | Q(book__visibility="public", book__moderation="ok")),
        ),
        pub_idx=Count(
            "id",
            filter=Q(visibility="public", is_published=True, moderation="ok")
            & (
                Q(book__isnull=True)
                | Q(book__visibility="public", book__is_published=True, book__moderation="ok")
            ),
        ),
    )
    book_agg = Book.objects.filter(author_id=user_id).aggregate(
        pub_vis=Count("id", filter=Q(visibility="public", moderation="ok")),
        pub_idx=Count("id", filter=Q(visibility="public", is_published=True, moderation="ok")),
    )
    User.objects.filter(pk=user_id).update(
        public_note_count=note_agg["pub_vis"] or 0,
        published_note_count=note_agg["pub_idx"] or 0,
        public_book_count=book_agg["pub_vis"] or 0,
        published_book_count=book_agg["pub_idx"] or 0,
    )


def update_note_search_vector(note: Note, tag_names: list[str] | None = None) -> None:
    """Populate PostgreSQL weighted search_vector on `note` including tags."""
    if connection.vendor != "postgresql":
        return

    if tag_names is None:
        tag_names = list(note.tags.values_list("name", flat=True))
    tags_text = " ".join(tag_names)

    vector = (
        SearchVector("title", weight="A", config="simple")
        + SearchVector("summary", weight="B", config="simple")
        + SearchVector(Value(tags_text), weight="B", config="simple")
        + SearchVector("content_md", weight="C", config="simple")
    )
    Note.objects.filter(pk=note.pk).update(search_vector=vector)


def rebuild_derived_data(
    *,
    search_vectors: bool = True,
    counters: bool = True,
    links: bool = False,
    html: bool = False,
    embeddings: bool = False,
) -> dict[str, int]:
    """Rebuild derived columns and counters across the database (per RULES.md section 6)."""
    from apps.notes.markdown import render_markdown
    from apps.notes.services.links import sync_note_links
    from apps.notes.services.notes import _extract_summary
    from apps.notes.services.recall import sync_markdown_recall_cards
    from apps.search.embeddings import sync_note_embeddings

    stats = {"notes": 0, "books": 0, "users": 0, "embeddings": 0}

    if html or links or search_vectors or embeddings:
        qs = Note.objects.prefetch_related("tags").order_by("id")
        for note in qs.iterator(chunk_size=200):
            tag_names = [t.name for t in note.tags.all()]
            if html or links:
                with transaction.atomic():
                    rendered_html, extracted_links = render_markdown(note.content_md)
                    if html:
                        summary = _extract_summary(rendered_html)
                        Note.objects.filter(pk=note.pk).update(
                            content_html=rendered_html,
                            summary=summary,
                        )
                        sync_markdown_recall_cards(note)
                    if links:
                        sync_note_links(note, extracted_links)
            if search_vectors:
                update_note_search_vector(note, tag_names=tag_names)
            if embeddings:
                stats["embeddings"] += sync_note_embeddings(note.id)
            stats["notes"] += 1

    if counters:
        prereq_rows = (
            NoteLink.objects.filter(link_type="prereq")
            .values("source_id")
            .annotate(cnt=Count("id"))
        )
        prereq_map = {row["source_id"]: row["cnt"] for row in prereq_rows}
        for note in Note.objects.only("id", "prereq_count").iterator(chunk_size=500):
            cnt = prereq_map.get(note.id, 0)
            if note.prereq_count != cnt:
                Note.objects.filter(pk=note.id).update(prereq_count=cnt)

        for book_id in Book.objects.values_list("id", flat=True).iterator(chunk_size=500):
            sync_book_counters(book_id)
            stats["books"] += 1

        for user_id in User.objects.values_list("id", flat=True).iterator(chunk_size=500):
            sync_user_counters(user_id)
            stats["users"] += 1

    return stats

from functools import reduce
from operator import or_

from django.db import transaction
from django.db.models import Q
from selectolax.parser import HTMLParser

from apps.notes.models import Note, NoteLink, SlugHistory
from apps.notes.services.notes import visible_notes_q


def resolve_target_note(source_author, target_ref: str) -> Note | None:
    """Resolve a wikilink reference string to a target Note, or None if pending.

    Resolution order (FR-L3):
    1. If ref contains '/', resolve 'username/slug' to a visible note of that user.
    2. Otherwise, resolve source_author's own note by title (case-insensitive).
    3. Fallback to source_author's own note by slug (case-insensitive).
    """
    ref = target_ref.strip()
    if not ref:
        return None

    if "/" in ref:
        username, slug = ref.split("/", 1)
        username = username.strip()
        slug = slug.strip()
        if not username or not slug:
            return None

        note = (
            Note.objects.filter(visible_notes_q(source_author))
            .filter(author__username__iexact=username, slug__iexact=slug)
            .first()
        )
        if note:
            return note

        history = (
            SlugHistory.objects.filter(author__username__iexact=username, old_slug__iexact=slug)
            .select_related("note")
            .first()
        )
        if history and history.note:
            if Note.objects.filter(visible_notes_q(source_author)).filter(pk=history.note.pk).exists():
                return history.note
        return None

    # Same-author resolution: title first (case-insensitive), then slug
    by_title = Note.objects.filter(author=source_author, title__iexact=ref).first()
    if by_title:
        return by_title

    return Note.objects.filter(author=source_author, slug__iexact=ref).first()


def get_link_status(viewer, target_ref: str) -> str:
    """Return 'resolved', 'private', or 'missing' for a wikilink target reference."""
    target = resolve_target_note(viewer, target_ref)
    if target is None:
        return "missing"
    if target.visibility == "private":
        return "private"
    return "resolved"


def get_link_statuses(viewer, target_refs: list[str]) -> dict[str, str]:
    """Batch-resolve 'resolved' | 'private' | 'missing' statuses for a list of wikilink refs."""
    cleaned_refs = [ref.strip() for ref in target_refs if ref and ref.strip()]
    if not cleaned_refs:
        return {}

    own_refs: list[str] = []
    cross_pairs: list[tuple[str, str, str]] = []
    for ref in dict.fromkeys(cleaned_refs):
        if "/" in ref:
            username, slug = ref.split("/", 1)
            username = username.strip()
            slug = slug.strip()
            if username and slug:
                cross_pairs.append((ref, username, slug))
        else:
            own_refs.append(ref)

    statuses: dict[str, str] = {}

    if own_refs and viewer and getattr(viewer, "is_authenticated", False):
        own_q = reduce(
            or_,
            [Q(title__iexact=r) | Q(slug__iexact=r) for r in own_refs],
        )
        own_notes = list(
            Note.objects.filter(author=viewer)
            .filter(own_q)
            .only("id", "title", "slug", "visibility")
        )
        by_title = {n.title.lower(): n for n in own_notes}
        by_slug = {n.slug.lower(): n for n in own_notes}
        for ref in own_refs:
            key = ref.lower()
            target = by_title.get(key) or by_slug.get(key)
            if target is None:
                statuses[ref] = "missing"
            elif target.visibility == "private":
                statuses[ref] = "private"
            else:
                statuses[ref] = "resolved"

    if cross_pairs:
        cross_q = reduce(
            or_,
            [Q(author__username__iexact=u, slug__iexact=s) for _, u, s in cross_pairs],
        )
        cross_notes = list(
            Note.objects.filter(visible_notes_q(viewer))
            .filter(cross_q)
            .select_related("author")
            .only("id", "slug", "visibility", "author__username")
        )
        cross_map = {(n.author.username.lower(), n.slug.lower()): n for n in cross_notes}

        unresolved_pairs: list[tuple[str, str, str]] = []
        for ref, u, s in cross_pairs:
            target = cross_map.get((u.lower(), s.lower()))
            if target is None:
                unresolved_pairs.append((ref, u, s))
            elif target.visibility == "private":
                statuses[ref] = "private"
            else:
                statuses[ref] = "resolved"

        if unresolved_pairs:
            hist_q = reduce(
                or_,
                [
                    Q(author__username__iexact=u, old_slug__iexact=s)
                    for _, u, s in unresolved_pairs
                ],
            )
            histories = list(
                SlugHistory.objects.filter(hist_q)
                .select_related("author", "note")
                .only("old_slug", "author__username", "note_id", "note__visibility")
            )
            visible_target_ids = (
                set(
                    Note.objects.filter(visible_notes_q(viewer))
                    .filter(pk__in=[h.note_id for h in histories if h.note_id])
                    .values_list("id", flat=True)
                )
                if histories
                else set()
            )
            hist_map = {
                (h.author.username.lower(), h.old_slug.lower()): h.note
                for h in histories
                if h.note_id in visible_target_ids
            }
            for ref, u, s in unresolved_pairs:
                target = hist_map.get((u.lower(), s.lower()))
                if target is None:
                    statuses[ref] = "missing"
                elif target.visibility == "private":
                    statuses[ref] = "private"
                else:
                    statuses[ref] = "resolved"

    for ref in cleaned_refs:
        statuses.setdefault(ref, "missing")
    return statuses


def sync_note_links(note: Note, extracted_links: list[tuple[str, str]]) -> None:
    """Replace NoteLink rows for `note` and update Note.prereq_count."""
    with transaction.atomic():
        NoteLink.objects.filter(source=note).delete()

        if not extracted_links:
            if note.prereq_count != 0:
                Note.objects.filter(pk=note.pk).update(prereq_count=0)
                note.prereq_count = 0
            return

        resolved_cache: dict[str, Note | None] = {}
        links_to_create: list[NoteLink] = []
        prereq_count = 0

        for target_ref, link_type in extracted_links:
            ref_key = target_ref.lower()
            if ref_key not in resolved_cache:
                resolved_cache[ref_key] = resolve_target_note(note.author, target_ref)
            target_note = resolved_cache[ref_key]
            if link_type == "prereq":
                prereq_count += 1

            links_to_create.append(
                NoteLink(
                    source=note,
                    target=target_note,
                    target_ref=target_ref,
                    link_type=link_type,
                )
            )

        NoteLink.objects.bulk_create(links_to_create, ignore_conflicts=True)
        Note.objects.filter(pk=note.pk).update(prereq_count=prereq_count)
        note.prereq_count = prereq_count


def resolve_pending_links_for(note: Note) -> int:
    """Auto-resolve pending NoteLink rows that match a newly created or renamed note.

    Returns the number of NoteLink rows resolved.
    """
    # 1. Own-author pending links matching title or slug
    own_q = Q(
        target__isnull=True,
        source__author=note.author,
    ) & (Q(target_ref__iexact=note.title) | Q(target_ref__iexact=note.slug))

    # 2. Cross-author pending links matching username/slug (only if public & ok)
    is_public = (
        note.visibility == "public"
        and note.moderation == "ok"
        and not note.author.is_banned
    )
    if is_public:
        full_ref = f"{note.author.username}/{note.slug}"
        cross_q = Q(target__isnull=True, target_ref__iexact=full_ref)
        combined_q = own_q | cross_q
    else:
        combined_q = own_q

    return NoteLink.objects.filter(combined_q).update(target=note)


def resolve_wikilinks_html(content_html: str, source_note: Note, viewer) -> str:
    """Resolve wikilink placeholders in `content_html` for `viewer` in one batched query."""
    if not content_html or "wikilink" not in content_html:
        return content_html

    tree = HTMLParser(content_html)
    nodes = tree.css("a.wikilink")
    if not nodes:
        return content_html

    # Single batched query for all NoteLinks of source_note with their targets
    note_links = list(
        NoteLink.objects.filter(source=source_note).select_related("target", "target__author")
    )
    link_map: dict[tuple[str, str], NoteLink] = {
        (nl.target_ref.lower(), nl.link_type): nl for nl in note_links
    }

    target_ids = [nl.target_id for nl in note_links if nl.target_id is not None]
    if target_ids:
        visible_ids = set(
            Note.objects.filter(visible_notes_q(viewer))
            .filter(id__in=target_ids)
            .values_list("id", flat=True)
        )
    else:
        visible_ids = set()

    for node in nodes:
        ref = (node.attributes.get("data-ref") or "").strip()
        link_type = (node.attributes.get("data-type") or "related").strip()
        nl = link_map.get((ref.lower(), link_type))

        base_classes = ["wikilink"]
        if link_type in ("prereq", "deep"):
            base_classes.append(f"wikilink--{link_type}")

        if nl and nl.target_id is not None:
            if nl.target_id in visible_ids:
                base_classes.append("wikilink--ok")
                node.attrs["href"] = f"/u/{nl.target.author.username}/{nl.target.slug}"
                node.attrs["data-note-id"] = str(nl.target_id)
                node.attrs["data-state"] = "ok"
            else:
                base_classes.append("wikilink--private")
                cls_str = " ".join(base_classes)
                node.replace_with(
                    f'<a href="#private" data-type="{link_type}" data-state="private" '
                    f'title="Private note" class="{cls_str}">Private note</a>'
                )
                continue
        else:
            base_classes.append("wikilink--missing")
            node.attrs["href"] = "#missing"
            node.attrs["data-state"] = "missing"
            node.attrs["title"] = "Missing note"

        node.attrs["class"] = " ".join(base_classes)

    body = tree.body
    return body.html[6:-7] if body and body.html.startswith("<body>") else tree.html


def get_backlinks(note: Note, viewer) -> list[dict]:
    """Return viewer-visible notes linking to `note`."""
    visible_sources = Note.objects.filter(visible_notes_q(viewer))
    links = (
        NoteLink.objects.filter(target=note, source__in=visible_sources)
        .select_related("source", "source__author")
        .order_by("source__title", "link_type")
    )

    seen_ids: set[int] = set()
    results: list[dict] = []
    for nl in links:
        if nl.source_id in seen_ids:
            continue
        seen_ids.add(nl.source_id)
        results.append(
            {
                "id": nl.source.id,
                "title": nl.source.title,
                "slug": nl.source.slug,
                "author_username": nl.source.author.username,
                "link_type": nl.link_type,
                "summary": nl.source.summary,
            }
        )
    return results


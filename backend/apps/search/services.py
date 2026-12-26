import re
from collections import defaultdict
from difflib import SequenceMatcher

from django.contrib.postgres.search import SearchQuery, SearchRank, TrigramSimilarity
from django.core.cache import cache
from django.db import connection
from django.db.models import Count, F, Q

from apps.accounts.models import User
from apps.core.metrics import metrics
from apps.notes.models import Book, Note, NoteLink, Tag
from apps.notes.services.books import list_categories_with_counts
from apps.notes.services.cache import (
    HOME_FEED_CACHE_KEY,
    HOME_FEED_CACHE_TTL,
    SITEMAP_CACHE_KEY,
    SITEMAP_CACHE_TTL,
    decode_cursor,
    encode_cursor,
)
from apps.notes.services.notes import (
    published_books_q,
    published_notes_q,
    visible_books_q,
    visible_notes_q,
)
from apps.search.embeddings import chunk_note_text, embed_texts, search_similar_note_ids
from config.db_router import using_replica


def _visible_chapter_q(viewer) -> Q:
    q = Q(notes__visibility="public", notes__moderation="ok", notes__author__is_banned=False)
    if viewer and getattr(viewer, "is_authenticated", False):
        q = q | Q(notes__author_id=viewer.id)
    return q


def _published_chapter_q() -> Q:
    return Q(
        notes__visibility="public",
        notes__is_published=True,
        notes__moderation="ok",
        notes__author__is_banned=False,
    )


def _serialize_book_hit(book: Book) -> dict:
    return {
        "id": book.id,
        "title": book.title,
        "slug": book.slug,
        "description": book.description,
        "visibility": book.visibility,
        "is_published": book.is_published,
        "moderation": book.moderation,
        "moderation_note": "",
        "author_username": book.author.username,
        "category": {
            "id": book.category.id,
            "name": book.category.name,
            "slug": book.category.slug,
            "description": book.category.description,
            "book_count": 0,
        },
        "chapter_count": getattr(book, "_chapter_count", 0),
        "created_at": book.created_at,
        "updated_at": book.updated_at,
    }


_WIKILINK_RE = re.compile(r"\[\[(?:(?:prereq|deep):)?([^\]\|]{1,200})(?:\|([^\]]{1,100}))?\]\]")


def _batch_hidden_wikilink_refs(notes: list[Note], viewer) -> dict[int, set[str]]:
    """Batch-load hidden wikilink refs for a list of notes in a single SQL query (zero N+1)."""
    viewer_id = (
        viewer.id
        if (viewer and getattr(viewer, "is_authenticated", False))
        else None
    )
    candidate_ids = [
        n.id
        for n in notes
        if n.content_md and "[[" in n.content_md and n.author_id != viewer_id
    ]
    if not candidate_ids:
        return {}

    hidden_map: dict[int, set[str]] = defaultdict(set)
    rows = (
        NoteLink.objects.filter(source_id__in=candidate_ids, target__isnull=False)
        .exclude(target__in=Note.objects.filter(visible_notes_q(viewer)))
        .values_list("source_id", "target_ref")
    )
    for source_id, target_ref in rows:
        hidden_map[source_id].add(target_ref.strip().lower())
    return hidden_map


def _redact_private_wikilinks(
    content_md: str,
    hidden_refs: set[str] | None,
) -> str:
    """Replace wikilinks pointing to notes the viewer cannot access with 'Private note'."""
    if not content_md or "[[" not in content_md or not hidden_refs:
        return content_md or ""

    def _replace(match: re.Match) -> str:
        ref = match.group(1).strip().lower()
        if ref in hidden_refs:
            return "Private note"
        return match.group(0)

    return _WIKILINK_RE.sub(_replace, content_md)


def _build_snippet(content_md: str, query: str, max_len: int = 160) -> str:
    """Extract a plain-text snippet around the first query match, or the start of content."""
    clean = re.sub(r"\s+", " ", content_md or "").strip()
    if not clean:
        return ""
    if query:
        idx = clean.lower().find(query.lower())
        if idx != -1:
            start = max(0, idx - 40)
            end = min(len(clean), start + max_len)
            prefix = "..." if start > 0 else ""
            suffix = "..." if end < len(clean) else ""
            return f"{prefix}{clean[start:end].strip()}{suffix}"
    if len(clean) <= max_len:
        return clean
    return f"{clean[:max_len].rstrip()}..."


def _trigram_like_similarity(a: str, b: str) -> float:
    """Compute fuzzy similarity on strings and individual title words for SQLite fallback."""
    a_low = a.lower().strip()
    b_low = b.lower().strip()
    if not a_low or not b_low:
        return 0.0
    if b_low in a_low:
        return 0.95 if a_low.startswith(b_low) else 0.85

    best = SequenceMatcher(None, a_low, b_low).ratio()
    for word in re.findall(r"[a-z0-9]+", a_low):
        if len(word) >= 3:
            ratio = SequenceMatcher(None, word, b_low).ratio()
            if ratio > best:
                best = ratio
    return best


def _score_note_python(note: Note, query_text: str) -> float:
    """Weighted relevance score for non-PostgreSQL backends (SQLite dev/test)."""
    q_low = query_text.lower().strip()
    tokens = [t for t in re.findall(r"[a-z0-9_#-]+", q_low) if t]
    title_low = note.title.lower()
    body_low = (note.content_md or "").lower()
    tag_names = [t.name.lower() for t in note.tags.all()]

    score = 0.0

    # Exact / substring / prefix title match
    if title_low == q_low:
        score += 5.0
    elif title_low.startswith(q_low):
        score += 3.5
    elif q_low in title_low:
        score += 2.5

    # Fuzzy / typo match on title
    sim = _trigram_like_similarity(note.title, q_low)
    if sim >= 0.65:
        score += sim * 2.0

    # Token matches across title, tags, and body
    if tokens:
        matched_tokens = 0
        for tok in tokens:
            tok_hit = False
            if tok in title_low or _trigram_like_similarity(note.title, tok) >= 0.72:
                score += 1.2
                tok_hit = True
            if any(tok in tag for tag in tag_names):
                score += 0.8
                tok_hit = True
            if tok in body_low:
                score += 0.5
                tok_hit = True
            if tok_hit:
                matched_tokens += 1
        if matched_tokens == len(tokens):
            score += 0.8

    return score


def _serialize_search_hit(
    note: Note,
    query_text: str,
    *,
    hidden_map: dict[int, set[str]] | None = None,
) -> dict:
    hidden_refs = hidden_map.get(note.id) if hidden_map else None
    safe_md = _redact_private_wikilinks(note.content_md, hidden_refs)
    return {
        "id": note.id,
        "title": note.title,
        "slug": note.slug,
        "author_username": note.author.username,
        "visibility": note.visibility,
        "is_published": note.is_published,
        "tags": [t.name for t in note.tags.all()],
        "snippet": _build_snippet(safe_md, query_text),
        "book_id": note.book_id,
        "book_title": note.book.title if note.book else None,
        "book_slug": note.book.slug if note.book else None,
        "category_name": note.book.category.name if note.book else None,
        "sequence": note.sequence,
        "updated_at": note.updated_at,
    }


def _search_books(
    viewer,
    query_text: str,
    *,
    category: str | None = None,
    author: str | None = None,
    scope: str = "all",
) -> list[dict]:
    if scope == "mine":
        if not (viewer and getattr(viewer, "is_authenticated", False)):
            return []
        qs = Book.objects.filter(author=viewer).select_related("author", "category")
    else:
        qs = Book.objects.filter(published_books_q()).select_related("author", "category")

    if category and category.strip():
        qs = qs.filter(category__slug=category.strip().lower())
    if author and author.strip():
        qs = qs.filter(author__username__iexact=author.strip().lstrip("@"))
    if query_text:
        qs = qs.filter(
            Q(title__icontains=query_text)
            | Q(description__icontains=query_text)
            | Q(category__name__icontains=query_text)
        )
    chapter_filter = _visible_chapter_q(viewer) if scope == "mine" else _published_chapter_q()
    qs = qs.annotate(
        _chapter_count=Count("notes", filter=chapter_filter, distinct=True)
    ).order_by("-updated_at", "-id")[:20]
    return [_serialize_book_hit(b) for b in qs]


def _search_categories(viewer, query_text: str, category: str | None = None, author: str | None = None) -> list[dict]:
    if author and author.strip():
        cats = list_categories_with_counts(viewer, username=author.strip().lstrip("@"))
    elif viewer and getattr(viewer, "is_authenticated", False):
        cats = list_categories_with_counts(viewer)
    else:
        cats = []

    if category and category.strip():
        cat_slug = category.strip().lower()
        cats = [c for c in cats if c["slug"] == cat_slug]
    if query_text:
        q_low = query_text.lower()
        cats = [
            c
            for c in cats
            if q_low in c["name"].lower()
            or q_low in c["slug"].lower()
            or q_low in c["description"].lower()
        ]
    return cats


def _search_users(query_text: str) -> list[dict]:
    base_qs = User.objects.filter(is_banned=False)
    if query_text:
        clean_q = query_text.lstrip("@").strip()
        clean_tag = clean_q.lstrip("#")
        book_author_ids = list(
            Book.objects.filter(published_books_q())
            .filter(Q(title__icontains=query_text) | Q(description__icontains=query_text))
            .values_list("author_id", flat=True)
            .distinct()[:50]
        )
        note_filter = Q(title__icontains=query_text) | Q(tags__name__iexact=clean_tag)
        if connection.vendor == "postgresql":
            sq = SearchQuery(query_text, search_type="websearch", config="simple")
            note_filter = note_filter | Q(search_vector=sq)
        else:
            note_filter = note_filter | Q(content_md__icontains=query_text)

        note_author_ids = list(
            Note.objects.filter(published_notes_q())
            .filter(note_filter)
            .values_list("author_id", flat=True)
            .distinct()[:50]
        )
        matched_author_ids = set(book_author_ids) | set(note_author_ids)

        qs = base_qs.filter(
            Q(username__icontains=clean_q)
            | Q(bio__icontains=clean_q)
            | (Q(id__in=matched_author_ids) if matched_author_ids else Q(pk__in=[]))
        )
        candidate_ids = list(
            qs.order_by("-published_book_count", "-published_note_count", "username")
            .values_list("id", flat=True)[:15]
        )
    else:
        candidate_ids = list(
            base_qs.order_by(
                "-published_book_count",
                "-published_note_count",
                "-public_book_count",
                "username",
            ).values_list("id", flat=True)[:15]
        )

    if not candidate_ids:
        return []

    qs = (
        User.objects.filter(id__in=candidate_ids)
        .annotate(
            _pub_book_count=Count(
                "books",
                filter=Q(books__visibility="public", books__is_published=True, books__moderation="ok"),
                distinct=True,
            ),
            _pub_note_count=Count(
                "notes",
                filter=Q(notes__visibility="public", notes__is_published=True, notes__moderation="ok")
                & (
                    Q(notes__book__isnull=True)
                    | Q(
                        notes__book__visibility="public",
                        notes__book__is_published=True,
                        notes__book__moderation="ok",
                    )
                ),
                distinct=True,
            ),
            _vis_book_count=Count(
                "books",
                filter=Q(books__visibility="public", books__moderation="ok"),
                distinct=True,
            ),
            _vis_note_count=Count(
                "notes",
                filter=Q(notes__visibility="public", notes__moderation="ok")
                & (
                    Q(notes__book__isnull=True)
                    | Q(notes__book__visibility="public", notes__book__moderation="ok")
                ),
                distinct=True,
            ),
        )
        .order_by("-_pub_book_count", "-_pub_note_count", "-_vis_book_count", "username")
    )
    return [
        {
            "username": u.username,
            "bio": u.bio,
            "published_book_count": u._pub_book_count,
            "published_note_count": u._pub_note_count,
            "public_book_count": u._vis_book_count,
            "public_note_count": u._vis_note_count,
        }
        for u in qs
    ]


def search_notes(
    viewer,
    q: str = "",
    *,
    tag: str | None = None,
    category: str | None = None,
    author: str | None = None,
    scope: str = "all",
    search_type: str = "all",
    limit: int = 20,
    offset: int = 0,
    cursor: str | None = None,
) -> dict:
    """Search visible notes, books, categories, and developer profiles."""
    limit = max(1, min(limit, 50))
    offset = max(0, offset)
    query_text = (q or "").strip()
    decoded_cursor = decode_cursor(cursor)

    books_out = (
        _search_books(viewer, query_text, category=category, author=author, scope=scope)
        if search_type in ("all", "books")
        else []
    )
    categories_out = (
        _search_categories(viewer, query_text, category=category, author=author)
        if search_type in ("all", "categories") and (query_text or search_type == "categories")
        else []
    )
    users_out = (
        _search_users(query_text)
        if search_type in ("all", "users") and scope != "mine" and (query_text or search_type == "users")
        else []
    )

    if search_type not in ("all", "notes"):
        return {
            "total": 0,
            "limit": limit,
            "offset": offset,
            "next_cursor": None,
            "results": [],
            "books": books_out,
            "categories": categories_out,
            "users": users_out,
        }

    if scope == "mine":
        if not (viewer and getattr(viewer, "is_authenticated", False)):
            return {
                "total": 0,
                "limit": limit,
                "offset": offset,
                "next_cursor": None,
                "results": [],
                "books": [],
                "categories": [],
                "users": [],
            }
        qs = Note.objects.filter(author=viewer)
    else:
        # Global search: ONLY published notes
        qs = Note.objects.filter(published_notes_q())

    qs = (
        qs.select_related("author", "book", "book__category")
        .prefetch_related("tags")
        .defer("content_html")
        .distinct()
    )

    if tag and tag.strip():
        clean_tag = tag.strip().lstrip("#").lower()
        qs = qs.filter(tags__name__iexact=clean_tag)

    if category and category.strip():
        qs = qs.filter(book__category__slug=category.strip().lower())

    if author and author.strip():
        clean_author = author.strip().lstrip("@")
        qs = qs.filter(author__username__iexact=clean_author)

    if not query_text:
        if decoded_cursor is not None:
            c_dt, c_id = decoded_cursor
            keyset_qs = qs.filter(
                Q(updated_at__lt=c_dt) | Q(updated_at=c_dt, id__lt=c_id)
            ).order_by("-updated_at", "-id")
            fetched = list(keyset_qs[: limit + 1])
            has_more = len(fetched) > limit
            items = fetched[:limit]
            total = len(items)
        else:
            total = qs.count()
            fetched = list(qs.order_by("-updated_at", "-id")[offset : offset + limit + 1])
            has_more = len(fetched) > limit
            items = fetched[:limit]

        next_cursor = (
            encode_cursor(items[-1].updated_at, items[-1].id)
            if has_more and items
            else None
        )
        hidden_map = _batch_hidden_wikilink_refs(items, viewer)
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "next_cursor": next_cursor,
            "results": [_serialize_search_hit(n, "", hidden_map=hidden_map) for n in items],
            "books": books_out,
            "categories": categories_out,
            "users": users_out,
        }

    if connection.vendor == "postgresql":
        search_query = SearchQuery(query_text, search_type="websearch", config="simple")
        pg_qs = (
            qs.annotate(
                rank=SearchRank(F("search_vector"), search_query),
                sim=TrigramSimilarity("title", query_text),
            )
            .filter(Q(search_vector=search_query) | Q(sim__gte=0.2) | Q(title__icontains=query_text))
            .annotate(score=F("rank") * 2 + F("sim"))
            .order_by("-score", "-updated_at", "-id")
        )
        kw_ids = list(pg_qs.values_list("id", flat=True)[:100])
        hybrid_total, hybrid_items = _merge_hybrid_results(
            qs, kw_ids, query_text, limit=limit, offset=offset
        )
        if hybrid_items:
            total, items = hybrid_total, hybrid_items
        else:
            total = pg_qs.count()
            items = list(pg_qs[offset : offset + limit])
        hidden_map = _batch_hidden_wikilink_refs(items, viewer)
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "next_cursor": None,
            "results": [
                _serialize_search_hit(n, query_text, hidden_map=hidden_map) for n in items
            ],
            "books": books_out,
            "categories": categories_out,
            "users": users_out,
        }

    # SQLite / fallback path
    scored: list[tuple[float, float, Note]] = []
    for note in qs.order_by("-updated_at", "-id"):
        score = _score_note_python(note, query_text)
        if score > 0:
            scored.append((score, note.updated_at.timestamp(), note))

    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    kw_ids = [row[2].id for row in scored[:100]]
    hybrid_total, hybrid_items = _merge_hybrid_results(
        qs, kw_ids, query_text, limit=limit, offset=offset
    )
    if hybrid_items:
        total, page_items = hybrid_total, hybrid_items
    else:
        total = len(scored)
        page_items = [row[2] for row in scored[offset : offset + limit]]
    hidden_map = _batch_hidden_wikilink_refs(page_items, viewer)

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "next_cursor": None,
        "results": [
            _serialize_search_hit(n, query_text, hidden_map=hidden_map) for n in page_items
        ],
        "books": books_out,
        "categories": categories_out,
        "users": users_out,
    }


def reciprocal_rank_fusion(ranked_lists: list[list[int]], *, k: int = 60) -> list[tuple[int, float]]:
    """Combine multiple ranked note-ID lists via Reciprocal Rank Fusion (RRF)."""
    scores: dict[int, float] = defaultdict(float)
    for id_list in ranked_lists:
        seen_in_list: set[int] = set()
        for rank_idx, item_id in enumerate(id_list, start=1):
            if item_id in seen_in_list:
                continue
            seen_in_list.add(item_id)
            scores[item_id] += 1.0 / (k + rank_idx)
    return sorted(scores.items(), key=lambda pair: pair[1], reverse=True)


def _merge_hybrid_results(
    base_qs,
    keyword_ids: list[int],
    query_text: str,
    *,
    limit: int,
    offset: int,
) -> tuple[int, list[Note]]:
    """Fuse keyword IDs with semantic vector matches strictly scoped to `base_qs`."""
    embedded = embed_texts([query_text])
    if not embedded:
        return len(keyword_ids), []
    _, vectors = embedded
    if not vectors:
        return len(keyword_ids), []

    semantic_ids = search_similar_note_ids(vectors[0], base_qs, limit=40)
    if not semantic_ids:
        return len(keyword_ids), []

    fused = reciprocal_rank_fusion([keyword_ids, semantic_ids], k=60)
    fused_ids = [nid for nid, _ in fused]
    total = len(fused_ids)
    page_ids = fused_ids[offset : offset + limit]
    if not page_ids:
        return total, []

    notes_by_id = {n.id: n for n in base_qs.filter(id__in=page_ids)}
    ordered_notes = [notes_by_id[nid] for nid in page_ids if nid in notes_by_id]
    return total, ordered_notes


_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "have", "has", "had", "not", "but", "into", "your", "you", "can", "will",
        "about", "what", "when", "where", "how", "why", "use", "using", "used",
    }
)


def _extract_keywords(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9][a-z0-9_-]{2,}", (text or "").lower())
        if tok not in _STOPWORDS
    }


def suggest_links_for_draft(
    viewer,
    *,
    title: str = "",
    content_md: str = "",
    exclude_note_id: int | None = None,
    limit: int = 5,
) -> list[dict]:
    """Suggest relevant own notes to link as [[prereq:...]] or [[...]] (zero cross-user leakage)."""
    if not (viewer and getattr(viewer, "is_authenticated", False)):
        return []

    limit = max(1, min(limit, 10))
    already_linked = {
        m.group(1).strip().lower()
        for m in _WIKILINK_RE.finditer(content_md or "")
    }
    own_qs = (
        Note.objects.filter(author=viewer)
        .prefetch_related("tags")
        .defer("content_html")
        .order_by("-updated_at", "-id")
    )
    if exclude_note_id is not None:
        own_qs = own_qs.exclude(pk=exclude_note_id)

    # 1. Semantic ranking when embedding provider is active
    semantic_ids: list[int] = []
    draft_chunks = chunk_note_text(title, [], content_md)
    if draft_chunks:
        embedded = embed_texts([draft_chunks[0]])
        if embedded and embedded[1]:
            semantic_ids = search_similar_note_ids(
                embedded[1][0],
                own_qs,
                limit=20,
                min_similarity=0.2,
            )

    # 2. Keyword + tag overlap ranking (always works offline with zero AI keys)
    draft_kw = _extract_keywords(f"{title} {content_md}")
    candidates = list(own_qs[:150])
    cand_by_id = {n.id: n for n in candidates}
    if semantic_ids:
        missing_ids = [nid for nid in semantic_ids if nid not in cand_by_id]
        if missing_ids:
            for extra in own_qs.filter(id__in=missing_ids):
                cand_by_id[extra.id] = extra
                candidates.append(extra)

    kw_scored: list[tuple[float, int]] = []
    for cand in candidates:
        if (
            cand.title.strip().lower() in already_linked
            or cand.slug.strip().lower() in already_linked
        ):
            continue
        if title.strip() and cand.title.strip().lower() == title.strip().lower():
            continue

        cand_title_kw = _extract_keywords(cand.title)
        cand_tag_kw = {t.name.lower() for t in cand.tags.all()}
        cand_body_kw = _extract_keywords(cand.summary or cand.content_md[:400])

        score = (
            len(draft_kw & cand_title_kw) * 3.0
            + len(draft_kw & cand_tag_kw) * 2.5
            + len(draft_kw & cand_body_kw) * 1.0
        )
        if score > 0:
            kw_scored.append((score, cand.id))

    kw_scored.sort(key=lambda row: row[0], reverse=True)
    kw_ids = [nid for _, nid in kw_scored[:20]]

    # Filter semantic_ids for already-linked notes before fusion
    filtered_sem = [
        nid
        for nid in semantic_ids
        if nid in cand_by_id
        and cand_by_id[nid].title.strip().lower() not in already_linked
        and cand_by_id[nid].slug.strip().lower() not in already_linked
    ]

    if filtered_sem and kw_ids:
        fused = reciprocal_rank_fusion([filtered_sem, kw_ids], k=60)
        ordered_ids = [nid for nid, _ in fused]
        score_map = dict(fused)
        source = "hybrid"
    elif filtered_sem:
        ordered_ids = filtered_sem
        score_map = {nid: round(1.0 / (60 + i), 4) for i, nid in enumerate(filtered_sem, start=1)}
        source = "semantic"
    else:
        ordered_ids = kw_ids
        score_map = {nid: round(s, 3) for s, nid in kw_scored}
        source = "keyword"

    results: list[dict] = []
    for nid in ordered_ids[:limit]:
        note = cand_by_id[nid]
        # Suggest prereq when candidate has fewer prerequisites (foundational note)
        link_type = "prereq" if note.prereq_count == 0 else "related"
        results.append(
            {
                "id": note.id,
                "title": note.title,
                "slug": note.slug,
                "link_type": link_type,
                "visibility": note.visibility,
                "score": round(float(score_map.get(nid, 0.0)), 4),
                "source": source,
            }
        )
    return results


def _serialize_workspace_note(
    note: Note,
    *,
    hidden_map: dict[int, set[str]] | None = None,
) -> dict:
    hit = _serialize_search_hit(note, "", hidden_map=hidden_map)
    hit["prereq_count"] = note.prereq_count
    return hit


def get_home_feed(viewer) -> dict:
    """Return recent published books/notes, viewer's desk categories, published topics, and viewer's workspace."""
    is_authenticated = bool(viewer and getattr(viewer, "is_authenticated", False))
    if not is_authenticated:
        try:
            cached = cache.get(HOME_FEED_CACHE_KEY)
            if cached is not None:
                metrics.record_cache("home_feed", hit=True)
                return cached
        except Exception:
            pass
        metrics.record_cache("home_feed", hit=False)

    with using_replica():
        public_qs = (
            Note.objects.filter(published_notes_q())
            .select_related("author", "book", "book__category")
            .prefetch_related("tags")
            .defer("content_html")
            .order_by("-updated_at", "-id")
        )
        public_items = list(public_qs[:12])
        public_hidden = _batch_hidden_wikilink_refs(public_items, viewer)
        recent_public = [
            _serialize_workspace_note(n, hidden_map=public_hidden) for n in public_items
        ]

        public_books_qs = (
            Book.objects.filter(published_books_q())
            .select_related("author", "category")
            .annotate(_chapter_count=Count("notes", filter=_published_chapter_q(), distinct=True))
            .order_by("-updated_at", "-id")
        )
        recent_books = [_serialize_book_hit(b) for b in public_books_qs[:12]]

    categories = list_categories_with_counts(viewer)

    topics_qs = (
        Tag.objects.filter(
            Q(notetag__note__visibility="public")
            & Q(notetag__note__is_published=True)
            & Q(notetag__note__moderation="ok")
            & Q(notetag__note__author__is_banned=False)
            & (
                Q(notetag__note__book__isnull=True)
                | Q(
                    notetag__note__book__visibility="public",
                    notetag__note__book__is_published=True,
                    notetag__note__book__moderation="ok",
                )
            )
        )
        .annotate(note_count=Count("notetag__note", distinct=True))
        .filter(note_count__gt=0)
        .order_by("-note_count", "name")[:18]
    )
    topics = [{"name": t.name, "count": t.note_count} for t in topics_qs]

    my_notes: list[dict] = []
    my_books: list[dict] = []
    stats = {"total": 0, "public": 0, "private": 0}
    book_stats = {"total": 0, "public": 0, "private": 0}
    if is_authenticated:
        note_agg = Note.objects.filter(author=viewer).aggregate(
            total=Count("id"),
            public=Count("id", filter=Q(visibility="public")),
            private=Count("id", filter=Q(visibility="private")),
        )
        stats = {
            "total": note_agg["total"] or 0,
            "public": note_agg["public"] or 0,
            "private": note_agg["private"] or 0,
        }
        mine_qs = (
            Note.objects.filter(author=viewer)
            .select_related("author", "book", "book__category")
            .prefetch_related("tags")
            .defer("content_html")
            .order_by("-updated_at", "-id")
        )
        my_notes = [_serialize_workspace_note(n) for n in mine_qs[:30]]

        book_agg = Book.objects.filter(author=viewer).aggregate(
            total=Count("id"),
            public=Count("id", filter=Q(visibility="public")),
            private=Count("id", filter=Q(visibility="private")),
        )
        book_stats = {
            "total": book_agg["total"] or 0,
            "public": book_agg["public"] or 0,
            "private": book_agg["private"] or 0,
        }
        my_books_qs = (
            Book.objects.filter(author=viewer)
            .select_related("author", "category")
            .annotate(_chapter_count=Count("notes", distinct=True))
            .order_by("-updated_at", "-id")
        )
        my_books = [_serialize_book_hit(b) for b in my_books_qs[:20]]

    result = {
        "recent_public": recent_public,
        "recent_books": recent_books,
        "categories": categories,
        "topics": topics,
        "my_notes": my_notes,
        "my_books": my_books,
        "stats": stats,
        "book_stats": book_stats,
    }
    if not is_authenticated:
        try:
            cache.set(HOME_FEED_CACHE_KEY, result, HOME_FEED_CACHE_TTL)
        except Exception:
            pass
    return result


def get_user_profile(
    viewer,
    username: str,
    *,
    cursor: str | None = None,
    limit: int = 50,
) -> dict | None:
    """Return public profile info, visible books, categories, topics, and paginated notes."""
    limit = max(1, min(limit, 100))
    decoded_cursor = decode_cursor(cursor)

    try:
        profile_user = User.objects.get(username__iexact=username.strip(), is_banned=False)
    except User.DoesNotExist:
        return None

    books_qs = (
        Book.objects.filter(visible_books_q(viewer), author=profile_user)
        .select_related("author", "category")
        .annotate(_chapter_count=Count("notes", filter=_visible_chapter_q(viewer), distinct=True))
        .order_by("-updated_at", "-id")[:50]
    )
    books = [_serialize_book_hit(b) for b in books_qs]

    profile_categories = list_categories_with_counts(viewer, username=profile_user.username)

    base_notes_qs = Note.objects.filter(visible_notes_q(viewer), author=profile_user)
    notes_qs = (
        base_notes_qs.select_related("author", "book", "book__category")
        .prefetch_related("tags")
        .defer("content_html")
    )
    if decoded_cursor is not None:
        c_dt, c_id = decoded_cursor
        notes_qs = notes_qs.filter(Q(updated_at__lt=c_dt) | Q(updated_at=c_dt, id__lt=c_id))

    fetched_notes = list(notes_qs.order_by("-updated_at", "-id")[: limit + 1])
    has_more = len(fetched_notes) > limit
    page_notes = fetched_notes[:limit]
    next_cursor = (
        encode_cursor(page_notes[-1].updated_at, page_notes[-1].id)
        if has_more and page_notes
        else None
    )

    hidden_map = _batch_hidden_wikilink_refs(page_notes, viewer)
    notes = [_serialize_workspace_note(n, hidden_map=hidden_map) for n in page_notes]

    # Single aggregated topic query across all visible notes of this author
    topics_qs = (
        Tag.objects.filter(notetag__note__in=base_notes_qs)
        .annotate(note_count=Count("notetag__note", distinct=True))
        .filter(note_count__gt=0)
        .order_by("-note_count", "name")
    )
    topics = [{"name": t.name, "count": t.note_count} for t in topics_qs]

    return {
        "username": profile_user.username,
        "bio": profile_user.bio,
        "created_at": profile_user.created_at,
        "books": books,
        "categories": profile_categories,
        "notes": notes,
        "topics": topics,
        "next_cursor": next_cursor,
        "is_self": bool(
            viewer
            and getattr(viewer, "is_authenticated", False)
            and viewer.id == profile_user.id
        ),
    }


def get_sitemap_entries() -> dict:
    """Return URL paths and timestamps for published, non-hidden notes and books."""
    try:
        cached = cache.get(SITEMAP_CACHE_KEY)
        if cached is not None:
            metrics.record_cache("sitemap", hit=True)
            return cached
    except Exception:
        pass
    metrics.record_cache("sitemap", hit=False)

    with using_replica():
        notes_qs = (
            Note.objects.filter(published_notes_q())
            .select_related("author")
            .only("slug", "updated_at", "author__username")
            .order_by("-updated_at", "-id")
        )
        books_qs = (
            Book.objects.filter(published_books_q())
            .select_related("author")
            .only("slug", "updated_at", "author__username")
            .order_by("-updated_at", "-id")
        )

        notes = [
            {
                "path": f"/u/{n.author.username}/{n.slug}",
                "updated_at": n.updated_at,
            }
            for n in notes_qs
        ]
        books = [
            {
                "path": f"/u/{b.author.username}/books/{b.slug}",
                "updated_at": b.updated_at,
            }
            for b in books_qs
        ]
    result = {"notes": notes, "books": books}
    try:
        cache.set(SITEMAP_CACHE_KEY, result, SITEMAP_CACHE_TTL)
    except Exception:
        pass
    return result

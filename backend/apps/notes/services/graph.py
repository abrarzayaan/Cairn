from collections import defaultdict, deque

from apps.accounts.models import User
from apps.notes.models import Note, NoteLink
from apps.notes.services.notes import visible_notes_q

MAX_GRAPH_NODES = 250


def _compute_prereq_layers(node_keys: list[str], edges: list[dict]) -> dict[str, int]:
    """Assign deterministic DAG depth layers from prerequisites (0) toward dependents."""
    # Edge direction in NoteLink: source -> target with link_type='prereq' means
    # `source` requires `target`, so `target` precedes `source` (target -> source).
    depend_adj: dict[str, list[str]] = defaultdict(list)
    in_degree: dict[str, int] = dict.fromkeys(node_keys, 0)

    seen_prereq: set[tuple[str, str]] = set()
    for edge in edges:
        if edge["link_type"] != "prereq":
            continue
        src = edge["source"]
        tgt = edge["target"]
        if src == tgt or src not in in_degree or tgt not in in_degree:
            continue
        if (tgt, src) in seen_prereq:
            continue
        seen_prereq.add((tgt, src))
        depend_adj[tgt].append(src)
        in_degree[src] += 1

    layers: dict[str, int] = dict.fromkeys(node_keys, 0)
    queue: deque[str] = deque(sorted(k for k, deg in in_degree.items() if deg == 0))
    visited = 0

    while queue:
        u = queue.popleft()
        visited += 1
        u_layer = layers[u]
        for v in depend_adj.get(u, []):
            if u_layer + 1 > layers[v]:
                layers[v] = u_layer + 1
            in_degree[v] -= 1
            if in_degree[v] == 0:
                queue.append(v)

    # Nodes participating in cycles remain unvisited; place them after resolved layers
    if visited < len(node_keys):
        max_resolved = max(layers.values(), default=0)
        for key in node_keys:
            if in_degree[key] > 0:
                layers[key] = max_resolved + 1

    return layers


def build_user_knowledge_graph(
    username: str,
    viewer,
    *,
    book_slug: str | None = None,
    tag: str | None = None,
    broken_only: bool = False,
    max_nodes: int = MAX_GRAPH_NODES,
) -> dict | None:
    """Build viewer-safe prerequisite knowledge graph for `username`.

    Strictly enforces `visible_notes_q(viewer)` so private/hidden notes never leak
    titles, slugs, IDs, or counts to non-owners.
    """
    target_user = User.objects.filter(username__iexact=username, is_banned=False).first()
    if not target_user:
        return None

    is_self = bool(viewer and viewer.is_authenticated and viewer.id == target_user.id)
    capped_limit = max(1, min(int(max_nodes), MAX_GRAPH_NODES))

    base_qs = (
        Note.objects.filter(visible_notes_q(viewer))
        .filter(author=target_user)
        .select_related("book", "book__category")
        .prefetch_related("tags")
        .defer("content_md", "content_html")
    )

    # Collect available filter facets (books and tags) across visible notes
    filtered_qs = base_qs
    if book_slug:
        filtered_qs = filtered_qs.filter(book__slug=book_slug.strip())
    if tag:
        filtered_qs = filtered_qs.filter(tags__name=tag.strip().lower()).distinct()

    fetched_notes = list(filtered_qs.order_by("-updated_at", "-id")[: capped_limit + 1])
    truncated = len(fetched_notes) > capped_limit
    notes = fetched_notes[:capped_limit]

    note_by_id: dict[int, Note] = {n.id: n for n in notes}
    books_map: dict[str, dict] = {}
    tags_set: set[str] = set()
    nodes_map: dict[str, dict] = {}

    for note in notes:
        tag_names = [t.name for t in note.tags.all()]
        tags_set.update(tag_names)
        cat_name = None
        cat_slug = None
        if note.book_id and note.book:
            if note.book.category_id and note.book.category:
                cat_name = note.book.category.name
                cat_slug = note.book.category.slug
            books_map[note.book.slug] = {
                "id": note.book.id,
                "title": note.book.title,
                "slug": note.book.slug,
                "category_name": cat_name,
                "category_slug": cat_slug,
            }
        key = f"note:{note.id}"
        nodes_map[key] = {
            "key": key,
            "id": note.id,
            "title": note.title,
            "slug": note.slug,
            "author_username": target_user.username,
            "book_id": note.book_id,
            "book_title": note.book.title if note.book else None,
            "book_slug": note.book.slug if note.book else None,
            "category_name": cat_name,
            "category_slug": cat_slug,
            "sequence": note.sequence,
            "visibility": note.visibility,
            "is_published": note.is_published,
            "tags": tag_names,
            "status": "ok",
            "layer": 0,
            "in_degree": 0,
            "out_degree": 0,
            "has_missing_links": False,
            "is_orphan": True,
        }

    note_ids = list(note_by_id.keys())
    links = (
        list(
            NoteLink.objects.filter(source_id__in=note_ids)
            .select_related("target", "target__author", "target__book", "target__book__category")
            .order_by("id")
        )
        if note_ids
        else []
    )

    external_target_ids = list(
        {
            nl.target_id
            for nl in links
            if nl.target_id is not None and nl.target_id not in note_by_id
        }
    )
    visible_external_ids = (
        set(
            Note.objects.filter(visible_notes_q(viewer))
            .filter(id__in=external_target_ids)
            .values_list("id", flat=True)
        )
        if external_target_ids
        else set()
    )

    edges: list[dict] = []
    seen_edges: set[tuple[str, str, str]] = set()
    private_key_map: dict[int, str] = {}
    private_seq = 0
    missing_refs_count = 0

    for nl in links:
        src_key = f"note:{nl.source_id}"
        if src_key not in nodes_map:
            continue

        if nl.target_id is None:
            tgt_key = f"missing:{nl.target_ref.lower()}"
            if tgt_key not in nodes_map:
                nodes_map[tgt_key] = {
                    "key": tgt_key,
                    "id": None,
                    "title": nl.target_ref,
                    "slug": None,
                    "author_username": None,
                    "book_id": None,
                    "book_title": None,
                    "book_slug": None,
                    "category_name": None,
                    "category_slug": None,
                    "sequence": 0,
                    "visibility": "missing",
                    "is_published": False,
                    "tags": [],
                    "status": "missing",
                    "layer": 0,
                    "in_degree": 0,
                    "out_degree": 0,
                    "has_missing_links": False,
                    "is_orphan": False,
                }
                missing_refs_count += 1
            nodes_map[src_key]["has_missing_links"] = True
        elif nl.target_id in note_by_id:
            tgt_key = f"note:{nl.target_id}"
        elif nl.target_id in visible_external_ids and nl.target is not None:
            # Visible cross-author or unfiltered target note: include if within node budget
            tgt_key = f"note:{nl.target_id}"
            if tgt_key not in nodes_map:
                if len(nodes_map) >= capped_limit + 50:
                    continue
                nodes_map[tgt_key] = {
                    "key": tgt_key,
                    "id": nl.target.id,
                    "title": nl.target.title,
                    "slug": nl.target.slug,
                    "author_username": nl.target.author.username,
                    "book_id": nl.target.book_id,
                    "book_title": nl.target.book.title if nl.target.book else None,
                    "book_slug": nl.target.book.slug if nl.target.book else None,
                    "category_name": (
                        nl.target.book.category.name
                        if nl.target.book_id and nl.target.book and nl.target.book.category_id
                        else None
                    ),
                    "category_slug": (
                        nl.target.book.category.slug
                        if nl.target.book_id and nl.target.book and nl.target.book.category_id
                        else None
                    ),
                    "sequence": nl.target.sequence,
                    "visibility": nl.target.visibility,
                    "is_published": nl.target.is_published,
                    "tags": [],
                    "status": "ok",
                    "layer": 0,
                    "in_degree": 0,
                    "out_degree": 0,
                    "has_missing_links": False,
                    "is_orphan": False,
                }
        else:
            # Redacted placeholder: never expose private target ID, title, or slug
            if nl.target_id not in private_key_map:
                private_seq += 1
                private_key_map[nl.target_id] = f"private:{private_seq}"
            tgt_key = private_key_map[nl.target_id]
            if tgt_key not in nodes_map:
                nodes_map[tgt_key] = {
                    "key": tgt_key,
                    "id": None,
                    "title": "Private note",
                    "slug": None,
                    "author_username": None,
                    "book_id": None,
                    "book_title": None,
                    "book_slug": None,
                    "category_name": None,
                    "category_slug": None,
                    "sequence": 0,
                    "visibility": "private",
                    "is_published": False,
                    "tags": [],
                    "status": "private",
                    "layer": 0,
                    "in_degree": 0,
                    "out_degree": 0,
                    "has_missing_links": False,
                    "is_orphan": False,
                }

        edge_sig = (src_key, tgt_key, nl.link_type)
        if edge_sig not in seen_edges:
            seen_edges.add(edge_sig)
            edges.append({"source": src_key, "target": tgt_key, "link_type": nl.link_type})
            nodes_map[src_key]["out_degree"] += 1
            nodes_map[tgt_key]["in_degree"] += 1

    for node in nodes_map.values():
        if node["status"] == "ok":
            node["is_orphan"] = node["in_degree"] == 0 and node["out_degree"] == 0

    if broken_only:
        keep_keys = {
            k for k, n in nodes_map.items() if n["status"] == "missing" or n["has_missing_links"]
        }
        edges = [e for e in edges if e["source"] in keep_keys and e["target"] in keep_keys]
        nodes_map = {k: v for k, v in nodes_map.items() if k in keep_keys}

    layers = _compute_prereq_layers(list(nodes_map.keys()), edges)
    for key, layer in layers.items():
        nodes_map[key]["layer"] = layer

    sorted_nodes = sorted(
        nodes_map.values(),
        key=lambda n: (
            n["layer"],
            n["status"] != "ok",
            (n["book_title"] or ""),
            n["title"].lower(),
        ),
    )

    orphan_count = sum(1 for n in sorted_nodes if n["status"] == "ok" and n["is_orphan"])
    real_note_count = sum(1 for n in sorted_nodes if n["status"] == "ok")

    return {
        "username": target_user.username,
        "is_self": is_self,
        "nodes": sorted_nodes,
        "edges": edges,
        "books": sorted(books_map.values(), key=lambda b: b["title"].lower()),
        "tags": sorted(tags_set),
        "stats": {
            "total_notes": real_note_count,
            "total_edges": len(edges),
            "missing_links": missing_refs_count,
            "orphan_notes": orphan_count,
        },
        "truncated": truncated,
    }

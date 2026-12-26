from django.core.exceptions import ValidationError
from django.db.models import Q
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from api.deps import check_pat_scope, get_current_user, require_user, verify_csrf
from api.rate_limit import render_rate_limiter, write_rate_limiter
from api.routers.books import serialize_book_summary, serialize_chapter_ref
from api.schemas.notes import (
    BacklinkItem,
    ChapterRefOut,
    NoteCreateIn,
    NoteDetailResponse,
    NoteListItem,
    NoteOut,
    NotePreviewOut,
    NoteReferenceOut,
    NoteRevisionDetail,
    NoteRevisionItem,
    NoteUpdateIn,
    PathNodeOut,
    ReadingPathOut,
    RenderLinkOut,
    SuggestedLinkOut,
    SuggestLinksIn,
)
from apps.accounts.models import User
from apps.notes.models import Note, NoteLink, NoteRevision
from apps.notes.services.books import get_book_chapters
from apps.notes.services.cache import decode_cursor, encode_cursor
from apps.notes.services.links import get_backlinks, resolve_wikilinks_html
from apps.notes.services.notes import (
    _UNSET,
    NoteConflictError,
    create_note,
    delete_note,
    get_visible_note,
    update_note,
    visible_notes_q,
)
from apps.notes.services.paths import build_reading_path, get_direct_prerequisites
from apps.search.services import suggest_links_for_draft

router = APIRouter(prefix="/notes", tags=["notes"])


def _serialize_note(
    note: Note,
    include_editor_meta: bool = False,
    include_moderation_note: bool = False,
    viewer=None,
    book_chapter_count: int | None = None,
) -> NoteOut:
    links_out: list[RenderLinkOut] = []
    cycle_warnings: list[str] = []
    if include_editor_meta:
        note_links = NoteLink.objects.filter(source=note).select_related("target").order_by("id")
        for link in note_links:
            if link.target is None:
                link_status = "missing"
            elif link.target.visibility == "private":
                link_status = "private"
            else:
                link_status = "resolved"
            links_out.append(
                RenderLinkOut(
                    target_ref=link.target_ref,
                    link_type=link.link_type,
                    status=link_status,
                )
            )
        path_data = build_reading_path(note, note.author)
        cycle_warnings = [w for w in path_data.get("warnings", []) if "cycle" in w.lower()]

    book_out = (
        serialize_book_summary(
            note.book,
            viewer=viewer,
            include_moderation_note=include_moderation_note,
            chapter_count=book_chapter_count,
        )
        if note.book_id
        else None
    )

    return NoteOut(
        id=note.id,
        title=note.title,
        slug=note.slug,
        content_md=note.content_md,
        content_html=note.content_html,
        visibility=note.visibility,
        is_published=note.is_published,
        moderation=note.moderation,
        moderation_note=note.moderation_note if include_moderation_note else "",
        tags=[t.name for t in note.tags.all()],
        author_username=note.author.username,
        book=book_out,
        sequence=note.sequence,
        version=note.version,
        created_at=note.created_at,
        updated_at=note.updated_at,
        links=links_out,
        references=[
            NoteReferenceOut(
                id=r.id,
                title=r.title,
                url=r.url,
                ref_type=r.ref_type,
                health_status=r.health_status,
                last_checked_at=r.last_checked_at,
                position=r.position,
            )
            for r in note.references.all()
        ],
        cycle_warnings=cycle_warnings,
    )


@router.post("/suggest-links", response_model=list[SuggestedLinkOut])
def suggest_links_endpoint(
    data: SuggestLinksIn,
    user: User = Depends(require_user),
    _csrf: None = Depends(verify_csrf),
):
    """Suggest relevant own notes to link as [[prereq:...]] or [[...]] for the current draft."""
    render_rate_limiter.check(f"suggest:{user.id}")
    items = suggest_links_for_draft(
        user,
        title=data.title,
        content_md=data.content_md,
        exclude_note_id=data.exclude_note_id,
        limit=data.limit,
    )
    return [SuggestedLinkOut(**item) for item in items]


@router.get("/mine", response_model=list[NoteListItem])
def list_my_notes(
    request: Request,
    response: Response,
    limit: int = Query(default=100, ge=1, le=100),
    cursor: str | None = Query(default=None),
    user: User = Depends(require_user),
):
    """List notes authored by current user (deferred body + optional cursor pagination)."""
    check_pat_scope(request, "read:notes")
    try:
        decoded = decode_cursor(cursor)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "invalid_cursor", "message": str(exc)}},
        ) from None

    qs = (
        Note.objects.filter(author=user)
        .select_related("book", "book__category")
        .prefetch_related("tags")
        .defer("content_md", "content_html")
    )
    if decoded is not None:
        c_dt, c_id = decoded
        qs = qs.filter(Q(updated_at__lt=c_dt) | Q(updated_at=c_dt, id__lt=c_id))

    fetched = list(qs.order_by("-updated_at", "-id")[: limit + 1])
    has_more = len(fetched) > limit
    notes = fetched[:limit]
    if has_more and notes:
        response.headers["X-Next-Cursor"] = encode_cursor(notes[-1].updated_at, notes[-1].id)

    return [
        NoteListItem(
            id=n.id,
            title=n.title,
            slug=n.slug,
            visibility=n.visibility,
            is_published=n.is_published,
            tags=[t.name for t in n.tags.all()],
            book_id=n.book_id,
            book_title=n.book.title if n.book else None,
            book_slug=n.book.slug if n.book else None,
            category_name=n.book.category.name if n.book else None,
            sequence=n.sequence,
            updated_at=n.updated_at,
        )
        for n in notes
    ]


@router.post("", response_model=NoteOut, status_code=status.HTTP_201_CREATED)
def post_note(
    data: NoteCreateIn,
    request: Request,
    user: User = Depends(require_user),
    _csrf: None = Depends(verify_csrf),
):
    """Create a new note."""
    check_pat_scope(request, "write:notes")
    write_rate_limiter.check(f"write:{user.id}")
    try:
        note = create_note(
            author=user,
            title=data.title,
            content_md=data.content_md,
            tags=data.tags,
            visibility=data.visibility,
            is_published=data.is_published,
            custom_slug=data.slug,
            book_id=data.book_id,
            sequence=data.sequence,
            references=[r.model_dump() for r in data.references],
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "validation_error", "message": str(exc)}},
        ) from exc
    return _serialize_note(note, include_editor_meta=True, viewer=user)


@router.get("/by-slug/{username}/{slug}", response_model=NoteDetailResponse)
def get_note_by_slug(
    username: str,
    slug: str,
    request: Request,
    response: Response,
    viewer: User | None = Depends(get_current_user),
):
    """Retrieve a visible note by username and slug. Returns 404 for private/missing."""
    check_pat_scope(request, "read:notes")
    note, redirected = get_visible_note(viewer, username, slug)
    if not note:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Note not found"}},
        )

    is_owner = viewer is not None and viewer.id == note.author_id
    if (
        viewer is None
        and not redirected
        and note.visibility == "public"
        and note.moderation == "ok"
    ):
        etag = f'W/"note-{note.id}-v{note.version}-{note.book_id or 0}"'
        if request.headers.get("if-none-match") == etag:
            return Response(
                status_code=status.HTTP_304_NOT_MODIFIED,
                headers={
                    "ETag": etag,
                    "Cache-Control": "public, max-age=30, must-revalidate",
                },
            )
        response.headers["ETag"] = etag
        response.headers["Cache-Control"] = "public, max-age=30, must-revalidate"

    chapters_out: list[ChapterRefOut] = []
    prev_chapter: ChapterRefOut | None = None
    next_chapter: ChapterRefOut | None = None
    book_chapter_count: int | None = None

    if note.book_id:
        book_chapters = get_book_chapters(viewer, note.book)
        book_chapter_count = len(book_chapters)
        chapters_out = [serialize_chapter_ref(c) for c in book_chapters]
        for idx, ch in enumerate(book_chapters):
            if ch.id == note.id:
                if idx > 0:
                    prev_chapter = chapters_out[idx - 1]
                if idx + 1 < len(chapters_out):
                    next_chapter = chapters_out[idx + 1]
                break

    serialized = _serialize_note(
        note,
        include_moderation_note=is_owner,
        viewer=viewer,
        book_chapter_count=book_chapter_count,
    )
    serialized.content_html = resolve_wikilinks_html(note.content_html, note, viewer)
    direct_prereqs = [PathNodeOut(**p) for p in get_direct_prerequisites(note, viewer)]
    backlinks = [BacklinkItem(**b) for b in get_backlinks(note, viewer)]
    return NoteDetailResponse(
        note=serialized,
        redirected=redirected,
        direct_prereqs=direct_prereqs,
        chapters=chapters_out,
        prev_chapter=prev_chapter,
        next_chapter=next_chapter,
        backlinks=backlinks,
    )


@router.get("/by-slug/{username}/{slug}/path", response_model=ReadingPathOut)
def get_note_reading_path_by_slug(
    username: str,
    slug: str,
    viewer: User | None = Depends(get_current_user),
):
    """Retrieve the topological reading path for a visible note by username and slug."""
    note, redirected = get_visible_note(viewer, username, slug)
    if not note:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Note not found"}},
        )
    path_data = build_reading_path(note, viewer)
    return ReadingPathOut(
        root=PathNodeOut(**path_data["root"]),
        steps=[PathNodeOut(**s) for s in path_data["steps"]],
        warnings=path_data["warnings"],
        has_cycle=path_data["has_cycle"],
        redirected=redirected,
    )


@router.get("/{note_id}/path", response_model=ReadingPathOut)
def get_note_reading_path(
    note_id: int,
    viewer: User | None = Depends(get_current_user),
):
    """Retrieve the topological reading path for a visible note by ID."""
    note = (
        Note.objects.filter(visible_notes_q(viewer))
        .filter(id=note_id)
        .select_related("author")
        .first()
    )
    if not note:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Note not found"}},
        )
    path_data = build_reading_path(note, viewer)
    return ReadingPathOut(
        root=PathNodeOut(**path_data["root"]),
        steps=[PathNodeOut(**s) for s in path_data["steps"]],
        warnings=path_data["warnings"],
        has_cycle=path_data["has_cycle"],
    )


@router.get("/{note_id}/backlinks", response_model=list[BacklinkItem])
def get_note_backlinks(
    note_id: int,
    viewer: User | None = Depends(get_current_user),
):
    """Return viewer-filtered backlinks pointing to this note."""
    note = Note.objects.filter(visible_notes_q(viewer)).filter(id=note_id).first()
    if not note:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Note not found"}},
        )
    return [BacklinkItem(**item) for item in get_backlinks(note, viewer)]


@router.get("/{note_id}/preview", response_model=NotePreviewOut)
def get_note_preview(
    note_id: int,
    viewer: User | None = Depends(get_current_user),
):
    """Return hover preview data for a visible note."""
    note = (
        Note.objects.filter(visible_notes_q(viewer))
        .filter(id=note_id)
        .select_related("author")
        .first()
    )
    if not note:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Note not found"}},
        )

    prereq_count = NoteLink.objects.filter(
        source=note,
        link_type="prereq",
        target__in=Note.objects.filter(visible_notes_q(viewer)),
    ).count()

    return NotePreviewOut(
        id=note.id,
        title=note.title,
        slug=note.slug,
        author_username=note.author.username,
        summary=note.summary,
        prereq_count=prereq_count,
    )


@router.get("/{note_id}", response_model=NoteOut)
def get_note_for_edit(
    note_id: int,
    request: Request,
    user: User = Depends(require_user),
):
    """Retrieve own note by ID for editing. Returns 404 if not found or not owner."""
    check_pat_scope(request, "read:notes")
    try:
        note = (
            Note.objects.filter(id=note_id, author=user)
            .select_related("author", "book", "book__category")
            .prefetch_related("tags", "references")
            .get()
        )
    except Note.DoesNotExist:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Note not found"}},
        ) from None
    return _serialize_note(note, include_editor_meta=True, viewer=user)


@router.patch("/{note_id}", response_model=NoteOut)
def patch_note(
    note_id: int,
    data: NoteUpdateIn,
    request: Request,
    user: User = Depends(require_user),
    _csrf: None = Depends(verify_csrf),
):
    """Update note fields. Only owner can update."""
    check_pat_scope(request, "write:notes")
    write_rate_limiter.check(f"write:{user.id}")
    try:
        note = update_note(
            author=user,
            note_id=note_id,
            title=data.title,
            content_md=data.content_md,
            tags=data.tags,
            visibility=data.visibility,
            is_published=data.is_published,
            custom_slug=data.slug,
            book_id=data.book_id if "book_id" in data.model_fields_set else _UNSET,
            sequence=data.sequence,
            references=(
                [r.model_dump() for r in data.references]
                if "references" in data.model_fields_set and data.references is not None
                else _UNSET
            ),
            expected_version=data.expected_version,
        )
    except NoteConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": {"code": "version_conflict", "message": str(exc)}},
        ) from None
    except Note.DoesNotExist:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Note not found"}},
        ) from None
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "validation_error", "message": str(exc)}},
        ) from exc
    return _serialize_note(note, include_editor_meta=True, viewer=user)


@router.get("/{note_id}/revisions", response_model=list[NoteRevisionItem])
def list_note_revisions(note_id: int, user: User = Depends(require_user)):
    """List saved revisions for an owned note (newest first)."""
    if not Note.objects.filter(id=note_id, author=user).exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Note not found"}},
        )
    revisions = NoteRevision.objects.filter(note_id=note_id).order_by("-created_at", "-id")[:100]
    return [NoteRevisionItem(id=r.id, created_at=r.created_at) for r in revisions]


@router.get("/{note_id}/revisions/{revision_id}", response_model=NoteRevisionDetail)
def get_note_revision(note_id: int, revision_id: int, user: User = Depends(require_user)):
    """Retrieve a single revision's content for an owned note."""
    try:
        revision = NoteRevision.objects.filter(
            id=revision_id, note_id=note_id, note__author=user
        ).get()
    except NoteRevision.DoesNotExist:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Revision not found"}},
        ) from None
    return NoteRevisionDetail(
        id=revision.id,
        content_md=revision.content_md,
        created_at=revision.created_at,
    )


@router.delete("/{note_id}")
def remove_note(
    note_id: int,
    request: Request,
    user: User = Depends(require_user),
    _csrf: None = Depends(verify_csrf),
):
    """Permanently delete note. Only owner can delete."""
    check_pat_scope(request, "write:notes")
    write_rate_limiter.check(f"write:{user.id}")
    try:
        delete_note(author=user, note_id=note_id)
    except Note.DoesNotExist:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Note not found"}},
        ) from None
    return {"ok": True}

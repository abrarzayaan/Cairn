from django.core.exceptions import ValidationError
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from api.deps import check_pat_scope, get_current_user, require_user, verify_csrf
from api.rate_limit import render_rate_limiter, write_rate_limiter
from api.schemas.power import (
    DraftRecallCardItem,
    DraftRecallCardsIn,
    DraftRecallCardsOut,
    MarkdownImportIn,
    MarkdownImportOut,
    QuickCaptureIn,
    QuickCaptureOut,
    RecallCardCreateIn,
    RecallCardOut,
    RecallRateIn,
    ReviewQueueOut,
    ReviewSummaryOut,
    UserActivityOut,
    UserGraphOut,
)
from apps.accounts.models import User
from apps.notes.models import RecallCard
from apps.notes.services.activity import get_user_activity_history
from apps.notes.services.capture import quick_capture
from apps.notes.services.graph import build_user_knowledge_graph
from apps.notes.services.importer import import_markdown_bundle
from apps.notes.services.recall import (
    apply_sm2_review,
    create_recall_card,
    delete_recall_card,
    draft_recall_cards,
    get_due_review_queue,
    get_review_summary,
    list_note_recall_cards,
)

router = APIRouter(tags=["power-features"])


def _serialize_recall_card(card: RecallCard, username: str) -> RecallCardOut:
    return RecallCardOut(
        id=card.id,
        note_id=card.note_id,
        note_title=card.note.title,
        note_slug=card.note.slug,
        author_username=username,
        book_title=card.note.book.title if card.note.book_id and card.note.book else None,
        origin=card.origin,
        prompt=card.prompt,
        answer=card.answer,
        ease_factor=round(float(card.ease_factor), 2),
        interval_days=card.interval_days,
        repetitions=card.repetitions,
        lapses=card.lapses,
        due_at=card.due_at,
        last_reviewed_at=card.last_reviewed_at,
        unlocks_titles=[],
    )


@router.get("/users/{username}/graph", response_model=UserGraphOut)
def get_user_graph_endpoint(
    username: str,
    request: Request,
    book: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    broken_only: bool = Query(default=False),
    viewer: User | None = Depends(get_current_user),
):
    """Return viewer-filtered prerequisite knowledge graph for `username`."""
    check_pat_scope(request, "read:notes")
    data = build_user_knowledge_graph(
        username,
        viewer,
        book_slug=book,
        tag=tag,
        broken_only=broken_only,
    )
    if data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "User not found"}},
        )
    return UserGraphOut(**data)


@router.get("/users/{username}/activity", response_model=UserActivityOut)
def get_user_activity_endpoint(
    username: str,
    request: Request,
    days: int = Query(default=365, ge=30, le=365),
    viewer: User | None = Depends(get_current_user),
):
    """Return binary daily contribution calendar and per-day history notes."""
    check_pat_scope(request, "read:notes")
    data = get_user_activity_history(username, viewer, days=days)
    if data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "User not found"}},
        )
    return UserActivityOut(**data)


@router.get("/review/summary", response_model=ReviewSummaryOut)
def get_review_summary_endpoint(
    request: Request,
    user: User = Depends(require_user),
):
    """Return due/total/reviewed recall card counts for the authenticated user."""
    check_pat_scope(request, "read:notes")
    return ReviewSummaryOut(**get_review_summary(user))


@router.get("/review/queue", response_model=ReviewQueueOut)
def get_review_queue_endpoint(
    request: Request,
    limit: int = Query(default=30, ge=1, le=50),
    user: User = Depends(require_user),
):
    """Return due recall cards ordered topologically by prerequisites."""
    check_pat_scope(request, "read:notes")
    return ReviewQueueOut(**get_due_review_queue(user, limit=limit))


@router.post("/review/cards/{card_id}/rate", response_model=RecallCardOut)
def rate_recall_card_endpoint(
    card_id: int,
    data: RecallRateIn,
    request: Request,
    user: User = Depends(require_user),
    _csrf: None = Depends(verify_csrf),
):
    """Apply SM-2 rating to an owned recall card."""
    check_pat_scope(request, "write:notes")
    write_rate_limiter.check(f"review:{user.id}")
    card = (
        RecallCard.objects.filter(id=card_id, author=user)
        .select_related("note", "note__book")
        .first()
    )
    if not card:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Recall card not found"}},
        )
    try:
        updated = apply_sm2_review(card, data.rating)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "validation_error", "message": str(exc)}},
        ) from None
    return _serialize_recall_card(updated, user.username)


@router.delete("/review/cards/{card_id}")
def delete_recall_card_endpoint(
    card_id: int,
    request: Request,
    user: User = Depends(require_user),
    _csrf: None = Depends(verify_csrf),
):
    """Delete an owned recall card."""
    check_pat_scope(request, "write:notes")
    if not delete_recall_card(user, card_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Recall card not found"}},
        )
    return {"ok": True}


@router.get("/notes/{note_id}/recall-cards", response_model=list[RecallCardOut])
def list_note_recall_cards_endpoint(
    note_id: int,
    request: Request,
    user: User = Depends(require_user),
):
    """List recall cards belonging to an owned note."""
    check_pat_scope(request, "read:notes")
    cards = list_note_recall_cards(user, note_id)
    if cards is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Note not found"}},
        )
    return [_serialize_recall_card(c, user.username) for c in cards]


@router.post(
    "/notes/{note_id}/recall-cards",
    response_model=RecallCardOut,
    status_code=status.HTTP_201_CREATED,
)
def create_note_recall_card_endpoint(
    note_id: int,
    data: RecallCardCreateIn,
    request: Request,
    user: User = Depends(require_user),
    _csrf: None = Depends(verify_csrf),
):
    """Create a manual or AI-drafted recall card on an owned note."""
    check_pat_scope(request, "write:notes")
    write_rate_limiter.check(f"write:{user.id}")
    try:
        card = create_recall_card(
            user,
            note_id,
            prompt=data.prompt,
            answer=data.answer,
            origin=data.origin,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "validation_error", "message": str(exc)}},
        ) from None
    if card is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "Note not found"}},
        )
    return _serialize_recall_card(card, user.username)


@router.post("/notes/draft-recall-cards", response_model=DraftRecallCardsOut)
def draft_recall_cards_endpoint(
    data: DraftRecallCardsIn,
    request: Request,
    user: User = Depends(require_user),
    _csrf: None = Depends(verify_csrf),
):
    """Draft grounded Q&A recall cards from note Markdown (never auto-saved)."""
    check_pat_scope(request, "read:notes")
    render_rate_limiter.check(f"recall_draft:{user.id}")
    provider, cards = draft_recall_cards(
        title=data.title,
        content_md=data.content_md,
        count=data.count,
    )
    return DraftRecallCardsOut(
        provider=provider,
        cards=[DraftRecallCardItem(**c) for c in cards],
    )


@router.post("/import/markdown", response_model=MarkdownImportOut)
def import_markdown_endpoint(
    data: MarkdownImportIn,
    request: Request,
    user: User = Depends(require_user),
    _csrf: None = Depends(verify_csrf),
):
    """Preview (dry_run=true) or atomically import Obsidian/Markdown ZIP bundles."""
    check_pat_scope(request, "write:notes")
    write_rate_limiter.check(f"import:{user.id}")
    try:
        result = import_markdown_bundle(
            user,
            zip_base64=data.zip_base64,
            files=[f.model_dump() for f in data.files] if data.files else None,
            dry_run=data.dry_run,
            default_visibility=data.default_visibility,
            create_books=data.create_books,
            on_conflict=data.on_conflict,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "validation_error",
                    "message": exc.messages[0] if exc.messages else str(exc),
                }
            },
        ) from None
    return MarkdownImportOut(**result)


@router.post(
    "/notes/quick-capture",
    response_model=QuickCaptureOut,
    status_code=status.HTTP_201_CREATED,
)
def quick_capture_endpoint(
    data: QuickCaptureIn,
    request: Request,
    user: User = Depends(require_user),
    _csrf: None = Depends(verify_csrf),
):
    """Sub-3-second snippet/reference capture (new note or append to Scratchpad)."""
    check_pat_scope(request, "write:notes")
    write_rate_limiter.check(f"write:{user.id}")
    try:
        note = quick_capture(
            user,
            mode=data.mode,
            title=data.title,
            content_md=data.content_md,
            tags=data.tags,
            book_id=data.book_id,
            reference_url=data.reference_url,
            reference_title=data.reference_title,
            visibility=data.visibility,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "validation_error",
                    "message": exc.messages[0] if exc.messages else str(exc),
                }
            },
        ) from None
    return QuickCaptureOut(
        id=note.id,
        title=note.title,
        slug=note.slug,
        author_username=user.username,
        visibility=note.visibility,
        mode=data.mode,
        updated_at=note.updated_at,
    )

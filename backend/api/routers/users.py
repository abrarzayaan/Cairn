from datetime import datetime

from django.core.exceptions import ValidationError
from django.middleware.csrf import _get_new_csrf_string, _mask_cipher_secret
from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel

from api.deps import _get_session_store, get_current_user, require_user, verify_csrf
from api.rate_limit import avatar_rate_limiter, get_client_ip
from api.schemas.notes import BookSummaryOut, CategoryOut
from api.schemas.users import AuthStatus, DeleteAccountIn, UpdateBioIn, UserOut
from apps.accounts.ascii_avatar import get_github_ascii_avatar
from apps.accounts.models import User
from apps.accounts.services import delete_user_account, export_user_notes_zip, update_user_bio
from apps.moderation.services import invalidate_user_sessions
from apps.search.services import get_user_profile

router = APIRouter(tags=["auth"])


class ProfileNoteOut(BaseModel):
    id: int
    title: str
    slug: str
    author_username: str
    visibility: str
    tags: list[str] = []
    snippet: str = ""
    book_id: int | None = None
    book_title: str | None = None
    book_slug: str | None = None
    category_name: str | None = None
    sequence: int = 1
    prereq_count: int = 0
    updated_at: datetime


class ProfileTopicOut(BaseModel):
    name: str
    count: int


class UserProfileOut(BaseModel):
    username: str
    bio: str
    created_at: datetime
    books: list[BookSummaryOut] = []
    categories: list[CategoryOut] = []
    notes: list[ProfileNoteOut] = []
    topics: list[ProfileTopicOut] = []
    next_cursor: str | None = None
    is_self: bool = False


class AsciiAvatarOut(BaseModel):
    available: bool = False
    light: str = ""
    dark: str = ""
    cols: int = 24
    rows: int = 12


@router.get("/auth/me", response_model=AuthStatus)
def get_me(
    response: Response,
    user: User | None = Depends(get_current_user),
    csrftoken: str | None = Cookie(None),
):
    if not csrftoken:
        token = _mask_cipher_secret(_get_new_csrf_string())
        response.set_cookie(
            "csrftoken",
            token,
            httponly=False,
            samesite="lax",
            path="/",
        )
    if not user:
        return AuthStatus(authenticated=False, user=None)
    return AuthStatus(
        authenticated=True,
        user=UserOut(id=user.id, username=user.username, bio=user.bio),
    )


@router.post("/auth/bio", response_model=UserOut, dependencies=[Depends(verify_csrf)])
def set_bio(data: UpdateBioIn, user: User = Depends(require_user)):
    updated = update_user_bio(user, data.bio)
    return UserOut(id=updated.id, username=updated.username, bio=updated.bio)


@router.post("/auth/logout")
def logout(response: Response, sessionid: str | None = Cookie(None)):
    if sessionid:
        _get_session_store(sessionid).flush()
    response.delete_cookie("sessionid")
    return {"ok": True}


@router.post("/auth/logout-all", dependencies=[Depends(verify_csrf)])
def logout_all_devices(
    response: Response,
    user: User = Depends(require_user),
    sessionid: str | None = Cookie(None),
):
    """Revoke every active server-side session belonging to the authenticated user."""
    revoked = invalidate_user_sessions(user)
    if sessionid:
        _get_session_store(sessionid).flush()
    response.delete_cookie("sessionid")
    return {"ok": True, "revoked": revoked}


@router.get("/auth/export")
def export_notes(user: User = Depends(require_user)):
    """Export all of the authenticated user's notes as a Markdown ZIP archive."""
    zip_bytes = export_user_notes_zip(user)
    filename = f"cairn-{user.username}-export.zip"
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/auth/delete-account", dependencies=[Depends(verify_csrf)])
def delete_account(
    data: DeleteAccountIn,
    response: Response,
    user: User = Depends(require_user),
    sessionid: str | None = Cookie(None),
):
    """Permanently delete the authenticated user's account after username confirmation."""
    try:
        delete_user_account(user, data.confirm_username)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "confirmation_mismatch",
                    "message": exc.messages[0] if exc.messages else str(exc),
                }
            },
        ) from None

    if sessionid:
        _get_session_store(sessionid).flush()
    response.delete_cookie("sessionid")
    return {"ok": True}


@router.get("/users/{username}/profile", response_model=UserProfileOut)
def user_profile(
    username: str,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    viewer: User | None = Depends(get_current_user),
):
    """Retrieve a user's public profile and visible notes."""
    try:
        profile = get_user_profile(viewer, username, cursor=cursor, limit=limit)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "invalid_cursor", "message": str(exc)}},
        ) from None
    if not profile:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "User not found"}},
        )
    return profile


@router.get("/users/{username}/ascii-avatar", response_model=AsciiAvatarOut)
def user_ascii_avatar(username: str, request: Request, response: Response):
    """Return a cached, live GitHub-synced Unicode Braille avatar (zero DB storage)."""
    client_ip = get_client_ip(request)
    avatar_rate_limiter.check(f"avatar:ip:{client_ip}")

    user = (
        User.objects.filter(username__iexact=username, is_banned=False)
        .only("id", "github_id")
        .first()
    )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "not_found", "message": "User not found"}},
        )

    result = get_github_ascii_avatar(user.github_id)
    if result.get("available"):
        response.headers["Cache-Control"] = "public, max-age=3600, stale-while-revalidate=600"
    else:
        response.headers["Cache-Control"] = "public, max-age=120"
    return AsciiAvatarOut(**result)

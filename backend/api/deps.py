from importlib import import_module

from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore as DbSessionStore
from django.middleware.csrf import (
    CSRF_TOKEN_LENGTH,
    _check_token_format,
    _does_token_match,
    _unmask_cipher_token,
)
from fastapi import Cookie, Depends, HTTPException, Request, status

from apps.accounts.models import User
from apps.accounts.tokens import verify_api_token


def _get_session_store(session_key: str):
    engine_mod = import_module(settings.SESSION_ENGINE)
    store_cls = getattr(engine_mod, "SessionStore", DbSessionStore)
    return store_cls(session_key=session_key)


def get_current_user(request: Request, sessionid: str | None = Cookie(None)) -> User | None:
    """Extract authenticated User from Bearer PAT (`crn_...`) or Django sessionid cookie."""
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        raw_token = auth_header[7:].strip()
        token_obj = verify_api_token(raw_token)
        if not token_obj:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error": {"code": "invalid_token", "message": "Invalid or expired API token"}
                },
            )
        request.state.api_token = token_obj
        request.state.auth_via_pat = True
        return token_obj.user

    request.state.api_token = None
    request.state.auth_via_pat = False
    if not sessionid:
        return None
    session = _get_session_store(sessionid)
    user_id = session.get("_auth_user_id")
    if not user_id:
        return None
    try:
        user = User.objects.get(pk=user_id)
        if user.is_banned or not user.is_active:
            return None
        return user
    except User.DoesNotExist:
        return None


def require_user(current_user: User | None = Depends(get_current_user)) -> User:
    """Dependency that requires an authenticated user (session or PAT)."""
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "unauthorized", "message": "Sign in required"}},
        )
    return current_user


def check_pat_scope(request: Request, required_scope: str) -> None:
    """Enforce PAT scope when request is authenticated via Bearer token (cookies have full access)."""
    if getattr(request.state, "auth_via_pat", False):
        token_obj = getattr(request.state, "api_token", None)
        scopes = (token_obj.scopes or []) if token_obj else []
        if required_scope not in scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": {
                        "code": "insufficient_scope",
                        "message": f"Token requires '{required_scope}' scope.",
                    }
                },
            )


def require_session_only(request: Request) -> None:
    """Forbid sensitive account/token-management endpoints from being called via PAT."""
    if getattr(request.state, "auth_via_pat", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": {
                    "code": "session_required",
                    "message": "This action requires a browser session.",
                }
            },
        )


def verify_csrf(request: Request, csrftoken: str | None = Cookie(None)):
    """Verify X-CSRFToken against Django's csrftoken cookie (skipped for verified Bearer PATs)."""
    if getattr(request.state, "auth_via_pat", False) and getattr(request.state, "api_token", None):
        return
    header_token = request.headers.get("x-csrftoken") or request.headers.get("X-CSRFToken")
    if not header_token or not csrftoken:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "csrf_missing", "message": "CSRF token missing"}},
        )
    try:
        _check_token_format(header_token)
        _check_token_format(csrftoken)
        secret = (
            _unmask_cipher_token(csrftoken) if len(csrftoken) == CSRF_TOKEN_LENGTH else csrftoken
        )
        if not _does_token_match(header_token, secret):
            raise ValueError
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": {"code": "csrf_mismatch", "message": "CSRF token mismatch"}},
        ) from None

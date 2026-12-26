import hashlib
import secrets
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.accounts.models import ApiToken, User

TOKEN_PREFIX = "crn_"
VALID_TOKEN_SCOPES = ("read:notes", "read:search", "write:notes")
MAX_ACTIVE_TOKENS_PER_USER = 10
_LAST_USED_UPDATE_INTERVAL = timedelta(seconds=60)


def hash_raw_token(raw_token: str) -> str:
    """Return SHA-256 hex digest of a raw personal access token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_api_token(
    user: User,
    *,
    name: str,
    scopes: list[str],
    expires_in_days: int | None = None,
) -> tuple[ApiToken, str]:
    """Create a scoped hashed PAT and return (ApiToken, raw_token_shown_once)."""
    clean_name = (name or "").strip()
    if not clean_name or len(clean_name) > 80:
        raise ValidationError("Token name is required and must be 80 characters or fewer.")

    clean_scopes = list(dict.fromkeys(s.strip() for s in (scopes or []) if s and s.strip()))
    if not clean_scopes:
        raise ValidationError("Select at least one token scope.")
    invalid = [s for s in clean_scopes if s not in VALID_TOKEN_SCOPES]
    if invalid:
        raise ValidationError(f"Invalid scope(s): {', '.join(invalid)}.")

    active_count = ApiToken.objects.filter(user=user, revoked_at__isnull=True).count()
    if active_count >= MAX_ACTIVE_TOKENS_PER_USER:
        raise ValidationError(
            f"You can have at most {MAX_ACTIVE_TOKENS_PER_USER} active API tokens."
        )

    expires_at = None
    if expires_in_days is not None:
        if expires_in_days < 1 or expires_in_days > 365:
            raise ValidationError("Expiration must be between 1 and 365 days.")
        expires_at = timezone.now() + timedelta(days=expires_in_days)

    raw_token = f"{TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
    token = ApiToken.objects.create(
        user=user,
        name=clean_name,
        token_prefix=raw_token[:12],
        token_hash=hash_raw_token(raw_token),
        scopes=clean_scopes,
        expires_at=expires_at,
    )
    return token, raw_token


def verify_api_token(raw_token: str) -> ApiToken | None:
    """Validate a raw Bearer PAT; returns ApiToken or None if invalid/revoked/expired/banned."""
    raw = (raw_token or "").strip()
    if not raw.startswith(TOKEN_PREFIX) or len(raw) < 16:
        return None

    digest = hash_raw_token(raw)
    token = (
        ApiToken.objects.select_related("user")
        .filter(token_hash=digest, revoked_at__isnull=True)
        .first()
    )
    if not token:
        return None

    now = timezone.now()
    if token.expires_at is not None and token.expires_at <= now:
        return None
    if token.user.is_banned or not token.user.is_active:
        return None

    if token.last_used_at is None or (now - token.last_used_at) >= _LAST_USED_UPDATE_INTERVAL:
        ApiToken.objects.filter(pk=token.pk).update(last_used_at=now)
        token.last_used_at = now

    return token


def revoke_api_token(user: User, token_id: int) -> bool:
    """Soft-revoke an owned API token immediately."""
    updated = ApiToken.objects.filter(
        pk=token_id,
        user=user,
        revoked_at__isnull=True,
    ).update(revoked_at=timezone.now())
    return updated > 0

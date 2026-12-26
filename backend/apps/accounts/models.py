from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.db.models.functions import Lower


class UserManager(BaseUserManager):
    def create_user(self, username, github_id=None, password=None, **extra_fields):
        if not username:
            raise ValueError("The Username field must be set")
        user = self.model(username=username, github_id=github_id, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, username, github_id=None, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if not github_id:
            # Generate a negative id for staff created via CLI if not provided
            github_id = -1
        return self.create_user(username, github_id=github_id, password=password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    github_id = models.BigIntegerField(unique=True, null=True, blank=True)
    username = models.CharField(max_length=39, unique=True)
    bio = models.CharField(max_length=280, default="", blank=True)
    is_banned = models.BooleanField(default=False)
    banned_reason = models.TextField(default="", blank=True)
    is_staff = models.BooleanField(default=False)
    is_superuser = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    public_note_count = models.PositiveIntegerField(default=0)
    published_note_count = models.PositiveIntegerField(default=0)
    public_book_count = models.PositiveIntegerField(default=0)
    published_book_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = []

    class Meta:
        db_table = "users"
        indexes = [
            models.Index(Lower("username"), name="users_username_lower_idx"),
        ]

    def __str__(self):
        return self.username


class ApiToken(models.Model):
    """Scoped personal access token (SHA-256 hashed; raw token is shown only once at creation)."""

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="api_tokens",
    )
    name = models.CharField(max_length=80)
    token_prefix = models.CharField(max_length=16)
    token_hash = models.CharField(max_length=64, unique=True)
    scopes = models.JSONField(default=list)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "api_tokens"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["user", "revoked_at"], name="api_tokens_user_revoked_idx"),
        ]

    def __str__(self):
        return f"{self.name} ({self.token_prefix}...) [@{self.user.username}]"

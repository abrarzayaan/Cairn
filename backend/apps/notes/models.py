from django.conf import settings
from django.contrib.postgres.search import SearchVectorField
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class Tag(models.Model):
    name = models.CharField(max_length=30, unique=True)  # lowercase, a-z0-9-

    class Meta:
        db_table = "tags"

    def __str__(self):
        return f"#{self.name}"


class Category(models.Model):
    """Canonical globally deduplicated topic category dictionary."""

    name = models.CharField(max_length=60)
    slug = models.CharField(max_length=70, unique=True)
    description = models.CharField(max_length=200, default="", blank=True)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "categories"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="categories_name_lower_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["is_default", "name"], name="categories_default_name_idx"),
        ]

    def __str__(self):
        return self.name


class UserCategory(models.Model):
    """Lazy personal desk shelf linking a user to a canonical Category."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="desk_categories",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="user_shelves",
    )
    description = models.CharField(max_length=200, default="", blank=True)
    sort_order = models.SmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "user_categories"
        ordering = ["sort_order", "category__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "category"],
                name="user_categories_user_cat_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "sort_order"], name="user_categories_user_idx"),
        ]

    def __str__(self):
        return f"{self.category.name} (@{self.user.username})"


class Book(models.Model):
    VISIBILITY_CHOICES = [
        ("public", "Public"),
        ("private", "Private"),
    ]
    MODERATION_CHOICES = [
        ("ok", "OK"),
        ("hidden", "Hidden"),
    ]

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="books",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="books",
    )
    title = models.CharField(max_length=120)
    slug = models.CharField(max_length=140)
    description = models.CharField(max_length=400, default="", blank=True)
    visibility = models.CharField(
        max_length=10,
        default="private",
        choices=VISIBILITY_CHOICES,
    )
    is_published = models.BooleanField(default=False)
    moderation = models.CharField(
        max_length=10,
        default="ok",
        choices=MODERATION_CHOICES,
    )
    moderation_note = models.TextField(default="", blank=True)
    chapter_count = models.PositiveIntegerField(default=0)
    published_chapter_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "books"
        constraints = [
            models.UniqueConstraint(
                fields=["author", "slug"],
                name="books_author_slug_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(visibility__in=["public", "private"]),
                name="books_visibility_check",
            ),
            models.CheckConstraint(
                condition=models.Q(visibility="public") | models.Q(is_published=False),
                name="books_published_requires_public_check",
            ),
            models.CheckConstraint(
                condition=models.Q(moderation__in=["ok", "hidden"]),
                name="books_moderation_check",
            ),
        ]
        indexes = [
            models.Index(fields=["author", "-updated_at"], name="books_author_idx"),
            models.Index(fields=["category", "-updated_at"], name="books_category_idx"),
            models.Index(
                fields=["-updated_at"],
                name="books_published_idx",
                condition=models.Q(visibility="public", is_published=True, moderation="ok"),
            ),
        ]

    def __str__(self):
        return f"{self.title} (@{self.author.username})"


class Note(models.Model):
    VISIBILITY_CHOICES = [
        ("public", "Public"),
        ("private", "Private"),
    ]
    MODERATION_CHOICES = [
        ("ok", "OK"),
        ("hidden", "Hidden"),
    ]

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notes",
    )
    book = models.ForeignKey(
        Book,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notes",
    )
    sequence = models.PositiveIntegerField(default=1)
    title = models.CharField(max_length=120)
    slug = models.CharField(max_length=140)
    content_md = models.TextField(default="", blank=True)
    content_html = models.TextField(default="", blank=True)
    summary = models.CharField(max_length=220, default="", blank=True)
    visibility = models.CharField(
        max_length=10,
        default="private",
        choices=VISIBILITY_CHOICES,
    )
    is_published = models.BooleanField(default=False)
    moderation = models.CharField(
        max_length=10,
        default="ok",
        choices=MODERATION_CHOICES,
    )
    moderation_note = models.TextField(default="", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    prereq_count = models.PositiveIntegerField(default=0)
    version = models.PositiveIntegerField(default=1)
    search_vector = SearchVectorField(null=True, blank=True)

    tags = models.ManyToManyField(
        Tag,
        through="NoteTag",
        related_name="notes",
        blank=True,
    )

    class Meta:
        db_table = "notes"
        constraints = [
            models.UniqueConstraint(
                fields=["author", "slug"],
                name="notes_author_slug_unique",
            ),
            models.UniqueConstraint(
                "author",
                Lower("title"),
                name="notes_author_title_lower_idx",
            ),
            models.CheckConstraint(
                condition=models.Q(visibility__in=["public", "private"]),
                name="notes_visibility_check",
            ),
            models.CheckConstraint(
                condition=models.Q(visibility="public") | models.Q(is_published=False),
                name="notes_published_requires_public_check",
            ),
            models.CheckConstraint(
                condition=models.Q(moderation__in=["ok", "hidden"]),
                name="notes_moderation_check",
            ),
        ]
        indexes = [
            models.Index(fields=["author", "-updated_at"], name="notes_author_idx"),
            models.Index(fields=["book", "sequence", "id"], name="notes_book_seq_idx"),
            models.Index(
                fields=["-updated_at"],
                name="notes_public_idx",
                condition=models.Q(visibility="public", moderation="ok"),
            ),
            models.Index(
                fields=["-updated_at"],
                name="notes_published_idx",
                condition=models.Q(visibility="public", is_published=True, moderation="ok"),
            ),
        ]

    def __str__(self):
        return f"{self.title} by @{self.author.username}"


class NoteTag(models.Model):
    note = models.ForeignKey(Note, on_delete=models.CASCADE)
    tag = models.ForeignKey(Tag, on_delete=models.CASCADE)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "note_tags"
        unique_together = (("note", "tag"),)
        indexes = [
            models.Index(fields=["tag"], name="note_tags_tag_idx"),
        ]


class NoteLink(models.Model):
    TYPE_CHOICES = [
        ("related", "Related"),
        ("prereq", "Prerequisite"),
        ("deep", "Deep Dive"),
    ]

    source = models.ForeignKey(
        Note,
        on_delete=models.CASCADE,
        related_name="outgoing_links",
    )
    target = models.ForeignKey(
        Note,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="incoming_links",
    )
    target_ref = models.CharField(max_length=200)
    link_type = models.CharField(
        max_length=10,
        default="related",
        choices=TYPE_CHOICES,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "note_links"
        constraints = [
            models.UniqueConstraint(
                fields=["source", "target_ref", "link_type"],
                name="note_links_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(link_type__in=["related", "prereq", "deep"]),
                name="note_links_type_check",
            ),
        ]
        indexes = [
            models.Index(fields=["target", "link_type"], name="note_links_target_idx"),
            models.Index(
                Lower("target_ref"),
                name="note_links_pending_ref_idx",
                condition=models.Q(target__isnull=True),
            ),
        ]

    def __str__(self):
        return f"{self.source.slug} -> {self.target_ref} ({self.link_type})"


class NoteRevision(models.Model):
    note = models.ForeignKey(
        Note,
        on_delete=models.CASCADE,
        related_name="revisions",
    )
    title = models.CharField(max_length=120)
    content_md = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "note_revisions"
        indexes = [
            models.Index(fields=["note", "-created_at"], name="note_revisions_note_idx"),
        ]

    def __str__(self):
        return f"Revision of {self.note.slug} at {self.created_at}"


class SlugHistory(models.Model):
    note = models.ForeignKey(
        Note,
        on_delete=models.CASCADE,
        related_name="slug_history",
    )
    old_slug = models.CharField(max_length=140)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="slug_history",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "slug_history"
        constraints = [
            models.UniqueConstraint(
                fields=["author", "old_slug"],
                name="slug_history_author_old_slug",
            ),
        ]

    def __str__(self):
        return f"{self.author.username}/{self.old_slug} -> {self.note.slug}"


class NoteChunkEmbedding(models.Model):
    """Chunked vector embedding for hybrid semantic search (pgvector HNSW on Postgres)."""

    note = models.ForeignKey(
        Note,
        on_delete=models.CASCADE,
        related_name="embeddings",
    )
    chunk_index = models.PositiveSmallIntegerField(default=0)
    content_hash = models.CharField(max_length=64)
    provider = models.CharField(max_length=32, default="disabled")
    embedding_json = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "note_chunk_embeddings"
        ordering = ["note_id", "chunk_index"]
        constraints = [
            models.UniqueConstraint(
                fields=["note", "chunk_index"],
                name="note_chunk_emb_note_idx_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["note", "content_hash"], name="note_chunk_emb_hash_idx"),
        ]

    def __str__(self):
        return f"Embedding {self.note_id}#{self.chunk_index} ({self.provider})"


class NoteReference(models.Model):
    TYPE_CHOICES = [
        ("video", "Video"),
        ("image", "Image"),
        ("link", "Link"),
    ]
    HEALTH_CHOICES = [
        ("unchecked", "Unchecked"),
        ("ok", "OK"),
        ("broken", "Broken"),
    ]

    note = models.ForeignKey(
        Note,
        on_delete=models.CASCADE,
        related_name="references",
    )
    title = models.CharField(max_length=120, default="", blank=True)
    url = models.URLField(max_length=500)
    ref_type = models.CharField(
        max_length=10,
        default="link",
        choices=TYPE_CHOICES,
    )
    health_status = models.CharField(
        max_length=12,
        default="unchecked",
        choices=HEALTH_CHOICES,
    )
    http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    position = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "note_references"
        ordering = ["position", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ref_type__in=["video", "image", "link"]),
                name="note_references_type_check",
            ),
            models.CheckConstraint(
                condition=models.Q(health_status__in=["unchecked", "ok", "broken"]),
                name="note_references_health_check",
            ),
        ]
        indexes = [
            models.Index(fields=["note", "position", "id"], name="note_references_note_idx"),
            models.Index(
                fields=["health_status", "last_checked_at"],
                name="note_references_health_idx",
            ),
        ]

    def __str__(self):
        label = self.title or self.url
        return f"{self.note.slug} ref: {label}"


class RecallCard(models.Model):
    """Spaced-repetition active recall card linked to a note (strictly private to author)."""

    ORIGIN_CHOICES = [
        ("markdown", "Markdown"),
        ("manual", "Manual"),
        ("ai", "AI"),
    ]

    note = models.ForeignKey(
        Note,
        on_delete=models.CASCADE,
        related_name="recall_cards",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="recall_cards",
    )
    source_key = models.CharField(max_length=64, default="", blank=True)
    origin = models.CharField(
        max_length=16,
        default="markdown",
        choices=ORIGIN_CHOICES,
    )
    prompt = models.TextField()
    answer = models.TextField()
    ease_factor = models.FloatField(default=2.5)
    interval_days = models.PositiveIntegerField(default=0)
    repetitions = models.PositiveIntegerField(default=0)
    lapses = models.PositiveIntegerField(default=0)
    due_at = models.DateTimeField(default=timezone.now)
    last_reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "recall_cards"
        ordering = ["due_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(origin__in=["markdown", "manual", "ai"]),
                name="recall_cards_origin_check",
            ),
            models.CheckConstraint(
                condition=models.Q(ease_factor__gte=1.3),
                name="recall_cards_ease_check",
            ),
        ]
        indexes = [
            models.Index(fields=["author", "due_at"], name="recall_cards_author_due_idx"),
            models.Index(fields=["note", "origin"], name="recall_cards_note_origin_idx"),
        ]

    def __str__(self):
        return f"RecallCard({self.note_id}): {self.prompt[:40]}"

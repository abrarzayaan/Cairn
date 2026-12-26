from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class GraphBookFacet(BaseModel):
    id: int
    title: str
    slug: str
    category_name: str | None = None
    category_slug: str | None = None


class GraphNodeOut(BaseModel):
    key: str
    id: int | None = None
    title: str
    slug: str | None = None
    author_username: str | None = None
    book_id: int | None = None
    book_title: str | None = None
    book_slug: str | None = None
    category_name: str | None = None
    category_slug: str | None = None
    sequence: int = 1
    visibility: str
    is_published: bool = False
    tags: list[str] = []
    status: Literal["ok", "missing", "private"] = "ok"
    layer: int = 0
    in_degree: int = 0
    out_degree: int = 0
    has_missing_links: bool = False
    is_orphan: bool = False


class GraphEdgeOut(BaseModel):
    source: str
    target: str
    link_type: Literal["prereq", "deep", "related"] | str


class GraphStatsOut(BaseModel):
    total_notes: int = 0
    total_edges: int = 0
    missing_links: int = 0
    orphan_notes: int = 0


class UserGraphOut(BaseModel):
    username: str
    is_self: bool = False
    nodes: list[GraphNodeOut] = []
    edges: list[GraphEdgeOut] = []
    books: list[GraphBookFacet] = []
    tags: list[str] = []
    stats: GraphStatsOut
    truncated: bool = False


class ReviewSummaryOut(BaseModel):
    due_count: int = 0
    total_cards: int = 0
    reviewed_today: int = 0


class RecallCardOut(BaseModel):
    id: int
    note_id: int
    note_title: str
    note_slug: str
    author_username: str
    book_title: str | None = None
    origin: Literal["markdown", "manual", "ai"] | str
    prompt: str
    answer: str
    ease_factor: float
    interval_days: int
    repetitions: int
    lapses: int
    due_at: datetime
    last_reviewed_at: datetime | None = None
    unlocks_titles: list[str] = []


class ReviewQueueOut(ReviewSummaryOut):
    cards: list[RecallCardOut] = []


class RecallCardCreateIn(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=1000)
    answer: str = Field(..., min_length=1, max_length=4000)
    origin: Literal["manual", "ai"] = "manual"


class RecallRateIn(BaseModel):
    rating: Literal["again", "hard", "good", "easy"]


class DraftRecallCardsIn(BaseModel):
    title: str = Field(default="", max_length=120)
    content_md: str = Field(default="", max_length=100000)
    count: int = Field(default=3, ge=1, le=5)


class DraftRecallCardItem(BaseModel):
    prompt: str
    answer: str


class DraftRecallCardsOut(BaseModel):
    provider: str
    cards: list[DraftRecallCardItem] = []


class ImportMarkdownFileIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=300)
    content: str = Field(default="", max_length=100000)


class MarkdownImportIn(BaseModel):
    zip_base64: str | None = Field(default=None)
    files: list[ImportMarkdownFileIn] | None = Field(default=None, max_length=200)
    dry_run: bool = True
    default_visibility: Literal["private", "public"] = "private"
    create_books: bool = True
    on_conflict: Literal["rename", "skip"] = "rename"


class ImportBookOut(BaseModel):
    id: int
    title: str
    slug: str


class ImportNotePreviewOut(BaseModel):
    path: str
    title: str
    book_title: str | None = None
    sequence: int | None = None
    tags: list[str] = []
    visibility: str
    action: Literal["create", "skip"]
    link_count: int = 0
    resolved_link_count: int = 0
    slug: str | None = None
    note_id: int | None = None


class MarkdownImportOut(BaseModel):
    dry_run: bool
    books_to_create: list[str] = []
    books_created: list[ImportBookOut] = []
    notes: list[ImportNotePreviewOut] = []
    created_count: int = 0
    skipped_count: int = 0
    total_links: int = 0
    resolved_links: int = 0
    warnings: list[str] = []


class QuickCaptureIn(BaseModel):
    mode: Literal["note", "scratchpad"] = "note"
    title: str = Field(default="", max_length=120)
    content_md: str = Field(default="", max_length=50000)
    tags: list[str] = Field(default_factory=list, max_length=5)
    book_id: int | None = None
    reference_url: str = Field(default="", max_length=500)
    reference_title: str = Field(default="", max_length=120)
    visibility: Literal["private", "public"] = "private"


class QuickCaptureOut(BaseModel):
    id: int
    title: str
    slug: str
    author_username: str
    visibility: str
    mode: str
    updated_at: datetime


class ActivityItemOut(BaseModel):
    kind: Literal["note_created", "note_updated", "book_created", "review"] | str
    label: str
    title: str
    href: str


class ActivityDayOut(BaseModel):
    date: str
    items: list[ActivityItemOut] = []


class UserActivityOut(BaseModel):
    username: str
    start_date: str
    end_date: str
    active_days: list[ActivityDayOut] = []

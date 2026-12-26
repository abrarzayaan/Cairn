from datetime import datetime

from pydantic import BaseModel, Field


class CategoryOut(BaseModel):
    id: int
    name: str
    slug: str
    description: str = ""
    book_count: int = 0


class CategoryCreateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    description: str = Field(default="", max_length=200)


class CategoryUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    description: str | None = Field(default=None, max_length=200)


class BookCreateIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    category_id: int | None = None
    description: str = Field(default="", max_length=400)
    visibility: str = Field(default="private", pattern="^(public|private)$")
    is_published: bool = False
    slug: str | None = Field(default=None, max_length=140)


class BookUpdateIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    category_id: int | None = None
    description: str | None = Field(default=None, max_length=400)
    visibility: str | None = Field(default=None, pattern="^(public|private)$")
    is_published: bool | None = None
    slug: str | None = Field(default=None, max_length=140)


class BookReorderIn(BaseModel):
    ordered_note_ids: list[int] = Field(..., min_length=1)


class BookSummaryOut(BaseModel):
    id: int
    title: str
    slug: str
    description: str = ""
    visibility: str
    is_published: bool = False
    moderation: str = "ok"
    moderation_note: str = ""
    author_username: str
    category: CategoryOut
    chapter_count: int = 0
    created_at: datetime
    updated_at: datetime


class ChapterRefOut(BaseModel):
    id: int
    title: str
    slug: str
    sequence: int
    visibility: str
    is_published: bool = False
    summary: str = ""
    updated_at: datetime


class BookDetailOut(BaseModel):
    book: BookSummaryOut
    chapters: list[ChapterRefOut] = []


class NoteReferenceIn(BaseModel):
    title: str = Field(default="", max_length=120)
    url: str = Field(..., min_length=1, max_length=500)
    ref_type: str | None = Field(default=None, pattern="^(video|image|link)$")


class NoteReferenceOut(BaseModel):
    id: int
    title: str = ""
    url: str
    ref_type: str = "link"
    health_status: str = "unchecked"
    last_checked_at: datetime | None = None
    position: int = 0


class NoteCreateIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    content_md: str = Field(default="", max_length=100000)
    tags: list[str] = Field(default_factory=list, max_length=5)
    visibility: str = Field(default="private", pattern="^(public|private)$")
    is_published: bool = False
    slug: str | None = Field(default=None, max_length=140)
    book_id: int | None = None
    sequence: int | None = Field(default=None, ge=1)
    references: list[NoteReferenceIn] = Field(default_factory=list, max_length=20)


class NoteUpdateIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    content_md: str | None = Field(default=None, max_length=100000)
    tags: list[str] | None = Field(default=None, max_length=5)
    visibility: str | None = Field(default=None, pattern="^(public|private)$")
    is_published: bool | None = None
    slug: str | None = Field(default=None, max_length=140)
    book_id: int | None = None
    sequence: int | None = Field(default=None, ge=1)
    references: list[NoteReferenceIn] | None = Field(default=None, max_length=20)
    expected_version: int | None = Field(default=None, ge=1)


class RenderLinkOut(BaseModel):
    target_ref: str
    link_type: str
    status: str = "missing"  # resolved | missing | private


class NoteOut(BaseModel):
    id: int
    title: str
    slug: str
    content_md: str
    content_html: str = ""
    visibility: str
    is_published: bool = False
    moderation: str
    moderation_note: str = ""
    tags: list[str] = []
    author_username: str
    book: BookSummaryOut | None = None
    sequence: int = 1
    version: int = 1
    created_at: datetime
    updated_at: datetime
    links: list[RenderLinkOut] = []
    references: list[NoteReferenceOut] = []
    cycle_warnings: list[str] = []


class NoteListItem(BaseModel):
    id: int
    title: str
    slug: str
    visibility: str
    is_published: bool = False
    tags: list[str] = []
    book_id: int | None = None
    book_title: str | None = None
    book_slug: str | None = None
    category_name: str | None = None
    sequence: int = 1
    updated_at: datetime


class PathNodeOut(BaseModel):
    key: str
    id: int | None = None
    title: str
    slug: str | None = None
    author_username: str | None = None
    status: str  # ok | missing | private
    depth: int
    is_root: bool = False


class ReadingPathOut(BaseModel):
    root: PathNodeOut
    steps: list[PathNodeOut] = []
    warnings: list[str] = []
    has_cycle: bool = False
    redirected: bool = False


class BacklinkItem(BaseModel):
    id: int
    title: str
    slug: str
    author_username: str
    link_type: str
    summary: str = ""


class NoteDetailResponse(BaseModel):
    note: NoteOut
    redirected: bool = False
    direct_prereqs: list[PathNodeOut] = []
    chapters: list[ChapterRefOut] = []
    prev_chapter: ChapterRefOut | None = None
    next_chapter: ChapterRefOut | None = None
    backlinks: list[BacklinkItem] = []


class NotePreviewOut(BaseModel):
    id: int
    title: str
    slug: str
    author_username: str
    summary: str
    prereq_count: int


class RenderIn(BaseModel):
    content_md: str = Field(default="", max_length=100000)


class RenderOut(BaseModel):
    html: str
    links: list[RenderLinkOut] = []


class TitleSuggestionOut(BaseModel):
    id: int
    title: str
    slug: str
    visibility: str


class NoteRevisionItem(BaseModel):
    id: int
    created_at: datetime


class NoteRevisionDetail(BaseModel):
    id: int
    content_md: str
    created_at: datetime


class SuggestLinksIn(BaseModel):
    title: str = Field(default="", max_length=120)
    content_md: str = Field(default="", max_length=100000)
    exclude_note_id: int | None = None
    limit: int = Field(default=5, ge=1, le=10)


class SuggestedLinkOut(BaseModel):
    id: int
    title: str
    slug: str
    link_type: str = "related"
    visibility: str = "private"
    score: float = 0.0
    source: str = "keyword"

import base64
import io
import json
import posixpath
import re
import zipfile
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.notes.markdown import render_markdown
from apps.notes.models import Book, Note
from apps.notes.services.books import create_book
from apps.notes.services.cache import invalidate_public_discovery_caches
from apps.notes.services.links import resolve_pending_links_for
from apps.notes.services.notes import create_note, normalize_tag

MAX_IMPORT_ZIP_BYTES = 4 * 1024 * 1024  # 4 MB compressed archive cap
MAX_IMPORT_UNCOMPRESSED_BYTES = 10 * 1024 * 1024  # 10 MB anti-zip-bomb cap
MAX_IMPORT_FILES = 200
MAX_SINGLE_FILE_CHARS = 100_000

_FRONTMATTER_RE = re.compile(r"\A---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", re.DOTALL)
_SEQ_PREFIX_RE = re.compile(r"^(\d{1,4})[\s._-]+(.+)$")
_H1_RE = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)
_OBSIDIAN_EMBED_RE = re.compile(r"!\[\[([^\]]+)\]\]")
_OBSIDIAN_WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")


def _sanitize_archive_path(raw_path: str) -> str | None:
    """Validate relative archive path and reject traversal, hidden files, and non-.md files."""
    normalized = (raw_path or "").replace("\\", "/").strip()
    if not normalized or normalized.startswith("/") or normalized.endswith("/"):
        return None
    cleaned = posixpath.normpath(normalized)
    if cleaned.startswith("../") or cleaned == ".." or "/../" in cleaned or ":" in cleaned:
        return None
    parts = cleaned.split("/")
    if any(p.startswith(".") or p == "__MACOSX" for p in parts):
        return None
    if not cleaned.lower().endswith(".md"):
        return None
    return cleaned


def _parse_scalar(val: str) -> Any:
    raw = val.strip()
    if not raw:
        return ""
    if raw.lower() == "true":
        return True
    if raw.lower() == "false":
        return False
    if raw.startswith(("[", '"', "'")):
        try:
            if raw.startswith("'") and raw.endswith("'"):
                return raw[1:-1]
            return json.loads(raw)
        except json.JSONDecodeError:
            if raw.startswith("[") and raw.endswith("]"):
                inner = raw[1:-1].strip()
                if not inner:
                    return []
                return [item.strip().strip("'\"") for item in inner.split(",") if item.strip()]
    if raw.isdigit():
        return int(raw)
    return raw


def parse_frontmatter(raw_md: str) -> tuple[dict[str, Any], str]:
    """Parse lightweight YAML frontmatter from Markdown without extra dependencies."""
    text = (raw_md or "").lstrip("\ufeff")
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}, text

    fm_block = match.group(1)
    body = text[match.end() :]
    meta: dict[str, Any] = {}
    current_list_key: str | None = None

    for line in fm_block.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        list_match = re.match(r"^\s*-\s+(.+)$", line)
        if list_match and current_list_key:
            meta.setdefault(current_list_key, []).append(_parse_scalar(list_match.group(1)))
            continue

        kv_match = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
        if not kv_match:
            current_list_key = None
            continue
        key = kv_match.group(1).strip().lower()
        val_str = kv_match.group(2).strip()
        if not val_str:
            meta[key] = []
            current_list_key = key
        else:
            meta[key] = _parse_scalar(val_str)
            current_list_key = None

    return meta, body


def _infer_title_and_sequence(
    rel_path: str, meta: dict[str, Any], body: str
) -> tuple[str, int | None]:
    """Infer clean note title and optional chapter sequence from frontmatter, filename, or H1."""
    stem = posixpath.splitext(posixpath.basename(rel_path))[0]
    inferred_seq: int | None = None
    seq_match = _SEQ_PREFIX_RE.match(stem)
    if seq_match:
        inferred_seq = max(1, int(seq_match.group(1)))
        stem = seq_match.group(2).strip()

    if isinstance(meta.get("sequence"), int) and meta["sequence"] >= 1:
        inferred_seq = meta["sequence"]

    raw_title = str(meta.get("title") or "").strip()
    if not raw_title:
        h1 = _H1_RE.search(body)
        if h1:
            raw_title = h1.group(1).strip()
    if not raw_title:
        raw_title = re.sub(r"[-_]+", " ", stem).strip()

    return (raw_title or "Untitled Note")[:120], inferred_seq


def _infer_book_name(rel_path: str, meta: dict[str, Any], create_books: bool) -> str | None:
    if not create_books:
        return None
    if meta.get("book"):
        return str(meta["book"]).strip()[:120] or None

    parts = rel_path.split("/")
    if len(parts) < 2:
        return None

    # Ignore top-level generic wrappers like "notes/" or "books/" from Cairn ZIP exports
    folders = parts[:-1]
    if folders[0].lower() == "notes" and len(folders) == 1:
        return None
    if folders[0].lower() == "books" and len(folders) >= 2:
        folder = folders[1]
    else:
        folder = folders[-1]

    folder_clean = re.sub(r"[-_]+", " ", folder).strip()
    return folder_clean[:120] if folder_clean else None


def _normalize_obsidian_markdown(body: str, batch_stem_to_title: dict[str, str]) -> str:
    """Normalize Obsidian embeds/wikilinks into Cairn-safe Markdown."""

    def _replace_embed(match: re.Match) -> str:
        inner = match.group(1).strip()
        target = inner.split("|", 1)[0].strip()
        if target.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".pdf")):
            return f"[attachment: {target}]"
        return f"[[{inner}]]"

    text = _OBSIDIAN_EMBED_RE.sub(_replace_embed, body)

    def _replace_wikilink(match: re.Match) -> str:
        raw = match.group(1).strip()
        if not raw or "\n" in raw:
            return match.group(0)
        if "|" in raw:
            target_part, label_part = raw.split("|", 1)
            target_part = target_part.strip()
            label_part = label_part.strip()
        else:
            target_part = raw
            label_part = ""

        prefix = ""
        lower_t = target_part.lower()
        for p in ("prereq:", "deep:"):
            if lower_t.startswith(p):
                prefix = p
                target_part = target_part[len(p) :].strip()
                break

        # Strip Obsidian heading anchor (#section) for internal resolution
        if "#" in target_part:
            target_part = target_part.split("#", 1)[0].strip()
        if not target_part:
            return match.group(0)

        # Strip folder path (e.g. "networking/01-tcp" -> "TCP Handshake") when in batch
        leaf = target_part.rsplit("/", 1)[-1]
        if leaf.lower().endswith(".md"):
            leaf = leaf[:-3]
        resolved_title = batch_stem_to_title.get(leaf.lower())
        if resolved_title:
            target_part = resolved_title
        elif "/" in target_part and not target_part.startswith("@"):
            target_part = leaf

        if label_part and label_part != target_part:
            return f"[[{prefix}{target_part}|{label_part}]]"
        return f"[[{prefix}{target_part}]]"

    return _OBSIDIAN_WIKILINK_RE.sub(_replace_wikilink, text)


def _extract_tags(meta: dict[str, Any]) -> list[str]:
    raw = meta.get("tags")
    if isinstance(raw, str):
        candidates = re.split(r"[\s,]+", raw)
    elif isinstance(raw, list):
        candidates = [str(x) for x in raw]
    else:
        candidates = []

    cleaned: list[str] = []
    for item in candidates:
        try:
            tag = normalize_tag(item)
            if tag not in cleaned:
                cleaned.append(tag)
        except ValidationError:
            continue
        if len(cleaned) >= 5:
            break
    return cleaned


def extract_markdown_entries(
    *,
    zip_base64: str | None = None,
    files: list[dict[str, str]] | None = None,
) -> tuple[list[tuple[str, str]], list[str]]:
    """Decode uploaded ZIP archive or file list into validated (path, markdown_text) tuples."""
    entries: list[tuple[str, str]] = []
    skipped: list[str] = []

    if zip_base64:
        try:
            raw_bytes = base64.b64decode(zip_base64, validate=True)
        except Exception as exc:
            raise ValidationError("Invalid base64 ZIP archive payload.") from exc
        if len(raw_bytes) > MAX_IMPORT_ZIP_BYTES:
            raise ValidationError("ZIP archive exceeds 4 MB compressed size limit.")

        try:
            zf = zipfile.ZipFile(io.BytesIO(raw_bytes), mode="r")
        except zipfile.BadZipFile as exc:
            raise ValidationError("Uploaded file is not a valid ZIP archive.") from exc

        total_uncompressed = 0
        with zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                safe_path = _sanitize_archive_path(info.filename)
                if not safe_path:
                    skipped.append(info.filename)
                    continue
                if len(entries) >= MAX_IMPORT_FILES:
                    raise ValidationError(
                        f"Import exceeds maximum of {MAX_IMPORT_FILES} Markdown files."
                    )
                if info.file_size > MAX_SINGLE_FILE_CHARS * 4:
                    skipped.append(info.filename)
                    continue
                data = zf.read(info)
                total_uncompressed += len(data)
                if total_uncompressed > MAX_IMPORT_UNCOMPRESSED_BYTES:
                    raise ValidationError("Decompressed archive exceeds 10 MB safety limit.")
                text = data.decode("utf-8", errors="replace")[:MAX_SINGLE_FILE_CHARS]
                entries.append((safe_path, text))
    elif files:
        if len(files) > MAX_IMPORT_FILES:
            raise ValidationError(f"Import exceeds maximum of {MAX_IMPORT_FILES} Markdown files.")
        total_chars = 0
        for item in files:
            safe_path = _sanitize_archive_path(item.get("path", ""))
            if not safe_path:
                skipped.append(str(item.get("path", "")))
                continue
            content = str(item.get("content", ""))[:MAX_SINGLE_FILE_CHARS]
            total_chars += len(content)
            if total_chars > MAX_IMPORT_UNCOMPRESSED_BYTES:
                raise ValidationError("Total imported content exceeds 10 MB safety limit.")
            entries.append((safe_path, content))
    else:
        raise ValidationError("Provide either a ZIP archive or Markdown files to import.")

    if not entries:
        raise ValidationError("No valid Markdown (.md) files found in the upload.")

    return entries, skipped


def import_markdown_bundle(
    author,
    *,
    zip_base64: str | None = None,
    files: list[dict[str, str]] | None = None,
    dry_run: bool = True,
    default_visibility: str = "private",
    create_books: bool = True,
    on_conflict: str = "rename",
) -> dict[str, Any]:
    """Preview or atomically import Obsidian/Markdown files with wikilink resolution."""
    if default_visibility not in ("private", "public"):
        raise ValidationError("Default visibility must be 'private' or 'public'.")
    if on_conflict not in ("rename", "skip"):
        raise ValidationError("on_conflict must be 'rename' or 'skip'.")

    raw_entries, skipped_files = extract_markdown_entries(zip_base64=zip_base64, files=files)

    # Pass 1: Parse frontmatter, infer titles, and build stem -> title map for Obsidian wikilinks
    parsed_items: list[dict[str, Any]] = []
    stem_to_title: dict[str, str] = {}
    for rel_path, raw_md in sorted(raw_entries, key=lambda x: x[0].lower()):
        meta, body = parse_frontmatter(raw_md)
        title, sequence = _infer_title_and_sequence(rel_path, meta, body)
        stem = posixpath.splitext(posixpath.basename(rel_path))[0]
        stem_to_title[stem.lower()] = title
        stem_to_title[title.lower()] = title
        seq_match = _SEQ_PREFIX_RE.match(stem)
        if seq_match:
            stem_to_title[seq_match.group(2).strip().lower()] = title

        parsed_items.append(
            {
                "path": rel_path,
                "meta": meta,
                "raw_body": body,
                "title": title,
                "sequence": sequence,
                "tags": _extract_tags(meta),
                "book_title": _infer_book_name(rel_path, meta, create_books),
                "category_name": str(meta.get("category") or "").strip()[:60] or None,
                "visibility": (
                    str(meta.get("visibility")).strip().lower()
                    if str(meta.get("visibility") or "").strip().lower() in ("private", "public")
                    else default_visibility
                ),
            }
        )

    existing_titles = {
        t.lower() for t in Note.objects.filter(author=author).values_list("title", flat=True)
    }
    existing_slugs = set(Note.objects.filter(author=author).values_list("slug", flat=True))
    existing_books = {
        b.title.lower(): b for b in Book.objects.filter(author=author).select_related("category")
    }

    batch_titles: set[str] = set()
    books_to_create: list[str] = []
    seen_new_books: set[str] = set()
    warnings: list[str] = []

    # Resolve title conflicts deterministically before link preview
    for item in parsed_items:
        base_title = item["title"]
        lower = base_title.lower()
        conflict = lower in existing_titles or lower in batch_titles
        item["conflict"] = conflict
        item["action"] = "create"
        if conflict:
            if on_conflict == "skip":
                item["action"] = "skip"
                warnings.append(f"Skipped duplicate title: {base_title}")
                continue
            counter = 2
            candidate = f"{base_title[:110]} ({counter})"
            while candidate.lower() in existing_titles or candidate.lower() in batch_titles:
                counter += 1
                candidate = f"{base_title[:110]} ({counter})"
            item["title"] = candidate
            warnings.append(f"Renamed duplicate '{base_title}' to '{candidate}'.")

        batch_titles.add(item["title"].lower())
        if item["book_title"]:
            b_lower = item["book_title"].lower()
            if b_lower not in existing_books and b_lower not in seen_new_books:
                seen_new_books.add(b_lower)
                books_to_create.append(item["book_title"])

    # Normalize Obsidian wikilinks and preview link resolution
    known_batch_and_existing = existing_titles | existing_slugs | batch_titles
    total_links = 0
    resolved_links = 0
    preview_notes: list[dict[str, Any]] = []

    for item in parsed_items:
        normalized_body = _normalize_obsidian_markdown(item["raw_body"], stem_to_title)
        item["content_md"] = normalized_body
        _, links = render_markdown(normalized_body)
        item_resolved = 0
        for ref, _ltype in links:
            total_links += 1
            if ref.lower() in known_batch_and_existing:
                resolved_links += 1
                item_resolved += 1

        preview_notes.append(
            {
                "path": item["path"],
                "title": item["title"],
                "book_title": item["book_title"],
                "sequence": item["sequence"],
                "tags": item["tags"],
                "visibility": item["visibility"],
                "action": item["action"],
                "link_count": len(links),
                "resolved_link_count": item_resolved,
                "slug": None,
                "note_id": None,
            }
        )

    if dry_run:
        return {
            "dry_run": True,
            "books_to_create": books_to_create,
            "books_created": [],
            "notes": preview_notes,
            "created_count": sum(1 for n in preview_notes if n["action"] == "create"),
            "skipped_count": sum(1 for n in preview_notes if n["action"] == "skip")
            + len(skipped_files),
            "total_links": total_links,
            "resolved_links": resolved_links,
            "warnings": warnings[:50],
        }

    # Commit atomically
    created_notes: list[Note] = []
    created_books: list[dict[str, Any]] = []

    with transaction.atomic():
        book_lookup = dict(existing_books)

        for item, p_row in zip(parsed_items, preview_notes, strict=True):
            if item["action"] == "skip":
                continue

            book_obj = None
            if item["book_title"]:
                b_key = item["book_title"].lower()
                book_obj = book_lookup.get(b_key)
                if book_obj is None:
                    book_obj = create_book(
                        author=author,
                        title=item["book_title"],
                        category_id=None,
                        visibility=default_visibility,
                        is_published=False,
                    )
                    book_lookup[b_key] = book_obj
                    created_books.append(
                        {"id": book_obj.id, "title": book_obj.title, "slug": book_obj.slug}
                    )

            note = create_note(
                author=author,
                title=item["title"],
                content_md=item["content_md"],
                tags=item["tags"],
                visibility=item["visibility"],
                is_published=False,
                book_id=book_obj.id if book_obj else None,
                sequence=item["sequence"],
            )
            created_notes.append(note)
            p_row["note_id"] = note.id
            p_row["slug"] = note.slug

        # Second pass: resolve forward/mutual wikilinks among newly imported notes
        for note in created_notes:
            resolve_pending_links_for(note)

    invalidate_public_discovery_caches()
    return {
        "dry_run": False,
        "books_to_create": books_to_create,
        "books_created": created_books,
        "notes": preview_notes,
        "created_count": len(created_notes),
        "skipped_count": sum(1 for n in preview_notes if n["action"] == "skip")
        + len(skipped_files),
        "total_links": total_links,
        "resolved_links": resolved_links,
        "warnings": warnings[:50],
    }

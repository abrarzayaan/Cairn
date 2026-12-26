import hashlib
import math
import os
import re
from typing import Any

import requests
from django.db import connection

EMBEDDING_DIM = 384
DEFAULT_CHUNK_CHARS = 1200
DEFAULT_CHUNK_OVERLAP = 150
_EMBED_TIMEOUT = (3.0, 15.0)
_PGVECTOR_AVAILABLE: bool | None = None

_CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_WIKILINK_STRIP_RE = re.compile(r"\[\[(?:(?:prereq|deep):)?([^\]\|]+)(?:\|[^\]]+)?\]\]")


def get_embedding_provider() -> str:
    return (os.environ.get("EMBEDDING_PROVIDER") or "disabled").strip().lower()


def chunk_note_text(
    title: str,
    tags: list[str],
    content_md: str,
    *,
    max_chars: int = DEFAULT_CHUNK_CHARS,
    overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    """Split a note into clean overlapping text chunks with title & tags anchored in chunk 0."""
    header_parts = [title.strip()]
    if tags:
        header_parts.append("Tags: " + ", ".join(t.strip() for t in tags if t.strip()))
    header = "\n".join(p for p in header_parts if p)

    body = _WIKILINK_STRIP_RE.sub(r"\1", content_md or "")
    body = _CODE_FENCE_RE.sub(" ", body)
    body = re.sub(r"\s+", " ", body).strip()

    if not body:
        return [header] if header else []

    combined = f"{header}\n\n{body}".strip() if header else body
    if len(combined) <= max_chars:
        return [combined]

    chunks: list[str] = []
    start = 0
    step = max(200, max_chars - overlap)
    while start < len(combined):
        end = min(len(combined), start + max_chars)
        chunk = combined[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(combined):
            break
        start += step
    return chunks[:8]  # bound max chunks per note


def hash_chunk(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity between two equal-length float vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for a, b in zip(vec_a, vec_b, strict=True):
        dot += a * b
        norm_a += a * a
        norm_b += b * b
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (math.sqrt(norm_a) * math.sqrt(norm_b))


def _embed_local_fastembed(texts: list[str]) -> list[list[float]] | None:
    """Local ONNX embedding via optional fastembed (private notes never leave the server)."""
    try:
        from fastembed import TextEmbedding  # type: ignore[import-not-found]
    except ImportError:
        return None
    model_name = os.environ.get("FASTEMBED_MODEL", "BAAI/bge-small-en-v1.5")
    model = TextEmbedding(model_name=model_name)
    return [vec.tolist() for vec in model.embed(texts)]


def _embed_ollama(texts: list[str]) -> list[list[float]] | None:
    base_url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    model = os.environ.get("OLLAMA_EMBED_MODEL", "nomic-embed-text")
    vectors: list[list[float]] = []
    for text in texts:
        resp = requests.post(
            f"{base_url}/api/embeddings",
            json={"model": model, "prompt": text},
            timeout=_EMBED_TIMEOUT,
        )
        resp.raise_for_status()
        vec = resp.json().get("embedding")
        if not isinstance(vec, list):
            return None
        vectors.append([float(x) for x in vec])
    return vectors


def _embed_openai(texts: list[str]) -> list[list[float]] | None:
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    model = os.environ.get("OPENAI_EMBED_MODEL", "text-embedding-3-small")
    resp = requests.post(
        "https://api.openai.com/v1/embeddings",
        headers={"Authorization": f"Bearer {api_key}"},
        json={"model": model, "input": texts, "dimensions": EMBEDDING_DIM},
        timeout=_EMBED_TIMEOUT,
    )
    resp.raise_for_status()
    data = resp.json().get("data") or []
    return [[float(x) for x in item["embedding"]] for item in sorted(data, key=lambda d: d["index"])]


def _embed_gemini(texts: list[str]) -> list[list[float]] | None:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    model = os.environ.get("GEMINI_EMBED_MODEL", "text-embedding-004")
    vectors: list[list[float]] = []
    for text in texts:
        resp = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:embedContent",
            params={"key": api_key},
            json={
                "model": f"models/{model}",
                "content": {"parts": [{"text": text}]},
                "outputDimensionality": EMBEDDING_DIM,
            },
            timeout=_EMBED_TIMEOUT,
        )
        resp.raise_for_status()
        values = (resp.json().get("embedding") or {}).get("values")
        if not isinstance(values, list):
            return None
        vectors.append([float(x) for x in values])
    return vectors


def embed_texts(texts: list[str]) -> tuple[str, list[list[float]]] | None:
    """Embed texts using the configured provider; returns None when disabled or unavailable."""
    if not texts:
        return None
    provider = get_embedding_provider()
    if provider in ("", "disabled", "none"):
        return None

    try:
        if provider == "local":
            vectors = _embed_local_fastembed(texts)
        elif provider == "ollama":
            vectors = _embed_ollama(texts)
        elif provider == "openai":
            vectors = _embed_openai(texts)
        elif provider == "gemini":
            vectors = _embed_gemini(texts)
        else:
            return None
    except Exception:
        return None

    if not vectors or len(vectors) != len(texts):
        return None
    return provider, vectors


def has_pgvector_column() -> bool:
    """Check once whether PostgreSQL note_chunk_embeddings.embedding vector column exists."""
    global _PGVECTOR_AVAILABLE
    if connection.vendor != "postgresql":
        return False
    if _PGVECTOR_AVAILABLE is not None:
        return _PGVECTOR_AVAILABLE
    try:
        with connection.cursor() as cur:
            cur.execute(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = 'note_chunk_embeddings'
                  AND column_name = 'embedding'
                LIMIT 1
                """
            )
            _PGVECTOR_AVAILABLE = cur.fetchone() is not None
    except Exception:
        _PGVECTOR_AVAILABLE = False
    return _PGVECTOR_AVAILABLE


def _vector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def sync_note_embeddings(note_id: int) -> int:
    """Chunk and embed a note, skipping chunks whose content_hash has not changed."""
    from apps.notes.models import Note, NoteChunkEmbedding

    note = Note.objects.prefetch_related("tags").filter(pk=note_id).first()
    if not note:
        return 0

    provider = get_embedding_provider()
    if provider in ("", "disabled", "none"):
        return 0

    tags = [t.name for t in note.tags.all()]
    chunks = chunk_note_text(note.title, tags, note.content_md)
    if not chunks:
        NoteChunkEmbedding.objects.filter(note=note).delete()
        return 0

    existing = {
        row.chunk_index: row
        for row in NoteChunkEmbedding.objects.filter(note=note)
    }

    to_embed_indices: list[int] = []
    to_embed_texts: list[str] = []
    hashes: dict[int, str] = {}
    for idx, chunk in enumerate(chunks):
        h = hash_chunk(chunk)
        hashes[idx] = h
        prev = existing.get(idx)
        if prev and prev.content_hash == h and prev.provider == provider and prev.embedding_json:
            continue
        to_embed_indices.append(idx)
        to_embed_texts.append(chunk)

    # Remove stale trailing chunks if note shrank
    NoteChunkEmbedding.objects.filter(note=note, chunk_index__gte=len(chunks)).delete()

    if not to_embed_texts:
        return 0

    embedded = embed_texts(to_embed_texts)
    if not embedded:
        return 0
    resolved_provider, vectors = embedded

    pgvec_ready = has_pgvector_column()
    updated = 0
    for idx, vec in zip(to_embed_indices, vectors, strict=True):
        obj, _ = NoteChunkEmbedding.objects.update_or_create(
            note=note,
            chunk_index=idx,
            defaults={
                "content_hash": hashes[idx],
                "provider": resolved_provider,
                "embedding_json": vec,
            },
        )
        if pgvec_ready and len(vec) == EMBEDDING_DIM:
            with connection.cursor() as cur:
                cur.execute(
                    "UPDATE note_chunk_embeddings SET embedding = %s::vector WHERE id = %s",
                    [_vector_literal(vec), obj.id],
                )
        updated += 1
    return updated


def search_similar_note_ids(
    query_vector: list[float],
    allowed_note_ids_qs: Any,
    *,
    limit: int = 40,
    min_similarity: float = 0.25,
) -> list[int]:
    """Return top-K note IDs strictly restricted to `allowed_note_ids_qs` ordered by cosine similarity."""
    if not query_vector:
        return []

    from apps.notes.models import NoteChunkEmbedding

    if has_pgvector_column() and len(query_vector) == EMBEDDING_DIM:
        allowed_ids = list(allowed_note_ids_qs.values_list("id", flat=True)[:5000])
        if not allowed_ids:
            return []
        placeholders = ",".join(["%s"] * len(allowed_ids))
        lit = _vector_literal(query_vector)
        sql = (
            f"SELECT note_id, MAX(1 - (embedding <=> %s::vector)) AS sim "
            f"FROM note_chunk_embeddings "
            f"WHERE embedding IS NOT NULL AND note_id IN ({placeholders}) "
            f"GROUP BY note_id "
            f"HAVING MAX(1 - (embedding <=> %s::vector)) >= %s "
            f"ORDER BY sim DESC "
            f"LIMIT %s"
        )
        with connection.cursor() as cur:
            cur.execute(sql, [lit, *allowed_ids, lit, min_similarity, limit])
            return [row[0] for row in cur.fetchall()]

    # Portable Python fallback (SQLite / non-pgvector Postgres)
    best_by_note: dict[int, float] = {}
    rows = NoteChunkEmbedding.objects.filter(note_id__in=allowed_note_ids_qs.values("id")).values_list(
        "note_id", "embedding_json"
    )[:1000]
    for note_id, vec in rows:
        if not isinstance(vec, list):
            continue
        sim = cosine_similarity(query_vector, vec)
        if sim >= min_similarity and sim > best_by_note.get(note_id, -1.0):
            best_by_note[note_id] = sim

    ranked = sorted(best_by_note.items(), key=lambda item: item[1], reverse=True)
    return [nid for nid, _ in ranked[:limit]]

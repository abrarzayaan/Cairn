import hashlib
import heapq
import json
import os
import re
from collections import defaultdict
from datetime import datetime, timedelta

import requests
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.notes.markdown import extract_recall_blocks
from apps.notes.models import Note, NoteLink, RecallCard

VALID_RATINGS = {
    "again": 1,
    "hard": 3,
    "good": 4,
    "easy": 5,
}
MAX_PROMPT_LEN = 1000
MAX_ANSWER_LEN = 4000
MAX_CARDS_PER_NOTE = 50
_LLM_TIMEOUT = (4.0, 20.0)

_HEADING_RE = re.compile(r"^#{1,3}\s+(.+?)\s*$")
_CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_RECALL_BLOCK_RE = re.compile(r":::recall.*?:::", re.DOTALL | re.IGNORECASE)
_DEF_LINE_RE = re.compile(r"^(?:[-*]\s+)?\*\*([^*]{2,90})\*\*\s*(?::|—|-)\s*(.{15,400})$")
_WIKILINK_CLEAN_RE = re.compile(r"\[\[(?:(?:prereq|deep):)?([^\]\|]+)(?:\|([^\]]+))?\]\]")


def _source_key_for_prompt(prompt: str) -> str:
    normalized = " ".join(prompt.strip().lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]


def sync_markdown_recall_cards(note: Note) -> int:
    """Sync inline :::recall blocks from note.content_md into RecallCard rows.

    Preserves SM-2 schedule for unchanged prompts; never modifies manual or AI cards.
    """
    extracted = extract_recall_blocks(note.content_md or "")
    existing_qs = RecallCard.objects.filter(note=note, origin="markdown")
    existing_by_key = {c.source_key: c for c in existing_qs}

    desired_keys: set[str] = set()
    now = timezone.now()
    to_create: list[RecallCard] = []
    to_update: list[RecallCard] = []

    for prompt, answer in extracted:
        skey = _source_key_for_prompt(prompt)
        if skey in desired_keys:
            continue
        desired_keys.add(skey)
        existing = existing_by_key.get(skey)
        if existing is not None:
            if existing.prompt != prompt or existing.answer != answer:
                existing.prompt = prompt
                existing.answer = answer
                existing.updated_at = now
                to_update.append(existing)
        else:
            to_create.append(
                RecallCard(
                    note=note,
                    author_id=note.author_id,
                    source_key=skey,
                    origin="markdown",
                    prompt=prompt,
                    answer=answer,
                    due_at=now,
                )
            )

    stale_ids = [c.id for skey, c in existing_by_key.items() if skey not in desired_keys]
    if stale_ids:
        RecallCard.objects.filter(id__in=stale_ids).delete()
    if to_update:
        RecallCard.objects.bulk_update(to_update, ["prompt", "answer", "updated_at"])
    if to_create:
        RecallCard.objects.bulk_create(to_create)

    return len(desired_keys)


def apply_sm2_review(
    card: RecallCard,
    rating: str,
    *,
    now: datetime | None = None,
) -> RecallCard:
    """Apply SM-2 spaced-repetition scheduling update to an owned RecallCard."""
    clean_rating = (rating or "").strip().lower()
    if clean_rating not in VALID_RATINGS:
        raise ValidationError("Rating must be one of: again, hard, good, easy.")

    q = VALID_RATINGS[clean_rating]
    ts = now or timezone.now()
    ef = max(1.3, float(card.ease_factor or 2.5))
    reps = int(card.repetitions or 0)
    prev_interval = int(card.interval_days or 0)

    if q < 3:
        # Lapse: reset repetitions and bring back tomorrow
        reps = 0
        interval = 1
        ef = max(1.3, round(ef - 0.2, 4))
        card.lapses = int(card.lapses or 0) + 1
    else:
        ef = max(1.3, round(ef + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02)), 4))
        if reps == 0:
            interval = 1 if clean_rating in ("hard", "good") else 4
        elif reps == 1:
            interval = 3 if clean_rating == "hard" else (6 if clean_rating == "good" else 8)
        else:
            if clean_rating == "hard":
                interval = max(1, round(prev_interval * 1.2))
            elif clean_rating == "easy":
                interval = max(prev_interval + 1, round(prev_interval * ef * 1.3))
            else:
                interval = max(1, round(prev_interval * ef))
        reps += 1

    card.ease_factor = ef
    card.interval_days = min(interval, 3650)
    card.repetitions = reps
    card.last_reviewed_at = ts
    card.due_at = ts + timedelta(days=card.interval_days)
    card.save(
        update_fields=[
            "ease_factor",
            "interval_days",
            "repetitions",
            "lapses",
            "last_reviewed_at",
            "due_at",
            "updated_at",
        ]
    )
    return card


def get_review_summary(user) -> dict[str, int]:
    """Return lightweight review counters for sidebar badge and review dashboard."""
    now = timezone.now()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    agg = RecallCard.objects.filter(author=user).aggregate(
        total_cards=Count("id"),
        due_count=Count("id", filter=Q(due_at__lte=now)),
        reviewed_today=Count("id", filter=Q(last_reviewed_at__gte=day_start)),
    )
    return {
        "due_count": agg["due_count"] or 0,
        "total_cards": agg["total_cards"] or 0,
        "reviewed_today": agg["reviewed_today"] or 0,
    }


def _topological_note_order(note_ids: list[int], note_titles: dict[int, str]) -> dict[int, int]:
    """Order note IDs so foundational prerequisites come before dependent notes."""
    id_set = set(note_ids)
    depend_adj: dict[int, list[int]] = defaultdict(list)
    in_degree: dict[int, int] = dict.fromkeys(id_set, 0)

    if len(id_set) > 1:
        links = NoteLink.objects.filter(
            source_id__in=id_set,
            target_id__in=id_set,
            link_type="prereq",
        ).values_list("source_id", "target_id")
        seen_edges: set[tuple[int, int]] = set()
        for src_id, tgt_id in links:
            if src_id == tgt_id or (tgt_id, src_id) in seen_edges:
                continue
            seen_edges.add((tgt_id, src_id))
            depend_adj[tgt_id].append(src_id)
            in_degree[src_id] += 1

    heap: list[tuple[str, int]] = []
    for nid, deg in in_degree.items():
        if deg == 0:
            heapq.heappush(heap, (note_titles.get(nid, "").lower(), nid))

    rank: dict[int, int] = {}
    pos = 0
    while heap:
        _, u = heapq.heappop(heap)
        rank[u] = pos
        pos += 1
        for v in depend_adj.get(u, []):
            in_degree[v] -= 1
            if in_degree[v] == 0:
                heapq.heappush(heap, (note_titles.get(v, "").lower(), v))

    # Append any cycle nodes deterministically
    for nid in sorted(id_set):
        if nid not in rank:
            rank[nid] = pos
            pos += 1
    return rank


def get_due_review_queue(user, *, limit: int = 30) -> dict:
    """Return due recall cards ordered topologically by note prerequisites."""
    capped = max(1, min(int(limit), 50))
    now = timezone.now()
    summary = get_review_summary(user)

    due_cards = list(
        RecallCard.objects.filter(author=user, due_at__lte=now)
        .select_related("note", "note__book")
        .order_by("due_at", "id")[:200]
    )
    if not due_cards:
        return {**summary, "cards": []}

    note_titles = {c.note_id: c.note.title for c in due_cards}
    note_ids = list(note_titles.keys())
    topo_rank = _topological_note_order(note_ids, note_titles)

    # Identify which due notes unlock other due notes so the UI can show context
    unlocks_map: dict[int, list[str]] = defaultdict(list)
    if len(note_ids) > 1:
        prereq_links = (
            NoteLink.objects.filter(
                source_id__in=note_ids,
                target_id__in=note_ids,
                link_type="prereq",
            )
            .select_related("source")
            .order_by("id")
        )
        for nl in prereq_links:
            if nl.target_id and nl.source_id != nl.target_id:
                title = nl.source.title
                if title not in unlocks_map[nl.target_id]:
                    unlocks_map[nl.target_id].append(title)

    ordered = sorted(
        due_cards,
        key=lambda c: (topo_rank.get(c.note_id, 999999), c.due_at, c.id),
    )[:capped]

    return {
        **summary,
        "cards": [
            {
                "id": c.id,
                "note_id": c.note_id,
                "note_title": c.note.title,
                "note_slug": c.note.slug,
                "author_username": user.username,
                "book_title": c.note.book.title if c.note.book else None,
                "origin": c.origin,
                "prompt": c.prompt,
                "answer": c.answer,
                "ease_factor": round(c.ease_factor, 2),
                "interval_days": c.interval_days,
                "repetitions": c.repetitions,
                "lapses": c.lapses,
                "due_at": c.due_at,
                "last_reviewed_at": c.last_reviewed_at,
                "unlocks_titles": unlocks_map.get(c.note_id, [])[:3],
            }
            for c in ordered
        ],
    }


def list_note_recall_cards(user, note_id: int) -> list[RecallCard] | None:
    """List recall cards for an owned note; returns None if note not owned."""
    note = Note.objects.filter(id=note_id, author=user).only("id").first()
    if not note:
        return None
    return list(
        RecallCard.objects.filter(note=note, author=user)
        .select_related("note", "note__book")
        .order_by("due_at", "id")
    )


def create_recall_card(
    user,
    note_id: int,
    *,
    prompt: str,
    answer: str,
    origin: str = "manual",
) -> RecallCard | None:
    """Create a manual or AI-reviewed recall card on an owned note."""
    note = Note.objects.filter(id=note_id, author=user).select_related("book").first()
    if not note:
        return None

    clean_prompt = (prompt or "").strip()
    clean_answer = (answer or "").strip()
    if not clean_prompt or len(clean_prompt) > MAX_PROMPT_LEN:
        raise ValidationError(f"Prompt is required and must be {MAX_PROMPT_LEN} chars or fewer.")
    if not clean_answer or len(clean_answer) > MAX_ANSWER_LEN:
        raise ValidationError(f"Answer is required and must be {MAX_ANSWER_LEN} chars or fewer.")
    if origin not in ("manual", "ai"):
        raise ValidationError("Origin must be 'manual' or 'ai'.")

    if RecallCard.objects.filter(note=note, author=user).count() >= MAX_CARDS_PER_NOTE:
        raise ValidationError(f"A note can have at most {MAX_CARDS_PER_NOTE} recall cards.")

    with transaction.atomic():
        return RecallCard.objects.create(
            note=note,
            author=user,
            source_key="",
            origin=origin,
            prompt=clean_prompt,
            answer=clean_answer,
            due_at=timezone.now(),
        )


def delete_recall_card(user, card_id: int) -> bool:
    """Delete an owned recall card. Returns False if not found or not owned."""
    deleted, _ = RecallCard.objects.filter(id=card_id, author=user).delete()
    return deleted > 0


def _clean_md_text(raw: str) -> str:
    text = _WIKILINK_CLEAN_RE.sub(lambda m: m.group(2) or m.group(1), raw)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"\*([^*]+)\*", r"\1", text)
    return " ".join(text.split()).strip()


def _heuristic_draft_cards(title: str, content_md: str, count: int) -> list[dict[str, str]]:
    """Deterministic zero-dependency grounded Q&A extraction strictly from note text."""
    stripped = _RECALL_BLOCK_RE.sub("", content_md or "")
    stripped = _CODE_FENCE_RE.sub("\n", stripped)
    lines = stripped.splitlines()

    cards: list[dict[str, str]] = []
    seen_prompts: set[str] = set()

    def _add(prompt: str, answer: str) -> None:
        p = _clean_md_text(prompt)[:300]
        a = _clean_md_text(answer)[:600]
        if len(p) < 8 or len(a) < 12:
            return
        key = p.lower()
        if key in seen_prompts:
            return
        seen_prompts.add(key)
        cards.append({"prompt": p, "answer": a})

    # 1. Extract explicit bold term definitions (**Term**: explanation)
    for line in lines:
        m = _DEF_LINE_RE.match(line.strip())
        if m:
            term = m.group(1).strip()
            definition = m.group(2).strip()
            _add(f"What is {term} in the context of {title or 'this note'}?", definition)
            if len(cards) >= count:
                return cards[:count]

    # 2. Extract heading -> body summary pairs
    current_heading: str | None = None
    buffer: list[str] = []

    def _flush_heading() -> None:
        if not current_heading:
            return
        body = " ".join(b.strip().lstrip("-* ").strip() for b in buffer if b.strip())
        clean_heading = current_heading.strip().rstrip(":?")
        if clean_heading.lower() in ("prerequisites", "related", "references", "links"):
            return
        if len(body) >= 20:
            question = (
                f"{clean_heading}?"
                if clean_heading.lower().startswith(("how ", "why ", "what ", "when "))
                else f"Explain {clean_heading} ({title})."
                if title
                else f"Explain {clean_heading}."
            )
            _add(question, body[:450])

    for line in lines:
        h_match = _HEADING_RE.match(line.strip())
        if h_match:
            _flush_heading()
            if len(cards) >= count:
                return cards[:count]
            current_heading = h_match.group(1)
            buffer = []
        elif current_heading is not None:
            if line.strip():
                buffer.append(line)
            elif buffer:
                _flush_heading()
                if len(cards) >= count:
                    return cards[:count]
                current_heading = None
                buffer = []

    _flush_heading()
    if len(cards) >= count:
        return cards[:count]

    # 3. Fallback: summarize top substantive paragraphs if note has no headings
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", stripped) if len(p.strip()) >= 30]
    for idx, para in enumerate(paragraphs):
        if len(cards) >= count:
            break
        if para.startswith("#"):
            continue
        label = f"key point #{idx + 1}" if idx > 0 else "core takeaway"
        q = f"What is the {label} of {title or 'this note'}?"
        _add(q, para[:450])

    return cards[:count]


def _parse_llm_cards_json(raw_text: str, count: int) -> list[dict[str, str]]:
    """Safely parse JSON array of {prompt, answer} cards from LLM output."""
    text = (raw_text or "").strip()
    match = re.search(r"\[.*\]", text, re.DOTALL)
    if not match:
        return []
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    results: list[dict[str, str]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        p = str(item.get("prompt") or item.get("question") or "").strip()
        a = str(item.get("answer") or "").strip()
        if p and a:
            results.append({"prompt": p[:MAX_PROMPT_LEN], "answer": a[:MAX_ANSWER_LEN]})
        if len(results) >= count:
            break
    return results


def _draft_via_llm(provider: str, title: str, content_md: str, count: int) -> list[dict[str, str]]:
    """Call configured local/cloud LLM strictly grounded in provided note content."""
    instruction = (
        f"Generate exactly {count} concise developer active-recall flashcards grounded ONLY "
        "in the provided note. Do not invent facts outside the note. Return a raw JSON array "
        'of objects with keys "prompt" and "answer".\n\n'
        f"Title: {title}\n\nNote:\n{content_md[:6000]}"
    )

    if provider == "ollama":
        base_url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
        model = os.environ.get("OLLAMA_CHAT_MODEL", "llama3.2")
        resp = requests.post(
            f"{base_url}/api/generate",
            json={"model": model, "prompt": instruction, "stream": False},
            timeout=_LLM_TIMEOUT,
        )
        resp.raise_for_status()
        return _parse_llm_cards_json(resp.json().get("response", ""), count)

    if provider == "openai":
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            return []
        model = os.environ.get("OPENAI_CHAT_MODEL", "gpt-4o-mini")
        resp = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "messages": [{"role": "user", "content": instruction}],
                "temperature": 0.2,
            },
            timeout=_LLM_TIMEOUT,
        )
        resp.raise_for_status()
        choices = resp.json().get("choices") or []
        content = choices[0]["message"]["content"] if choices else ""
        return _parse_llm_cards_json(content, count)

    if provider == "gemini":
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            return []
        model = os.environ.get("GEMINI_CHAT_MODEL", "gemini-2.0-flash")
        resp = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            params={"key": api_key},
            json={"contents": [{"parts": [{"text": instruction}]}]},
            timeout=_LLM_TIMEOUT,
        )
        resp.raise_for_status()
        candidates = resp.json().get("candidates") or []
        parts = candidates[0]["content"]["parts"] if candidates else []
        content = "".join(p.get("text", "") for p in parts)
        return _parse_llm_cards_json(content, count)

    return []


def draft_recall_cards(
    title: str,
    content_md: str,
    *,
    count: int = 3,
) -> tuple[str, list[dict[str, str]]]:
    """Draft grounded recall cards from note text (optional LLM + deterministic fallback)."""
    capped = max(1, min(int(count), 5))
    provider = (os.environ.get("RECALL_AI_PROVIDER") or "heuristic").strip().lower()

    if provider in ("ollama", "openai", "gemini"):
        try:
            llm_cards = _draft_via_llm(provider, title, content_md, capped)
            if llm_cards:
                return provider, llm_cards
        except Exception:
            pass

    return "grounded-extract", _heuristic_draft_cards(title, content_md, capped)

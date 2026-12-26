import random
import time

from django.core.management.base import BaseCommand
from django.db import connection, transaction

from apps.accounts.models import User
from apps.notes.models import Book, Note, NoteLink, NoteTag, Tag
from apps.notes.services.books import ensure_default_categories
from apps.notes.services.cache import invalidate_public_discovery_caches
from apps.notes.services.counters import rebuild_derived_data

TOPICS = (
    "postgresql",
    "indexing",
    "redis",
    "fastapi",
    "django",
    "nextjs",
    "kubernetes",
    "docker",
    "networking",
    "distributed",
    "caching",
    "raft",
    "concurrency",
    "compilers",
    "security",
    "oauth",
    "graphql",
    "grpc",
    "linux",
    "rust",
)

SENTENCES = (
    "B-tree and GIN indexes drastically reduce query latency on large relational tables.",
    "Transaction pooling via PgBouncer bounds PostgreSQL backend connections safely.",
    "Idempotent retries and bounded queues protect downstream services under traffic spikes.",
    "Keyset cursor pagination avoids linear OFFSET scans when traversing deep feeds.",
    "Weighted tsvector search combined with trigram similarity handles both keywords and typos.",
    "Strict visibility predicates prevent cross-tenant and private note leakage across APIs.",
    "Optimistic locking with a version column prevents silent overwrites across concurrent tabs.",
)


class Command(BaseCommand):
    help = "Bulk-seed synthetic users, books, notes, and wikilinks for load testing and EXPLAIN benchmarks."

    def add_arguments(self, parser):
        parser.add_argument("--users", type=int, default=100, help="Number of synthetic users.")
        parser.add_argument("--notes", type=int, default=1000, help="Number of synthetic notes.")
        parser.add_argument("--links", type=int, default=3000, help="Number of synthetic wikilinks.")
        parser.add_argument("--books-per-user", type=int, default=2, help="Books per synthetic user.")
        parser.add_argument("--batch-size", type=int, default=500, help="ORM bulk_create batch size.")
        parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed.")
        parser.add_argument(
            "--cleanup",
            action="store_true",
            help="Delete all synthetic scale_u_* users and cascade their books/notes/links.",
        )

    def handle(self, *args, **options):
        if options["cleanup"]:
            deleted_count, _ = User.objects.filter(username__startswith="scale_u_").delete()
            invalidate_public_discovery_caches()
            self.stdout.write(
                self.style.SUCCESS(f"Cleaned up synthetic dataset (objects removed={deleted_count}).")
            )
            return

        rng = random.Random(options["seed"])
        num_users = max(1, options["users"])
        num_notes = max(1, options["notes"])
        num_links = max(0, options["links"])
        books_per_user = max(1, options["books_per_user"])
        batch_size = max(50, options["batch_size"])

        t0 = time.monotonic()
        categories = ensure_default_categories()
        tags = [Tag.objects.get_or_create(name=name)[0] for name in TOPICS]

        # 1. Create synthetic users
        users_to_create = [
            User(
                username=f"scale_u_{i:06d}",
                github_id=9_000_000 + i,
                bio=f"Backend & systems engineer documenting {rng.choice(TOPICS)}.",
            )
            for i in range(1, num_users + 1)
        ]
        User.objects.bulk_create(users_to_create, batch_size=batch_size, ignore_conflicts=True)
        users = list(
            User.objects.filter(username__startswith="scale_u_")
            .order_by("id")
            .only("id", "username")[:num_users]
        )

        # 2. Create books per user
        books_to_create: list[Book] = []
        for user in users:
            for b in range(1, books_per_user + 1):
                topic = rng.choice(TOPICS)
                is_pub = rng.random() < 0.75
                books_to_create.append(
                    Book(
                        author=user,
                        category=rng.choice(categories),
                        title=f"{topic.title()} Guide {b}",
                        slug=f"{topic}-guide-{b}-{user.id}",
                        description=f"Structured notes covering {topic} architecture and scaling.",
                        visibility="public" if is_pub else "private",
                        is_published=is_pub,
                    )
                )
        Book.objects.bulk_create(books_to_create, batch_size=batch_size, ignore_conflicts=True)
        books_by_user: dict[int, list[int]] = {}
        for book_id, author_id in Book.objects.filter(author__in=users).values_list(
            "id", "author_id"
        ):
            books_by_user.setdefault(author_id, []).append(book_id)

        # 3. Create notes in batches
        notes_to_create: list[Note] = []
        for idx in range(1, num_notes + 1):
            author = users[(idx - 1) % len(users)]
            user_books = books_by_user.get(author.id, [])
            book_id = rng.choice(user_books) if user_books and rng.random() < 0.8 else None
            topic_a = rng.choice(TOPICS)
            topic_b = rng.choice(TOPICS)
            roll = rng.random()
            if roll < 0.70:
                visibility, is_published = "public", True
            elif roll < 0.85:
                visibility, is_published = "public", False
            else:
                visibility, is_published = "private", False

            body = " ".join(rng.sample(SENTENCES, k=3))
            title = f"{topic_a.title()} {topic_b.title()} Pattern {idx}"
            slug = f"{topic_a}-{topic_b}-pattern-{idx}"
            notes_to_create.append(
                Note(
                    author=author,
                    book_id=book_id,
                    sequence=(idx % 12) + 1,
                    title=title,
                    slug=slug,
                    content_md=f"# {title}\n\n{body}\n",
                    content_html=f"<h1>{title}</h1><p>{body}</p>",
                    summary=body[:200],
                    visibility=visibility,
                    is_published=is_published,
                )
            )
            if len(notes_to_create) >= batch_size:
                Note.objects.bulk_create(notes_to_create, batch_size=batch_size, ignore_conflicts=True)
                notes_to_create.clear()
        if notes_to_create:
            Note.objects.bulk_create(notes_to_create, batch_size=batch_size, ignore_conflicts=True)

        seeded_notes = list(
            Note.objects.filter(author__in=users)
            .order_by("id")
            .values_list("id", "author_id", "title")
        )
        note_ids = [r[0] for r in seeded_notes]

        # 4. Attach up to 2 tags per note
        notetag_batch: list[NoteTag] = []
        for nid in note_ids:
            chosen = rng.sample(tags, k=min(2, len(tags)))
            for pos, tag in enumerate(chosen):
                notetag_batch.append(NoteTag(note_id=nid, tag_id=tag.id, position=pos))
            if len(notetag_batch) >= batch_size * 2:
                NoteTag.objects.bulk_create(notetag_batch, batch_size=batch_size, ignore_conflicts=True)
                notetag_batch.clear()
        if notetag_batch:
            NoteTag.objects.bulk_create(notetag_batch, batch_size=batch_size, ignore_conflicts=True)

        # 5. Create wikilink graph edges (mix of resolved & pending)
        if num_links > 0 and len(seeded_notes) >= 2:
            links_batch: list[NoteLink] = []
            seen_edges: set[tuple[int, str, str]] = set()
            attempts = 0
            max_attempts = num_links * 3
            while len(seen_edges) < num_links and attempts < max_attempts:
                attempts += 1
                src_id, _, _ = rng.choice(seeded_notes)
                ltype = rng.choices(["prereq", "related", "deep"], weights=[0.45, 0.35, 0.20])[0]
                if rng.random() < 0.15:
                    target_id = None
                    target_ref = f"Missing Concept {rng.randint(1, 500)}"
                else:
                    tgt_id, _, tgt_title = rng.choice(seeded_notes)
                    if tgt_id == src_id:
                        continue
                    target_id = tgt_id
                    target_ref = tgt_title[:200]
                edge_key = (src_id, target_ref, ltype)
                if edge_key in seen_edges:
                    continue
                seen_edges.add(edge_key)
                links_batch.append(
                    NoteLink(
                        source_id=src_id,
                        target_id=target_id,
                        target_ref=target_ref,
                        link_type=ltype,
                    )
                )
                if len(links_batch) >= batch_size:
                    NoteLink.objects.bulk_create(links_batch, batch_size=batch_size, ignore_conflicts=True)
                    links_batch.clear()
            if links_batch:
                NoteLink.objects.bulk_create(links_batch, batch_size=batch_size, ignore_conflicts=True)

        # 6. Populate derived counters and Postgres search vectors
        with transaction.atomic():
            rebuild_derived_data(
                search_vectors=(connection.vendor == "postgresql"),
                counters=True,
                links=False,
                html=False,
            )
        invalidate_public_discovery_caches()

        elapsed = round(time.monotonic() - t0, 2)
        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded scale data in {elapsed}s: users={len(users)} "
                f"notes={len(seeded_notes)} links={len(seen_edges) if num_links > 0 and len(seeded_notes) >= 2 else 0}"
            )
        )

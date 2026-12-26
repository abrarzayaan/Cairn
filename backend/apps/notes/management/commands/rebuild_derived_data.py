from django.core.management.base import BaseCommand

from apps.notes.services.cache import invalidate_public_discovery_caches
from apps.notes.services.counters import rebuild_derived_data


class Command(BaseCommand):
    help = "Rebuild derived search vectors, denormalized counters, wikilinks, and rendered HTML."

    def add_arguments(self, parser):
        parser.add_argument("--search-vectors", action="store_true", help="Rebuild Postgres search_vector.")
        parser.add_argument("--counters", action="store_true", help="Rebuild User/Book/Note counters.")
        parser.add_argument("--links", action="store_true", help="Re-extract and sync note_links.")
        parser.add_argument("--html", action="store_true", help="Re-render content_html and summary.")
        parser.add_argument("--embeddings", action="store_true", help="Rebuild note chunk embeddings.")
        parser.add_argument("--all", action="store_true", help="Rebuild all derived data.")

    def handle(self, *args, **options):
        run_all = options["all"] or not any(
            options[k] for k in ("search_vectors", "counters", "links", "html", "embeddings")
        )
        stats = rebuild_derived_data(
            search_vectors=run_all or options["search_vectors"],
            counters=run_all or options["counters"],
            links=run_all or options["links"],
            html=run_all or options["html"],
            embeddings=options["all"] or options["embeddings"],
        )
        invalidate_public_discovery_caches()
        self.stdout.write(
            self.style.SUCCESS(
                f"Rebuilt derived data: notes={stats['notes']} books={stats['books']} "
                f"users={stats['users']} embeddings={stats.get('embeddings', 0)}"
            )
        )

from contextlib import contextmanager
from contextvars import ContextVar

from django.conf import settings

_USE_REPLICA: ContextVar[bool] = ContextVar("cairn_use_replica", default=False)
_REPLICA_ELIGIBLE_APPS = frozenset({"notes", "search"})


@contextmanager
def using_replica():
    """Opt-in context manager routing read-only content queries to REPLICA_DATABASE_URL if configured."""
    if "replica" not in settings.DATABASES:
        yield
        return
    token = _USE_REPLICA.set(True)
    try:
        yield
    finally:
        _USE_REPLICA.reset(token)


class PrimaryReplicaRouter:
    """Route writes and auth/security reads to primary; opt-in read-heavy queries to replica."""

    def db_for_read(self, model, **hints):
        if (
            _USE_REPLICA.get()
            and "replica" in settings.DATABASES
            and model._meta.app_label in _REPLICA_ELIGIBLE_APPS
        ):
            return "replica"
        return "default"

    def db_for_write(self, model, **hints):
        return "default"

    def allow_relation(self, obj1, obj2, **hints):
        return True

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        return db == "default"

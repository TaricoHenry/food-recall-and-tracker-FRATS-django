from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "core"

    def ready(self):
        from django.db.models.signals import post_migrate

        def protect(sender, using, **kwargs):
            """Put the append-only triggers in place once every table exists."""
            from django.db import connections

            from . import triggers

            tables = connections[using].introspection.table_names()
            if all(t in tables for t in triggers.APPEND_ONLY):
                triggers.install(connections[using])

        post_migrate.connect(protect, sender=self, dispatch_uid="fdirt_triggers", weak=False)

"""
Create DB tables for apps that have a migrations package but no migration files.

Django's `migrate --run-syncdb` only syncs apps *without* a migrations module.
Several TopTeen apps (careers, colleges, …) ship an empty migrations/ package, so
fresh local MySQL never gets their tables and the homepage 500s.
"""
from __future__ import annotations

import os

from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import connection


def _empty_migration_app_labels() -> list[str]:
    labels: list[str] = []
    for app_config in apps.get_app_configs():
        try:
            migrations_mod = __import__(f"{app_config.name}.migrations", fromlist=["*"])
        except ImportError:
            continue
        path = os.path.dirname(getattr(migrations_mod, "__file__", "") or "")
        if not path or not os.path.isdir(path):
            continue
        files = [
            f
            for f in os.listdir(path)
            if f.endswith(".py") and f != "__init__.py" and not f.startswith("__")
        ]
        if not files:
            labels.append(app_config.label)
    return labels


class Command(BaseCommand):
    help = "Create missing tables for apps with empty migration packages (local/fresh DB)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="List apps/tables that would be created without writing.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        labels = _empty_migration_app_labels()
        if not labels:
            self.stdout.write("No empty-migration apps found.")
            return

        with connection.cursor() as cursor:
            existing = set(connection.introspection.table_names(cursor))

        created = 0
        skipped = 0
        # FK order across apps: disable checks while creating.
        with connection.cursor() as cursor:
            if connection.vendor == "mysql" and not dry_run:
                cursor.execute("SET FOREIGN_KEY_CHECKS=0")

        try:
            with connection.schema_editor() as editor:
                for label in labels:
                    app_config = apps.get_app_config(label)
                    # Do not include auto-created M2M through models: create_model()
                    # on the concrete model already builds those tables.
                    for model in app_config.get_models(include_auto_created=False):
                        if model._meta.proxy or not model._meta.managed:
                            continue
                        table = model._meta.db_table
                        if table in existing:
                            skipped += 1
                            continue
                        self.stdout.write(f"  create {label}.{model.__name__} -> {table}")
                        if dry_run:
                            created += 1
                            continue
                        try:
                            editor.create_model(model)
                        except Exception as exc:
                            # Race with M2M through tables / partial prior run
                            if "already exists" not in str(exc).lower():
                                raise
                            self.stdout.write(f"  skip {table} (already exists)")
                        with connection.cursor() as cursor:
                            existing.update(connection.introspection.table_names(cursor))
                        created += 1
        finally:
            if connection.vendor == "mysql" and not dry_run:
                with connection.cursor() as cursor:
                    cursor.execute("SET FOREIGN_KEY_CHECKS=1")

        self.stdout.write(
            self.style.SUCCESS(
                f"sync_legacy_schema: apps={len(labels)} created={created} skipped_existing={skipped}"
                + (" (dry-run)" if dry_run else "")
            )
        )

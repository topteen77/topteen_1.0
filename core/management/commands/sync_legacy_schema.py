"""
Create missing DB tables for project apps that migrations never CREATE.

Django's `migrate --run-syncdb` only syncs apps *without* a migrations module.
Several TopTeen apps ship an empty migrations/ package, and some (e.g. forum)
only have ALTER/RunPython migrations — so fresh local MySQL never gets their
tables, homepage/demo seed fail, and CASCADE deletes hit missing tables.
"""
from __future__ import annotations

import os
from pathlib import Path

from django.apps import apps
from django.conf import settings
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


def _is_project_app(app_config) -> bool:
    """True for apps living under BASE_DIR (not django / site-packages)."""
    app_path = getattr(app_config, "path", None) or ""
    if not app_path:
        return False
    try:
        Path(app_path).resolve().relative_to(Path(settings.BASE_DIR).resolve())
        return True
    except ValueError:
        return False


def _app_labels_needing_table_sync() -> list[str]:
    """Empty-migration apps plus any project app with a missing managed table."""
    labels = set(_empty_migration_app_labels())
    with connection.cursor() as cursor:
        existing = set(connection.introspection.table_names(cursor))

    for app_config in apps.get_app_configs():
        if not _is_project_app(app_config):
            continue
        for model in app_config.get_models(include_auto_created=False):
            if model._meta.proxy or not model._meta.managed:
                continue
            if model._meta.db_table not in existing:
                labels.add(app_config.label)
                break
    return sorted(labels)


class Command(BaseCommand):
    help = (
        "Create missing tables for empty-migration apps and project apps "
        "whose migrations never CREATE tables (local/fresh DB)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="List apps/tables that would be created without writing.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        labels = _app_labels_needing_table_sync()
        if not labels:
            self.stdout.write("No apps need table sync.")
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

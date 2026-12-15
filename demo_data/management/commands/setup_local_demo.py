"""
Enable demo login cards and seed the fixed demo dataset for local/dev.

Counselor login only lists demo counselors; student login lists demo students.
"""
from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Turn on SHOW_DEMO_ACCOUNT_ON_DEVELOPMENT and seed demo users (local/dev)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--skip-seed",
            action="store_true",
            help="Only enable the Configuration flag; do not create demo users.",
        )
        parser.add_argument(
            "--with-counselor",
            action="store_true",
            help="Also create demo counselor (needs CounselorCourse).",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Run even when not DEBUG/development.",
        )

    def handle(self, *args, **options):
        env = (getattr(settings, "ENVIRONMENT", "") or "").strip().lower()
        if not (
            options["force"]
            or settings.DEBUG
            or env in ("development", "dev", "local")
            or getattr(settings, "ENSURE_LOCAL_ADMIN", False)
        ):
            self.stdout.write("setup_local_demo: skipped (not a local/dev environment).")
            return

        from core.models import Configuration

        Configuration.objects.update_or_create(
            key="SHOW_DEMO_ACCOUNT_ON_DEVELOPMENT",
            defaults={"value": "true", "editable": True},
        )
        Configuration.clear_cache()
        self.stdout.write(self.style.SUCCESS("SHOW_DEMO_ACCOUNT_ON_DEVELOPMENT=true"))

        if options["skip_seed"]:
            return

        from demo_data.demo_dataset import (
            DEMO_COUNSELOR_EMAIL,
            DEMO_COUNSELOR_UNPAID_EMAIL,
            DEMO_PASSWORD,
            create_demo_dataset,
            setup_demo_counselor_data,
        )

        self.stdout.write("Seeding demo dataset (institute / students / parent)...")
        result = create_demo_dataset()
        self.stdout.write(
            self.style.SUCCESS(
                f"Demo students ready: {len(result.get('student_user_ids') or [])} "
                f"(password: {DEMO_PASSWORD}). "
                f"Use student login — not counselor login — to see them."
            )
        )

        if options["with_counselor"]:
            try:
                c = setup_demo_counselor_data()
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Paid demo counselor: {DEMO_COUNSELOR_EMAIL} "
                        f"(password: {DEMO_PASSWORD}, id={c.get('counselor_user_id')})"
                    )
                )
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Unpaid demo counselor: {DEMO_COUNSELOR_UNPAID_EMAIL} "
                        f"(password: {DEMO_PASSWORD}, id={c.get('unpaid_counselor_user_id')})"
                    )
                )
            except Exception as exc:
                self.stdout.write(
                    self.style.WARNING(f"Demo counselor skipped: {exc}")
                )

"""
Ensure a local Django admin (staff/superuser) exists.

Intended for local/dev deploys with an empty MySQL. Skips unless DEBUG,
ENVIRONMENT=development, or ENSURE_LOCAL_ADMIN=1.
"""
from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create or update a local staff/superuser for /admin/ login."

    def add_arguments(self, parser):
        parser.add_argument("--email", default="")
        parser.add_argument("--password", default="")
        parser.add_argument("--name", default="")
        parser.add_argument(
            "--force",
            action="store_true",
            help="Run even when DEBUG is False (use only for known-safe envs).",
        )

    def handle(self, *args, **options):
        env = (getattr(settings, "ENVIRONMENT", "") or "").strip().lower()
        ensure = str(getattr(settings, "ENSURE_LOCAL_ADMIN", "") or "").lower() in (
            "1",
            "true",
            "yes",
        )
        if not (options["force"] or settings.DEBUG or env in ("development", "dev", "local") or ensure):
            self.stdout.write("ensure_local_admin: skipped (not a local/dev environment).")
            return

        email = (
            (options["email"] or "").strip()
            or getattr(settings, "LOCAL_ADMIN_EMAIL", "")
            or "admin@topteen.careers"
        ).strip().lower()
        password = (
            (options["password"] or "").strip()
            or getattr(settings, "LOCAL_ADMIN_PASSWORD", "")
            or "Admin@12345"
        )
        name = (
            (options["name"] or "").strip()
            or getattr(settings, "LOCAL_ADMIN_NAME", "")
            or "Local Admin"
        )

        if not email or not password:
            raise CommandError("LOCAL_ADMIN_EMAIL and LOCAL_ADMIN_PASSWORD are required.")

        from users.models import User

        user = User.objects.complete().filter(email__iexact=email).first()
        created = False
        if user is None:
            user = User.objects.create_superuser(email=email, name=name, password=password)
            created = True
        else:
            user.name = name or user.name
            user.is_staff = True
            user.is_superuser = True
            user.is_active = True
            user.set_password(password)
            user.save()

        action = "created" if created else "updated"
        self.stdout.write(self.style.SUCCESS(f"ensure_local_admin: {action} {email}"))
        # Machine-readable line for deploy.sh to parse/display.
        self.stdout.write(f"LOCAL_ADMIN_EMAIL={email}")
        self.stdout.write(f"LOCAL_ADMIN_PASSWORD={password}")

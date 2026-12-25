from django.core.management.base import BaseCommand

from core.newsletter import seed_newsletter_editions


class Command(BaseCommand):
    help = "Seed Career Compass newsletter editions 01 and 02 from the HTML templates."

    def add_arguments(self, parser):
        parser.add_argument(
            "--overwrite-html",
            action="store_true",
            help="Replace stored HTML for existing editions with the template files.",
        )

    def handle(self, *args, **options):
        created = seed_newsletter_editions(overwrite_html=options["overwrite_html"])
        if created:
            self.stdout.write(self.style.SUCCESS("Created: {0}".format(", ".join(created))))
        else:
            self.stdout.write(self.style.SUCCESS("Newsletter editions already present."))

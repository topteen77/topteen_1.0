"""Rename one Skill Lab course and keep the old public URL as a redirect.

Dry run (default):

    python manage.py rename_skilllab_course \\
        --old-name "Public Policy Awareness & Civic Engagement for High Schoolers" \\
        --new-name "Public Policy Awareness & Civic Engagement"

Write the change:

    python manage.py rename_skilllab_course --apply \\
        --old-name "..." --new-name "..."
"""

from django.core.management.base import BaseCommand, CommandError

from skilllab.course_rename import apply_skilllab_rename, preview_skilllab_rename
from skilllab.models import SkillLabCourse

PUBLIC_ORIGIN = "https://www.topteen.in"


class Command(BaseCommand):
    help = "Rename one Skill Lab course name and public URL, keeping the old URL as a redirect."

    def add_arguments(self, parser):
        parser.add_argument("--old-name", required=True, help="Course name as it exists now.")
        parser.add_argument("--new-name", required=True, help="Replacement course name.")
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Write the rename. Without this flag the command only prints the change.",
        )

    def handle(self, *args, **options):
        old_name = " ".join(options["old_name"].replace("\xa0", " ").split())
        new_name = " ".join(options["new_name"].replace("\xa0", " ").split())
        matches = list(SkillLabCourse.objects.filter(name__iexact=old_name).order_by("id"))
        if not matches:
            matches = list(SkillLabCourse.objects.filter(name__iexact=options["old_name"].strip()).order_by("id"))
        if not matches:
            raise CommandError("No Skill Lab course named '{}'.".format(old_name))
        if len(matches) > 1:
            ids = ", ".join(str(course.id) for course in matches)
            raise CommandError("More than one course matches that name (ids: {}).".format(ids))

        course = matches[0]
        if options["apply"]:
            try:
                preview = apply_skilllab_rename(course, new_name)
            except ValueError as exc:
                raise CommandError(str(exc))
            self.stdout.write(self.style.SUCCESS("Updated course id {}.".format(course.id)))
        else:
            preview = preview_skilllab_rename(course, new_name)
            self.stdout.write("Dry run only. No rows were changed.")

        self.stdout.write("course id: {}".format(preview["id"]))
        self.stdout.write("old name: {}".format(preview["old_name"]))
        self.stdout.write("new name: {}".format(preview["new_name"]))
        self.stdout.write("old path: {}".format(preview["old_path"]))
        self.stdout.write("new path: {}".format(preview["new_path"]))
        self.stdout.write("old url: {}{}".format(PUBLIC_ORIGIN, preview["old_path"]))
        self.stdout.write("new url: {}{}".format(PUBLIC_ORIGIN, preview["new_path"]))
        if preview["slug_changes"]:
            self.stdout.write("redirect: {} -> {}".format(preview["old_path"], preview["new_path"]))
        else:
            self.stdout.write("redirect: not needed, public slug stays the same")

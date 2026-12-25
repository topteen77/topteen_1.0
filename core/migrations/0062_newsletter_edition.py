from django.db import migrations, models


def seed_editions(apps, schema_editor):
    from core.newsletter import seed_newsletter_editions

    seed_newsletter_editions(apps=apps)


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0061_intake_session_tables"),
    ]

    operations = [
        migrations.CreateModel(
            name="NewsletterEdition",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("edition_number", models.PositiveIntegerField(help_text="Edition number shown on the listing, e.g. 1 for Edition 01.")),
                ("slug", models.SlugField(help_text="URL slug, e.g. edition-01 → /newsletter/edition-01/", max_length=80, unique=True)),
                ("title", models.CharField(help_text="Title shown on the newsletter listing card.", max_length=255)),
                ("published_label", models.CharField(blank=True, help_text="Date label on the listing card, e.g. December 2026.", max_length=64)),
                ("cover_image", models.ImageField(blank=True, help_text="Optional uploaded cover image. Leave empty to use the static cover path.", null=True, upload_to="upload/core/newsletter/cover/")),
                ("cover_static_path", models.CharField(blank=True, help_text="Static cover path under /static/, e.g. images_new/newsletter/01-career-choice.jpg", max_length=255)),
                ("html_file", models.FileField(blank=True, help_text="Upload the full newsletter HTML file. Saving copies it into HTML content.", null=True, upload_to="upload/core/newsletter/html/")),
                ("html_content", models.TextField(blank=True, help_text="Full HTML document for this edition. Used to render /newsletter/<slug>/.")),
                ("is_active", models.BooleanField(default=True, help_text="Disabled editions are hidden from the listing and public edition URL.")),
                ("sort_order", models.PositiveIntegerField(default=0, help_text="Lower numbers appear first when edition numbers match.")),
                ("created", models.DateTimeField(auto_now_add=True)),
                ("modified", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Newsletter edition",
                "verbose_name_plural": "Newsletter editions",
                "ordering": ["-edition_number", "sort_order", "-id"],
            },
        ),
        migrations.RunPython(seed_editions, noop_reverse),
    ]

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("skilllab", "0024_merge_0002_initial_0023_skilllabcertification"),
    ]

    operations = [
        migrations.CreateModel(
            name="SkillLabCourseSlugRedirect",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("old_slug", models.SlugField(max_length=255, unique=True)),
                ("created", models.DateTimeField(auto_now_add=True)),
                (
                    "course",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="former_slugs",
                        to="skilllab.skilllabcourse",
                    ),
                ),
            ],
            options={
                "verbose_name": "Skill Lab course URL redirect",
                "verbose_name_plural": "Skill Lab course URL redirects",
            },
        ),
    ]

import django.core.validators
import django.db.models.deletion
from django.db import migrations, models

import counselor.models


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="CounselorToolkitSettings",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "price",
                    models.PositiveIntegerField(
                        default=1000,
                        help_text="Counselors who have already paid for a counselor course get the toolkit included. Everyone else can buy it at this price.",
                        validators=[django.core.validators.MinValueValidator(1)],
                        verbose_name="Toolkit price (₹)",
                    ),
                ),
                (
                    "max_upload_mb",
                    models.PositiveIntegerField(
                        default=10,
                        help_text="Each toolkit PDF must be this size or smaller. Only PDF uploads are accepted.",
                        validators=[
                            django.core.validators.MinValueValidator(1),
                            django.core.validators.MaxValueValidator(200),
                        ],
                        verbose_name="Maximum PDF size (MB)",
                    ),
                ),
            ],
            options={
                "verbose_name": "Counselor toolkit settings",
                "verbose_name_plural": "Counselor toolkit settings",
            },
        ),
        migrations.CreateModel(
            name="CounselorToolkitCategory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=255)),
                (
                    "objective",
                    models.TextField(blank=True, help_text="Short purpose of this category, shown above its resources."),
                ),
                (
                    "note",
                    models.TextField(
                        blank=True,
                        help_text="Optional note for counselors, such as how this category should be used.",
                    ),
                ),
                ("sort_order", models.PositiveIntegerField(default=0)),
                ("is_published", models.BooleanField(default=True)),
            ],
            options={
                "verbose_name": "Counselor toolkit category",
                "verbose_name_plural": "Counselor toolkit categories",
                "ordering": ("sort_order", "id"),
            },
        ),
        migrations.CreateModel(
            name="CounselorToolkitGroup",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=255)),
                ("sort_order", models.PositiveIntegerField(default=0)),
                (
                    "category",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="groups",
                        to="counselor.counselortoolkitcategory",
                    ),
                ),
            ],
            options={
                "verbose_name": "Counselor toolkit section",
                "verbose_name_plural": "Counselor toolkit sections",
                "ordering": ("sort_order", "id"),
            },
        ),
        migrations.CreateModel(
            name="CounselorToolkitResource",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "resource_code",
                    models.CharField(
                        blank=True,
                        help_text="Index id, for example CG-01 or SC-02.",
                        max_length=32,
                        verbose_name="ID",
                    ),
                ),
                ("title", models.CharField(max_length=255, verbose_name="Resource")),
                ("purpose", models.TextField(blank=True)),
                ("audience", models.CharField(blank=True, max_length=120, verbose_name="Target audience")),
                (
                    "format_label",
                    models.CharField(
                        default="PDF",
                        help_text="How the resource is described in the index. The file itself must be a PDF.",
                        max_length=80,
                        verbose_name="Format",
                    ),
                ),
                ("document", models.FileField(upload_to=counselor.models.toolkit_pdf_upload_to)),
                ("file_size", models.PositiveIntegerField(default=0, editable=False)),
                ("original_filename", models.CharField(blank=True, editable=False, max_length=255)),
                ("is_published", models.BooleanField(default=True)),
                ("sort_order", models.PositiveIntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "category",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="resources",
                        to="counselor.counselortoolkitcategory",
                    ),
                ),
                (
                    "group",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="resources",
                        to="counselor.counselortoolkitgroup",
                        verbose_name="Section",
                    ),
                ),
            ],
            options={
                "verbose_name": "Counselor toolkit document",
                "verbose_name_plural": "Counselor toolkit",
                "ordering": ("sort_order", "resource_code", "id"),
            },
        ),
    ]

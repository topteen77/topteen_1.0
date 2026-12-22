from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("counselor", "0002_toolkit_promo_coupons"),
    ]

    operations = [
        migrations.AddField(
            model_name="counselortoolkitresource",
            name="content_kind",
            field=models.CharField(
                choices=[
                    ("reading", "Reading content"),
                    ("questionnaire", "Questionnaire / worksheet"),
                    ("other", "Other"),
                ],
                default="reading",
                help_text=(
                    "Reading content = guide PDF (e.g. SC03.pdf). "
                    "Questionnaire / worksheet = fillable form PDF "
                    "(e.g. SC03- student interest discovery form.pdf)."
                ),
                max_length=20,
                verbose_name="Content type",
            ),
        ),
    ]

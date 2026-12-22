from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("counselor", "0003_toolkit_content_kind"),
    ]

    operations = [
        migrations.AlterField(
            model_name="counselortoolkitresource",
            name="resource_code",
            field=models.CharField(
                blank=True,
                help_text="Index id, for example CG-01, SC-02, or SC-03-Q-FORM for a questionnaire twin.",
                max_length=64,
                verbose_name="ID",
            ),
        ),
    ]

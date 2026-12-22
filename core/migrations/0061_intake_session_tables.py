"""Create intake-session tables only. Existing student and result tables stay unchanged."""

from django.db import migrations

from core.safe_schema_utils import safe_create_model_if_not_exists


def create_intake_session_tables(apps, schema_editor):
    # Institute has no numbered migrations; create from live models if missing.
    from institute.models import AcademicSession, PsychometricAttempt, StudentIntake

    for model in (AcademicSession, StudentIntake, PsychometricAttempt):
        safe_create_model_if_not_exists(schema_editor, model)


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("core", "0060_trending_exam"),
    ]

    operations = [
        migrations.RunPython(create_intake_session_tables, noop_reverse),
    ]

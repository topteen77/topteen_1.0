# Historical branch kept for merge 0024. All three AddFields are already present
# in 0001_initial; applying them again raises "Duplicate column name 'user_id'"
# on a fresh database.

from django.conf import settings
from django.db import migrations


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('skilllab', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = []

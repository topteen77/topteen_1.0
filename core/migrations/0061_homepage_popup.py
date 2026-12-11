from pathlib import Path

import core.models
from django.db import migrations, models


def seed_homepage_popups(apps, schema_editor):
    HomepagePopup = apps.get_model('core', 'HomepagePopup')
    HomepagePopup.objects.get_or_create(
        slug='career_battle',
        defaults={
            'name': 'Career Battle',
            'is_active': False,
            'display_mode': 'builtin',
            'sort_order': 2,
            'link_url': '',
        },
    )
    popup, _created = HomepagePopup.objects.get_or_create(
        slug='esummit',
        defaults={
            'name': 'E-Summit',
            'is_active': True,
            'display_mode': 'image',
            'sort_order': 1,
            'link_url': '',
        },
    )
    if popup.image:
        return
    seed_path = Path(__file__).resolve().parent.parent / 'seed_assets' / 'esummit-2027.jpeg'
    if not seed_path.is_file():
        return
    from django.core.files import File

    try:
        with seed_path.open('rb') as handle:
            popup.image.save('esummit-2027.jpeg', File(handle), save=True)
    except Exception:
        # Keep the row so admin can upload the poster if storage is unavailable.
        pass


def unseed_homepage_popups(apps, schema_editor):
    HomepagePopup = apps.get_model('core', 'HomepagePopup')
    HomepagePopup.objects.filter(slug__in=['career_battle', 'esummit']).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0060_trending_exam'),
    ]

    operations = [
        migrations.CreateModel(
            name='HomepagePopup',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('slug', models.CharField(choices=[('career_battle', 'Career Battle'), ('esummit', 'E-Summit')], max_length=40, unique=True)),
                ('name', models.CharField(max_length=120)),
                ('is_active', models.BooleanField(default=False, help_text='Only one homepage popup can be on. Turning this on switches the other off.')),
                ('display_mode', models.CharField(choices=[('builtin', 'Built-in Career Battle layout'), ('image', 'Image overlay')], default='image', help_text='Career Battle uses the built-in layout. E-Summit uses the uploaded image.', max_length=20)),
                ('image', models.ImageField(blank=True, help_text='Poster shown in the image overlay. Required to turn an image popup on.', upload_to=core.models.homepage_popup_image_path)),
                ('link_url', models.CharField(blank=True, help_text='Optional. Clicking the image opens this URL. Leave blank for no link.', max_length=500)),
                ('sort_order', models.PositiveSmallIntegerField(default=1, help_text='If more than one is active before save, the lowest number is preferred.')),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('modified', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'Homepage popup',
                'verbose_name_plural': 'Homepage popups',
                'ordering': ('sort_order', 'id'),
            },
        ),
        migrations.RunPython(seed_homepage_popups, unseed_homepage_popups),
    ]

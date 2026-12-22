import django.core.validators
from django.db import migrations, models
from django.utils import timezone
from datetime import timedelta


def seed_promo_defaults(apps, schema_editor):
    Settings = apps.get_model("counselor", "CounselorToolkitSettings")
    obj, created = Settings.objects.get_or_create(
        pk=1,
        defaults={
            "price": 2000,
            "max_upload_mb": 10,
            "limited_coupon_code": "TOOLKIT50",
            "limited_offer_price": 1000,
            "limited_offer_ends_at": timezone.now() + timedelta(days=7),
            "full_price_days": 3,
            "last_chance_coupon_code": "LASTCHANCE",
            "last_chance_price": 1200,
            "last_chance_days": 2,
            "auto_apply_coupon": True,
        },
    )
    updates = {}
    if not created and int(getattr(obj, "price", 0) or 0) == 1000:
        # Existing installs used 1000 as the sale price; treat it as limited offer
        # and raise MRP so the limited/full/last-chance cycle is meaningful.
        updates["price"] = 2000
        updates["limited_offer_price"] = 1000
    if not getattr(obj, "limited_offer_ends_at", None):
        updates["limited_offer_ends_at"] = timezone.now() + timedelta(days=7)
    if updates:
        for key, value in updates.items():
            setattr(obj, key, value)
        obj.save()


class Migration(migrations.Migration):

    dependencies = [
        ("counselor", "0001_counselor_toolkit"),
    ]

    operations = [
        migrations.AlterField(
            model_name="counselortoolkitsettings",
            name="price",
            field=models.PositiveIntegerField(
                default=2000,
                help_text=(
                    "MRP shown when no coupon is active. Counselors with a paid counselor course "
                    "still get the toolkit included for free."
                ),
                validators=[django.core.validators.MinValueValidator(1)],
                verbose_name="Full toolkit price (₹)",
            ),
        ),
        migrations.AddField(
            model_name="counselortoolkitsettings",
            name="limited_coupon_code",
            field=models.CharField(
                blank=True,
                default="TOOLKIT50",
                max_length=32,
                verbose_name="Limited-time coupon code",
            ),
        ),
        migrations.AddField(
            model_name="counselortoolkitsettings",
            name="limited_offer_price",
            field=models.PositiveIntegerField(
                default=1000,
                help_text="Charge when the limited-time coupon is applied.",
                validators=[django.core.validators.MinValueValidator(1)],
                verbose_name="Limited-time price (₹)",
            ),
        ),
        migrations.AddField(
            model_name="counselortoolkitsettings",
            name="limited_offer_ends_at",
            field=models.DateTimeField(
                blank=True,
                help_text="After this time, full MRP is shown for Full-price days.",
                null=True,
                verbose_name="Limited-time offer ends at",
            ),
        ),
        migrations.AddField(
            model_name="counselortoolkitsettings",
            name="full_price_days",
            field=models.PositiveIntegerField(
                default=3,
                help_text="Days to show full MRP after the limited offer expires.",
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(60),
                ],
                verbose_name="Full-price days after limited offer",
            ),
        ),
        migrations.AddField(
            model_name="counselortoolkitsettings",
            name="last_chance_coupon_code",
            field=models.CharField(
                blank=True,
                default="LASTCHANCE",
                max_length=32,
                verbose_name="Last-chance coupon code",
            ),
        ),
        migrations.AddField(
            model_name="counselortoolkitsettings",
            name="last_chance_price",
            field=models.PositiveIntegerField(
                default=1200,
                validators=[django.core.validators.MinValueValidator(1)],
                verbose_name="Last-chance price (₹)",
            ),
        ),
        migrations.AddField(
            model_name="counselortoolkitsettings",
            name="last_chance_days",
            field=models.PositiveIntegerField(
                default=2,
                help_text="How long the last-chance coupon stays valid after the full-price window.",
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(30),
                ],
                verbose_name="Last-chance offer days",
            ),
        ),
        migrations.AddField(
            model_name="counselortoolkitsettings",
            name="auto_apply_coupon",
            field=models.BooleanField(
                default=True,
                help_text="When on, the current phase coupon is applied automatically on the buy page.",
                verbose_name="Auto-apply active coupon",
            ),
        ),
        migrations.RunPython(seed_promo_defaults, migrations.RunPython.noop),
    ]

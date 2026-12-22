import tempfile
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from core import choices
from counselor.models import (
    Counselor,
    CounselorToolkitCategory,
    CounselorToolkitGroup,
    CounselorToolkitResource,
    CounselorToolkitSettings,
    ToolkitContentKind,
    infer_toolkit_content_kind,
    validate_toolkit_pdf,
)
from counselor.toolkit import (
    build_toolkit_index,
    counselor_bought_toolkit,
    counselor_has_paid_course,
    seed_toolkit_outline,
)
from payments.models import Payment
from users.models import User


PDF_BYTES = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def _pdf(name="guide.pdf", payload=None):
    return SimpleUploadedFile(name, payload or PDF_BYTES, content_type="application/pdf")


def _ensure_model_table(model):
    """Counselor and Payment are not created by this app's migration history."""
    table = model._meta.db_table
    if table in set(connection.introspection.table_names()):
        return
    try:
        with connection.schema_editor() as editor:
            editor.create_model(model)
        return
    except Exception:
        columns = []
        for field in model._meta.concrete_fields:
            if field.primary_key:
                columns.append(f'"{field.column}" integer NOT NULL PRIMARY KEY AUTOINCREMENT')
            elif field.is_relation:
                columns.append(f'"{field.column}" bigint NULL')
            elif field.null:
                columns.append(f'"{field.column}" text NULL')
            else:
                columns.append(f'"{field.column}" text NOT NULL')
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE TABLE IF NOT EXISTS "{table}" ({", ".join(columns)})')


@override_settings(
    MEDIA_ROOT=tempfile.mkdtemp(prefix="toolkit-tests-"),
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class CounselorToolkitTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ensure_model_table(Payment)
        _ensure_model_table(Counselor)

    def setUp(self):
        self.user = User.create_user(
            email="toolkit-counselor@example.com",
            name="Toolkit Counselor",
            user_type=choices.UserType.COUNSELOR,
        )
        self.counselor = Counselor.objects.create(
            counselor_name="Toolkit Counselor",
            counselor_email="toolkit-counselor@example.com",
            coun_user=self.user,
        )
        from django.utils import timezone
        from datetime import timedelta

        CounselorToolkitSettings.objects.update_or_create(
            pk=1,
            defaults={
                "price": 2000,
                "max_upload_mb": 1,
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

    def _mark_paid(self, obj_type):
        payment = Payment.objects.create(
            user=self.user,
            amount=1000,
            currency=choices.Currency.IND,
            obj_type=obj_type,
            obj_id=1,
            is_success=choices.YesNoChoices.NO,
        )
        Payment.objects.filter(pk=payment.pk).update(is_success=choices.YesNoChoices.YES)

    def test_infer_reading_vs_questionnaire_from_filename(self):
        self.assertEqual(
            infer_toolkit_content_kind(filename="SC03.pdf"),
            ToolkitContentKind.READING,
        )
        self.assertEqual(
            infer_toolkit_content_kind(filename="SC03- student  interest discovery form.pdf"),
            ToolkitContentKind.QUESTIONNAIRE,
        )
        self.assertEqual(
            infer_toolkit_content_kind(filename="SC05 Student Strengths and Abilities Worksheet.pdf"),
            ToolkitContentKind.QUESTIONNAIRE,
        )
        self.assertEqual(
            infer_toolkit_content_kind(filename="CG01.pdf"),
            ToolkitContentKind.READING,
        )

    def test_index_bundles_chapter_with_exercise(self):
        seed_toolkit_outline()
        category = CounselorToolkitCategory.objects.get(sort_order=2)
        CounselorToolkitResource.objects.create(
            category=category,
            resource_code="SC-03",
            title="Student Interest Discovery",
            content_kind=ToolkitContentKind.READING,
            format_label="Reading PDF",
            document=_pdf("SC03.pdf"),
        )
        CounselorToolkitResource.objects.create(
            category=category,
            resource_code="SC-03-Q-FORM",
            title="student interest discovery form",
            content_kind=ToolkitContentKind.QUESTIONNAIRE,
            format_label="Questionnaire PDF",
            document=_pdf("SC03- student interest discovery form.pdf"),
        )
        index = build_toolkit_index()
        section = next(item for item in index["sections"] if item["id"] == category.id)
        self.assertEqual(section["count"], 2)
        self.assertEqual(section["groups"], [])
        self.assertEqual(len(section["bundles"]), 1)
        bundle = section["bundles"][0]
        self.assertEqual(bundle["base_code"], "SC-03")
        self.assertEqual(bundle["chapter"].resource_code, "SC-03")
        self.assertEqual(len(bundle["exercises"]), 1)
        self.assertEqual(bundle["exercises"][0].resource_code, "SC-03-Q-FORM")

    def test_pdf_only_and_size_limit(self):
        docx = SimpleUploadedFile("notes.docx", b"PK\x03\x04not-a-pdf", content_type="application/vnd.openxmlformats")
        with self.assertRaises(ValidationError):
            validate_toolkit_pdf(docx)

        renamed = SimpleUploadedFile("notes.pdf", b"not-a-pdf", content_type="application/pdf")
        with self.assertRaises(ValidationError):
            validate_toolkit_pdf(renamed)

        too_big = _pdf(payload=b"%PDF-" + (b"0" * (1024 * 1024)))
        with self.assertRaises(ValidationError):
            validate_toolkit_pdf(too_big)

        validate_toolkit_pdf(_pdf())

    def test_index_follows_published_pdfs(self):
        self.assertTrue(seed_toolkit_outline())
        self.assertFalse(seed_toolkit_outline())
        category = CounselorToolkitCategory.objects.get(sort_order=3)
        group = CounselorToolkitGroup.objects.get(category=category, sort_order=1)
        CounselorToolkitResource.objects.create(
            category=category,
            group=group,
            resource_code="PA-01",
            title="Understanding the Stream Sorter Test",
            purpose="Explain the assessment structure and purpose",
            audience="Counsellors",
            format_label="PDF Guide",
            document=_pdf("pa-01.pdf"),
        )
        index = build_toolkit_index()
        self.assertEqual(index["resource_count"], 1)
        self.assertEqual(index["category_count"], 9)
        section = next(item for item in index["sections"] if item["id"] == category.id)
        self.assertEqual(section["count"], 1)
        self.assertEqual(section["groups"][0]["resources"][0].resource_code, "PA-01")
        self.assertEqual(section["resources"], [])

    def test_access_requires_paid_course_or_toolkit_purchase(self):
        self.assertFalse(counselor_has_paid_course(self.user))
        self.assertFalse(counselor_bought_toolkit(self.user))
        self._mark_paid(choices.PaymentObjectType.COUNSELOR)
        self.assertTrue(counselor_has_paid_course(self.user))

        other = User.create_user(
            email="toolkit-buyer@example.com",
            name="Toolkit Buyer",
            user_type=choices.UserType.COUNSELOR,
        )
        self.assertFalse(counselor_bought_toolkit(other))
        Payment.objects.filter(user=self.user).update(user=other, obj_type=choices.PaymentObjectType.COUNSELOR_TOOLKIT)
        self.assertFalse(counselor_has_paid_course(self.user))
        self.assertTrue(counselor_bought_toolkit(other))

    @patch("counselor.toolkit_views._razorpay_order_for_toolkit", return_value=(None, None, ""))
    def test_counselor_page_locks_documents_until_paid(self, _checkout):
        seed_toolkit_outline()
        category = CounselorToolkitCategory.objects.get(sort_order=1)
        CounselorToolkitResource.objects.create(
            category=category,
            resource_code="CG-01",
            title="Introduction to TopTeen",
            purpose="Understand the TopTeen approach",
            audience="Counsellors",
            document=_pdf("cg-01.pdf"),
        )
        self.client.force_login(self.user)
        locked = self.client.get(reverse("counselor:toolkit", args=[self.counselor.id]))
        self.assertEqual(locked.status_code, 200)
        self.assertContains(locked, "toolkit free")
        self.assertContains(locked, "Buy Counselor Toolkit")
        self.assertContains(locked, "TOOLKIT50")
        self.assertContains(locked, "Limited time")
        self.assertContains(locked, "₹2,000")
        self.assertContains(locked, "Apply")
        self.assertContains(locked, "Best value")
        self.assertContains(locked, "Buy Counselor Toolkit")
        self.assertNotContains(locked, "auto-applied")
        self.assertNotContains(locked, "Become practice-ready")
        self.assertNotContains(locked, "Introduction to TopTeen")

        applied = self.client.post(
            reverse("counselor:apply_toolkit_coupon"),
            data='{"coupon_code":"TOOLKIT50"}',
            content_type="application/json",
        )
        self.assertEqual(applied.status_code, 200)
        after = self.client.get(reverse("counselor:toolkit", args=[self.counselor.id]) + "?celebrate=1")
        self.assertContains(after, "₹1,000")
        self.assertContains(after, "₹2,000")
        self.assertContains(after, "TOOLKIT50")

        resource = CounselorToolkitResource.objects.get(resource_code="CG-01")
        hidden = self.client.get(reverse("counselor:toolkit_file", args=[resource.id]))
        self.assertEqual(hidden.status_code, 404)

        self._mark_paid(choices.PaymentObjectType.COUNSELOR)
        opened = self.client.get(reverse("counselor:toolkit", args=[self.counselor.id]))
        self.assertContains(opened, "Introduction to TopTeen")
        self.assertContains(opened, "CG-01")
        self.assertContains(opened, "Getting Started")
        preview = self.client.get(reverse("counselor:toolkit_file", args=[resource.id]) + "?inline=1")
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview["Content-Type"], "application/pdf")
        self.assertIn("inline", preview["Content-Disposition"])

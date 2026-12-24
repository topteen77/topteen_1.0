from django.test import TestCase, override_settings

from core import choices
from institute.intake_service import (
    find_existing_upload_user,
    record_existing_upload_row,
    record_student_intake,
)
from institute.models import AcademicSession, ClassAndSection, StudentIntake, StudentManagement
from institute.session_utils import current_session_code, session_dates_for_code
from users.models import User


@override_settings(INTAKE_SESSION_ENABLED=True)
class ExistingUploadSessionTests(TestCase):
    def setUp(self):
        from institute.models import Institute

        self.institute = Institute.objects.create(name="Session Upload School")
        self.old_class = ClassAndSection.objects.create(class_and_section="IX-B")
        self.student = User.create_user(
            name="ATHARVA GOYAL",
            email="atharva_goyal___8420@yopmail.com",
            mobile="9812700401",
            password="demo123",
            skip_avatar=True,
        )
        self.roster = StudentManagement.objects.create(
            institute=self.institute,
            student=self.student,
            class_and_section=self.old_class,
        )
        start_date, end_date = session_dates_for_code("2025-26")
        old_session, _created = AcademicSession.objects.get_or_create(
            code="2025-26",
            defaults={
                "name": "2025-26",
                "start_date": start_date,
                "end_date": end_date,
                "is_current": False,
                "is_active": True,
            },
        )
        StudentIntake.objects.create(
            student=self.student,
            institute=self.institute,
            academic_session=old_session,
            student_management=self.roster,
            class_and_section=self.old_class,
            class_label="IX-B",
            school_name=self.institute.name,
            status=StudentIntake.STATUS_OLD,
        )

    def _reupload_row(self):
        return {
            "name": "ATHARVA GOYAL  ",
            "email": "9812700401-cl11@yopmail.com",
            "mobile": "9812700401",
            "class_section": "XI Med-B1",
            "stream": "PCB",
        }

    def test_finds_old_student_when_sheet_email_is_new(self):
        found = find_existing_upload_user(self._reupload_row())
        self.assertIsNotNone(found)
        self.assertEqual(found.id, self.student.id)

    def test_reupload_updates_class_and_current_session(self):
        updated = record_existing_upload_row(self._reupload_row(), self.institute)
        self.assertIsNotNone(updated)
        self.roster.refresh_from_db()
        self.assertEqual(self.roster.class_and_section.class_and_section, "XI Med-B1")
        current = current_session_code()
        intake = StudentIntake.objects.filter(
            student=self.student,
            academic_session__code=current,
        ).first()
        self.assertIsNotNone(intake)
        self.assertEqual(intake.class_label, "XI Med-B1")
        self.assertEqual(intake.institute_id, self.institute.id)
        self.assertTrue(
            StudentIntake.objects.filter(
                student=self.student,
                academic_session__code="2025-26",
            ).exists()
        )

    def test_reupload_restores_soft_deleted_roster_row(self):
        self.roster.delete()
        self.assertFalse(
            StudentManagement.objects.filter(
                student=self.student,
                institute=self.institute,
            ).exists()
        )
        updated = record_existing_upload_row(self._reupload_row(), self.institute)
        self.assertIsNotNone(updated)
        restored = StudentManagement.objects.filter(
            student=self.student,
            institute=self.institute,
        ).first()
        self.assertIsNotNone(restored)
        self.assertEqual(restored.object_status, choices.ObjectStatus.ACTIVE)
        self.assertEqual(restored.class_and_section.class_and_section, "XI Med-B1")
        self.assertTrue(
            StudentIntake.objects.filter(
                student=self.student,
                academic_session__code=current_session_code(),
            ).exists()
        )

    def test_reupload_reattaches_student_missing_from_school(self):
        self.roster.delete(hard_delete=True)
        updated = record_existing_upload_row(self._reupload_row(), self.institute)
        self.assertIsNotNone(updated)
        roster = StudentManagement.objects.filter(
            student=self.student,
            institute=self.institute,
        ).first()
        self.assertIsNotNone(roster)
        self.assertEqual(roster.class_and_section.class_and_section, "XI Med-B1")
        self.assertTrue(
            StudentIntake.objects.filter(
                student=self.student,
                academic_session__code=current_session_code(),
            ).exists()
        )

    def test_existing_current_session_is_refreshed(self):
        record_student_intake(
            self.student,
            student_management=self.roster,
            class_label="IX-B",
            confirmed=True,
        )
        record_existing_upload_row(self._reupload_row(), self.institute)
        intake = StudentIntake.objects.get(
            student=self.student,
            academic_session__code=current_session_code(),
        )
        self.assertEqual(intake.class_label, "XI Med-B1")

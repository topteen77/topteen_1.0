"""
Fill intake-session rows from each student's registration or upload date.

Session window is 1 Apr to 31 Mar, for example:
  2023-06-10 -> 2023-24
  2026-12-22 -> 2026-27

This does not change StudentManagement, UserProfile, TestCompletion, Results,
or post-matric TestSession rows. Production views keep reading those tables.
"""

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from app.models import Results, TestCompletion
from app_post_matric.models import TestSession
from core import choices
from institute.models import AcademicSession, PsychometricAttempt, StudentIntake, StudentManagement
from institute.session_utils import (
    current_session_code,
    normalize_session_code,
    session_code_for_date,
    session_codes_from_to,
    session_dates_for_code,
)
from users.models import User, UserProfile


CLASS10_PAPERS = (
    "test1",
    "test2",
    "test3",
    "numerical",
    "verbal",
    "logical",
    "emotional",
    "machanical",
    "language",
    "spatial",
)


class Command(BaseCommand):
    help = "Fill missing or wrong student intakes from registration/upload date."

    def add_arguments(self, parser):
        parser.add_argument("--current-code", default="")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        current_code = normalize_session_code(options["current_code"] or current_session_code())
        dry_run = bool(options["dry_run"])
        rows = self._student_rows()
        session_codes = self._needed_session_codes(rows, current_code)

        self.stdout.write(
            f"Current session {current_code}; students={len(rows)}; "
            f"sessions={', '.join(session_codes)}; dry_run={dry_run}"
        )
        for row in rows:
            self.stdout.write(
                f"{row['email']} registered={row['source_date']} "
                f"-> {row['session_code']} class={row['class_label'] or '-'} "
                f"existing={row['existing_session'] or 'none'}"
            )

        if dry_run:
            return

        with transaction.atomic():
            sessions = self._ensure_sessions(session_codes, current_code)
            self._remove_non_student_intakes()
            intake_created, intake_moved = self._fill_intakes(rows, sessions, current_code)
            attempt_created = self._backfill_attempts()

        missing = self._students_missing_intake()
        self.stdout.write(self.style.SUCCESS(
            "Fill complete. "
            f"intakes_created={intake_created} intakes_moved={intake_moved} "
            f"attempts_created={attempt_created} still_missing={missing}"
        ))
        self.stdout.write(
            "Live class, login, and result tables were not updated. "
            "INTAKE_SESSION_ENABLED should stay False until manual testing."
        )

    def _is_real_student(self, user):
        return bool(
            user
            and user.user_type == choices.UserType.STUDENT
            and not user.is_staff
            and not user.is_superuser
        )

    def _source_date(self, user, student_management=None):
        dates = []
        if user is not None and getattr(user, "created", None):
            dates.append(user.created)
        if student_management is not None and getattr(student_management, "created", None):
            dates.append(student_management.created)
        return min(dates) if dates else timezone.now()

    def _student_rows(self):
        rows = []
        school_rows = list(
            StudentManagement.objects.select_related(
                "student", "institute", "class_and_section"
            )
        )
        school_user_ids = []
        profiles = {}
        user_ids = [row.student_id for row in school_rows if row.student_id]
        if user_ids:
            profiles = {
                profile.user_id: profile
                for profile in UserProfile.objects.filter(user_id__in=user_ids).only(
                    "user_id", "grade", "schoolname"
                )
            }

        for row in school_rows:
            user = row.student
            if not self._is_real_student(user):
                continue
            school_user_ids.append(user.id)
            profile = profiles.get(user.id)
            class_label = ""
            if row.class_and_section_id and row.class_and_section:
                class_label = (row.class_and_section.class_and_section or "").strip()
            if not class_label and profile:
                class_label = (profile.grade or "").strip()
            school_name = ""
            if profile:
                school_name = (profile.schoolname or "").strip()
            if not school_name and row.institute_id and row.institute:
                school_name = (row.institute.name or "").strip()
            source_date = self._source_date(user, row)
            existing = (
                StudentIntake.objects.filter(student_id=user.id)
                .select_related("academic_session")
                .order_by("id")
                .first()
            )
            rows.append({
                "user": user,
                "email": user.email,
                "student_management": row,
                "institute": row.institute,
                "class_and_section": row.class_and_section,
                "class_label": class_label[:100],
                "education_audience": row.education_audience or choices.EducationAudience.SCHOOL,
                "school_name": school_name[:250],
                "source_date": source_date,
                "session_code": session_code_for_date(source_date),
                "existing_session": getattr(getattr(existing, "academic_session", None), "code", ""),
            })

        individual_students = User.objects.filter(
            user_type=choices.UserType.STUDENT,
            is_staff=False,
            is_superuser=False,
        ).exclude(id__in=school_user_ids)
        individual_ids = list(individual_students.values_list("id", flat=True))
        individual_profiles = {
            profile.user_id: profile
            for profile in UserProfile.objects.filter(user_id__in=individual_ids).only(
                "user_id", "grade", "schoolname"
            )
        }
        for user in individual_students:
            profile = individual_profiles.get(user.id)
            source_date = self._source_date(user)
            existing = (
                StudentIntake.objects.filter(student_id=user.id)
                .select_related("academic_session")
                .order_by("id")
                .first()
            )
            rows.append({
                "user": user,
                "email": user.email,
                "student_management": None,
                "institute": None,
                "class_and_section": None,
                "class_label": ((profile.grade or "").strip()[:100] if profile else ""),
                "education_audience": choices.EducationAudience.SCHOOL,
                "school_name": ((profile.schoolname or "").strip()[:250] if profile else ""),
                "source_date": source_date,
                "session_code": session_code_for_date(source_date),
                "existing_session": getattr(getattr(existing, "academic_session", None), "code", ""),
            })
        return rows

    def _needed_session_codes(self, rows, current_code):
        codes = [current_code]
        codes.extend(row["session_code"] for row in rows)
        start = min(codes, key=lambda code: int(code[:4]))
        end = max(codes, key=lambda code: int(code[:4]))
        return session_codes_from_to(start, end)

    def _ensure_sessions(self, session_codes, current_code):
        sessions = {}
        for code in session_codes:
            start_date, end_date = session_dates_for_code(code)
            session, _created = AcademicSession.objects.get_or_create(
                code=code,
                defaults={
                    "name": code,
                    "start_date": start_date,
                    "end_date": end_date,
                    "is_current": code == current_code,
                    "is_active": True,
                },
            )
            updates = []
            if session.name != code:
                session.name = code
                updates.append("name")
            if session.start_date != start_date:
                session.start_date = start_date
                updates.append("start_date")
            if session.end_date != end_date:
                session.end_date = end_date
                updates.append("end_date")
            want_current = code == current_code
            if session.is_current != want_current:
                session.is_current = want_current
                updates.append("is_current")
            if not session.is_active:
                session.is_active = True
                updates.append("is_active")
            if updates:
                session.save(update_fields=updates + ["modified"])
            sessions[code] = session
        AcademicSession.objects.exclude(code=current_code).filter(is_current=True).update(is_current=False)
        return sessions

    def _remove_non_student_intakes(self):
        bad_ids = list(
            StudentIntake.objects.exclude(
                student__user_type=choices.UserType.STUDENT,
                student__is_staff=False,
                student__is_superuser=False,
            ).values_list("id", flat=True)
        )
        if not bad_ids:
            return
        PsychometricAttempt.objects.filter(intake_id__in=bad_ids).delete()
        StudentIntake.objects.filter(id__in=bad_ids).delete()

    def _fill_intakes(self, rows, sessions, current_code):
        created = 0
        moved = 0
        for row in rows:
            session = sessions[row["session_code"]]
            status = (
                StudentIntake.STATUS_CURRENT
                if row["session_code"] == current_code
                else StudentIntake.STATUS_OLD
            )
            existing_qs = StudentIntake.objects.filter(student_id=row["user"].id).order_by("id")
            target = existing_qs.filter(academic_session=session).first()
            if target is None:
                old = existing_qs.first()
                if old is not None and existing_qs.count() == 1:
                    old.academic_session = session
                    old.institute = row["institute"]
                    old.student_management = row["student_management"]
                    old.class_and_section = row["class_and_section"]
                    old.class_label = row["class_label"]
                    old.education_audience = row["education_audience"]
                    old.school_name = row["school_name"]
                    old.status = status
                    old.save()
                    PsychometricAttempt.objects.filter(intake=old).update(academic_session=session)
                    moved += 1
                    continue
                StudentIntake.objects.create(
                    student=row["user"],
                    institute=row["institute"],
                    academic_session=session,
                    student_management=row["student_management"],
                    class_and_section=row["class_and_section"],
                    class_label=row["class_label"],
                    education_audience=row["education_audience"],
                    school_name=row["school_name"],
                    status=status,
                )
                created += 1
                continue

            updates = []
            if target.status != status:
                target.status = status
                updates.append("status")
            if target.class_label != row["class_label"]:
                target.class_label = row["class_label"]
                updates.append("class_label")
            if updates:
                target.save(update_fields=updates + ["modified"])
        return created, moved

    def _students_missing_intake(self):
        student_ids = set(
            User.objects.filter(
                user_type=choices.UserType.STUDENT,
                is_staff=False,
                is_superuser=False,
            ).values_list("id", flat=True)
        )
        filled = set(StudentIntake.objects.values_list("student_id", flat=True))
        return len(student_ids - filled)

    def _intake_for_user(self, user_id):
        return (
            StudentIntake.objects.filter(student_id=user_id)
            .select_related("academic_session")
            .order_by("-academic_session__code", "id")
            .first()
        )

    def _create_attempt(self, intake, *, test_key, test_label, started_at, completed_at, source_model, source_id):
        if intake is None:
            return 0
        if PsychometricAttempt.objects.filter(
            intake=intake, test_key=test_key, attempt_number=1
        ).exists():
            return 0
        PsychometricAttempt.objects.create(
            user_id=intake.student_id,
            intake=intake,
            academic_session=intake.academic_session,
            test_key=test_key,
            test_label=test_label,
            attempt_number=1,
            started_at=started_at,
            completed_at=completed_at,
            is_completed=bool(completed_at),
            source_model=source_model,
            source_id=source_id,
        )
        return 1

    def _backfill_attempts(self):
        created = 0
        completions = {row.user_id: row for row in TestCompletion.objects.all()}
        for result in Results.objects.all().iterator():
            intake = self._intake_for_user(result.user_id)
            paper = (result.test_paper or "").strip() or "unknown"
            completion = completions.get(result.user_id)
            completed = False
            if completion is not None and paper in CLASS10_PAPERS:
                completed = bool(getattr(completion, f"{paper}_complete", False))
            elif paper:
                completed = True
            completed_at = result.modified if completed else None
            created += self._create_attempt(
                intake,
                test_key=f"class10:{paper}",
                test_label=paper,
                started_at=result.modified,
                completed_at=completed_at,
                source_model="Results",
                source_id=result.id,
            )

        for session in TestSession.objects.select_related("test").iterator():
            intake = self._intake_for_user(session.user_id)
            test_id = session.test_id or 0
            title = ""
            if session.test_id and session.test:
                title = session.test.title or ""
            created += self._create_attempt(
                intake,
                test_key=f"post_matric:{test_id}",
                test_label=title or f"Post-matric test {test_id}",
                started_at=session.start_time,
                completed_at=session.end_time if session.is_completed else None,
                source_model="TestSession",
                source_id=session.id,
            )
        return created

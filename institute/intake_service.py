"""Create and read student intakes. Session is chosen from the upload or confirm date."""

from __future__ import annotations

from django.utils import timezone

from core import choices
from institute.models import AcademicSession, ClassAndSection, StudentIntake, StudentManagement
from institute.session_utils import (
    current_session_code,
    intake_session_enabled,
    session_code_for_date,
    session_dates_for_code,
)
from users.models import User, UserProfile


def ensure_session_for_date(when=None) -> AcademicSession:
    code = session_code_for_date(when or timezone.now())
    start_date, end_date = session_dates_for_code(code)
    current_code = current_session_code()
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
    if code == current_code and not session.is_current:
        session.is_current = True
        session.save(update_fields=["is_current", "modified"])
    return session


def current_intake_for_user(user):
    if not user or not getattr(user, "pk", None):
        return None
    cached = getattr(user, "_current_intake_cache", None)
    if cached is not None or getattr(user, "_current_intake_checked", False):
        return cached
    session = AcademicSession.objects.filter(is_current=True, is_active=True).first()
    intake = None
    if session is not None:
        intake = (
            StudentIntake.objects.filter(student=user, academic_session=session)
            .select_related("academic_session", "class_and_section", "institute")
            .first()
        )
    try:
        user._current_intake_cache = intake
        user._current_intake_checked = True
    except Exception:
        pass
    return intake


def latest_intake_for_user(user):
    if not user or not getattr(user, "pk", None):
        return None
    return (
        StudentIntake.objects.filter(student=user)
        .select_related("academic_session", "class_and_section")
        .order_by("-academic_session__code", "-id")
        .first()
    )


def intake_status_label(status, session_code="", is_current_session=None) -> str:
    raw = (status or "").strip().lower()
    if is_current_session is None:
        is_current_session = raw == "current" or (
            bool(session_code) and session_code == current_session_code()
        )
    if not raw and not session_code:
        return ""
    label = "Current session" if is_current_session else "Previous session"
    if raw == "not_confirmed":
        return label + " · Not confirmed"
    return label


def intake_for_display(user, session_code=None):
    if not user or not getattr(user, "pk", None):
        return None
    code = (session_code or "").strip()
    if code and code != "all":
        return (
            StudentIntake.objects.filter(student=user, academic_session__code=code)
            .select_related("academic_session", "class_and_section", "institute")
            .first()
        )
    return current_intake_for_user(user) or latest_intake_for_user(user)


def intake_display_for_user(user, session_code=None) -> dict:
    intake = intake_for_display(user, session_code)
    if intake is None:
        return {
            "session": "",
            "status": "",
            "status_label": "",
            "class_label": "",
            "label": "",
        }
    session_code_value = getattr(intake.academic_session, "code", "") or ""
    status = intake.status or ""
    class_label = (intake.class_label or "").strip()
    is_current_session = bool(
        getattr(intake.academic_session, "is_current", False)
        or session_code_value == current_session_code()
    )
    status_label = intake_status_label(
        status, session_code_value, is_current_session=is_current_session
    )
    bits = [part for part in (class_label, session_code_value, status_label) if part]
    return {
        "session": session_code_value,
        "status": status,
        "status_label": status_label,
        "class_label": class_label,
        "label": " · ".join(bits),
    }


def attach_intake_display(student_managements, session_code=None):
    """Put enrolled session + current/previous label on each roster row."""
    if not intake_session_enabled():
        return
    rows = list(student_managements or [])
    user_ids = [sm.student_id for sm in rows if getattr(sm, "student_id", None)]
    if not user_ids:
        return
    intakes = (
        StudentIntake.objects.filter(student_id__in=user_ids)
        .select_related("academic_session")
        .order_by("-academic_session__code", "-id")
    )
    by_user = {}
    for intake in intakes:
        by_user.setdefault(intake.student_id, []).append(intake)
    selected = (session_code or "").strip()
    current_code = current_session_code()
    for sm in rows:
        chosen = None
        options = by_user.get(getattr(sm, "student_id", None), [])
        if selected and selected != "all":
            chosen = next(
                (
                    item
                    for item in options
                    if getattr(item.academic_session, "code", "") == selected
                ),
                None,
            )
        if chosen is None:
            chosen = next(
                (
                    item
                    for item in options
                    if getattr(item.academic_session, "is_current", False)
                    or getattr(item.academic_session, "code", "") == current_code
                ),
                None,
            ) or (options[0] if options else None)
        if chosen is None:
            sm.intake_session_label = "Not set"
            sm.intake_session_status = ""
            continue
        code = getattr(chosen.academic_session, "code", "") or ""
        is_current_session = bool(
            getattr(chosen.academic_session, "is_current", False) or code == current_code
        )
        sm.intake_session_label = code or "Not set"
        sm.intake_session_status = intake_status_label(
            chosen.status, code, is_current_session=is_current_session
        )


def student_needs_intake_confirmation(user) -> bool:
    if not intake_session_enabled():
        return False
    if not user or getattr(user, "user_type", None) != choices.UserType.STUDENT:
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return False
    intake = current_intake_for_user(user)
    return intake is None or not intake.confirmed_at


def _class_label_from_management(student_management, profile=None) -> str:
    if student_management is not None and student_management.class_and_section_id:
        section = student_management.class_and_section
        label = (getattr(section, "class_and_section", None) or "").strip()
        if label:
            return label[:100]
    if profile is not None:
        return ((profile.grade or "").strip())[:100]
    return ""


def record_student_intake(
    user,
    *,
    student_management=None,
    class_label="",
    school_name="",
    education_audience="",
    confirmed=False,
    when=None,
):
    """Create or update the intake for the session of ``when`` (upload/login date)."""
    if not user or not getattr(user, "pk", None):
        return None
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return None

    session = ensure_session_for_date(when)
    if student_management is None:
        student_management = (
            StudentManagement.objects.filter(student=user)
            .select_related("class_and_section", "institute")
            .first()
        )
    profile = None
    try:
        profile = user.user_profile
    except Exception:
        profile = UserProfile.objects.filter(user=user).first()

    if not class_label:
        class_label = _class_label_from_management(student_management, profile)
    if not school_name:
        if profile and (profile.schoolname or "").strip():
            school_name = profile.schoolname.strip()
        elif student_management is not None and student_management.institute_id:
            school_name = (getattr(student_management.institute, "name", None) or "").strip()
    if not education_audience:
        education_audience = (
            getattr(student_management, "education_audience", None)
            or choices.EducationAudience.SCHOOL
        )

    current_code = current_session_code()
    status = (
        StudentIntake.STATUS_CURRENT
        if session.code == current_code
        else StudentIntake.STATUS_OLD
    )
    defaults = {
        "institute": getattr(student_management, "institute", None),
        "student_management": student_management,
        "class_and_section": getattr(student_management, "class_and_section", None),
        "class_label": (class_label or "")[:100],
        "education_audience": education_audience,
        "school_name": (school_name or "")[:250],
        "status": status,
    }
    if confirmed:
        defaults["confirmed_at"] = timezone.now()

    intake, created = StudentIntake.objects.get_or_create(
        student=user,
        academic_session=session,
        defaults=defaults,
    )
    if not created:
        for field, value in defaults.items():
            setattr(intake, field, value)
        intake.save()
    try:
        user._current_intake_checked = False
        user._current_intake_cache = None
        user._student_management_cache = None
    except Exception:
        pass
    return intake


def record_uploaded_student(student_management):
    """Pick the intake session from today's upload date. CSV has no session column."""
    if not intake_session_enabled():
        return None
    if student_management is None or not student_management.student_id:
        return None
    try:
        return record_student_intake(
            student_management.student,
            student_management=student_management,
            confirmed=True,
        )
    except Exception:
        return None


def _upload_person_name(value):
    return " ".join((value or "").strip().lower().split())


def find_existing_upload_user(row):
    """
    Match a CSV row to an existing student the same way upload preflight does.

    The sheet email may be new while the old account still has the same name
    and mobile. Name matching ignores extra spaces and letter case.
    """
    email = (row.get("email") or "").strip()
    name = (row.get("name") or "").strip()
    mobile = (row.get("mobile") or "").strip()
    person = _upload_person_name(name)
    if email:
        owner = User.objects.filter(email__iexact=email).first()
        if owner and (not person or _upload_person_name(owner.name) == person):
            return owner
    if person and mobile:
        for user in User.objects.filter(mobile=mobile).only("id", "name", "email", "mobile"):
            if _upload_person_name(user.name) == person:
                return user
    return None


def _class_for_upload_row(row):
    class_section = (row.get("class_section") or row.get("class_and_section") or "").strip()
    if not class_section:
        return "", None
    stream = (row.get("stream") or "").strip() or None
    existing = ClassAndSection.objects.filter(class_and_section=class_section).order_by("id")
    if stream:
        class_obj = existing.filter(stream=stream).first() or existing.first()
    else:
        class_obj = existing.first()
    if class_obj is None:
        class_obj = ClassAndSection.objects.create(
            class_and_section=class_section,
            stream=stream,
        )
    return class_section, class_obj


def record_existing_upload_row(row, institute):
    """
    Re-upload of an existing student restores the school roster row and
    writes the current upload-date session.
    """
    if institute is None:
        return None
    user = find_existing_upload_user(row)
    if user is None:
        return None

    class_section, class_obj = _class_for_upload_row(row)
    student_management = (
        StudentManagement.objects.complete()
        .filter(student=user, institute=institute)
        .select_related("class_and_section", "institute", "student")
        .order_by("-id")
        .first()
    )
    if student_management is None:
        student_management = StudentManagement(
            institute=institute,
            student=user,
            class_and_section=class_obj,
        )
        student_management.save()
    else:
        changed = []
        if student_management.object_status != choices.ObjectStatus.ACTIVE:
            student_management.object_status = choices.ObjectStatus.ACTIVE
            changed.append("object_status")
        if class_obj is not None and student_management.class_and_section_id != class_obj.id:
            student_management.class_and_section = class_obj
            changed.append("class_and_section")
        if changed:
            changed.append("modified")
            student_management.save(update_fields=changed)

    if not intake_session_enabled():
        return student_management
    try:
        record_student_intake(
            student_management.student,
            student_management=student_management,
            class_label=class_section,
            confirmed=True,
        )
    except Exception:
        return student_management
    return student_management


def confirm_student_intake(user, *, session_code, class_label, school_name):
    from institute.session_utils import normalize_session_code

    code = normalize_session_code(session_code)
    start_date, end_date = session_dates_for_code(code)
    session, _created = AcademicSession.objects.get_or_create(
        code=code,
        defaults={
            "name": code,
            "start_date": start_date,
            "end_date": end_date,
            "is_current": code == current_session_code(),
            "is_active": True,
        },
    )
    class_label = (class_label or "").strip()
    school_name = (school_name or "").strip()

    student_management = (
        StudentManagement.objects.filter(student=user)
        .select_related("class_and_section", "institute")
        .first()
    )
    class_section = None
    if class_label and student_management is not None:
        class_section, _created = ClassAndSection.objects.get_or_create(
            class_and_section=class_label,
            defaults={"stream": getattr(student_management.class_and_section, "stream", None)},
        )
        student_management.class_and_section = class_section
        student_management.save(update_fields=["class_and_section", "modified"])

    profile, _created = UserProfile.objects.get_or_create(user=user)
    if class_label:
        profile.grade = class_label
    if school_name:
        profile.schoolname = school_name[:250]
    profile.save()

    intake = record_student_intake(
        user,
        student_management=student_management,
        class_label=class_label,
        school_name=school_name,
        confirmed=True,
        when=session.start_date,
    )
    if intake is not None and intake.academic_session_id != session.id:
        intake.academic_session = session
        intake.confirmed_at = timezone.now()
        intake.status = (
            StudentIntake.STATUS_CURRENT
            if session.code == current_session_code()
            else StudentIntake.STATUS_OLD
        )
        intake.save()
    return intake

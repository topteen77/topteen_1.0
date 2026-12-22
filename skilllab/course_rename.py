"""Rename a Skill Lab course and keep the previous public URL working."""

from django.db import transaction
from django.utils.text import slugify

from skilllab.models import SkillLabCourse, SkillLabCourseSlugRedirect


def clean_course_name(name):
    return " ".join((name or "").replace("\xa0", " ").split())


def resolve_skilllab_course_slug(slug):
    """Return (course, redirect_needed).

    A current slug wins. A stored previous slug points at the course that owns it now.
    """
    course = SkillLabCourse.objects.filter(slug=slug).first()
    if course is not None:
        return course, False
    alias = (
        SkillLabCourseSlugRedirect.objects.select_related("course")
        .filter(old_slug=slug)
        .first()
    )
    if alias is None or not alias.course_id:
        return None, False
    current = SkillLabCourse.objects.filter(pk=alias.course_id).first()
    if current is None or not current.slug or current.slug == slug:
        return None, False
    return current, True


def course_public_path(slug):
    from django.urls import reverse

    return reverse("skilllabcourse:skilllabcoursedetail", args=[slug])


def preview_skilllab_rename(course, new_name):
    new_name = clean_course_name(new_name)
    new_slug = slugify(new_name)
    old_slug = course.slug or ""
    return {
        "id": course.pk,
        "old_name": course.name,
        "new_name": new_name,
        "old_slug": old_slug,
        "new_slug": new_slug,
        "old_path": course_public_path(old_slug) if old_slug else "",
        "new_path": course_public_path(new_slug) if new_slug else "",
        "slug_changes": bool(new_slug) and old_slug != new_slug,
    }


def apply_skilllab_rename(course, new_name):
    """Update the course name and slug. Store the previous slug for a 301 redirect."""
    preview = preview_skilllab_rename(course, new_name)
    new_name = preview["new_name"]
    new_slug = preview["new_slug"]
    if not new_name:
        raise ValueError("New course name is empty.")
    if not new_slug:
        raise ValueError("New course name does not produce a URL slug.")
    taken = SkillLabCourse.objects.filter(slug=new_slug).exclude(pk=course.pk).exists()
    if taken:
        raise ValueError("Another course already uses the slug '{}'.".format(new_slug))

    with transaction.atomic():
        if preview["slug_changes"]:
            SkillLabCourseSlugRedirect.objects.filter(old_slug=new_slug).delete()
            SkillLabCourseSlugRedirect.objects.update_or_create(
                old_slug=preview["old_slug"],
                defaults={"course": course},
            )
        course.name = new_name
        if any(field.name == "name_en" for field in course._meta.concrete_fields):
            course.name_en = new_name
        course.slug = new_slug
        course.save()
    course.refresh_from_db()
    return preview

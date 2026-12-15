"""Access rules and the live master index for the counselor toolkit."""

from django.db.models import Prefetch

from counselor.models import (
    CounselorCertification,
    CounselorToolkitCategory,
    CounselorToolkitGroup,
    CounselorToolkitResource,
    CounselorToolkitSettings,
)
from counselor.toolkit_outline import DEFAULT_OUTLINE


def seed_toolkit_outline():
    """Create the sample index headings once. Later edits in admin are left alone."""
    if CounselorToolkitCategory.objects.exists():
        return False
    for item in DEFAULT_OUTLINE:
        category = CounselorToolkitCategory.objects.create(
            title=item["title"],
            objective=item["objective"],
            note=item["note"],
            sort_order=item["sort_order"],
            is_published=True,
        )
        for index, title in enumerate(item["groups"], start=1):
            CounselorToolkitGroup.objects.create(
                category=category,
                title=title,
                sort_order=index,
            )
    return True


def counselor_has_paid_course(user):
    """True when this login has bought a counselor course (or holds its certificate)."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    from core import choices
    from invoices.models import Invoice
    from payments.models import Payment

    if Payment.objects.filter(
        user=user,
        obj_type=choices.PaymentObjectType.COUNSELOR,
        is_success=choices.YesNoChoices.YES,
    ).exists():
        return True
    if Invoice.objects.filter(
        payment__user=user,
        payment__obj_type=choices.PaymentObjectType.COUNSELOR,
    ).exists():
        return True
    return CounselorCertification.objects.filter(user=user).exists()


def counselor_bought_toolkit(user):
    if not user or not getattr(user, "is_authenticated", False):
        return False
    from core import choices
    from payments.models import Payment

    return Payment.objects.filter(
        user=user,
        obj_type=choices.PaymentObjectType.COUNSELOR_TOOLKIT,
        is_success=choices.YesNoChoices.YES,
    ).exists()


def toolkit_access_for_user(user):
    """
    Return (has_access, reason).

    reason is ``course`` when a paid counselor course already includes the toolkit,
    ``purchase`` when the toolkit itself was bought, ``staff`` for admin preview,
    or ``none``.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return False, "none"
    if getattr(user, "is_staff", False):
        return True, "staff"
    if counselor_has_paid_course(user):
        return True, "course"
    if counselor_bought_toolkit(user):
        return True, "purchase"
    return False, "none"


def user_can_read_toolkit_file(user, resource):
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if not resource or not resource.document:
        return False
    if getattr(user, "is_staff", False):
        return True
    from core import choices

    if getattr(user, "user_type", None) != choices.UserType.COUNSELOR:
        return False
    if not resource.is_published:
        return False
    category = getattr(resource, "category", None)
    if category is not None and not category.is_published:
        return False
    has_access, _reason = toolkit_access_for_user(user)
    return has_access


def build_toolkit_index():
    """
    Group published PDFs the way the master resource index is read:
    category, optional section, then ID / resource / purpose / audience / format.
    Counts follow whatever is published, so the index changes when admin edits content.
    """
    seed_toolkit_outline()
    categories = (
        CounselorToolkitCategory.objects.filter(is_published=True)
        .prefetch_related(
            Prefetch(
                "groups",
                queryset=CounselorToolkitGroup.objects.order_by("sort_order", "id"),
            ),
            Prefetch(
                "resources",
                queryset=(
                    CounselorToolkitResource.objects.filter(is_published=True)
                    .select_related("group")
                    .order_by("sort_order", "resource_code", "id")
                ),
            ),
        )
        .order_by("sort_order", "id")
    )
    sections = []
    resource_count = 0
    for category in categories:
        resources = list(category.resources.all())
        grouped = {}
        ungrouped = []
        for resource in resources:
            if resource.group_id:
                grouped.setdefault(resource.group_id, []).append(resource)
            else:
                ungrouped.append(resource)
        groups = []
        seen = set()
        for group in category.groups.all():
            items = grouped.get(group.id, [])
            seen.add(group.id)
            if not items:
                continue
            groups.append(
                {
                    "id": group.id,
                    "title": group.title,
                    "resources": items,
                    "count": len(items),
                }
            )
        for group_id, items in grouped.items():
            if group_id in seen or not items:
                continue
            groups.append(
                {
                    "id": group_id,
                    "title": items[0].group.title if items[0].group_id else "Resources",
                    "resources": items,
                    "count": len(items),
                }
            )
        resource_count += len(resources)
        sections.append(
            {
                "id": category.id,
                "title": category.title,
                "objective": (category.objective or "").strip(),
                "note": (category.note or "").strip(),
                "groups": groups,
                "resources": ungrouped,
                "count": len(resources),
            }
        )
    return {
        "sections": sections,
        "resource_count": resource_count,
        "category_count": len(sections),
    }

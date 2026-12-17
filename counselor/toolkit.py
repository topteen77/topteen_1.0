"""Access rules and the live master index for the counselor toolkit."""

from django.db.models import Prefetch

from counselor.models import (
    CounselorCertification,
    CounselorToolkitCategory,
    CounselorToolkitGroup,
    CounselorToolkitResource,
    CounselorToolkitSettings,
    ToolkitContentKind,
    toolkit_base_code,
)
from counselor.toolkit_outline import DEFAULT_OUTLINE


def _bundle_resources_by_chapter(resources):
    """
    Pair reading (chapter) PDFs with their questionnaire / worksheet exercises
    under the same base id (e.g. SC-03 + SC-03-Q-…).
    """
    buckets = {}
    order = []
    for resource in resources:
        base = (getattr(resource, "base_code", None) or toolkit_base_code(resource.resource_code) or "").strip()
        if not base:
            base = f"id-{resource.id}"
        if base not in buckets:
            buckets[base] = {
                "base_code": base,
                "chapter": None,
                "exercises": [],
                "others": [],
                "sort_order": int(getattr(resource, "sort_order", 0) or 0),
            }
            order.append(base)
        bucket = buckets[base]
        kind = resource.content_kind or ToolkitContentKind.READING
        code = (resource.resource_code or "").strip().upper()
        if kind == ToolkitContentKind.QUESTIONNAIRE:
            bucket["exercises"].append(resource)
        elif kind == ToolkitContentKind.READING:
            # Prefer the plain base-code row as the chapter guide.
            if bucket["chapter"] is None or code == base:
                if bucket["chapter"] is not None and code == base:
                    bucket["others"].append(bucket["chapter"])
                bucket["chapter"] = resource
                bucket["sort_order"] = int(getattr(resource, "sort_order", 0) or 0)
            else:
                bucket["others"].append(resource)
        else:
            bucket["others"].append(resource)

    bundles = []
    for base in order:
        bucket = buckets[base]
        chapter = bucket["chapter"]
        exercises = bucket["exercises"]
        others = bucket["others"]
        title = ""
        if chapter is not None:
            title = (chapter.title or "").strip()
        elif exercises:
            title = (exercises[0].title or "").strip()
        elif others:
            title = (others[0].title or "").strip()
        search_bits = [base, title]
        for res in ([chapter] if chapter else []) + exercises + others:
            search_bits.extend(
                [
                    res.resource_code or "",
                    res.title or "",
                    res.purpose or "",
                    res.audience or "",
                    res.format_label or "",
                    getattr(res, "content_kind_label", "") or "",
                ]
            )
        bundles.append(
            {
                "base_code": base,
                "title": title or base,
                "chapter": chapter,
                "exercises": exercises,
                "others": others,
                "count": (1 if chapter else 0) + len(exercises) + len(others),
                "sort_order": bucket["sort_order"],
                "search_text": " ".join(str(bit) for bit in search_bits if bit),
            }
        )
    bundles.sort(key=lambda item: (item["sort_order"], item["base_code"]))
    return bundles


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
                    .order_by(
                        "sort_order",
                        "content_kind",
                        "resource_code",
                        "id",
                    )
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
                    "is_content_kind_group": False,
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
                    "is_content_kind_group": False,
                }
            )
        # Ungrouped PDFs: show chapter (reading) + exercise (questionnaire) in one block.
        bundles = []
        flat_ungrouped = []
        if ungrouped and not groups:
            bundles = _bundle_resources_by_chapter(ungrouped)
        elif ungrouped:
            flat_ungrouped = ungrouped
        # Also bundle resources inside each admin section when reading+exercise share an id.
        for group in groups:
            group["bundles"] = _bundle_resources_by_chapter(group.get("resources") or [])
        # Learning sidebar: category = chapter; reading = lesson; questionnaire = exercise.
        learning_units = list(bundles)
        if not learning_units:
            for group in groups:
                learning_units.extend(group.get("bundles") or [])
        if not learning_units and flat_ungrouped:
            learning_units = _bundle_resources_by_chapter(flat_ungrouped)

        resource_count += len(resources)
        sections.append(
            {
                "id": category.id,
                "title": category.title,
                "objective": (category.objective or "").strip(),
                "note": (category.note or "").strip(),
                "groups": groups,
                "resources": flat_ungrouped,
                "bundles": bundles,
                "learning_units": learning_units,
                "count": len(resources),
            }
        )
    return {
        "sections": sections,
        "resource_count": resource_count,
        "category_count": len(sections),
    }

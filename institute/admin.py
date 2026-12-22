import random
import string

from django import forms
from django.contrib import admin, messages
from django.contrib.admin import RelatedOnlyFieldListFilter
from django.db.models import Count, Q
from institute.models import (
    Institute,
    StudentManagement,
    InstituteAccountDeletion,
    InstituteLog,
    ClassAndSection,
    InstituteGroup,
    InstituteMarketingGroup,
    InstituteDiscountCoupon,
    InstituteTieUpOrder,
    InstituteTieUpLineItem,
    AcademicSession,
    StudentIntake,
    PsychometricAttempt,
)
from users.models import User
from core import choices
from django.utils.html import format_html
from django.utils.http import urlencode
import re
from django.urls import reverse
# Register your models here.

def _filtered_changelist(url_name, params):
    return "%s?%s" % (reverse(url_name), urlencode(params))


def _user_listing_link(user, label=None):
    """Link a user to the users changelist filtered to that user."""
    if not user:
        return ""
    text = label or getattr(user, "email", "") or getattr(user, "name", "") or f"User #{user.pk}"
    url = _filtered_changelist("admin:users_user_changelist", {"id__exact": user.pk})
    return format_html('<a href="{}">{}</a>', url, text)


def _institute_listing_link(label, **params):
    """Open the institutes changelist filtered by the given lookups."""
    url = _filtered_changelist("admin:institute_institute_changelist", params)
    return format_html('<a href="{}">{}</a>', url, label)

class UserStatusFilter(admin.SimpleListFilter):
    """Filter marketing groups by user status (active/inactive)"""
    title = 'user status'
    parameter_name = 'user_status'

    def lookups(self, request, model_admin):
        return (
            ('active', 'Active Users'),
            ('inactive', 'Inactive Users'),
        )

    def queryset(self, request, queryset):
        if self.value() == 'active':
            return queryset.filter(marketing_group_admin__user_status=choices.UserStatus.UNBLOCK)
        elif self.value() == 'inactive':
            return queryset.filter(marketing_group_admin__user_status=choices.UserStatus.BLOCK)
        return queryset

class InstituteMarketingGroupAdmin(admin.ModelAdmin):
    list_display=[
        "id",
        "marketing_group_institutes_link",
        "marketing_group_admin_link",
        "whatsapp_notifications_enabled",
        "email_notifications_enabled",
        "institutes_list_link",
        "get_object_status",
        "get_user_status",
        "get_user_email",
        "created",
        "modified",
    ]
    list_editable=["whatsapp_notifications_enabled", "email_notifications_enabled"]
    readonly_fields=["created","modified"]
    list_filter=[
        UserStatusFilter,
        "whatsapp_notifications_enabled",
        "email_notifications_enabled",
        "object_status",
        "created",
        "modified",
    ]
    search_fields=["m_group_name","marketing_group_admin__email","marketing_group_admin__name"]
    fieldsets = (
        (None, {"fields": ("m_group_name", "marketing_group_admin")}),
        (
            "Demo institute alerts",
            {
                "fields": ("whatsapp_notifications_enabled", "email_notifications_enabled"),
                "description": (
                    "Controls outbound alerts to this marketing admin for demo institutes. "
                    "In-app bell notifications always send. WhatsApp also requires Communication → "
                    "WhatsApp settings to be enabled/ready, and the admin user must have a mobile number."
                ),
            },
        ),
        ("Meta", {"fields": ("created", "modified")}),
    )
    
    def get_queryset(self, request):
        # Show all marketing groups including those with inactive users
        # Use complete() to show all marketing groups (not just active ones)
        qs = InstituteMarketingGroup.objects.complete()
        # Also ensure we get users from complete queryset (including soft-deleted)
        return qs.select_related("marketing_group_admin").annotate(
            _institute_count=Count(
                "institute",
                filter=Q(institute__object_status=choices.ObjectStatus.ACTIVE),
                distinct=True,
            )
        )
    
    def get_object_status(self, obj):
        """Display the object_status of the marketing group itself"""
        # ObjectStatus: DELETED=0, ACTIVE=1, INACTIVE=2
        if obj.object_status == choices.ObjectStatus.ACTIVE:
            return "Active"
        elif obj.object_status == choices.ObjectStatus.INACTIVE:
            return "Inactive"
        elif obj.object_status == choices.ObjectStatus.DELETED:
            return "Deleted"
        else:
            return f"Unknown ({obj.object_status})"
    get_object_status.short_description = "Group Status"
    get_object_status.admin_order_field = "object_status"
    
    def get_user_status(self, obj):
        """Display the status of the marketing group admin user"""
        if obj.marketing_group_admin:
            # Get fresh user from complete queryset to avoid caching issues
            try:
                user = User.objects.complete().get(id=obj.marketing_group_admin.id)
                user_status = user.user_status
                # UserStatus.BLOCK = 1 (inactive), UserStatus.UNBLOCK = 2 (active)
                if user_status == choices.UserStatus.UNBLOCK:  # 2 = Active
                    return "Active"
                elif user_status == choices.UserStatus.BLOCK:  # 1 = Inactive
                    return "Inactive"
                else:
                    # Handle any unexpected values
                    return f"Unknown ({user_status})"
            except User.DoesNotExist:
                return "User Not Found"
        return "No User"
    get_user_status.short_description = "User Status"
    get_user_status.admin_order_field = "marketing_group_admin__user_status"
    
    
    def get_user_email(self, obj):
        """Email of the marketing group admin, linked to that user on the users list."""
        if obj.marketing_group_admin:
            return _user_listing_link(obj.marketing_group_admin)
        return "N/A"
    get_user_email.short_description = "User Email"
    get_user_email.admin_order_field = "marketing_group_admin__email"

    @admin.display(description="Marketing group", ordering="m_group_name")
    def marketing_group_institutes_link(self, obj):
        label = obj.m_group_name or f"Group #{obj.pk}"
        url = _filtered_changelist(
            "admin:institute_institute_changelist",
            {"marketing_group__id__exact": obj.pk},
        )
        return format_html('<a href="{}">{}</a>', url, label)

    @admin.display(description="Marketing group admin", ordering="marketing_group_admin__email")
    def marketing_group_admin_link(self, obj):
        user = obj.marketing_group_admin
        if not user:
            return "—"
        return _user_listing_link(user, user.email or user.name or f"User #{user.pk}")

    @admin.display(description="Institutes", ordering="_institute_count")
    def institutes_list_link(self, obj):
        """Link to institute changelist filtered to this marketing group (related_name=institute)."""
        n = getattr(obj, "_institute_count", None)
        if n is None:
            try:
                n = obj.institute.filter(object_status=choices.ObjectStatus.ACTIVE).count()
            except Exception:
                n = 0
        url = _filtered_changelist(
            "admin:institute_institute_changelist",
            {"marketing_group__id__exact": obj.pk},
        )
        return format_html('<a href="{}">{}</a>', url, n)

admin.site.register(InstituteMarketingGroup,InstituteMarketingGroupAdmin)

class InstituteAdmin(admin.ModelAdmin):
    def save_model(self, request, obj, form, change):
        if not change:
            from institute.models import institute_status_for_creator

            obj.institute_status = institute_status_for_creator(request.user)
        super().save_model(request, obj, form, change)

    list_display = [
        "name",
        "institute_group_column",
        "marketing_group_column",
        "student_count",
        "created_by_name",
        "created_by_email",
        "is_demo_institute",
        "is_system_demo",
        "demo_seed_count",
        "logo_preview",
        "modified",
    ]
    list_editable = ["is_demo_institute"]
    list_filter = [
        "is_demo_institute",
        "is_system_demo",
        "institute_status",
        ("marketing_group", RelatedOnlyFieldListFilter),
        ("institute_group", RelatedOnlyFieldListFilter),
    ]
    readonly_fields = ["created", "modified", "slug", "logo_preview", "is_system_demo", "demo_seed_count"]
    search_fields = [
        "name",
        "created_by__name",
        "created_by__email",
        "marketing_group__m_group_name",
        "marketing_group__marketing_group_admin__email",
        "marketing_group__marketing_group_admin__name",
    ]
    list_select_related = (
        "created_by",
        "institute_group",
        "institute_group__institute_group_admin",
        "marketing_group",
        "marketing_group__marketing_group_admin",
    )
    ordering = ["-modified", "-created"]

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.annotate(
            _student_count=Count(
                "student_management",
                filter=Q(
                    student_management__object_status=choices.ObjectStatus.ACTIVE,
                    student_management__student__isnull=False,
                ),
                distinct=True,
            )
        )

    fieldsets = (
        (None, {
            "fields": (
                "name",
                "created_by",
                "logo",
                "logo_preview",
                "address",
                "contact_info",
                "administrator_contact",
            )
        }),
        ("Groups & status", {
            "fields": (
                "institute_group",
                "marketing_group",
                "institute_type",
                "institute_status",
                "psychometric_access_mode",
                "credit_counts",
                "assignment_credits",
            )
        }),
        ("Seat capacity — Class 11", {
            "fields": ("pcm", "cbm", "comm", "hme", "hmb"),
            "description": "Seats per stream for class 11.",
        }),
        ("Seat capacity — Class 12", {
            "fields": ("pcm_12", "cbm_12", "comm_12", "hme_12", "hmb_12"),
            "description": "Seats per stream for class 12.",
        }),
        ("Demo", {
            "fields": ("is_demo_institute", "is_system_demo", "demo_seed_count"),
        }),
        ("Meta", {
            "fields": ("object_status", "slug", "created", "modified"),
        }),
    )

    def _user_admin_link(self, user, label=None):
        return _user_listing_link(user, label)

    @admin.display(description="Institute group", ordering="institute_group__group_name")
    def institute_group_column(self, obj):
        ig = obj.institute_group
        if not ig:
            return "—"
        label = ig.group_name or f"Group #{ig.pk}"
        return _institute_listing_link(label, institute_group__id__exact=ig.pk)

    @admin.display(description="Students", ordering="_student_count")
    def student_count(self, obj):
        n = getattr(obj, "_student_count", None)
        if n is None:
            n = obj.student_management.filter(student__isnull=False).count()
        base = reverse("admin:institute_studentmanagement_changelist")
        q = urlencode({"institute__id__exact": str(obj.pk)})
        return format_html('<a href="{}?{}">{}</a>', base, q, n)

    @admin.display(description="Marketing group", ordering="marketing_group__m_group_name")
    def marketing_group_column(self, obj):
        mg = obj.marketing_group
        if not mg:
            return "—"
        label = mg.m_group_name or f"Group #{mg.pk}"
        group_link = _institute_listing_link(label, marketing_group__id__exact=mg.pk)
        admin_user = mg.marketing_group_admin
        if admin_user and (admin_user.email or admin_user.name):
            user_link = self._user_admin_link(admin_user)
            return format_html("{} ({})", group_link, user_link)
        return group_link

    @admin.display(description="Institute User Name", ordering="created_by__name")
    def created_by_name(self, obj):
        user = obj.created_by
        if not user:
            return ""
        return self._user_admin_link(user, user.name or user.email or f"User #{user.pk}")

    @admin.display(description="Institute User Email", ordering="created_by__email")
    def created_by_email(self, obj):
        return self._user_admin_link(obj.created_by) if obj.created_by else ""

    @admin.display(description="Logo")
    def logo_preview(self, obj):
        if obj and getattr(obj, "logo", None):
            try:
                if obj.logo.url:
                    return format_html(
                        '<img src="{}" style="height:40px;width:auto;border-radius:4px;object-fit:contain;" />',
                        obj.logo.url,
                    )
            except Exception:
                pass
        return "-"

admin.site.register(Institute,InstituteAdmin)

class ClassAndSectionAdmin(admin.ModelAdmin):
    list_display = ["class_and_section", "stream"]
    readonly_fields = ["created", "modified"]
    search_fields = ["class_and_section", "stream"]
    list_filter = ["stream"]
    ordering = ["class_and_section"]
    
admin.site.register(ClassAndSection,ClassAndSectionAdmin)


class StudentManagementSessionFilter(admin.SimpleListFilter):
    title = "Intake session"
    parameter_name = "intake_session"

    def lookups(self, request, model_admin):
        try:
            from institute.session_utils import intake_session_enabled

            if not intake_session_enabled():
                return []
            return [
                (
                    session.code,
                    "%s%s" % (session.code, " · Current" if session.is_current else ""),
                )
                for session in AcademicSession.objects.filter(is_active=True).order_by("-code")
            ]
        except Exception:
            return []

    def queryset(self, request, queryset):
        value = self.value()
        if not value:
            return queryset
        return queryset.filter(student__intakes__academic_session__code=value).distinct()


class StudentManagementAdmin(admin.ModelAdmin):
    list_display = [
        "student_name",
        "student_email",
        "institute_students_link",
        "student_mobile_masked",
        "parent_mobiles_masked",
        "class_and_section",
        "intake_session",
    ]
    list_display_links = ["student_name"]
    readonly_fields = ["created", "modified"]
    list_select_related = ("student", "institute", "class_and_section")
    list_filter = [("institute", RelatedOnlyFieldListFilter)]

    def get_list_display(self, request):
        display = list(self.list_display)
        try:
            from institute.session_utils import intake_session_enabled

            if not intake_session_enabled() and "intake_session" in display:
                display.remove("intake_session")
        except Exception:
            pass
        return display

    def get_list_filter(self, request):
        filters = list(self.list_filter)
        try:
            from institute.session_utils import intake_session_enabled

            if intake_session_enabled():
                filters.append(StudentManagementSessionFilter)
        except Exception:
            pass
        return filters
    search_fields = [
        "student__name",
        "student__email",
        "student__mobile",
        "institute__name",
        "class_and_section__class_and_section",
    ]

    @admin.display(description="Institute", ordering="institute__name")
    def institute_students_link(self, obj):
        inst = obj.institute
        if not inst:
            return "—"
        label = inst.name or f"Institute #{inst.pk}"
        base = reverse("admin:institute_studentmanagement_changelist")
        q = urlencode({"institute__id__exact": str(inst.pk)})
        return format_html('<a href="{}?{}">{}</a>', base, q, label)

    @admin.display(description="Intake session")
    def intake_session(self, obj):
        try:
            from institute.intake_service import intake_display_for_user

            if not obj.student_id:
                return "—"
            info = intake_display_for_user(obj.student)
            if not info.get("session"):
                return "—"
            status = info.get("status_label") or info.get("status") or ""
            return f"{info['session']} · {status}".strip(" ·")
        except Exception:
            return "—"

    @admin.display(description="Student name", ordering="student__name")
    def student_name(self, obj):
        if not obj.student:
            return "—"
        return obj.student.name or f"User #{obj.student.pk}"

    def _mask_mobile(self, mobile):
        if not mobile:
            return "-"
        # keep only digits
        digits = re.sub(r"\D+", "", str(mobile))
        if not digits:
            return "-"
        # Expected format: 99XXXX1234 (first 2 + XXXX + last 4)
        if len(digits) >= 6:
            return f"{digits[:2]}XXXX{digits[-4:]}"
        # fallback for short numbers
        return f"XX{digits[-2:]}"

    @admin.display(description="Student Email", ordering="student__email")
    def student_email(self, obj):
        if not obj.student:
            return ""
        return getattr(obj.student, "email", "") or ""

    @admin.display(description="Student Mobile", ordering="student__mobile")
    def student_mobile_masked(self, obj):
        return self._mask_mobile(getattr(obj.student, "mobile", None)) if obj.student else "-"

    @admin.display(description="Parent Mobile(s)")
    def parent_mobiles_masked(self, obj):
        """
        Parent mobiles are derived from ParentStudentLink (parents can link to multiple students).
        """
        if not obj.student:
            return "-"
        try:
            from users.models import ParentStudentLink
            parents = (
                ParentStudentLink.objects
                .filter(student=obj.student)
                .select_related("parent")
                .values_list("parent__mobile", flat=True)
            )
            masked = [self._mask_mobile(m) for m in parents if m]
            masked = [m for m in masked if m and m != "-"]
            if not masked:
                return "-"
            # Avoid overly long columns
            if len(masked) > 3:
                return ", ".join(masked[:3]) + f" (+{len(masked)-3} more)"
            return ", ".join(masked)
        except Exception:
            return "-"
    
admin.site.register(StudentManagement,StudentManagementAdmin)

class InstituteAccountDeletionAdmin(admin.ModelAdmin):
    list_display=["institute","reason"]
    readonly_fields=["created","modified"]
    
admin.site.register(InstituteAccountDeletion,InstituteAccountDeletionAdmin)

class InstituteLogAdmin(admin.ModelAdmin):
    list_display=["institute","email","students_counts"]
    readonly_fields=["created","modified"]
    
admin.site.register(InstituteLog,InstituteLogAdmin)

class InstituteGroupAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "group_institutes_link",
        "institute_group_admin_link",
        "institutes_count",
        "created",
        "modified",
    ]
    list_select_related = ("institute_group_admin",)
    search_fields = ["group_name", "institute_group_admin__email", "institute_group_admin__name"]
    readonly_fields = ["created", "modified"]

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.annotate(
            _institute_count=Count(
                "institute",
                filter=Q(institute__object_status=choices.ObjectStatus.ACTIVE),
                distinct=True,
            )
        )

    @admin.display(description="Group name", ordering="group_name")
    def group_institutes_link(self, obj):
        label = obj.group_name or f"Group #{obj.pk}"
        return _institute_listing_link(label, institute_group__id__exact=obj.pk)

    @admin.display(description="Group admin", ordering="institute_group_admin__email")
    def institute_group_admin_link(self, obj):
        user = obj.institute_group_admin
        if not user:
            return "—"
        return _user_listing_link(user, user.email or user.name or f"User #{user.pk}")

    @admin.display(description="Institutes", ordering="_institute_count")
    def institutes_count(self, obj):
        n = getattr(obj, "_institute_count", None)
        if n is None:
            n = obj.institute.filter(object_status=choices.ObjectStatus.ACTIVE).count()
        return _institute_listing_link(n, institute_group__id__exact=obj.pk)

admin.site.register(InstituteGroup,InstituteGroupAdmin)


def _generate_random_coupon_code(prefix, length=8):
    chars = string.ascii_uppercase + string.digits
    return prefix + "_" + "".join(random.choices(chars, k=length))


class InstituteDiscountCouponAdminForm(forms.ModelForm):
    generate_count = forms.IntegerField(
        min_value=0,
        max_value=100,
        required=False,
        initial=0,
        help_text="Generate additional coupon codes with same settings (PREFIX_random).",
    )

    class Meta:
        model = InstituteDiscountCoupon
        fields = "__all__"


class InstituteDiscountCouponAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "institute",
        "discount_type",
        "value",
        "applies_to",
        "times_used",
        "max_uses",
        "is_active",
        "valid_from",
        "valid_until",
        "created",
    )
    list_filter = ("is_active", "discount_type", "applies_to")
    search_fields = ("code", "institute__name")
    readonly_fields = ("times_used", "created", "modified")
    form = InstituteDiscountCouponAdminForm
    autocomplete_fields = ("institute",)

    def save_model(self, request, obj, form, change):
        if not obj.created_by_id:
            obj.created_by = request.user
        if obj.institute_id and not obj.marketing_group_id:
            obj.marketing_group = getattr(obj.institute, "marketing_group", None)
        super().save_model(request, obj, form, change)
        generate_count = form.cleaned_data.get("generate_count") or 0
        if generate_count > 0:
            prefix = (obj.code or "").strip().upper()
            created = []
            for _ in range(generate_count):
                new_code = _generate_random_coupon_code(prefix)
                while InstituteDiscountCoupon.objects.filter(code__iexact=new_code).exists():
                    new_code = _generate_random_coupon_code(prefix)
                dup = InstituteDiscountCoupon(
                    institute=obj.institute,
                    marketing_group=obj.marketing_group,
                    created_by=request.user,
                    code=new_code.upper() if new_code else new_code,
                    discount_type=obj.discount_type,
                    value=obj.value,
                    applies_to=obj.applies_to,
                    valid_from=obj.valid_from,
                    valid_until=obj.valid_until,
                    max_uses=obj.max_uses,
                    is_active=obj.is_active,
                )
                dup.save()
                created.append(dup.code)
            messages.success(
                request, f"Generated {len(created)} coupon(s): {', '.join(created)}"
            )


class InstituteTieUpLineItemInline(admin.TabularInline):
    model = InstituteTieUpLineItem
    extra = 0
    readonly_fields = ("line_subtotal", "total_amount", "created", "modified")


class InstituteTieUpOrderAdmin(admin.ModelAdmin):
    list_display = ("id", "institute", "status", "subtotal", "discount_amount", "total_amount", "created")
    list_filter = ("status",)
    search_fields = ("institute__name",)
    inlines = [InstituteTieUpLineItemInline]
    readonly_fields = ("created", "modified")


admin.site.register(InstituteDiscountCoupon, InstituteDiscountCouponAdmin)
admin.site.register(InstituteTieUpOrder, InstituteTieUpOrderAdmin)


class AcademicSessionAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "start_date", "end_date", "is_current", "is_active")
    list_filter = ("is_current", "is_active")
    search_fields = ("code", "name")
    readonly_fields = ("created", "modified")


class StudentIntakeAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "student",
        "academic_session",
        "class_label",
        "education_audience",
        "status",
        "institute",
    )
    list_filter = ("academic_session", "status", "education_audience")
    search_fields = ("student__name", "student__email", "class_label", "school_name")
    readonly_fields = ("created", "modified")
    raw_id_fields = ("student", "institute", "student_management", "class_and_section")


class PsychometricAttemptAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "academic_session",
        "test_key",
        "attempt_number",
        "is_completed",
        "completed_at",
    )
    list_filter = ("academic_session", "is_completed", "test_key")
    search_fields = ("user__name", "user__email", "test_key", "test_label")
    readonly_fields = ("created", "modified")
    raw_id_fields = ("user", "intake")


admin.site.register(AcademicSession, AcademicSessionAdmin)
admin.site.register(StudentIntake, StudentIntakeAdmin)
admin.site.register(PsychometricAttempt, PsychometricAttemptAdmin)
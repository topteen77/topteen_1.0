import os
import re

from django.db import models
from institute.models import Institute, StudentManagement
from psychometric_tests.models import PsychometricTestPayment
from psychometric_tests.task import create_central_test_candidate

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.utils.timezone import localtime

from users.models import User
from core import choices
from core.models import BaseModel, BaseMoneyModel, Configuration,SlugModel


class CounselorCourse(models.Model):
    title = models.CharField(max_length=200, blank=True, null=True)
    currency = models.PositiveSmallIntegerField(
        choices=choices.Currency.CHOICES,
        default=choices.Currency.IND,
        verbose_name='Currency',
        help_text='Default is INR (same as other payments in this app).',
    )
    actual_price = models.PositiveIntegerField(
        default=19999,
        verbose_name='MRP',
        help_text='Maximum retail price (list price) in the selected currency.',
    )
    discount_percent = models.PositiveSmallIntegerField(
        default=0,
        verbose_name='Discount (%)',
        help_text='Price is calculated from MRP. Use 0 for no discount (price equals MRP).',
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    amount = models.PositiveIntegerField(
        default=19999,
        verbose_name='Price',
        help_text='Always calculated from MRP and discount %. Charged at checkout unless dynamic price is set.',
    )
    dynamic_price = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name='Dynamic price',
        help_text='Optional. If set, this amount is charged at checkout instead of the calculated price.',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Courses"

    def __str__(self):
        return self.title or ''

    def get_charge_amount_rupees(self):
        """Major currency units (INR, USD, …) stored on Payment and sent to the gateway."""
        if self.dynamic_price is not None:
            return int(self.dynamic_price)
        return int(self.amount)

    def apply_discount_from_percent(self):
        """Set ``amount`` from MRP and ``discount_percent`` (0 = pay full MRP)."""
        if self.actual_price is None:
            return
        p = int(self.discount_percent)
        mrp = int(self.actual_price)
        self.amount = max(0, int(round(mrp * (100 - p) / 100.0)))

    def has_active_discount(self):
        """True when a promotional discount % is applied (shows discount UI on site)."""
        return int(self.discount_percent) > 0

    def get_currency_code(self):
        """ISO code for payment gateways (matches project default mapping)."""
        return 'USD' if int(self.currency) == choices.Currency.USD else 'INR'

    def get_currency_symbol(self):
        return '$' if int(self.currency) == choices.Currency.USD else '₹'

    def clean(self):
        self.apply_discount_from_percent()
        super().clean()
        mrp = self.actual_price
        if mrp is None:
            return
        mrp = int(mrp)
        if self.amount is not None:
            amt = int(self.amount)
            if amt > mrp:
                raise ValidationError({'amount': 'Price cannot be greater than MRP.'})
            if amt >= mrp and int(self.discount_percent) != 0:
                raise ValidationError(
                    {'amount': 'Price must be less than MRP unless discount is 0% (full MRP).'}
                )
        if self.dynamic_price is not None:
            d = int(self.dynamic_price)
            if d > mrp:
                raise ValidationError({'dynamic_price': 'Dynamic price cannot be greater than MRP.'})
            if d >= mrp and int(self.discount_percent) != 0:
                raise ValidationError(
                    {'dynamic_price': 'Dynamic price must be less than MRP unless discount is 0%.'}
                )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

class Chapter(models.Model):
    course = models.ForeignKey(CounselorCourse, on_delete=models.CASCADE, related_name="chapters",blank=True, null=True)
    title = models.CharField(max_length=100)

    class Meta:
        verbose_name_plural = "Course Chapters"

    def __str__(self):
        return self.title

class Part(models.Model):
    chapter = models.ForeignKey(Chapter, on_delete=models.CASCADE, related_name="parts",blank=True, null=True)
    title = models.CharField(max_length=100)
    description = models.TextField(blank=True, null=True)
    video_url = models.URLField(blank=True, null=True)  # URL for the video
    video_vtt = models.URLField(
        blank=True,
        null=True,
        help_text="Optional WebVTT captions URL. If empty, captions are assumed at the same path as the video with a .vtt extension.",
    )
    pdf_url = models.URLField(blank=True, null=True)  # URL for the PDF
    case_study_folder_url = models.TextField(
        blank=True,
        null=True,
        help_text=(
            "Optional base URL for case study PDFs (e.g. S3 folder prefix ending with /). "
            "When set, each Case Study can use a relative filename only (e.g. CS1.pdf)."
        ),
    )
    suppress_pdf_notes_tab = models.BooleanField(
        default=False,
        help_text=(
            "Hide the PDF Notes tab for this lesson (e.g. when case studies replace an index PDF)."
        ),
    )

    class Meta:
        verbose_name_plural = "Course Parts"

    def __str__(self):
        return self.title

    def get_caption_vtt_url(self):
        """
        WebVTT URL for HTML5 <track>: explicit video_vtt, or same path as video_url with .vtt
        (e.g. .../chapter3part3.mp4 -> .../chapter3part3.vtt).
        """
        import re
        from urllib.parse import urlparse, urlunparse

        explicit = (getattr(self, "video_vtt", None) or "").strip()
        if explicit:
            return explicit
        video = (self.video_url or "").strip()
        if not video:
            return ""
        parsed = urlparse(video)
        path = parsed.path or ""
        if not path:
            return ""
        new_path = re.sub(r"\.[^./\\]+$", ".vtt", path, count=1, flags=re.IGNORECASE)
        if new_path == path:
            new_path = path.rstrip("/") + ".vtt"
        return urlunparse(parsed._replace(path=new_path))


class CaseStudy(models.Model):
    """
    Case study PDF attached to a course Part (managed in Admin).
    pdf_url may be a full https URL (e.g. S3) or a relative filename if Part.case_study_folder_url is set.
    """

    part = models.ForeignKey(Part, on_delete=models.CASCADE, related_name="case_studies")
    title = models.CharField(max_length=200)
    pdf_url = models.TextField(
        help_text="Full PDF URL (https), or relative path/filename if Part has a folder URL set."
    )
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("part", "sort_order", "id")
        verbose_name = "Case study"
        verbose_name_plural = "Case studies"

    def __str__(self):
        return f"{self.title} ({self.part_id})"

    def resolve_pdf_url(self) -> str:
        raw = (self.pdf_url or "").strip()
        if not raw:
            return ""
        if raw.startswith(("http://", "https://")):
            return raw
        folder = (getattr(self.part, "case_study_folder_url", None) or "").strip().rstrip("/")
        if not folder:
            return raw
        return f"{folder}/{raw.lstrip('/')}"


class Notes(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
    part = models.ForeignKey(Part, on_delete=models.CASCADE, related_name="notes")
    content = models.TextField()
    video_timestamp = models.CharField(
        max_length=8, null=True, blank=True, help_text="Clip start in video (e.g. 0:12 or 1:02:30)"
    )
    video_end_timestamp = models.CharField(
        max_length=8, null=True, blank=True, help_text="Clip end in video (e.g. 0:45 or 1:05:00)"
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Note by {self.user.username if self.user else 'Anonymous'} on {self.part.title}"

class Quiz(models.Model):
    title = models.CharField(max_length=200, blank=True, null=True)
    quiz_part = models.ForeignKey(Part, related_name='quizzes', on_delete=models.CASCADE,blank=True, null=True)

    class Meta:
        verbose_name_plural = "Course Quizzes"

    def __str__(self):
        return f"Quiz: {self.title} (Part: {self.quiz_part.title})"

class Question(models.Model):
    quiz = models.ForeignKey(Quiz, related_name='questions', on_delete=models.CASCADE,blank=True, null=True)
    question_text = models.TextField(max_length=200, blank=True, null=True)

    class Meta:
        verbose_name_plural = "Quiz Questions"

    def __str__(self):
        return f"Question: {self.question_text[:50]} (Quiz: {self.quiz.title})"

class QuizAnswers(models.Model):
    question = models.ForeignKey(Question, related_name='answers', on_delete=models.CASCADE,blank=True, null=True)
    answer_text = models.CharField(max_length=200, blank=True, null=True)
    is_correct = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = "Quiz Answers"

    def __str__(self):
        return f"Answer {self.id} for Question {self.question.id}"

class QuizResults(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, blank=True, null=True
    )
    scores = models.JSONField(default=dict)
    modified = models.DateTimeField(auto_now=True)

    def __str__(self):
        user_info = self.user.username if self.user else "Anonymous User"
        modified_time = localtime(self.modified).strftime("%Y-%m-%d %H:%M:%S")
        return f"Scores for {user_info} | Last Modified: {modified_time}"

class VideoProgress(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True
    )
    video_id = models.CharField(max_length=255, db_index=True)
    progress = models.IntegerField(default=0)
    completed = models.BooleanField(default=False)
    duration = models.PositiveIntegerField(blank=True, null=True)

    class Meta:
        indexes = [models.Index(fields=['user', 'video_id'])]
        verbose_name_plural = "Video progress"

    def __str__(self):
        return f"{self.video_id}: {self.progress}%"


class CounselorCertification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
    certificate_code = models.CharField(max_length=8, null=True, blank=True)
    grade = models.CharField(max_length=8, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)  # Automatically set the field to now when the object is created

    def __str__(self):
        return f"{self.user} - {self.certificate_code}"


class CounselorCourseAttemptBackup(models.Model):
    """
    Snapshot of counselor course progress before a soft reset (audit / optional recovery).
    Hard resets do not create a row here.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="counselor_course_attempt_backups",
    )
    snapshot = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="counselor_course_backups_created",
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Counselor course attempt backup"
        verbose_name_plural = "Counselor course attempt backups"

    def __str__(self):
        return f"Backup for {self.user_id} @ {self.created_at}"


# class Notes(models.Model):
#     user = models.ForeignKey(
#         settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True
#     )
#     part = models.ForeignKey(Part, on_delete=models.CASCADE, related_name='notes')
#     content = models.TextField()
#     video_timestamp = models.CharField(max_length=8, null=True, blank=True)  # New field to store HH:MM:SS format
#     updated_at = models.DateTimeField(auto_now=True)

#     def __str__(self):
#         return f"Note by {self.user.username if self.user else 'Anonymous'} on {self.part.title}"

# class UserQuizAttempt(models.Model):
#     user = models.ForeignKey(User, on_delete=models.CASCADE,blank=True, null=True)
#     quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE,blank=True, null=True)
    

#     class Meta:
#         verbose_name_plural = "User Quiz Attempt"

#     def __str__(self):
#         return f"{self.user.username} - {self.quiz.title}"


# Create your models here.
class Counselor(BaseModel):
    counselor_name=models.CharField(max_length=250)    
    coun_user =models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True,related_name="counselor",limit_choices_to={'user_type':choices.UserType.COUNSELOR})
    counselor_email = models.EmailField(max_length=255,unique=True,null=True)
    counselor_address=models.CharField(max_length=350,null=True,blank=True)
    counselor_contact_info=models.CharField(max_length=250,null=True,blank=True)
    counselor_education=models.CharField(max_length=250,null=True,blank=True)
    counselor_gender=models.PositiveSmallIntegerField(choices=choices.GenderChoices.CHOICES,default=choices.GenderChoices.MALE)
    counselor_admin = models.ForeignKey(Institute,on_delete=models.SET_NULL,null=True,blank=True,related_name="coun_institute")
    detached_from_institute_group = models.ForeignKey(
        "institute.InstituteGroup",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="detached_counselor_rows",
        help_text="When set, this profile is not linked to a school but remains in the group for re-assignment.",
    )
    institute_placements = models.ManyToManyField(
        Institute,
        blank=True,
        related_name="counselors_additional_placements",
        help_text="Extra schools (e.g. other institutes in the same group) where this advisor is placed. Primary school remains counselor_admin.",
    )

    # Many-to-Many relationship with StudentManagement
    students = models.ManyToManyField('institute.StudentManagement', related_name='counselors', blank=True)
    
    def __str__(self):
        return self.counselor_name

    def serves_institute(self, institute):
        if institute is None:
            return False
        iid = institute.id if hasattr(institute, "id") else int(institute)
        if self.counselor_admin_id == iid:
            return True
        return self.institute_placements.filter(pk=iid).exists()

    @classmethod
    def qs_for_institute(cls, institute):
        from django.db.models import Q

        return cls.objects.filter(
            Q(counselor_admin=institute) | Q(institute_placements=institute)
        ).distinct()

    def get_students(self, institute):
        """Return students assigned to this counselor within the specified institute."""
        from django.db.models import Q

        uid = getattr(self, "coun_user_id", None)
        inst = institute if institute is not None else getattr(self, "counselor_admin", None)
        inst_id = getattr(inst, "id", None) if inst is not None else None
        if uid and inst_id:
            c_ids = list(
                Counselor.objects.filter(coun_user_id=uid)
                .filter(
                    Q(counselor_admin_id=inst_id)
                    | Q(institute_placements__id=inst_id)
                )
                .values_list("id", flat=True)
                .distinct()
            )
            if not c_ids:
                return self.students.filter(institute=inst)
            from institute.models import StudentManagement

            return (
                StudentManagement.objects.filter(institute_id=inst_id)
                .filter(Q(counselor_id__in=c_ids) | Q(counselors__id__in=c_ids))
                .distinct()
            )
        return self.students.filter(institute=institute)


def primary_counselor_for_user(user):
    """
    One Counselor row for this login user (used for redirects / login API).

    Multiple ``Counselor`` rows may reference the same ``coun_user`` (legacy data);
    ``.get()`` would raise MultipleObjectsReturned. This returns the lowest-id row.
    """
    if user is None:
        return None
    uid = getattr(user, "pk", None)
    if not uid:
        return None
    return Counselor.objects.filter(coun_user_id=uid).order_by("id").first()


class FollowUpStatus(BaseModel):

    MODE_CHOICES = [
        ('email', 'Email'),
        ('call', 'Call'),
        ('meeting', 'Meeting'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('completed', 'Completed'),
        ('follow-up', 'Follow-up'),
    ]

    counselor = models.ForeignKey('Counselor', on_delete=models.CASCADE, related_name='follow_ups')
    student = models.ForeignKey('institute.StudentManagement', on_delete=models.SET_NULL, null=True, blank=True, related_name='follow_up_statuses')
    mode_of_follow_up = models.CharField(max_length=20, choices=MODE_CHOICES,default='Call')
    follow_up_status = models.CharField(max_length=20, choices=STATUS_CHOICES,default='pending')
    next_follow_up_date = models.DateField(null=True, blank=True)
    last_follow_up_date = models.DateField(null=True, blank=True)
    is_followed_up = models.BooleanField(default=False)
    message = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"Follow Up for {self.student} - Mode: {self.mode_of_follow_up}"
    

# class PsychometricTestPayment(BaseModel,BaseMoneyModel):
#     user = models.ForeignKey(User,on_delete=models.CASCADE,related_name="counselorcourses")
#     gateway_receipt=models.CharField(max_length=120,blank=True,null=True)
#     test_type = models.SmallIntegerField(choices=choices.PsychometricTestType.CHOICES)
#     is_success = models.SmallIntegerField(choices=choices.YesNoChoices.CHOICES,default=choices.YesNoChoices.NO)

# class CounselorCourses(BaseModel,BaseMoneyModel):
#     course = models.ForeignKey(User,on_delete=models.CASCADE,related_name="counselorcourses")
#     gateway_receipt=models.CharField(max_length=120,blank=True,null=True)
#     test_type = models.SmallIntegerField(choices=choices.PsychometricTestType.CHOICES)
#     is_success = models.SmallIntegerField(choices=choices.YesNoChoices.CHOICES,default=choices.YesNoChoices.NO)


def toolkit_pdf_upload_to(instance, filename):
    base = os.path.basename(filename or "document.pdf")
    code = (getattr(instance, "resource_code", None) or "resource").strip() or "resource"
    safe_code = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in code)[:40]
    return f"counselor_toolkit/{safe_code}-{base}"


class CounselorToolkitSettings(models.Model):
    """Singleton. Price is charged only when the counselor has no paid counselor course."""

    price = models.PositiveIntegerField(
        default=2000,
        validators=[MinValueValidator(1)],
        verbose_name="Full toolkit price (₹)",
        help_text=(
            "MRP shown when no coupon is active. Counselors with a paid counselor course "
            "still get the toolkit included for free."
        ),
    )
    max_upload_mb = models.PositiveIntegerField(
        default=10,
        validators=[MinValueValidator(1), MaxValueValidator(200)],
        verbose_name="Maximum PDF size (MB)",
        help_text="Each toolkit PDF must be this size or smaller. Only PDF uploads are accepted.",
    )
    # Limited-time → full price window → last-chance coupon cycle
    limited_coupon_code = models.CharField(
        max_length=32,
        default="TOOLKIT50",
        blank=True,
        verbose_name="Limited-time coupon code",
    )
    limited_offer_price = models.PositiveIntegerField(
        default=1000,
        validators=[MinValueValidator(1)],
        verbose_name="Limited-time price (₹)",
        help_text="Charge when the limited-time coupon is applied.",
    )
    limited_offer_ends_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Limited-time offer ends at",
        help_text="After this time, full MRP is shown for Full-price days.",
    )
    full_price_days = models.PositiveIntegerField(
        default=3,
        validators=[MinValueValidator(1), MaxValueValidator(60)],
        verbose_name="Full-price days after limited offer",
        help_text="Days to show full MRP after the limited offer expires.",
    )
    last_chance_coupon_code = models.CharField(
        max_length=32,
        default="LASTCHANCE",
        blank=True,
        verbose_name="Last-chance coupon code",
    )
    last_chance_price = models.PositiveIntegerField(
        default=1200,
        validators=[MinValueValidator(1)],
        verbose_name="Last-chance price (₹)",
    )
    last_chance_days = models.PositiveIntegerField(
        default=2,
        validators=[MinValueValidator(1), MaxValueValidator(30)],
        verbose_name="Last-chance offer days",
        help_text="How long the last-chance coupon stays valid after the full-price window.",
    )
    auto_apply_coupon = models.BooleanField(
        default=True,
        verbose_name="Auto-apply active coupon",
        help_text=(
            "When on, the current phase coupon is filled and applied on the buy page "
            "if the counselor does not tap Apply. The discount only takes effect when "
            "payment completes — browsing or leaving does not consume the coupon."
        ),
    )

    class Meta:
        verbose_name = "Counselor toolkit settings"
        verbose_name_plural = "Counselor toolkit settings"

    def __str__(self):
        return f"Toolkit MRP ₹{self.price} · max {self.max_upload_mb} MB"

    def save(self, *args, **kwargs):
        self.pk = 1
        if self.limited_coupon_code:
            self.limited_coupon_code = self.limited_coupon_code.strip().upper()
        if self.last_chance_coupon_code:
            self.last_chance_coupon_code = self.last_chance_coupon_code.strip().upper()
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        from django.utils import timezone
        from datetime import timedelta

        defaults = {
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
        }
        obj, _created = cls.objects.get_or_create(pk=1, defaults=defaults)
        if obj.limited_offer_ends_at is None:
            obj.limited_offer_ends_at = timezone.now() + timedelta(days=7)
            obj.save(update_fields=["limited_offer_ends_at"])
        return obj

    @property
    def max_upload_bytes(self):
        return int(self.max_upload_mb) * 1024 * 1024


class CounselorToolkitCategory(models.Model):
    """A section of the master resource index. The counselor index is built from these rows."""

    title = models.CharField(max_length=255)
    objective = models.TextField(
        blank=True,
        help_text="Short purpose of this category, shown above its resources.",
    )
    note = models.TextField(
        blank=True,
        help_text="Optional note for counselors, such as how this category should be used.",
    )
    sort_order = models.PositiveIntegerField(default=0)
    is_published = models.BooleanField(default=True)

    class Meta:
        ordering = ("sort_order", "id")
        verbose_name = "Counselor toolkit category"
        verbose_name_plural = "Counselor toolkit categories"

    def __str__(self):
        return self.title


class CounselorToolkitGroup(models.Model):
    """Optional subsection inside a category (for example A. Student Worksheets)."""

    category = models.ForeignKey(
        CounselorToolkitCategory,
        on_delete=models.CASCADE,
        related_name="groups",
    )
    title = models.CharField(max_length=255)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("sort_order", "id")
        verbose_name = "Counselor toolkit section"
        verbose_name_plural = "Counselor toolkit sections"

    def __str__(self):
        return f"{self.category.title} — {self.title}"


class ToolkitContentKind:
    """Reading guides vs fillable questionnaires / worksheets that share an ID."""

    READING = "reading"
    QUESTIONNAIRE = "questionnaire"
    OTHER = "other"
    CHOICES = (
        (READING, "Reading content"),
        (QUESTIONNAIRE, "Questionnaire / worksheet"),
        (OTHER, "Other"),
    )
    LABELS = dict(CHOICES)
    FORMAT_DEFAULTS = {
        READING: "Reading PDF",
        QUESTIONNAIRE: "Questionnaire PDF",
        OTHER: "PDF",
    }


_QUESTIONNAIRE_NAME_RE = re.compile(
    r"\b(form|forms|questionnaire|worksheet|worksheets|checklist|planner|"
    r"matrix|template|templates|discovery|activity|activities|assignment)\b",
    re.IGNORECASE,
)


def infer_toolkit_content_kind(*, filename="", title="", format_label="") -> str:
    """
    Detect reading vs questionnaire from upload naming.

    Bare codes like ``SC03.pdf`` are reading content. Descriptive names with
    form / worksheet / questionnaire (e.g. ``SC03- student interest discovery form.pdf``)
    are questionnaires.
    """
    name = os.path.basename(filename or "") or ""
    stem = os.path.splitext(name)[0].strip()
    haystack = " ".join(part for part in (stem, title or "", format_label or "") if part).strip()
    if not haystack:
        return ToolkitContentKind.READING

    # Bare code only: SC03, SC-03, CW01, CE 03
    if re.fullmatch(r"[A-Za-z]+\s*-?\s*\d{1,3}", stem or ""):
        return ToolkitContentKind.READING

    fmt = (format_label or "").strip().lower()
    if "questionnaire" in fmt or "worksheet" in fmt or "form" in fmt:
        return ToolkitContentKind.QUESTIONNAIRE
    if "reading" in fmt or "guide" in fmt or "handbook" in fmt:
        return ToolkitContentKind.READING

    if _QUESTIONNAIRE_NAME_RE.search(haystack):
        return ToolkitContentKind.QUESTIONNAIRE
    # Descriptive but not a form → still treat as reading companion material
    if re.match(r"^[A-Za-z]+\s*-?\s*\d{1,3}\b", stem or ""):
        remainder = re.sub(r"^[A-Za-z]+\s*-?\s*\d{1,3}\s*", "", stem or "").strip(" -_")
        if remainder:
            return ToolkitContentKind.QUESTIONNAIRE
    return ToolkitContentKind.READING


def toolkit_base_code(resource_code: str) -> str:
    """SC-03-STUDENT-INTEREST → SC-03; SC-03-A → SC-03."""
    code = (resource_code or "").strip().upper()
    if not code:
        return ""
    match = re.match(r"^([A-Z]+-\d{1,3})", code)
    return match.group(1) if match else code


class CounselorToolkitResource(models.Model):
    """One PDF in the counselor toolkit. The public index is generated from these rows."""

    category = models.ForeignKey(
        CounselorToolkitCategory,
        on_delete=models.CASCADE,
        related_name="resources",
    )
    group = models.ForeignKey(
        CounselorToolkitGroup,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="resources",
        verbose_name="Section",
    )
    resource_code = models.CharField(
        max_length=64,
        blank=True,
        verbose_name="ID",
        help_text="Index id, for example CG-01, SC-02, or SC-03-Q-FORM for a questionnaire twin.",
    )
    title = models.CharField(max_length=255, verbose_name="Resource")
    purpose = models.TextField(blank=True)
    audience = models.CharField(max_length=120, blank=True, verbose_name="Target audience")
    content_kind = models.CharField(
        max_length=20,
        choices=ToolkitContentKind.CHOICES,
        default=ToolkitContentKind.READING,
        verbose_name="Content type",
        help_text=(
            "Reading content = guide PDF (e.g. SC03.pdf). "
            "Questionnaire / worksheet = fillable form PDF "
            "(e.g. SC03- student interest discovery form.pdf)."
        ),
    )
    format_label = models.CharField(
        max_length=80,
        default="PDF",
        verbose_name="Format",
        help_text="How the resource is described in the index. The file itself must be a PDF.",
    )
    document = models.FileField(upload_to=toolkit_pdf_upload_to)
    file_size = models.PositiveIntegerField(default=0, editable=False)
    original_filename = models.CharField(max_length=255, blank=True, editable=False)
    is_published = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("sort_order", "resource_code", "id")
        verbose_name = "Counselor toolkit document"
        verbose_name_plural = "Counselor toolkit"

    def __str__(self):
        code = (self.resource_code or "").strip()
        if code:
            return f"{code} {self.title}"
        return self.title

    def clean(self):
        super().clean()
        if self.group_id and self.category_id and self.group.category_id != self.category_id:
            raise ValidationError({"group": "Section must belong to the selected category."})
        document = self.document
        if not document:
            raise ValidationError({"document": "Upload a PDF."})
        if not getattr(document, "_committed", True):
            validate_toolkit_pdf(document)
        self._apply_content_kind_defaults()

    def _apply_content_kind_defaults(self):
        filename = self.original_filename or os.path.basename(
            getattr(self.document, "name", "") or ""
        )
        inferred = infer_toolkit_content_kind(
            filename=filename,
            title=self.title or "",
            format_label=self.format_label or "",
        )
        # Keep an explicit "Other"; otherwise prefer inference from the PDF name.
        if self.content_kind != ToolkitContentKind.OTHER:
            if not self.content_kind or self.content_kind == ToolkitContentKind.READING:
                self.content_kind = inferred
            elif (
                self.content_kind == ToolkitContentKind.QUESTIONNAIRE
                and inferred == ToolkitContentKind.READING
                and filename
                and re.fullmatch(
                    r"[A-Za-z]+\s*-?\s*\d{1,3}",
                    os.path.splitext(os.path.basename(filename))[0].strip() or "",
                )
            ):
                self.content_kind = ToolkitContentKind.READING
        fmt = (self.format_label or "").strip()
        if not fmt or fmt.upper() == "PDF":
            self.format_label = ToolkitContentKind.FORMAT_DEFAULTS.get(
                self.content_kind, "PDF"
            )

    def save(self, *args, **kwargs):
        document = self.document
        if document and not getattr(document, "_committed", True):
            self.file_size = int(getattr(document, "size", 0) or 0)
            self.original_filename = os.path.basename(getattr(document, "name", "") or "")[:255]
        self._apply_content_kind_defaults()
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def file_size_label(self):
        return format_toolkit_file_size(self.file_size)

    @property
    def content_kind_label(self):
        return ToolkitContentKind.LABELS.get(self.content_kind, "PDF")

    @property
    def base_code(self):
        return toolkit_base_code(self.resource_code)


def format_toolkit_file_size(num):
    size = float(int(num or 0))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{int(num or 0)} B"


def validate_toolkit_pdf(uploaded):
    """Reject anything that is not a PDF, and reject files over the admin size limit."""
    name = os.path.basename(getattr(uploaded, "name", "") or "")
    if not name.lower().endswith(".pdf"):
        raise ValidationError("Only PDF files can be uploaded to the counselor toolkit.")
    size = int(getattr(uploaded, "size", 0) or 0)
    limit = CounselorToolkitSettings.load()
    if size <= 0:
        raise ValidationError("The PDF is empty.")
    if size > limit.max_upload_bytes:
        raise ValidationError(
            f"This PDF is {format_toolkit_file_size(size)}. "
            f"The maximum is {limit.max_upload_mb} MB (Counselor toolkit settings)."
        )
    header = b""
    if hasattr(uploaded, "read"):
        try:
            header = uploaded.read(5) or b""
        finally:
            if hasattr(uploaded, "seek"):
                uploaded.seek(0)
    if header and header != b"%PDF-":
        raise ValidationError("Only PDF files can be uploaded to the counselor toolkit.")
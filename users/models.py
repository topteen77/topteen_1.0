import datetime
import random
from datetime import datetime, timedelta, timezone

import requests
from core.models import BaseModel
from core.utils import get_current_user
from django.conf import settings
from django.contrib import auth
from django.contrib.auth.models import (AbstractBaseUser, AbstractUser,
                                        BaseUserManager, Group, Permission,
                                        UserManager)
from django.core.exceptions import PermissionDenied
from django.core.mail import EmailMessage
from django.db import models
from django.db.models import Q
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.utils.translation import gettext_lazy as _
from django.core.files import File
from django.core.files.temp import NamedTemporaryFile
from core.models import BaseModel,Hobbies,Subject,UserFigureOut
from ckeditor.fields import RichTextField
from dateutil import relativedelta
from django.core.signing import Signer
from core.models import SoftDeletionQuerySet
from core import choices
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
class PermissionsMixin(models.Model):
    """
    A mixin class that adds the fields and methods necessary to support
    Django's Group and Permission model using the ModelBackend.
    """
    is_superuser = models.BooleanField(
        _('superuser status'),
        default=False,
        help_text=_(
            'Designates that this user has all permissions without'
            'explicitly assigning them.'
        ),
    )
    groups = models.ManyToManyField(
        Group,
        verbose_name=_('groups'),
        blank=True,
        help_text=_(
            'The groups this user belongs to. A user will get all permissions '
            'granted to each of their groups.'
        ),
        related_name="user_groups_set",
        related_query_name="goognu_user",
    )
    user_permissions = models.ManyToManyField(
        Permission,
        verbose_name=_('user permissions'),
        blank=True,
        help_text=_('Specific permissions for this user.'),
        related_name="user_permissions_set",
        related_query_name="goognu_user",
    )

    class Meta:
        abstract = True

    def get_group_permissions(self, obj=None):
        """
        Returns a list of permission strings that this user has through their
        groups. This method queries all available auth backends. If an object
        is passed in, only permissions matching this object are returned.
        """
        permissions = set()
        for backend in auth.get_backends():
            if hasattr(backend, "get_group_permissions"):
                permissions.update(backend.get_group_permissions(self, obj))
        return permissions

    def get_all_permissions(self, obj=None):
        return _user_get_all_permissions(self, obj)

    def has_perm(self, perm, obj=None):
        """
        Returns True if the user has the specified permission. This method
        queries all available auth backends, but returns immediately if any
        backend returns True. Thus, a user who has permission from a single
        auth backend is assumed to have permission in general. If an object is
        provided, permissions for this specific object are checked.
        """

        # Active superusers have all permissions.
        if self.is_active and self.is_superuser:
            return True

        # Otherwise we need to check the backends.
        return _user_has_perm(self, perm, obj)

    def has_perms(self, perm_list, obj=None):
        """
        Returns True if the user has each of the specified permissions. If
        object is passed, it checks if the user has all required perms for this
        object.
        """
        for perm in perm_list:
            if not self.has_perm(perm, obj):
                return False
        return True

    def has_module_perms(self, app_label):
        """
        Returns True if the user has any permissions in the given app label.
        Uses pretty much the same logic as has_perm, above.
        """
        # Active superusers have all permissions.
        if self.is_active and self.is_superuser:
            return True

        return _user_has_module_perms(self, app_label)


def _user_get_all_permissions(user, obj):
    permissions = set()
    for backend in auth.get_backends():
        if hasattr(backend, "get_all_permissions"):
            permissions.update(backend.get_all_permissions(user, obj))
    return permissions


def _user_has_perm(user, perm, obj):
    """
    A backend can raise `PermissionDenied` to short-circuit permission checking.
    """
    for backend in auth.get_backends():
        if not hasattr(backend, 'has_perm'):
            continue
        try:
            if backend.has_perm(user, perm, obj):
                return True
        except PermissionDenied:
            return False
    return False


def _user_has_module_perms(user, app_label):
    """
    A backend can raise `PermissionDenied` to short-circuit permission checking.
    """
    for backend in auth.get_backends():
        if not hasattr(backend, 'has_module_perms'):
            continue
        try:
            if backend.has_module_perms(user, app_label):
                return True
        except PermissionDenied:
            return False
    return False

def filter_user_queryset_by_hierarchy(user, queryset,filter_on='assign_to_user__in'):

    if user.is_superuser:
        return queryset
    else:
        all_childrens = user.get_all_child
        return queryset.filter(**{filter_on:all_childrens})


class UserManager(BaseUserManager):
    def create_user(self, email, name=None, password=None):
        
        user = self.model(name=name, email=self.normalize_email(email))

        user.set_password(password)
        user.save(using=self._db)

        # #assing defult grade value.
        # for i in range(1,6):
        #     from colleges.models import UserGrade
        #     x = UserGrade(user=user,grade=i)
        #     x.save()
        return user

    def create_superuser(self, email, name, password):
        user = self.create_user(
            email=email, password=password, name=name)
        user.is_staff = True
        user.is_superuser = True
        user.save(using=self._db)
        return user
    
    def get_queryset(self):
        return SoftDeletionQuerySet(self.model).filter(
            object_status=choices.ObjectStatus.ACTIVE
        )
    def complete(self):
        return super().get_queryset()


def user_image_directory(instance, filename):
    # file will be uploaded to MEDIA_ROOT/user_<id>/<filename>
    return 'upload/users/{0}/{1}'.format(instance.id, filename)

class User(BaseModel,AbstractBaseUser, PermissionsMixin):
    created = models.DateTimeField(auto_now_add=True)
    modified = models.DateTimeField(auto_now=True)
    
    name = models.CharField('Full Name',max_length=255,null=True,blank=True)
    email = models.EmailField(max_length=255,unique=True,null=True)
    mobile = models.CharField(max_length=25,blank=True,null=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    image=models.ImageField(upload_to=user_image_directory,null=True,blank=True,max_length=250)
    is_completed=models.BooleanField(default=False)
    referral=models.CharField(max_length=255,null=True,blank=True)
    user_type = models.SmallIntegerField(choices=choices.UserType.CHOICES, default=choices.UserType.STUDENT)
    user_status=models.SmallIntegerField(choices=choices.UserStatus.CHOICES,default=choices.UserStatus.UNBLOCK)
    is_demo_account = models.BooleanField(
        default=False,
        help_text=_('If checked, this account is shown on the login page as a demo account (name and role only; credentials are not displayed).'),
    )
    is_system_demo = models.BooleanField(
        default=False,
        editable=False,
        help_text=_('Set only by the system when creating demo dataset. Only such data can be reset. Do not edit.'),
    )
    objects = UserManager()
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['name']
    
    @property
    def username(self):
        return self.email.replace('@','')

    def __str__(self):
        return "{}".format(self.name)
        
    @classmethod
    def create_user(cls, skip_avatar=False, **kwargs):
        password = kwargs.pop('password', None) or '12345'
        user = User(**kwargs)
        user.set_password(password)
        if skip_avatar:
            # Bulk CSV uploads must not call ui-avatars.com (up to 5s) per student.
            user._skip_avatar_fetch = True
        user.save()
        return user

    def has_module_perms(self, app_label):
        return True

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        super().save(*args, **kwargs)
        # Password / last_login-only saves must not run name fix or _grab_avatar (HTTP to ui-avatars.com,
        # up to ~5s) — otherwise admin "set password" and every login feel slow for users without an image.
        if update_fields is not None:
            uf = set(update_fields)
            identity_or_image = {"name", "email", "mobile", "image"}
            if not (uf & identity_or_image):
                return
        name_val = (self.name or "").strip()
        if not name_val or name_val == "Student":
            # str() so mobile (int) from signup doesn't break .strip()
            self.name = str(self.email or self.mobile or "").strip()
            if self.name:
                self.save(update_fields=["name"])
        # Demo/system accounts should not do network calls (ui-avatars) or storage uploads during save.
        # This is critical for admin demo dataset reset/setup speed and for offline dev.
        if (
            not self.image
            and not getattr(self, "is_system_demo", False)
            and not getattr(self, "is_demo_account", False)
            and not getattr(self, "_skip_avatar_fetch", False)
        ):
            try:
                self._grab_avatar()
            except Exception:
                # Don't fail user save if avatar fetch fails (network/timeout)
                pass

    def _grab_avatar(self):
        colors_lst=['00AA55','1BA39C','03A678','00AA00','26A65B','00A566','4183D7','3477DB','007FAA',\
            '3455DB','0000E0','0000B5','E26A6A','B381B3','E26A6A','BF6EE0','FF00FF','BF55EC','D252B2',\
            '9370DB','D25299','D25852','D2527F','E73C70','F62459','E000E0','AA8F00','AA8F00','D47500',\
            'FF4500','E63022','E76E3C','EF4836','FF0000','DC143C']
        url="https://ui-avatars.com/api/?name={}&background={}&color=FFF&font-size=0.55&bold=True&size=256".format(self.name or "User", random.choice(colors_lst))
        # image_content = ContentFile(requests.get(url).content)
        r = requests.get(url,timeout=5)

        img_temp = NamedTemporaryFile(delete=True)
        img_temp.write(r.content)
        img_temp.flush()

        self.image.save("user_{}.jpg".format(self.id), File(img_temp), save=True)

    def get_referral_url(self):
        sign = Signer()
        enc_id=sign.sign_object(({"refer_enc_id":self.id}))
        path=reverse('users:referallogin',args=[enc_id])
        from communication.email_layout import absolute_email_url
        return absolute_email_url(path)
    
    def get_user_status(self):
        return self.user_status==choices.UserStatus.UNBLOCK
    
    def get_user_type(self):
        return self.user_type==choices.UserType.STUDENT
    
    def get_institute_status(self):
        return self.user_type==choices.InstituteStatus.APPROVED

    def get_student_display_id(self):
        """Unique display ID for students (e.g. STU000123). Prefix from Configuration STUDENT_ID_PREFIX."""
        if self.user_type != choices.UserType.STUDENT:
            return None
        from core.models import Configuration
        prefix = (Configuration.get('STUDENT_ID_PREFIX', 'STU', editable=True) or 'STU').strip() or 'STU'
        return "{}{}".format(prefix, str(self.id).zfill(6))

    def get_display_class_label(self):
        """Class name, or the above-Class-12 education level when there is no class."""
        from core.psychometric_grade import student_class_display

        return student_class_display(self)

    def get_display_intake_label(self):
        """Current intake session code, blank when intake display is off."""
        try:
            from institute.intake_service import intake_display_for_user
            from institute.session_utils import intake_session_enabled

            if not intake_session_enabled():
                return ""
            return intake_display_for_user(self).get("session") or "Not set"
        except Exception:
            return ""

    def get_display_intake_status(self):
        """Current intake status label, blank when intake display is off."""
        try:
            from institute.intake_service import intake_display_for_user
            from institute.session_utils import intake_session_enabled

            if not intake_session_enabled():
                return ""
            return intake_display_for_user(self).get("status_label") or ""
        except Exception:
            return ""

    def get_display_school_name(self):
        """Profile school name, or the institute this student was uploaded to."""
        from core.psychometric_grade import student_school_display

        return student_school_display(self)

    def get_grade_form(self):
        """Grade/Class dropdown for profile add and edit, limited to this student's track."""
        from core.psychometric_grade import student_grade_form

        return student_grade_form(self)

    def get_display_student_id(self):
        """For school students: school ID (e.g. SCH/TT001919). Otherwise: direct student ID from get_student_display_id()."""
        # #region agent log
        import json
        import time as _time
        _log_path = "/home/itpc6/Public/django/git-repo/7nov/git/new_template-demo-topteens/topteen_1.0/.cursor/debug.log"
        # #endregion
        if self.user_type != choices.UserType.STUDENT:
            out = None
            is_school = False
        else:
            from institute.models import get_cached_student_management
            sm = get_cached_student_management(self)
            is_school = sm is not None
            if is_school:
                out = sm.get_school_student_id()
            else:
                out = self.get_student_display_id()
        # #region agent log
        try:
            with open(_log_path, "a") as _f:
                _f.write(json.dumps({"hypothesisId": "H1", "location": "users/models.py:get_display_student_id", "message": "display_student_id", "data": {"user_id": self.id, "is_school_student": is_school, "display_id": out}, "timestamp": round(_time.time() * 1000)}) + "\n")
        except Exception:
            pass
        # #endregion
        return out

    def get_profile_completion_percentage(self):
        """
        Return 0–100 based on how much of the user profile is filled.
        Used for the "Complete your profile" progress bar in the sidebar.
        """
        # Memoize per instance: the dashboard checks this several times per
        # render, and each run issues 3 M2M .exists() queries.
        cached = getattr(self, '_profile_completion_pct_cache', None)
        if cached is not None:
            return cached
        score = 0
        # User fields (40% total)
        if (self.name or '').strip() and (self.name or '').strip() != 'Student':
            score += 10
        if (self.email or '').strip():
            score += 10
        if (self.mobile or '').strip():
            score += 10
        if self.image:
            score += 10
        # UserProfile fields (60% total)
        try:
            profile = getattr(self, 'user_profile', None)
            if profile is None:
                result = min(score, 100)
                try:
                    self._profile_completion_pct_cache = result
                except Exception:
                    pass
                return result
            if (getattr(profile, 'schoolname', None) or '').strip():
                score += 15
            if (getattr(profile, 'grade', None) or '').strip():
                score += 15
            if getattr(profile, 'birthdate', None):
                score += 10
            if profile.hobbies.exists():
                score += 10
            if profile.subject.exists():
                score += 5
            if profile.figure_out.exists():
                score += 5
        except Exception:
            pass
        result = min(score, 100)
        try:
            self._profile_completion_pct_cache = result
        except Exception:
            pass
        return result

class UserSearchHistory(BaseModel):
    user=models.ForeignKey(User,blank=True,null=True,on_delete=models.SET_NULL)
    search=models.CharField(max_length=255,null=True,blank=True)

class UserProfile(BaseModel):
    user=models.OneToOneField(User,on_delete=models.CASCADE,related_name="user_profile")
    birthdate=models.DateField(null=True,blank=True)
    gender=models.PositiveSmallIntegerField(choices=choices.GenderChoices.CHOICES,default=choices.GenderChoices.MALE)
    schoolname=models.CharField(max_length=250,null=True,blank=True)
    grade=models.CharField(max_length=100,null=True,blank=True)
    hobbies=models.ManyToManyField(Hobbies,related_name='hobbies',blank=True)
    subject=models.ManyToManyField(Subject,related_name='subject',blank=True)
    figure_out=models.ManyToManyField(UserFigureOut,related_name='figureout',blank=True)
    resume_profile_json = models.TextField(null=True, blank=True)


class ParentStudentLink(BaseModel):
    """
    Link a parent user account to one or more student accounts.
    A parent can have multiple linked students; a student can have multiple parents.
    """
    parent = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="parent_links",
        limit_choices_to={'user_type': choices.UserType.PARENT},
    )
    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="student_parent_links",
        limit_choices_to={'user_type': choices.UserType.STUDENT},
    )

    class Meta:
        unique_together = ('parent', 'student')
        verbose_name = "Parent Student Link"
        verbose_name_plural = "Parent Student Links"

    def __str__(self):
        return f"{self.parent_id} -> {self.student_id}"


class ParentStudentBookmark(BaseModel):
    """
    Parent-suggested bookmark scoped to a specific linked student.
    Example: parent bookmarks a Career *for* Student A; that should not automatically
    appear for Student B.
    """
    REACTION_NONE = ""
    REACTION_LIKED = "liked"
    REACTION_DISLIKED = "disliked"
    REACTION_CHOICES = (
        (REACTION_NONE, "No reaction"),
        (REACTION_LIKED, "Liked"),
        (REACTION_DISLIKED, "Disliked"),
    )

    parent = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="parent_student_bookmarks",
        limit_choices_to={'user_type': choices.UserType.PARENT},
    )
    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="student_parent_bookmarks",
        limit_choices_to={'user_type': choices.UserType.STUDENT},
    )
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey("content_type", "object_id")
    student_reaction = models.CharField(
        max_length=16,
        choices=REACTION_CHOICES,
        blank=True,
        default=REACTION_NONE,
        db_index=True,
    )
    reacted_at = models.DateTimeField(null=True, blank=True)
    student_seen_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text="When the student opened the matching scrapbook section (clears unread badges).",
    )

    class Meta(BaseModel.Meta):
        unique_together = ("parent", "student", "content_type", "object_id")
        verbose_name = "Parent Student Bookmark"
        verbose_name_plural = "Parent Student Bookmarks"

def user_note_icon_directory(instance, filename):
    # file will be uploaded to MEDIA_ROOT/user_<id>/<filename>
    return 'upload/usernotes/{0}/{1}'.format(instance.id, filename)

class UserNote(BaseModel):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="user_notes")
    title=models.CharField(max_length=250,null=True,blank=True)
    content=RichTextField(null=True,blank=True)


class ResumeStudioHtmlTemplate(BaseModel):
    """
    Admin-managed gallery rows for the student HTML resume studio (static/js prototype).
    Each template_key must match a renderer in static/resume-builder-prototype/app.js.
    """

    name = models.CharField(max_length=120)
    template_key = models.SlugField(
        max_length=64,
        unique=True,
        help_text="Layout id implemented in the studio prototype, e.g. classic-sidebar, minimalist.",
    )
    category = models.CharField(
        max_length=32,
        default="professional",
        db_index=True,
        help_text="Gallery filter: professional, modern, creative, simple",
    )
    mock_class = models.CharField(
        max_length=80,
        blank=True,
        default="",
        help_text="Thumbnail mock CSS class, e.g. mock-classic-sidebar. Auto-filled as mock-<key> when empty.",
    )
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    description = models.TextField(blank=True)

    class Meta(BaseModel.Meta):
        ordering = ("sort_order", "id")
        verbose_name = "Resume studio HTML template"
        verbose_name_plural = "Resume studio HTML templates"

    def __str__(self):
        return self.name or self.template_key or "Studio template"

    def clean(self):
        from django.core.exceptions import ValidationError

        from users.resume_studio_html import ALLOWED_STUDIO_HTML_TEMPLATE_KEYS

        k = (self.template_key or "").strip()
        if k and k not in ALLOWED_STUDIO_HTML_TEMPLATE_KEYS:
            raise ValidationError(
                {
                    "template_key": (
                        "This layout is not implemented in the studio prototype. "
                        "Choose a key from the documented list (same as app.js RENDERERS)."
                    )
                }
            )

    def save(self, *args, **kwargs):
        tid = (self.template_key or "").strip()
        if tid and not (self.mock_class or "").strip():
            self.mock_class = f"mock-{tid}"
        super().save(*args, **kwargs)


class UserResume(BaseModel):
    user = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="user_resumes",
    )
    title = models.CharField(max_length=120, default="My resume", blank=True)
    about = models.TextField(null=True, blank=True)
    # AI-guided studio: full HTML from OpenAI + last wizard payload for restore / audit
    generated_html = models.TextField(null=True, blank=True)
    wizard_draft_json = models.TextField(null=True, blank=True)
    image = models.ImageField(upload_to="upload/resume_images/", null=True, blank=True, max_length=250)

    class Meta(BaseModel.Meta):
        ordering = ("-modified",)

    def __str__(self):
        return self.title or "Resume"

    def delete(self, hard_delete=False):
        """Hard-delete related sections first so CASCADE does not soft-delete child rows only."""
        if hard_delete and self.pk is not None:
            rid = self.pk
            # `.complete()` returns a plain QuerySet (no `hard_delete`); use SoftDeletionQuerySet directly.
            for model in (
                UserResumeSkill,
                UserResumeCertificate,
                UserResumeInternship,
                UserResumeActivity,
                UserResumeVolunteerInvolvement,
            ):
                SoftDeletionQuerySet(model).filter(resume_id=rid).hard_delete()
        super().delete(hard_delete=hard_delete)


class UserResumeChild(BaseModel):
    resume = models.ForeignKey(UserResume,null=True,blank=True,on_delete=models.CASCADE)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.resume.save()


class UserResumeSkill(UserResumeChild):
    title = models.CharField(max_length=250,null=True,blank=True)
    description = models.TextField(null=True,blank=True)
    profficiency = models.PositiveSmallIntegerField(choices=choices.UserResumeProficiency.CHOICES,default=choices.UserResumeProficiency.BEGINNER)

class UserResumeCertificate(UserResumeChild):
    title = models.CharField(max_length=250,null=True,blank=True)
    description = models.TextField(null=True,blank=True)
    issue_date=models.DateField(null=True,blank=True)

class UserResumeInternship(UserResumeChild):
    provider= models.CharField(max_length=250,null=True,blank=True)
    role = models.CharField(max_length=250,null=True,blank=True)
    description = models.TextField(null=True,blank=True)
    start_date=models.DateField(null=True,blank=True)    
    end_date=models.DateField(null=True,blank=True)    

class UserResumeActivity(UserResumeChild):
    title = models.CharField(max_length=250,null=True,blank=True)
    description = models.TextField(null=True,blank=True)
    issue_date=models.DateField(null=True,blank=True)    
  
class UserResumeVolunteerInvolvement(UserResumeChild):
    title = models.CharField(max_length=250,null=True,blank=True)
    role= models.CharField(max_length=250,null=True,blank=True)
    description = models.TextField(null=True,blank=True)
    start_date=models.DateField(null=True,blank=True)    
    end_date=models.DateField(null=True,blank=True)  

    def get_time_priode(self):
        delta = relativedelta.relativedelta(self.end_date, self.start_date)
        return delta


DEFAULT_RESUME_V2_AI_PROMPT = """You are an expert student resume writer.

The student is building a resume for: {goal_label} (goal code: {goal_id}).

Here is their current resume content as JSON:
{sections_json}

Improve and tailor the entire resume for the stated goal. Strengthen wording, fix grammar, and keep claims realistic based on the input.

Return ONLY valid JSON (no markdown fences) with exactly these keys:
- headline (string, max 200 chars)
- summary (string, 2-4 sentences)
- skills (array of strings)
- education (array of objects with school, grade, dates)
- projects (array of objects with title, technologies, description)
- certificates (array of objects with title, issuer, issue_date as YYYY-MM-DD or empty string)
- achievements (array of objects with title, description)
- experience (array of objects with role, provider, description, start_date, end_date as YYYY-MM-DD or empty)
- languages (array of objects with name, level)
- hobbies (string)

Do not invent schools, employers, or awards that contradict the input. Empty sections may receive light plausible student content only when appropriate for the goal."""


class ResumeV2AISettings(models.Model):
    """Singleton admin-editable OpenAI model + prompt for full-resume generation."""

    openai_model = models.CharField(
        max_length=120,
        blank=True,
        default="gpt-4o-mini",
        help_text="OpenAI model name (e.g. gpt-4o-mini, gpt-4o). Falls back to OPENAI_MODEL in settings if empty.",
    )
    generate_resume_prompt = models.TextField(
        blank=True,
        default=DEFAULT_RESUME_V2_AI_PROMPT,
        help_text="Prompt template. Placeholders: {goal_label}, {goal_id}, {sections_json}",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Resume V2 AI settings"
        verbose_name_plural = "Resume V2 AI settings"

    def __str__(self):
        return "Resume V2 AI settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        if not (obj.generate_resume_prompt or "").strip():
            obj.generate_resume_prompt = DEFAULT_RESUME_V2_AI_PROMPT
            obj.save(update_fields=["generate_resume_prompt", "updated_at"])
        return obj


class UserFolder(BaseModel):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name="user_folders")
    title=models.CharField(max_length=250)

def user_folder_upload_file_directory(instance, filename):
    return 'upload/userfolder/{0}/{1}'.format(instance.id, filename)    

class FolderFile(BaseModel):
    folder=models.ForeignKey(UserFolder,on_delete=models.CASCADE,related_name="folder_files")
    title=models.CharField(max_length=250)
    file = models.FileField(upload_to=user_folder_upload_file_directory)

class UserCalender(BaseModel):
    user=models.ForeignKey(User,blank=True,null=True,on_delete=models.CASCADE,related_name="user_calender")
    event_name=models.CharField(max_length=50)
    start_date=models.DateField()
    end_date=models.DateField()


class EducationLoanApplication(BaseModel):
    """Parent education loan calculator draft or submitted enquiry."""
    parent = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="education_loan_applications",
        limit_choices_to={"user_type": choices.UserType.PARENT},
    )
    student = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="linked_education_loan_applications",
        limit_choices_to={"user_type": choices.UserType.STUDENT},
    )
    status = models.PositiveSmallIntegerField(
        choices=choices.EducationLoanApplicationStatus.CHOICES,
        default=choices.EducationLoanApplicationStatus.DRAFT,
        db_index=True,
    )
    loan_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    interest_rate = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    tenure_years = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    moratorium_months = models.PositiveSmallIntegerField(null=True, blank=True)
    country_preference = models.CharField(max_length=100, blank=True)
    estimated_emi = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    total_interest = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    total_payable = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    student_name = models.CharField(max_length=200, blank=True)
    parent_name = models.CharField(max_length=200, blank=True)
    mobile = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    institute_name = models.CharField(max_length=300, blank=True)
    course_name = models.CharField(max_length=300, blank=True)
    additional_details = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    crm_sync_status = models.PositiveSmallIntegerField(
        choices=choices.EducationLoanCRMSyncStatus.CHOICES,
        default=choices.EducationLoanCRMSyncStatus.PENDING,
        db_index=True,
    )
    crm_synced_at = models.DateTimeField(null=True, blank=True)
    crm_external_id = models.CharField(max_length=120, blank=True)
    crm_sync_response = models.TextField(blank=True)
    assigned_to = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_education_loan_applications",
        limit_choices_to={
            "user_type__in": [
                choices.UserType.LOAN_MANAGER,
                choices.UserType.LOAN_EXECUTIVE,
            ]
        },
        help_text="Lead follow — loan executive/manager handling this enquiry.",
    )
    callback_preferred_at = models.DateTimeField(null=True, blank=True)
    callback_note = models.CharField(max_length=500, blank=True)
    next_follow_up_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_followed_up_at = models.DateTimeField(null=True, blank=True)

    # Manager qualification decision
    qualification_decision_at = models.DateTimeField(null=True, blank=True)
    qualification_decided_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="qualified_education_loan_applications",
        limit_choices_to={
            "user_type__in": [
                choices.UserType.LOAN_MANAGER,
                choices.UserType.LOAN_EXECUTIVE,
            ]
        },
    )
    qualification_note = models.CharField(max_length=500, blank=True)
    disqualify_reason = models.CharField(
        max_length=40,
        blank=True,
        choices=choices.EducationLoanDisqualifyReason.CHOICES,
    )
    disqualify_reason_text = models.CharField(max_length=500, blank=True)

    # Bank email handoff (separate from Bank API / crm_sync_*)
    bank_email_status = models.PositiveSmallIntegerField(
        choices=choices.EducationLoanBankEmailStatus.CHOICES,
        default=choices.EducationLoanBankEmailStatus.NONE,
        db_index=True,
    )
    bank_email_sent_at = models.DateTimeField(null=True, blank=True)
    bank_email_last_error = models.TextField(blank=True)
    bank_email_message_id = models.CharField(max_length=120, blank=True)

    class Meta:
        verbose_name = "Education Loan Lead"
        verbose_name_plural = "Education Loan Leads"
        indexes = [
            models.Index(fields=["parent", "status"]),
            models.Index(fields=["status", "crm_sync_status"]),
            models.Index(fields=["assigned_to", "status"]),
            models.Index(fields=["next_follow_up_at"]),
            models.Index(fields=["status", "bank_email_status"]),
        ]

    def __str__(self):
        return f"Loan {self.get_status_display()} — parent {self.parent_id}"

    @property
    def lead_follow_username(self) -> str:
        u = self.assigned_to
        if not u:
            return "—"
        return (getattr(u, "name", None) or getattr(u, "email", None) or str(u.id) or "—")


class EducationLoanRemark(BaseModel):
    """Internal loan-desk remark / follow-up note on an enquiry."""

    application = models.ForeignKey(
        EducationLoanApplication,
        on_delete=models.CASCADE,
        related_name="remarks",
    )
    author = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="education_loan_remarks",
    )
    body = models.TextField()

    class Meta:
        ordering = ("-created",)
        verbose_name = "Education Loan Remark"
        verbose_name_plural = "Education Loan Remarks"

    def __str__(self):
        return f"Remark on loan #{self.application_id}"


class EducationLoanClientEmailTemplate(BaseModel):
    """Manager-defined email templates for Loan Desk → client emails."""

    name = models.CharField(max_length=120)
    subject = models.CharField(
        max_length=200,
        help_text="Supports {{student_name}}, {{parent_name}}, {{enquiry_id}}, etc.",
    )
    body = models.TextField(
        help_text=(
            "Message body. Placeholders: {{student_name}}, {{parent_name}}, "
            "{{mobile}}, {{email}}, {{institute_name}}, {{course_name}}, "
            "{{loan_amount}}, {{enquiry_id}}, {{manager_name}}."
        ),
    )
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_loan_email_templates",
    )

    class Meta:
        ordering = ("sort_order", "name", "id")
        verbose_name = "Education Loan Email Template"
        verbose_name_plural = "Education Loan Email Templates"

    def __str__(self):
        return self.name or f"Template #{self.pk}"


class EducationLoanOpsSettings(models.Model):
    """Singleton: loan desk ops — manager report email, PWA, reminders."""

    pwa_enabled = models.BooleanField(
        default=True,
        help_text="When disabled, Loan Desk PWA manifest/SW return 404.",
    )
    daily_report_enabled = models.BooleanField(
        default=True,
        help_text="When off, daily loan report emails stop and Celery beat entries are removed (restart Beat).",
    )
    daily_report_times = models.TextField(
        default="09:30",
        blank=True,
        help_text=(
            "Send time(s) in IST (CELERY_TIMEZONE). One HH:MM per line, or comma-separated. "
            "Example: 09:30 and 17:00. Restart Celery Beat after changing."
        ),
    )
    manager_report_emails = models.TextField(
        blank=True,
        help_text="Comma-separated emails for the daily loan enquiry report.",
    )
    reminder_enabled = models.BooleanField(default=True)
    reminder_unfollowed_after_hours = models.PositiveIntegerField(
        default=24,
        help_text=(
            "Hours after a new enquiry is submitted with no follow-up before "
            "reminder emails. Default 24 (= 1 day). Change to any duration "
            "(e.g. 12, 48, 72)."
        ),
    )
    notify_on_enquiry = models.BooleanField(
        default=True,
        help_text="Email enabled Loan Managers (and manager report emails) when a parent submits an enquiry.",
    )
    auto_crm_on_enquiry = models.BooleanField(
        default=False,
        help_text=(
            "When enabled, push the lead to the Bank API automatically on parent submit. "
            "Leave off so managers push only after Qualify from Loan Desk."
        ),
    )
    bank_email_recipients = models.TextField(
        blank=True,
        help_text="Comma-separated bank emails for qualified-lead email push from Loan Desk.",
    )
    bank_email_subject_template = models.CharField(
        max_length=200,
        blank=True,
        default="Qualified education loan lead — #{id}",
        help_text="Subject for bank email push. Use {id} for enquiry id.",
    )
    instant_login_ttl_hours = models.PositiveSmallIntegerField(default=48)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Education Loan Ops settings"
        verbose_name_plural = "Education Loan Ops settings"

    def __str__(self):
        return "Education Loan Ops settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        from loan_desk.beat import format_daily_report_times, parse_daily_report_times

        times = parse_daily_report_times(self.daily_report_times or "")
        if not times:
            times = [(9, 30)]
        self.daily_report_times = format_daily_report_times(times)
        super().save(*args, **kwargs)
        try:
            from loan_desk.beat import sync_loan_daily_report_beat_schedule

            sync_loan_daily_report_beat_schedule(self)
        except Exception:
            pass

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def manager_email_list(self):
        raw = self.manager_report_emails or ""
        return [e.strip() for e in raw.replace(";", ",").split(",") if e.strip() and "@" in e]

    def bank_email_list(self):
        raw = self.bank_email_recipients or ""
        return [e.strip() for e in raw.replace(";", ",").split(",") if e.strip() and "@" in e]

    def parsed_daily_report_times(self):
        from loan_desk.beat import parse_daily_report_times

        times = parse_daily_report_times(self.daily_report_times or "")
        return times or [(9, 30)]


class LoanInstantLoginToken(models.Model):
    """Single-use token for loan team instant login into an enquiry."""

    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="loan_instant_login_tokens",
    )
    application = models.ForeignKey(
        EducationLoanApplication,
        on_delete=models.CASCADE,
        related_name="instant_login_tokens",
    )
    expires_at = models.DateTimeField(db_index=True)
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Loan Instant Login Token"
        verbose_name_plural = "Loan Instant Login Tokens"

    def __str__(self):
        return f"Instant login user={self.user_id} app={self.application_id}"


class EducationLoanCRMSettings(models.Model):
    """Singleton: Bank API configuration (URL, method, parameters with {{variables}})."""

    DEFAULT_PARAMETERS_TEMPLATE = (
        "{\n"
        '  "lead_id": "{{lead_id}}",\n'
        '  "source": "topteen_education_loan",\n'
        '  "student_name": "{{student_name}}",\n'
        '  "parent_name": "{{parent_name}}",\n'
        '  "mobile": "{{mobile}}",\n'
        '  "email": "{{email}}",\n'
        '  "institute_name": "{{institute_name}}",\n'
        '  "course_name": "{{course_name}}",\n'
        '  "country_preference": "{{country_preference}}",\n'
        '  "loan_amount": "{{loan_amount}}",\n'
        '  "interest_rate": "{{interest_rate}}",\n'
        '  "tenure_years": "{{tenure_years}}",\n'
        '  "estimated_emi": "{{estimated_emi}}",\n'
        '  "additional_details": "{{additional_details}}",\n'
        '  "status": "{{status}}"\n'
        "}"
    )

    is_enabled = models.BooleanField(
        default=False,
        help_text="When enabled, Loan Desk can push qualified leads to this Bank API.",
    )
    api_url = models.CharField(
        max_length=500,
        blank=True,
        help_text="Bank API endpoint URL. You may include variables, e.g. https://bank.example/leads/{{lead_id}}/",
    )
    http_method = models.CharField(
        max_length=10,
        choices=choices.EducationLoanBankApiHttpMethod.CHOICES,
        default=choices.EducationLoanBankApiHttpMethod.POST,
        help_text="HTTP method used for the Bank API call.",
    )
    parameters_template = models.TextField(
        blank=True,
        help_text=(
            "JSON object for request parameters. Use {{variable}} placeholders "
            "(e.g. {{student_name}}, {{loan_amount}}). "
            "GET sends these as query params; POST/PUT/PATCH send as JSON body. "
            "Leave blank to send the full default lead payload."
        ),
    )
    auth_header_name = models.CharField(
        max_length=120,
        blank=True,
        default="Authorization",
        help_text="HTTP header name for API authentication (e.g. Authorization, X-API-Key).",
    )
    auth_header_value = models.CharField(
        max_length=500,
        blank=True,
        help_text="API key or token value sent in the auth header.",
    )
    timeout_seconds = models.PositiveSmallIntegerField(default=20)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Education Loan Bank API settings"
        verbose_name_plural = "Education Loan Bank API settings"

    def __str__(self):
        return "Education Loan Bank API settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        if not (self.parameters_template or "").strip():
            self.parameters_template = self.DEFAULT_PARAMETERS_TEMPLATE
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        if not (obj.parameters_template or "").strip():
            obj.parameters_template = cls.DEFAULT_PARAMETERS_TEMPLATE
            obj.save(update_fields=["parameters_template", "updated_at"])
        return obj
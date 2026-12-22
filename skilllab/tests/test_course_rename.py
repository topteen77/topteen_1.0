from django.test import TestCase

from skilllab.course_rename import apply_skilllab_rename
from skilllab.models import SkillLabCourse, SkillLabCourseSlugRedirect


class SkillLabCourseRenameRedirectTests(TestCase):
    def test_old_detail_url_redirects_to_renamed_slug(self):
        course = SkillLabCourse.objects.create(
            name="Public Policy Awareness & Civic Engagement for High Schoolers",
            slug="public-policy-awareness-civic-engagement-for-high-schoolers",
            description="Course overview",
        )
        preview = apply_skilllab_rename(course, "Public Policy Awareness & Civic Engagement ")
        course.refresh_from_db()

        self.assertEqual(course.name, "Public Policy Awareness & Civic Engagement")
        self.assertEqual(course.slug, "public-policy-awareness-civic-engagement")
        self.assertTrue(
            SkillLabCourseSlugRedirect.objects.filter(
                old_slug="public-policy-awareness-civic-engagement-for-high-schoolers",
                course=course,
            ).exists()
        )

        old_response = self.client.get(preview["old_path"])
        self.assertEqual(old_response.status_code, 301)
        self.assertEqual(old_response["Location"], preview["new_path"])

        new_response = self.client.get(preview["new_path"])
        self.assertEqual(new_response.status_code, 200)
        self.assertContains(new_response, "Public Policy Awareness &amp; Civic Engagement")

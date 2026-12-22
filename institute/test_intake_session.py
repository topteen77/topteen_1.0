from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, override_settings

from datetime import date, datetime

from institute.session_utils import (
    intake_session_enabled,
    normalize_session_code,
    session_code_for_date,
    session_codes_from_to,
)


class SessionCodeNormalizeTests(SimpleTestCase):
    def test_common_spellings_collapse_to_one_code(self):
        for raw in ("2026-27", "2026-2027", "2026/27", "26-27", " 2026-27 "):
            self.assertEqual(normalize_session_code(raw), "2026-27")

    def test_invalid_session_is_rejected(self):
        with self.assertRaises(ValidationError):
            normalize_session_code("2026-28")
        with self.assertRaises(ValidationError):
            normalize_session_code("next year")


class IntakeSessionFlagTests(SimpleTestCase):
    @override_settings(INTAKE_SESSION_ENABLED=False)
    def test_flag_defaults_off_for_live_views(self):
        self.assertFalse(intake_session_enabled())


class SessionDateMappingTests(SimpleTestCase):
    def test_april_to_march_windows(self):
        self.assertEqual(session_code_for_date(date(2023, 4, 1)), "2023-24")
        self.assertEqual(session_code_for_date(date(2023, 6, 10)), "2023-24")
        self.assertEqual(session_code_for_date(date(2024, 3, 31)), "2023-24")
        self.assertEqual(session_code_for_date(date(2024, 4, 1)), "2024-25")
        self.assertEqual(session_code_for_date(datetime(2026, 12, 22, 8, 57)), "2026-27")
        self.assertEqual(session_code_for_date(date(2023, 1, 15)), "2022-23")

    def test_session_range_includes_old_years(self):
        self.assertEqual(
            session_codes_from_to("2023-24", "2026-27"),
            ["2023-24", "2024-25", "2025-26", "2026-27"],
        )

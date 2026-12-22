"""Academic session helpers. Views stay on the old path until the flag is enabled."""

from __future__ import annotations

import re

from django.conf import settings
from django.core.exceptions import ValidationError

SESSION_CODE_RE = re.compile(r"^(20\d{2})-(\d{2})$")


def intake_session_enabled() -> bool:
    """Production views must keep using the old student/result reads while this is false."""
    return bool(getattr(settings, "INTAKE_SESSION_ENABLED", False))


def normalize_session_code(raw) -> str:
    """
    Convert common spellings to one master code.

    2026-27, 2026-2027, 2026/27, and 26-27 all become 2026-27.
    """
    text = (raw or "").strip().replace("/", "-").replace(" ", "")
    if not text:
        raise ValidationError("Session is required.")

    full_year = re.fullmatch(r"(20\d{2})-(20\d{2})", text)
    if full_year:
        start = int(full_year.group(1))
        end = int(full_year.group(2))
        if end != start + 1:
            raise ValidationError("Session years must be consecutive, for example 2026-2027.")
        return f"{start}-{str(end)[-2:]}"

    short_year = re.fullmatch(r"(\d{2})-(\d{2})", text)
    if short_year:
        start = 2000 + int(short_year.group(1))
        end = int(short_year.group(2))
        if end != (start + 1) % 100:
            raise ValidationError("Session years must be consecutive, for example 26-27.")
        return f"{start}-{short_year.group(2)}"

    canonical = SESSION_CODE_RE.fullmatch(text)
    if canonical:
        start = int(canonical.group(1))
        end = int(canonical.group(2))
        if end != (start + 1) % 100:
            raise ValidationError("Session years must be consecutive, for example 2026-27.")
        return text

    raise ValidationError("Use a session like 2026-27.")


def session_dates_for_code(code: str):
    """Indian academic year: 1 Apr start year to 31 Mar next year."""
    from datetime import date

    canonical = normalize_session_code(code)
    start_year = int(canonical[:4])
    return date(start_year, 4, 1), date(start_year + 1, 3, 31)


def session_code_for_date(value) -> str:
    """
    Map a registration or upload date to the academic session.

    1 Apr 2023 to 31 Mar 2024 -> 2023-24
    1 Apr 2026 to 31 Mar 2027 -> 2026-27
    """
    from datetime import date, datetime

    from django.utils import timezone

    if value is None:
        value = timezone.now()
    if isinstance(value, datetime):
        if timezone.is_aware(value):
            value = timezone.localtime(value)
        value = value.date()
    elif not isinstance(value, date):
        raise ValidationError("Session date is invalid.")

    start_year = value.year if value.month >= 4 else value.year - 1
    return f"{start_year}-{str(start_year + 1)[-2:]}"


def session_codes_from_to(start_code: str, end_code: str) -> list[str]:
    start = normalize_session_code(start_code)
    end = normalize_session_code(end_code)
    start_year = int(start[:4])
    end_year = int(end[:4])
    if end_year < start_year:
        start_year, end_year = end_year, start_year
    return [f"{year}-{str(year + 1)[-2:]}" for year in range(start_year, end_year + 1)]


def current_session_code(today=None) -> str:
    return session_code_for_date(today)

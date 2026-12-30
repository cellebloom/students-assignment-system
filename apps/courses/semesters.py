"""Semester format, chronological order, and initial values for the picker."""
from __future__ import annotations

import re

from django.utils import timezone

SPRING = "春"
AUTUMN = "秋"
MIN_SEMESTER_YEAR = 1000
MAX_SEMESTER_YEAR = 9999


def is_valid_semester(value: str) -> bool:
    match = re.fullmatch(r"([0-9]{4})([春秋])", value)
    return bool(match and MIN_SEMESTER_YEAR <= int(match[1]) <= MAX_SEMESTER_YEAR)


def semester_options(anchor_year: int | None = None, back: int = 1, forward: int = 2) -> list[str]:
    """返回按时间正序排列的学期列表，默认覆盖 前一年—后两年。

    以 2026 年为例：2025春 2025秋 2026春 2026秋 2027春 2027秋 2028春 2028秋。
    """
    year = anchor_year or timezone.localdate().year
    options: list[str] = []
    for offset in range(-back, forward + 1):
        current = year + offset
        options.append(f"{current}{SPRING}")
        options.append(f"{current}{AUTUMN}")
    return options


def current_semester(today=None) -> str:
    """默认学期：7 月及以后算秋季学期，否则算春季学期。"""
    if today is None:
        from .models import SemesterSetting

        override = SemesterSetting.objects.filter(pk=1).values_list("semester", flat=True).first()
        if override:
            return override
    day = today or timezone.localdate()
    season = AUTUMN if day.month >= 7 else SPRING
    return f"{day.year}{season}"


def semester_order(value):
    match = re.fullmatch(r"([0-9]{4})\s*([春秋])", value.strip())
    if match:
        return int(match[1]) * 2 + int(match[2] == AUTUMN)
    match = re.fullmatch(r"([0-9]{4})-([0-9]{4})-([12])", value.strip())
    if match and int(match[2]) == int(match[1]) + 1:
        return int(match[1]) * 2 + 1 if match[3] == "1" else int(match[2]) * 2
    return None

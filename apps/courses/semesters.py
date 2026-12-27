"""学期取值：``2026秋`` 这类固定写法，供接口校验与页面下拉共用。

为什么不写成 model 的 ``choices``：学期会逐年滚动，一旦写进字段选项，每年
都要生成一条只有 choices 变化的迁移，``makemigrations --check`` 会因此变红；
同时历史数据（早期手工录入的学期）也会失去可读性。因此这里只做「一个来源、
两处使用」：接口层校验 + 模板下拉，数据库仍存字符串。
"""
from __future__ import annotations

import re

from django.utils import timezone

SPRING = "春"
AUTUMN = "秋"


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

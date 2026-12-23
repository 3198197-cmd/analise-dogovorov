"""Поиск дат и сроков в русском тексте договора."""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

MONTHS = ["январ", "феврал", "март", "апрел", "ма[йя]", "июн", "июл", "август",
          "сентябр", "октябр", "ноябр", "декабр"]
_MONTH = "|".join(m + (r"\w*" if not m.endswith("]") else "") for m in MONTHS)
_Q = "«»\"“”„‟'"
# Год в бланках часто разорван: «202 5 года», «202   5   г.»
_YEAR = r"2\s{0,4}0\s{0,4}\d\s{0,12}\d(?!\d)"

_DATE = re.compile(
    rf"(?<!\d)(?<!\d\.)[{_Q}]?\s*(?P<d>\d{{1,2}})(?!\d)"
    rf"(?:"
    rf"\s*[{_Q}]?\s*[{_Q}]?\s*(?P<mt>{_MONTH})\s*[{_Q}]?\s*"
    rf"|(?:\s*[./-]\s*|\s*[{_Q}]\s*[./-]?\s*[{_Q}]?\s*)(?P<mn>\d{{1,2}})(?!\d)(?:\s*[./-]\s*|\s*[{_Q}]\s*[./-]?\s*)"
    rf")(?P<y>{_YEAR}|\d{{2}}(?=\s*г))"
    rf"|(?<![\d.])(?P<sd>[0-3]\d)\.(?P<sm>[01]\d)\.(?P<sy>\d\d)(?![\d]|\.\d)"
    rf"|(?<!\d)(?P<iy>20\d\d)-(?P<im>\d\d)-(?P<id>\d\d)(?!\d)", re.I)

_END_OF_YEAR = re.compile(rf"(?:конца|окончания|завершения)\s+(?P<y>{_YEAR})", re.I)

_NUM = {"од": 1, "дв": 2, "тр": 3, "четыр": 4, "пят": 5, "шест": 6, "сем": 7,
        "вос": 8, "девят": 9, "десят": 10, "одиннадцат": 11, "двенадцат": 12,
        "полутор": 1.5}
DURATION = re.compile(
    r"(?:(?P<n>(?<!\d)(?!(?:19|20)\d\d)\d{1,4})|(?P<w>одиннадцат\w+|двенадцат\w+|одн\w+|один|дв[ау]\w*|тр[иеё]\w*|"
    r"четыр\w+|пят\w+|шест\w+|сем\w+|вос\w+|девят\w+|десят\w+))?\s*(?:\([^)]{1,40}\)\s*)?"
    r"(?:(?:календарн|полн|последующ|следующ)\w+\s+)?"
    r"(?P<u>год(?:а|ов)?|лет|месяц\w*|дн(?:я|ей)|день|недел\w+)\b", re.I)


def _mk(d: str, m: int, y: str) -> date | None:
    year = int(re.sub(r"\s", "", y))
    try:
        return date(year + 2000 if year < 100 else year, m, int(d))
    except ValueError:
        return None


def find_dates(text: str) -> list[tuple[int, int, date]]:
    """Все даты с позициями. Подчёркивания бланка («_30_») считаются пробелами."""
    text = text.replace("_", " ")
    out = []
    for m in _DATE.finditer(text):
        if m["iy"]:
            dt = _mk(m["id"], int(m["im"]), m["iy"])
        elif m["sd"]:
            dt = _mk(m["sd"], int(m["sm"]), m["sy"])
        elif m["mt"]:
            month = next(i for i, p in enumerate(MONTHS, 1) if re.match(p, m["mt"], re.I))
            dt = _mk(m["d"], month, m["y"])
        else:
            dt = _mk(m["d"], int(m["mn"]), m["y"])
        if dt:
            out.append((m.start(), m.end(), dt))
    for m in _END_OF_YEAR.finditer(text):
        out.append((m.start(), m.end(), date(int(re.sub(r"\s", "", m["y"])), 12, 31)))
    return sorted(out)


def has_blank_date(text: str) -> bool:
    """Незаполненная дата бланка: «___» _______ 202__ г."""
    return bool(re.search(rf"_{{2,}}\s*[{_Q}]?[\s_]*(?:20[\d_]{{0,2}}[\s_]*г|_{{3,}})", text))


def parse_duration(text: str) -> tuple[int, str] | None:
    """Первый срок вида «1 (один) год» -> (12, 'm') либо (N, 'd')."""
    m = DURATION.search(text)
    return duration_of(m) if m else None


def duration_of(m: re.Match) -> tuple[int, str] | None:
    if m["n"]:
        n = int(m["n"])
    elif m["w"]:
        w = m["w"].lower()
        n = next((v for k, v in sorted(_NUM.items(), key=lambda kv: -len(kv[0])) if w.startswith(k)), 1)
    else:
        n = 1
    u = m["u"].lower()
    if not n:
        return None
    if u.startswith(("год", "лет")):
        return int(n * 12), "m"
    if u.startswith("мес"):
        return int(n), "m"
    return int(n * (7 if u.startswith("нед") else 1)), "d"


def add_duration(d: date, dur: tuple[int, str], sign: int = 1,
                 keep_month_end: bool = False) -> date:
    n, unit = dur
    if unit == "d":
        return d + timedelta(days=sign * n)
    total = d.year * 12 + d.month - 1 + sign * n
    y, m = divmod(total, 12)
    last = calendar.monthrange(y, m + 1)[1]
    # При автопродлении конец месяца остаётся концом месяца: 30.06 + 6 мес. = 31.12.
    is_last = keep_month_end and d.day == calendar.monthrange(d.year, d.month)[1]
    return date(y, m + 1, last if is_last else min(d.day, last))

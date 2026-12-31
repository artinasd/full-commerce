"""Pure-Python Jalali (Solar Hijri) calendar and Persian formatting utilities.

Uses the Kazimierz M. Borkowski / jalaali-js astronomical approximation algorithm
with zero third-party dependencies.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

JALALI_MONTHS: tuple[str, ...] = (
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
)

# Maps Python datetime.weekday() (0=Monday .. 6=Sunday) to Persian names.
PERSIAN_WEEKDAYS: tuple[str, ...] = (
    "دوشنبه",
    "سه‌شنبه",
    "چهارشنبه",
    "پنج‌شنبه",
    "جمعه",
    "شنبه",
    "یک‌شنبه",
)

_FA_DIGITS_TABLE = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_LATIN_DIGITS_TABLE = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

# Breakpoints from jalaali-js / Kazimierz M. Borkowski algorithm.
_BREAKS: tuple[int, ...] = (
    -61,
    9,
    38,
    199,
    426,
    686,
    756,
    818,
    1111,
    1181,
    1210,
    1635,
    2060,
    2097,
    2192,
    2262,
    2324,
    2394,
    2456,
    3178,
)


def _div(a: int, b: int) -> int:
    """Truncating integer division toward zero (matches jalaali-js `div`)."""
    q, _ = divmod(abs(a), abs(b))
    return -q if (a < 0) ^ (b < 0) else q


def _mod(a: int, b: int) -> int:
    """Truncated remainder (matches JavaScript `%`)."""
    r = abs(a) % abs(b)
    return -r if a < 0 else r


def _jal_cal(jy: int) -> tuple[int, int, int]:
    """Return `(leap, gy, march)` for Jalali year `jy`.

    - `leap`: number of years since the last leap year (0..4; 0 means leap year).
    - `gy`: Gregorian year containing the start of Jalali year `jy`.
    - `march`: March day on which Farvardin 1 begins.
    """
    jp = _BREAKS[0]
    if jy < jp or jy >= _BREAKS[-1]:
        raise ValueError(f"Jalali year {jy} is out of supported range [{jp}, {_BREAKS[-1] - 1}]")

    gy = jy + 621
    leap_j = -14
    jump = 0

    for i in range(1, len(_BREAKS)):
        jm = _BREAKS[i]
        jump = jm - jp
        if jy < jm:
            break
        leap_j = leap_j + _div(jump, 33) * 8 + _div(_mod(jump, 33), 4)
        jp = jm

    n = jy - jp
    leap_j = leap_j + _div(n, 33) * 8 + _div(_mod(n, 33) + 3, 4)
    if _mod(jump, 33) == 4 and jump - n == 4:
        leap_j += 1

    leap_g = _div(gy, 4) - _div((_div(gy, 100) + 1) * 3, 4) - 150
    march = 20 + leap_j - leap_g

    if jump - n < 6:
        n = n - jump + _div(jump + 4, 33) * 33
    leap = _mod(_mod(n + 1, 33) - 1, 4)
    if leap == -1:
        leap = 4

    return leap, gy, march


def _g2d(gy: int, gm: int, gd: int) -> int:
    """Convert Gregorian date to Julian Day Number."""
    d = (
        _div((gy + _div(gm - 8, 6) + 100100) * 1461, 4)
        + _div(153 * _mod(gm + 9, 12) + 2, 5)
        + gd
        - 34840408
    )
    return d - _div(_div(gy + 100100 + _div(gm - 8, 6), 100) * 3, 4) + 752


def _d2g(jdn: int) -> tuple[int, int, int]:
    """Convert Julian Day Number to Gregorian `(gy, gm, gd)`."""
    j = 4 * jdn + 139361631
    j = j + _div(_div(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908
    i = _div(_mod(j, 1461), 4) * 5 + 308
    gd = _div(_mod(i, 153), 5) + 1
    gm = _mod(_div(i, 153), 12) + 1
    gy = _div(j, 1461) - 100100 + _div(8 - gm, 6)
    return gy, gm, gd


def _j2d(jy: int, jm: int, jd: int) -> int:
    """Convert Jalali date to Julian Day Number."""
    _, gy, march = _jal_cal(jy)
    return _g2d(gy, 3, march) + (jm - 1) * 31 - _div(jm, 7) * (jm - 7) + jd - 1


def _d2j(jdn: int) -> tuple[int, int, int]:
    """Convert Julian Day Number to Jalali `(jy, jm, jd)`."""
    gy = _d2g(jdn)[0]
    jy = gy - 621
    leap, _, march = _jal_cal(jy)
    jdn1f = _g2d(gy, 3, march)
    k = jdn - jdn1f
    if k >= 0:
        if k <= 185:
            jm = 1 + _div(k, 31)
            jd = _mod(k, 31) + 1
            return jy, jm, jd
        k -= 186
    else:
        jy -= 1
        k += 179
        if leap == 1:
            k += 1
    jm = 7 + _div(k, 30)
    jd = _mod(k, 30) + 1
    return jy, jm, jd


def is_jalali_leap(jy: int) -> bool:
    """Return True if Jalali year `jy` is a leap year."""
    leap, _, _ = _jal_cal(jy)
    return leap == 0


def jalali_month_days(jy: int, jm: int) -> int:
    """Return the number of days in Jalali month `jm` (1..12) of year `jy`."""
    if not 1 <= jm <= 12:
        raise ValueError(f"Invalid Jalali month: {jm}")
    if jm <= 6:
        return 31
    if jm <= 11:
        return 30
    return 30 if is_jalali_leap(jy) else 29


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Convert a Gregorian date `(gy, gm, gd)` to Jalali `(jy, jm, jd)`."""
    date(gy, gm, gd)  # Validate Gregorian date.
    return _d2j(_g2d(gy, gm, gd))


def jalali_to_gregorian(jy: int, jm: int, jd: int) -> tuple[int, int, int]:
    """Convert a Jalali date `(jy, jm, jd)` to Gregorian `(gy, gm, gd)`."""
    max_day = jalali_month_days(jy, jm)
    if not 1 <= jd <= max_day:
        raise ValueError(f"Invalid Jalali day {jd} for {jy:04d}/{jm:02d} (max {max_day})")
    return _d2g(_j2d(jy, jm, jd))


def fa_digits(value: str | int) -> str:
    """Convert ASCII digits `0-9` to Persian digits `۰-۹`."""
    return str(value).translate(_FA_DIGITS_TABLE)


def to_latin_digits(value: str) -> str:
    """Convert Persian (`۰-۹`) and Arabic-Indic (`٠-٩`) digits to ASCII `0-9`."""
    return str(value).translate(_LATIN_DIGITS_TABLE)


def format_jalali(
    dt: datetime | None,
    tz_name: str = "Asia/Tehran",
    include_time: bool = True,
    persian_digits: bool = True,
    month_name: bool = False,
) -> str:
    """Format a datetime as a Jalali date string.

    Naive datetimes are treated as UTC before converting to `tz_name`.
    Returns `"ثبت نشده"` when `dt` is None.
    """
    if dt is None:
        return "ثبت نشده"

    aware = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt
    local_dt = aware.astimezone(ZoneInfo(tz_name))
    jy, jm, jd = gregorian_to_jalali(local_dt.year, local_dt.month, local_dt.day)

    if month_name:
        result = f"{jd} {JALALI_MONTHS[jm - 1]} {jy}"
    else:
        result = f"{jy:04d}/{jm:02d}/{jd:02d}"

    if include_time:
        result = f"{result} {local_dt.hour:02d}:{local_dt.minute:02d}"

    return fa_digits(result) if persian_digits else result


def format_toman_fa(irr: int, *, with_unit: bool = True) -> str:
    """Format an exact integer rial amount in Tomans using Persian digits and separators.

    Preserves any non-zero final rial digit as a decimal tenth (matching `tomanDigits`
    in `frontend/src/lib/store.ts`).
    """
    negative = irr < 0
    abs_irr = abs(irr)
    whole = abs_irr // 10
    fraction = abs_irr % 10

    formatted = f"{whole:,}".replace(",", "٬")
    if fraction:
        formatted = f"{formatted}٫{fraction}"
    if negative:
        formatted = f"-{formatted}"

    result = fa_digits(formatted)
    return f"{result} تومان" if with_unit else result


def format_irr_fa(irr: int, *, with_unit: bool = True) -> str:
    """Format an exact integer rial amount using Persian digits and thousands separators."""
    negative = irr < 0
    formatted = f"{abs(irr):,}".replace(",", "٬")
    if negative:
        formatted = f"-{formatted}"

    result = fa_digits(formatted)
    return f"{result} ریال" if with_unit else result


def _clean_part(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def format_iran_address(address: dict) -> str:
    """Format an Iranian mailing address neatly, omitting empty components."""
    parts: list[str] = []

    region = _clean_part(address.get("region"))
    if region:
        parts.append(region if region.startswith("استان ") else f"استان {region}")

    city = _clean_part(address.get("city"))
    if city:
        parts.append(city if city.startswith("شهر ") else f"شهر {city}")

    street = _clean_part(address.get("street"))
    if street:
        parts.append(street)

    building = _clean_part(address.get("building_number"))
    if building:
        parts.append(f"پلاک {fa_digits(to_latin_digits(building))}")

    unit = _clean_part(address.get("unit"))
    if unit:
        parts.append(f"واحد {fa_digits(to_latin_digits(unit))}")

    floor = _clean_part(address.get("floor"))
    if floor:
        parts.append(f"طبقه {fa_digits(to_latin_digits(floor))}")

    postal = _clean_part(address.get("postal"))
    if postal:
        parts.append(f"کد پستی {fa_digits(to_latin_digits(postal))}")

    return "، ".join(parts)

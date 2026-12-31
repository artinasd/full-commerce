"""Iranian provinces, cities, normalized Persian location search, postal code & national ID validation."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.jalali import to_latin_digits
from app.services.normalization import normalize

DATA_PATH = Path(__file__).resolve().parents[1] / "knowledge" / "iran_locations.json"

# Iran Post 10-digit structural format:
# - First 4 digits: 1 or 3-9 (no 0 or 2), not all 4 identical
# - 5th digit: 1, 3, 4, 6-9 for buildings/streets (5 reserved for PO boxes; allow_po_box relaxes 5th digit to [13-9])
# - Last 5 digits: any digit 0-9
_POSTAL_STANDARD_RE = re.compile(r"^(?!(\d)\1{3})[13-9]{4}[1346-9]\d{5}$")
_POSTAL_WITH_POBOX_RE = re.compile(r"^(?!(\d)\1{3})[13-9]{5}\d{5}$")
_NATIONAL_ID_RE = re.compile(r"^\d{10}$")


@lru_cache(maxsize=1)
def _raw_dataset() -> dict[str, Any]:
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _indexes() -> tuple[dict[str, dict], dict[str, dict], dict[str, dict[str, dict]]]:
    by_code: dict[str, dict] = {}
    by_key: dict[str, dict] = {}
    cities_by_code: dict[str, dict[str, dict]] = {}
    for province in _raw_dataset().get("provinces", []):
        code = province["code"].upper()
        by_code[code] = province
        for key in (code, province["slug"], province["name_fa"], province["name_en"]):
            by_key[normalize(key)] = province
        # Allow stripped suffix lookups like "IR-23" -> "23"
        if "-" in code:
            by_key[normalize(code.split("-", 1)[1])] = province
        city_map: dict[str, dict] = {}
        for city in province.get("cities", []):
            for ckey in (city["slug"], city["name_fa"], city["name_en"]):
                city_map[normalize(ckey)] = city
        cities_by_code[code] = city_map
    return by_code, by_key, cities_by_code


def dataset() -> dict[str, Any]:
    return _raw_dataset()


def list_provinces() -> list[dict[str, Any]]:
    return [
        {
            "code": p["code"],
            "slug": p["slug"],
            "name_fa": p["name_fa"],
            "name_en": p["name_en"],
            "capital": p["capital"],
            "postal_prefixes": list(p.get("postal_prefixes", [])),
            "city_count": len(p.get("cities", [])),
        }
        for p in _raw_dataset().get("provinces", [])
    ]


def get_province(key: str | None) -> dict[str, Any] | None:
    if not key:
        return None
    _, by_key, _ = _indexes()
    return by_key.get(normalize(key))


def list_cities(province_key: str) -> list[dict[str, Any]]:
    province = get_province(province_key)
    if not province:
        return []
    return list(province.get("cities", []))


def find_city(province_key: str, city_key: str | None) -> dict[str, Any] | None:
    if not city_key:
        return None
    province = get_province(province_key)
    if not province:
        return None
    _, _, cities_by_code = _indexes()
    return cities_by_code.get(province["code"].upper(), {}).get(normalize(city_key))


def validate_iran_province_city(province_raw: str, city_raw: str) -> tuple[dict[str, Any], dict[str, Any]]:
    province = get_province(province_raw)
    if not province:
        raise ValueError("استان انتخاب‌شده معتبر نیست")
    city = find_city(province["code"], city_raw)
    if not city:
        raise ValueError(f"شهر «{city_raw}» در استان «{province['name_fa']}» یافت نشد")
    return province, city


def search_locations(query: str, province: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    needle = normalize(query)
    if not needle:
        return []
    limit = max(1, min(100, limit))
    scoped = [get_province(province)] if province else _raw_dataset().get("provinces", [])
    results: list[dict[str, Any]] = []
    for prov in scoped:
        if not prov:
            continue
        prov_match = (
            needle in normalize(prov["name_fa"])
            or needle in normalize(prov["name_en"])
            or needle == normalize(prov["code"])
        )
        if not province and prov_match:
            results.append(
                {
                    "kind": "province",
                    "province_code": prov["code"],
                    "province_name": prov["name_fa"],
                    "name_fa": prov["name_fa"],
                    "name_en": prov["name_en"],
                    "slug": prov["slug"],
                }
            )
            if len(results) >= limit:
                return results
        for city in prov.get("cities", []):
            if needle in normalize(city["name_fa"]) or needle in normalize(city["name_en"]):
                results.append(
                    {
                        "kind": "city",
                        "province_code": prov["code"],
                        "province_name": prov["name_fa"],
                        "name_fa": city["name_fa"],
                        "name_en": city["name_en"],
                        "slug": city["slug"],
                    }
                )
                if len(results) >= limit:
                    return results
    return results


def validate_iran_postal_code(raw: str, *, allow_po_box: bool = False) -> str:
    """Validate Iran Post 10-digit structural format. This is format-only, NOT GNAF verification."""
    cleaned = re.sub(r"[\s\-_]+", "", to_latin_digits(raw or "").strip())
    pattern = _POSTAL_WITH_POBOX_RE if allow_po_box else _POSTAL_STANDARD_RE
    if not pattern.match(cleaned):
        raise ValueError("کد پستی باید ۱۰ رقم معتبر پستی باشد (پنج رقم اول بدون ۰ و ۲)")
    return cleaned


def validate_iran_national_id(raw: str) -> str:
    """Validate 10-digit Iranian national ID (کد ملی) using official mod-11 check digit."""
    cleaned = re.sub(r"[\s\-]+", "", to_latin_digits(raw or "").strip())
    if not _NATIONAL_ID_RE.match(cleaned) or len(set(cleaned)) == 1:
        raise ValueError("کد ملی باید ۱۰ رقم معتبر باشد")
    digits = [int(ch) for ch in cleaned]
    checksum = sum(digits[i] * (10 - i) for i in range(9)) % 11
    expected = checksum if checksum < 2 else 11 - checksum
    if digits[9] != expected:
        raise ValueError("کد ملی واردشده نامعتبر است")
    return cleaned

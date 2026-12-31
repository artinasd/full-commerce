"""Character folding shared by search terms, database expressions and imports."""

# Keep the translation equivalent to PostgreSQL translate(source, FROM, TO).
# Characters following the replacement string are stripped (tashkil and kashida).
TO = "01234567890123456789ییکهاااو "
FROM = "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يىكةأإآؤ\u200cـًٌٍَُِّْٰ\u200e\u200f"
_TABLE = str.maketrans(FROM[: len(TO)], TO, FROM[len(TO) :])


def normalize(value: str) -> str:
    """Fold Arabic/Persian letters and digits, preserving word boundaries."""
    return " ".join(value.translate(_TABLE).lower().split())

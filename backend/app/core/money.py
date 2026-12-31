"""Minor-unit boundaries shared by the persistence and transport layers."""

from sqlalchemy import BigInteger, Integer, func

# JSON numeric fields must round-trip exactly through JavaScript.
MAX_IRR = (1 << 53) - 1
# Historical token prices and order amounts are NUMERIC(12,2).
MAX_USDT_CENTS = 999_999_999_999
ZARINPAL_FLOOR = 1_000
ZARINPAL_CEILING = 1_000_000_000

# SQLite's INTEGER already accepts signed 64-bit values. Keeping that spelling
# avoids copying every historical table during the PostgreSQL width upgrade.
MoneyColumn = BigInteger().with_variant(Integer, "sqlite")


def report_amount(amount: int) -> int | str:
    """Unbounded aggregates use decimal strings outside the safe JSON range."""
    return amount if abs(amount) <= MAX_IRR else str(amount)


def report_sum(session, column):
    """Exact SUM for nonnegative sales, tax, discounts and rewards.

    PostgreSQL promotes SUM(bigint) to numeric. SQLite overflows signed int64
    after just 1,025 maximal orders. Sum in base 10^8 and return the resulting
    digits as text there, keeping all intermediate arithmetic integral.
    """
    if session.get_bind().dialect.name != "sqlite":
        return func.coalesce(func.sum(column), 0)
    base = 100_000_000
    high = func.coalesce(func.sum(column.op("/")(base)), 0)
    low = func.coalesce(func.sum(column % base), 0)
    return func.printf("%d%08d", high + low.op("/")(base), low % base)

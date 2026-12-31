"""File adapters operate on balanced rial postings with no customer details."""

import csv
from io import BytesIO, StringIO
from typing import Protocol

from fastapi import HTTPException, Response
from openpyxl import Workbook

from app.services.merchant_reports import events

LABELS = {
    "name": "عنوان",
    "gross": "فروش ناخالص",
    "discount": "تخفیف",
    "refund": "برگشت از فروش",
    "net": "فروش خالص",
    "shipping": "خالص کرایه",
    "tax": "خالص مالیات",
    "collected": "خالص دریافتی",
    "orders": "سفارش",
    "known_cost": "هزینه معلوم",
    "unknown_cost": "فروش بدون هزینه ثبت‌شده",
    "unknown_reversal": "برگشت با هزینه نامعلوم",
    "cost": "بهای تمام‌شده",
    "profit": "سود ناخالص",
    "sold": "تعداد فروش",
    "units": "خالص تعداد",
    "returned": "تعداد برگشت",
    "new_customers": "خریدار جدید",
    "repeat_customers": "خریدار تکراری",
    "average": "میانگین سفارش",
    "opening": "موجودی اول دوره",
    "closing": "موجودی پایان دوره",
    "turnover": "گردش موجودی",
    "abandoned": "سبد رهاشده",
    "low_stock": "کم‌موجودی",
    "gateway": "درگاه",
    "kind": "نوع",
    "currency": "ارز",
    "count": "تعداد",
    "amount": "مبلغ در کوچک‌ترین واحد",
    "id": "شناسه",
    "sku": "کد کالا",
    "quantity": "موجودی",
    "variant": "تنوع",
    "key": "شناسه گروه",
}
SHEETS = {
    "summary": "خلاصه",
    "daily": "روزانه",
    "products": "کالا",
    "categories": "دسته",
    "brands": "برند",
    "settlements": "پرداخت تأییدشده",
    "stock": "کم‌موجودی",
}


def cell(value):
    if value is None:
        return "نامشخص"
    if isinstance(value, int):
        return value if abs(value) < 10**15 else str(value)
    s = str(value)
    if s.lstrip().startswith(("=", "+", "-", "@")) or s.startswith(("\t", "\r", "\n")):
        return "'" + s
    return s


def download(name, sheets, fmt="xlsx"):
    if fmt == "csv":
        data = StringIO(newline="")
        writer = csv.writer(data)
        for row in next(iter(sheets.values())):
            writer.writerow(map(cell, row))
        content = data.getvalue().encode("utf-8-sig")
        mime = "text/csv"
    else:
        wb = Workbook(write_only=True)
        for title, rows in sheets.items():
            ws = wb.create_sheet(title)
            ws.sheet_view.rightToLeft = True
            ws.freeze_panes = "B2"
            for row in rows:
                ws.append(list(map(cell, row)))
        out = BytesIO()
        wb.save(out)
        content = out.getvalue()
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(
        content,
        media_type=mime,
        headers={
            "Content-Disposition": f'attachment; filename="{name}.{fmt}"',
            "Cache-Control": "private, no-store",
        },
    )


def workbook(report):
    sheets = {}
    for key, title in SHEETS.items():
        rows = report[key]
        if key == "summary":
            rows = [rows]
        if not rows:
            continue
        columns = [k for k in rows[0] if k in LABELS]

        def record(row, cols):
            return [
                int(row[k])
                if k not in ("name", "key", "gateway", "kind", "currency", "variant", "sku", "id", "turnover")
                and row[k] is not None
                else row[k]
                for k in cols
            ]

        sheets[title] = [[LABELS[k] for k in columns], *(record(r, columns) for r in rows)]
    return download("sales-irr", sheets)


class JournalAdapter(Protocol):
    def render(self, rows: list[list]) -> Response: ...


class PersianJournal:
    def __init__(self, fmt):
        self.fmt = fmt

    def render(self, rows):
        header = [
            "تاریخ میلادی",
            "شماره سفارش",
            "ردیف کالا",
            "روش پرداخت",
            "کد حساب",
            "شرح",
            "بدهکار ریال",
            "بستانکار ریال",
        ]
        return download("journal-irr", {"سند فروش": [header, *rows]}, self.fmt)


ADAPTERS: dict[str, JournalAdapter] = {fmt: PersianJournal(fmt) for fmt in ("xlsx", "csv")}


async def journal(db, start, end, accounts, adapter):
    result = []
    async for day, row, d in events(db, start, end):
        entries = [
            (accounts.clearing, "حساب واسط", d["collected"]),
            (accounts.sales, "فروش", -d["gross"]),
            (accounts.discounts, "تخفیف", d["discount"]),
            (accounts.returns, "برگشت از فروش", d["refund"]),
            (accounts.freight, "کرایه", -d["shipping"]),
            (accounts.tax, "مالیات", -d["tax"]),
        ]
        if sum(entry[-1] for entry in entries):
            raise HTTPException(409, "سند تراز نیست")
        for code, title, amount in entries:
            if amount:
                result.append(
                    [
                        day,
                        row.id,
                        row.position,
                        row.payment_method,
                        code,
                        title,
                        max(amount, 0),
                        max(-amount, 0),
                    ]
                )
        if len(result) > 200000:
            raise HTTPException(422, "برای خروجی، دورهٔ کوتاه‌تری انتخاب کنید")
    return ADAPTERS[adapter].render(sorted(result))

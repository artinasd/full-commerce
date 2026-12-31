"""Bounded CSV and XLSX import, plus text-safe Persian spreadsheet export."""

import csv
import io
import re
from zipfile import ZipFile

from defusedxml.ElementTree import iterparse
from fastapi import HTTPException, Response
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import coordinate_to_tuple

from app.core.url_safety import csv_safe

MAX_BYTES = 2 * 1024**2
MAX_ROWS = 500
MAX_COLUMNS = 32
MAX_XML = 12 * 1024**2
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CONTROL = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")


class _BoundedStream:
    """Count actual decompressed bytes read from a ZIP entry against a shared budget."""

    def __init__(self, raw, budget: list[int]):
        self._raw = raw
        self._budget = budget

    def read(self, size: int = -1) -> bytes:
        chunk = self._raw.read(size)
        self._budget[0] += len(chunk)
        if self._budget[0] > MAX_XML:
            raise ValueError("Decompressed XML budget exceeded")
        return chunk


def _workbook_rows(data):
    # Reject excessive dimensions, formulas, embedded objects, active content
    # and entities before invoking the workbook parser. Read only a single sheet.
    with ZipFile(io.BytesIO(data)) as archive:
        parts = archive.infolist()
        if (
            len(parts) > 100
            or len({p.filename for p in parts}) != len(parts)
            or sum(p.file_size for p in parts) > MAX_XML
        ):
            raise ValueError
        budget = [0]
        for part in parts:
            path = part.filename.lower()
            if path.endswith("/") or path.endswith((".jpeg", ".png", ".jpg")):
                continue
            if (
                not path.endswith((".xml", ".rels"))
                or part.flag_bits & 1
                or path.startswith(("xl/externallinks/", "xl/embeddings/", "xl/activex/"))
            ):
                raise ValueError
            with archive.open(part) as raw_stream:
                stream = _BoundedStream(raw_stream, budget)
                count = 0
                for _, elem in iterparse(stream, forbid_dtd=True):
                    count += 1
                    if count > 110000:
                        raise ValueError
                    tag = elem.tag.rsplit("}", 1)[-1]
                    if tag == "f" or elem.get("TargetMode") == "External":
                        raise HTTPException(
                            422, "فرمول و پیوند خارجی مجاز نیست. فقط مقدار سلول‌ها را وارد کنید."
                        )
                    if tag == "c":
                        row, col = coordinate_to_tuple(elem.get("r", ""))
                        if not 1 <= row <= MAX_ROWS + 1 or not 1 <= col <= MAX_COLUMNS:
                            raise ValueError
                    if tag == "row" and not 1 <= int(elem.get("r", "0")) <= MAX_ROWS + 1:
                        raise ValueError
                    elem.clear()
    book = load_workbook(io.BytesIO(data), read_only=True, keep_links=False)
    try:
        if len(book.sheetnames) != 1:
            raise HTTPException(422, "فایل باید یک برگه داشته باشد.")
        sheet = book.active
        sheet.reset_dimensions()
        for row in sheet.iter_rows(max_row=MAX_ROWS + 1, max_col=MAX_COLUMNS):
            values = []
            for cell in row:
                if cell.data_type in ("f", "e"):
                    raise ValueError
                if isinstance(cell.value, (int, float)) and abs(cell.value) >= 10**15:
                    raise HTTPException(422, "برای اعداد بیش از ۱۵ رقم از قالب متنی استفاده کنید.")
                values.append("" if cell.value is None else str(cell.value))
            yield values
    finally:
        book.close()


def parse(data: bytes, extension: str):
    try:
        if extension == "csv":
            stream = io.StringIO(data.decode("utf-8-sig"), newline="")
            source = csv.reader(stream, strict=True)
        elif extension == "xlsx":
            source = _workbook_rows(data)
        else:
            raise HTTPException(415, "فقط CSV و XLSX پشتیبانی می‌شود.")
        headers, rows = [], []
        size = 0
        for n, raw in enumerate(source, 1):
            values = [s.strip() for s in raw]
            if n > MAX_ROWS + 1 or len(values) > MAX_COLUMNS:
                raise HTTPException(422, "حداکثر ۵۰۰ ردیف داده و ۳۲ ستون مجاز است.")
            while values and not values[-1]:
                values.pop()
            size += sum(map(len, values))
            if size > MAX_BYTES or any(CONTROL.search(s) or len(s) > 20000 for s in values):
                raise ValueError
            if n == 1:
                if (
                    not values
                    or len(set(values)) != len(values)
                    or any(not v or len(v) > 120 for v in values)
                ):
                    raise HTTPException(422, "عنوان ستون‌ها را در ردیف اول و بدون تکرار بنویسید.")
                headers = values
            elif values:
                if len(values) > len(headers):
                    raise HTTPException(422, f"ردیف {n} ستون بدون عنوان دارد.")
                rows.append([n, values + [""] * (len(headers) - len(values))])
        if not rows:
            raise HTTPException(422, "فایل داده‌ای ندارد.")
        return {"headers": headers, "rows": rows}
    except HTTPException:
        raise
    except Exception as exc:
        # Zip, CSV, XML and workbook parsers expose different error classes.
        raise HTTPException(
            422, "ساختار فایل معتبر نیست. از الگوی XLSX یا CSV با کدگذاری UTF-8 استفاده کنید."
        ) from exc


def file_bytes(headers, rows, extension):
    if extension == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output, quoting=csv.QUOTE_ALL)
        writer.writerow(headers)
        for row in rows:
            writer.writerow(csv_safe(v) if isinstance(v, str) else v for v in row)
        return output.getvalue().encode("utf-8-sig")
    book = Workbook()
    sheet = book.active
    sheet.title = "داده‌ها"
    sheet.sheet_view.rightToLeft = True
    sheet.freeze_panes = "A2"
    for i, header in enumerate(headers, 1):
        sheet.column_dimensions[get_column_letter(i)].width = max(19, len(header) + 6)
        cell = sheet.cell(1, i, header)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="185747")
    for n, row in enumerate(rows, 2):
        for i, v in enumerate(row, 1):
            # Preserve long integer amounts, leading zeroes, SKU and phone data.
            cell = sheet.cell(n, i, CONTROL.sub("", str(v)) if v is not None else "")
            cell.data_type = "s"
            cell.number_format = "@"
    sheet.auto_filter.ref = sheet.dimensions
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def download(name, headers, rows, extension):
    return Response(
        file_bytes(headers, rows, extension),
        media_type=XLSX if extension == "xlsx" else "text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{name}.{extension}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )

"""File readers. Each reader returns Grids: ordered rows of cells with a position and a source tag.

CSV / Excel cells carry their column index as the position. PDF cells carry real x-coordinates,
so a header and its numbers can be matched by position even when the PDF has no table lines.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from decimal import Decimal

from .money import from_number


class ReadError(Exception):
    """Raised with a plain-language message the UI can show as-is."""


@dataclass
class Cell:
    text: str
    x0: float
    x1: float
    value_note: str = ""      # note from numeric conversion (e.g. cell displays rounded)

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class Grid:
    name: str
    kind: str                                   # csv | xlsx | pdf
    rows: list[list[Cell]] = field(default_factory=list)
    src: list[str] = field(default_factory=list)  # human-readable location of each row


def _cells_from_strings(vals: list[str]) -> list[Cell]:
    return [Cell(v.strip(), i, i) for i, v in enumerate(vals)]


# ------------------------------------------------------------------ CSV
def read_csv(data: bytes, name: str) -> list[Grid]:
    text = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None or not text.strip():
        raise ReadError("The CSV file is empty or could not be read as text.")
    sample = text[:4000]
    delim = ","
    try:
        delim = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        counts = {d: sample.count(d) for d in [",", ";", "\t", "|"]}
        delim = max(counts, key=counts.get)
    g = Grid(name=name, kind="csv")
    for i, row in enumerate(csv.reader(io.StringIO(text), delimiter=delim), start=1):
        g.rows.append(_cells_from_strings(row))
        g.src.append(f"row {i}")
    return [g]


# ------------------------------------------------------------------ XLSX
def read_xlsx(data: bytes, name: str) -> list[Grid]:
    import openpyxl

    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        wb_f = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
    except Exception as e:  # corrupt / password protected
        raise ReadError(f"The Excel file could not be opened ({type(e).__name__}). "
                        "If it is password-protected or damaged, re-save it as .xlsx or CSV.") from e
    grids: list[Grid] = []
    for ws in wb.worksheets:
        if ws.sheet_state != "visible":
            continue
        wsf = wb_f[ws.title]
        g = Grid(name=ws.title, kind="xlsx")
        for r_idx, row in enumerate(ws.iter_rows(), start=1):
            cells: list[Cell] = []
            for c in row:
                v = c.value
                note = ""
                if v is None:
                    f = wsf.cell(row=c.row, column=c.column).value
                    if isinstance(f, str) and f.startswith("="):
                        note = "formula without a saved result (open and re-save the file in Excel)"
                    txt = ""
                elif isinstance(v, bool):
                    txt = str(v)
                elif isinstance(v, (int, float, Decimal)):
                    pm = from_number(v)
                    txt = format(pm.value, "f") if pm else str(v)
                    note = pm.note if pm else ""
                else:
                    txt = str(v).strip()
                cells.append(Cell(txt, c.column - 1, c.column - 1, note))
            g.rows.append(cells)
            g.src.append(f"sheet '{ws.title}' row {r_idx}")
        grids.append(g)
    if not grids:
        raise ReadError("The workbook has no visible sheets with data.")
    return grids


# ------------------------------------------------------------------ PDF
_GAP = 7.0   # points; bigger horizontal gap than this starts a new cell


def _is_money_word(t: str) -> bool:
    from .money import parse_money
    return parse_money(t, allow_int=False) is not None


def _words_to_cells(words: list[dict]) -> list[Cell]:
    words = sorted(words, key=lambda w: w["x0"])
    cells: list[Cell] = []
    cur: list[dict] = []
    for w in words:
        # a number never belongs to the text before it, however close the two sit
        if cur and (w["x0"] - cur[-1]["x1"] > _GAP or _is_money_word(w["text"]) != _is_money_word(cur[-1]["text"])):
            cells.append(Cell(" ".join(x["text"] for x in cur), cur[0]["x0"], cur[-1]["x1"]))
            cur = []
        cur.append(w)
    if cur:
        cells.append(Cell(" ".join(x["text"] for x in cur), cur[0]["x0"], cur[-1]["x1"]))
    return cells


def read_pdf(data: bytes, name: str) -> list[Grid]:
    import pdfplumber

    try:
        pdf = pdfplumber.open(io.BytesIO(data))
    except Exception as e:
        raise ReadError(f"The PDF could not be opened ({type(e).__name__}). It may be damaged or password-protected.") from e
    total_chars = 0
    grids: list[Grid] = []
    with pdf:
        for p_idx, page in enumerate(pdf.pages, start=1):
            total_chars += len(page.chars)
            g = Grid(name=f"page {p_idx}", kind="pdf")
            items: list[tuple[float, list[Cell], str]] = []   # (top, cells, src)

            tables = []
            for t in page.find_tables():
                if len(t.rows) >= 2 and max(len(r.cells) for r in t.rows) >= 2:
                    tables.append(t)
            boxes = [t.bbox for t in tables]

            for t_idx, t in enumerate(tables, start=1):
                extracted = t.extract()
                for r_idx, (row_obj, row_vals) in enumerate(zip(t.rows, extracted), start=1):
                    cells = []
                    for cell_box, v in zip(row_obj.cells, row_vals):
                        if cell_box is None:
                            continue
                        txt = " ".join((v or "").split())
                        cells.append(Cell(txt, cell_box[0], cell_box[2]))
                    items.append((row_obj.bbox[1], cells, f"page {p_idx}, table {t_idx}, row {r_idx}"))

            def outside(obj) -> bool:
                if obj.get("object_type") != "char":
                    return True
                cx, cy = (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2
                return not any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in boxes)

            rest = page.filter(outside) if boxes else page
            words = rest.extract_words(keep_blank_chars=False, use_text_flow=False)
            lines: dict[int, list[dict]] = {}
            for w in words:
                key = round(w["top"] / 3)
                lines.setdefault(key, []).append(w)
            # merge neighbouring buckets (words on the same visual line can straddle a bucket edge)
            merged: list[list[dict]] = []
            for key in sorted(lines):
                if merged and abs(merged[-1][0]["top"] - lines[key][0]["top"]) < 3:
                    merged[-1].extend(lines[key])
                else:
                    merged.append(lines[key])
            for ln in merged:
                cells = _words_to_cells(ln)
                items.append((ln[0]["top"], cells, f"page {p_idx}, line '{' '.join(c.text for c in cells)[:40]}'"))

            for _, cells, src in sorted(items, key=lambda x: x[0]):
                g.rows.append(cells)
                g.src.append(src)
            grids.append(g)
    if total_chars < 20:
        return _ocr_pdf(data, name)
    return grids


def _ocr_words_to_grid(img, name: str) -> Grid:
    """Run Tesseract on a picture and turn the recognised words into the same Grid structure as a PDF page."""
    try:
        import pytesseract
        d = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT, config="--psm 6")
    except Exception as e:  # tesseract missing or failing
        raise ReadError("This document is a scan or photo and the text-recognition engine (Tesseract) is not available here. "
                        "Please upload the PDF exported from the payroll system, or an Excel/CSV export.") from e
    lines: dict[tuple, list[dict]] = {}
    for i, t in enumerate(d["text"]):
        t = (t or "").strip()
        if not t or float(d["conf"][i]) < 0:
            continue
        w = {"text": t, "x0": float(d["left"][i]), "x1": float(d["left"][i] + d["width"][i]), "top": float(d["top"][i])}
        lines.setdefault((d["block_num"][i], d["par_num"][i], d["line_num"][i]), []).append(w)
    g = Grid(name=name, kind="pdf-ocr")
    scale = 72.0 / 200.0   # OCR ran at 200 dpi; convert pixels to PDF-like points so the same gap thresholds apply
    for key in sorted(lines, key=lambda k: min(w["top"] for w in lines[k])):
        ws = lines[key]
        for w in ws:
            w["x0"] *= scale
            w["x1"] *= scale
        cells = _words_to_cells(ws)
        g.rows.append(cells)
        g.src.append(f"{name}, scanned line '{' '.join(c.text for c in cells)[:40]}'")
    return g


def _ocr_pdf(data: bytes, name: str) -> list[Grid]:
    import pdfplumber

    grids = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for p_idx, page in enumerate(pdf.pages, start=1):
            img = page.to_image(resolution=200).original
            grids.append(_ocr_words_to_grid(img, f"page {p_idx}"))
    if not any(g.rows for g in grids):
        raise ReadError("This PDF looks like a scan, and no text could be recognised in it. Please upload a clearer copy, "
                        "the PDF exported directly from the payroll system, or an Excel/CSV export.")
    return grids


def read_image(data: bytes, name: str) -> list[Grid]:
    from PIL import Image
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception as e:
        raise ReadError("This image could not be opened. Please upload a PNG or JPG photo, or the original PDF/Excel/CSV.") from e
    if img.width < 1200:       # small photos: upscale so digits are large enough to recognise
        f = 1200 / img.width
        img = img.resize((int(img.width * f), int(img.height * f)))
    g = _ocr_words_to_grid(img, name)
    if not g.rows:
        raise ReadError("No text could be recognised in this image. Please upload a clearer photo or the original file.")
    return [g]


def read_any(data: bytes, filename: str) -> list[Grid]:
    low = filename.lower()
    if low.endswith(".csv") or low.endswith(".txt") or low.endswith(".tsv"):
        return read_csv(data, filename)
    if low.endswith((".xlsx", ".xlsm")):
        return read_xlsx(data, filename)
    if low.endswith(".xls"):
        raise ReadError("Old .xls files are not supported. Open it in Excel and use Save As > .xlsx (or CSV).")
    if low.endswith(".pdf"):
        return read_pdf(data, filename)
    if low.endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp")):
        return read_image(data, filename)
    if data[:4] == b"%PDF":
        return read_pdf(data, filename)
    if data[:2] == b"PK":
        return read_xlsx(data, filename)
    raise ReadError("Unsupported file type. Please upload a PDF, Excel (.xlsx) or CSV file.")

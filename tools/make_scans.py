"""Turn a few of the PDFs into scan-like documents (image only, slightly rotated + noisy) to test OCR."""
from __future__ import annotations
import io, random, sys
from pathlib import Path
import pdfplumber
from PIL import Image, ImageFilter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent / "samples"
OUT = ROOT / "scans"
OUT.mkdir(exist_ok=True)


def scanify(src: Path, dst_pdf: Path, dst_png: Path | None = None, dpi=150, rotate=0.6, noise=True):
    imgs = []
    with pdfplumber.open(src) as pdf:
        for page in pdf.pages:
            im = page.to_image(resolution=dpi).original.convert("L")
            im = im.rotate(rotate, expand=True, fillcolor=255)
            if noise:
                rnd = random.Random(7)
                px = im.load()
                for _ in range(int(im.width * im.height * 0.002)):
                    x, y = rnd.randrange(im.width), rnd.randrange(im.height)
                    px[x, y] = rnd.choice([0, 60, 200])
                im = im.filter(ImageFilter.GaussianBlur(0.6))
            imgs.append(im.convert("RGB"))
    buf = io.BytesIO()
    c = canvas.Canvas(str(dst_pdf))
    for im in imgs:
        w, h = im.size
        c.setPageSize((w * 72 / dpi, h * 72 / dpi))
        c.drawImage(ImageReader(im), 0, 0, width=w * 72 / dpi, height=h * 72 / dpi)
        c.showPage()
    c.save()
    if dst_png:
        imgs[0].save(dst_png)


if __name__ == "__main__":
    d = ROOT / "dev"
    scanify(d / "01_assignment_sample.pdf", OUT / "S1_assignment_sample_scan.pdf", OUT / "S1_assignment_sample_scan.png")
    scanify(d / "03_adp_style_payroll_register.pdf", OUT / "S2_adp_style_scan.pdf", dpi=150, rotate=0.4)
    scanify(d / "04_paychex_style_payroll_journal.pdf", OUT / "S3_paychex_style_scan.pdf", dpi=150, rotate=-0.5)
    print("scans written")

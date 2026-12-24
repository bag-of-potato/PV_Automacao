import csv
import io
import math
import os
import sys
import textwrap
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas


def get_app_dir() -> str:
    """Return the folder where the .exe (or .py script) is located."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def get_template_path(filename: str) -> str:
    """Look for the template next to the .exe first; fall back to bundled data."""
    local_path = os.path.join(get_app_dir(), filename)
    if os.path.exists(local_path):
        return local_path
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        bundled_path = os.path.join(sys._MEIPASS, filename)
        if os.path.exists(bundled_path):
            return bundled_path
    return local_path


APP_DIR      = get_app_dir()
INPUT_CSV    = os.path.join(APP_DIR, "out_details.csv")
TEMPLATE_PDF = get_template_path("Preçario de por.pdf")
OUTPUT_PDF   = os.path.join(APP_DIR, "precario_preenchido.pdf")

COLS = 3
ROWS = 8
TAGS_PER_PAGE = COLS * ROWS
COL_STEP = 184.25
ROW_STEP = 102.047

DE_X, DE_Y     = 70.0, 766.0
POR_X, POR_Y   = 141.0, 763.0

# Description position & style (adjust DESC_Y up/down to match your template)
DESC_X, DESC_Y = 105.5, 795.0
DESC_FONT_SIZE = 7.5
DESC_LINE_GAP  = 9.0
DESC_MAX_CHARS = 32  # chars per line (max 2 lines)


def parse_products(csv_path: str) -> list[tuple[str, str, str]]:
    items = []
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            original = (row.get("OriginalPrice") or "").strip().replace(".", ",")
            discounted = (row.get("DiscountedPrice") or "").strip().replace(".", ",")
            descricao = (row.get("Descricao") or "").strip()
            if original and discounted:
                items.append((descricao, original, discounted))
    return items


def build_overlay_page(
    page_items: list[tuple[str, str, str]], page_width: float, page_height: float
) -> PdfReader:
    packet = io.BytesIO()
    c = canvas.Canvas(packet, pagesize=(page_width, page_height))

    for idx, (descricao, original, discounted) in enumerate(page_items):
        row = idx // COLS
        col = idx % COLS

        # Draw description (wrapped to at most 2 lines)
        if descricao:
            lines = textwrap.wrap(descricao, width=DESC_MAX_CHARS)[:2]
            c.setFont("Helvetica-Bold", DESC_FONT_SIZE)
            base_x = DESC_X + col * COL_STEP
            base_y = DESC_Y - row * ROW_STEP
            for line_idx, line in enumerate(lines):
                c.drawCentredString(base_x, base_y - line_idx * DESC_LINE_GAP, line)

        c.setFont("Helvetica", 13)
        c.drawCentredString(DE_X + col * COL_STEP, DE_Y - row * ROW_STEP, original)

        c.setFont("Helvetica-Bold", 18)
        c.drawCentredString(POR_X + col * COL_STEP, POR_Y - row * ROW_STEP, discounted)

    c.save()
    packet.seek(0)
    return PdfReader(packet)


def main():
    if not os.path.exists(INPUT_CSV):
        print(f"Error: '{INPUT_CSV}' not found.")
        return

    if not os.path.exists(TEMPLATE_PDF):
        print(f"Error: '{TEMPLATE_PDF}' not found.")
        return

    items = parse_products(INPUT_CSV)
    if not items:
        print(f"No valid products found in '{INPUT_CSV}'.")
        return

    writer = PdfWriter()
    total_pages = math.ceil(len(items) / TAGS_PER_PAGE)

    for page_num in range(total_pages):
        template_reader = PdfReader(TEMPLATE_PDF)
        template_page = template_reader.pages[0]
        page_width = float(template_page.mediabox.width)
        page_height = float(template_page.mediabox.height)

        chunk = items[page_num * TAGS_PER_PAGE : (page_num + 1) * TAGS_PER_PAGE]
        overlay = build_overlay_page(chunk, page_width, page_height)

        template_page.merge_page(overlay.pages[0])
        writer.add_page(template_page)

    with open(OUTPUT_PDF, "wb") as out_file:
        writer.write(out_file)

    print(f"Generated '{OUTPUT_PDF}' with {len(items)} product(s) across {total_pages} page(s).")


if __name__ == "__main__":
    main()

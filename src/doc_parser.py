import json
from pathlib import Path

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption

PARSED_DIR = Path("data/parsed")


def build_converter(tables: bool = False) -> DocumentConverter:
    opts = PdfPipelineOptions()
    opts.do_ocr = False                 # PDF текстовий, OCR не потрібен
    opts.do_table_structure = tables    # нейромодель таблиць (повільна/падає на CPU)
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)}
    )


def parse_pdf(pdf_path: str, max_pages: int | None = None,
              tables: bool = False) -> list[dict]:
    """Повертає список {"page": N, "text": markdown} з кешем.

    Ключ кешу містить назву файлу, його розмір і ліміт сторінок, тому заміна PDF
    під тією самою назвою або інший max_pages не повертає застарілий розбір."""
    pdf = Path(pdf_path)
    PARSED_DIR.mkdir(parents=True, exist_ok=True)
    limit = max_pages if max_pages else "all"
    cache = PARSED_DIR / f"{pdf.stem}_{pdf.stat().st_size}_{limit}.json"

    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))

    converter = build_converter(tables)
    if max_pages:
        result = converter.convert(str(pdf), page_range=(1, max_pages))
    else:
        result = converter.convert(str(pdf))

    doc = result.document
    pages = []
    for page_no in sorted(doc.pages.keys()):
        text = doc.export_to_markdown(page_no=page_no)
        pages.append({"page": page_no, "text": text})

    cache.write_text(
        json.dumps(pages, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return pages

_CONVERTER = None

def parse_pages(pdf_path: str, page_numbers: list[int], tables: bool = False) -> list[dict]:
    """Розбирає лише вказані сторінки (нумерація з 1); кожна кешується окремо."""
    global _CONVERTER
    pdf = Path(pdf_path)
    cache_dir = PARSED_DIR / f"{pdf.stem}_{pdf.stat().st_size}"
    cache_dir.mkdir(parents=True, exist_ok=True)

    out = []
    for n in sorted(set(page_numbers)):
        cache = cache_dir / f"p{n}.json"
        if cache.exists():
            text = json.loads(cache.read_text(encoding="utf-8"))["text"]
        else:
            if _CONVERTER is None:
                _CONVERTER = build_converter(tables)
            result = _CONVERTER.convert(str(pdf), page_range=(n, n))
            text = result.document.export_to_markdown()
            cache.write_text(
                json.dumps({"page": n, "text": text}, ensure_ascii=False),
                encoding="utf-8")
        out.append({"page": n, "text": text})
    return out
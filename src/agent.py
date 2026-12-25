import statistics

import pymupdf

from src.extractor import KEYWORDS
from src.schema import DatasheetData

# ключові слова українською, щоб відбір сторінок працював і для укр. документів
KEYWORDS_UA = [
    "напруга живлення", "робоча напруга", "тактова частота", "частота",
    "пам'ять", "пам’ять", "температура", "діапазон температур",
    "електричні характеристики", "умови експлуатації", "основні параметри",
]
ALL_KEYWORDS = [k.lower() for k in KEYWORDS + KEYWORDS_UA]

PARAM_FIELDS = [n for n in DatasheetData.model_fields if n != "device_name"]


def inspect_pdf(pdf_path: str):
    """Швидкий прохід по всьому PDF: кількість сторінок, тип, текст сторінок."""
    doc = pymupdf.open(pdf_path)
    try:
        texts = [page.get_text() for page in doc]
    finally:
        doc.close()
    sizes = [len(t.strip()) for t in texts]
    kind = "text" if statistics.median(sizes) > 100 else "scan"
    return len(texts), kind, texts


def rank_pages(texts: list[str]) -> list[int]:
    """Номери сторінок (з 1) від найімовірніших до найменш імовірних."""
    scored = []
    for i, t in enumerate(texts, start=1):
        low = t.lower()
        distinct = sum(1 for k in ALL_KEYWORDS if k in low)
        total = sum(low.count(k) for k in ALL_KEYWORDS)
        score = distinct * 10 + min(total, 20)
        if score > 0:
            scored.append((score, i))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [p for _, p in scored]


def _status(field) -> int:
    if field.found:
        return 2          # знайдено і підтверджено
    if field.value is not None:
        return 1          # значення є, але цитату не підтверджено
    return 0              # не знайдено


def merge(base: DatasheetData, new: DatasheetData) -> DatasheetData:
    """Для кожного поля залишає кращий результат із двох."""
    for name in PARAM_FIELDS:
        if _status(getattr(new, name)) > _status(getattr(base, name)):
            setattr(base, name, getattr(new, name))
    if not base.device_name and new.device_name:
        base.device_name = new.device_name
    return base


def missing_fields(data: DatasheetData) -> list[str]:
    return [n for n in PARAM_FIELDS if _status(getattr(data, n)) < 2]
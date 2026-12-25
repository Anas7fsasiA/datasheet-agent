import io
import os
import time

import pymupdf as fitz  # pymupdf
from dotenv import load_dotenv
from PIL import Image
from src.providers import get_provider
from src.extractor import RETRY_CODES

load_dotenv()

TABLE_PROMPT = """На зображенні сторінка технічного документа.
Витягни таблицю (таблиці), які на ній є.

Правила:
- Поверни результат як таблицю Markdown.
- Якщо таблиця продовжується в другій частині сторінки
  (наприклад, під написом "Закінчення таблиці"), об'єднай обидві частини в одну таблицю.
- Формули запиши в LaTeX між $...$, наприклад $\\frac{{1}}{{\\lambda}}$.
- Кілька рядків в одній клітинці розділяй тегом <br>.
- Кожну формулу записуй ОДНИМ виразом у LaTeX між $...$. Дріб, де чисельник стоїть над знаменником, пиши як \\frac{{чисельник}}{{знаменник}} повністю в одному виразі, не розбиваючи його на рядки.
- Переписуй формули так, як вони надруковані, без спрощень і перетворень.
- Не додавай "f(t) =" чи інших слів, яких немає на зображенні.
- Нічого не вигадуй. Нерозбірливий фрагмент познач як [нерозбірливо].
- Примітки під таблицею виведи окремим списком після таблиці.
- Заголовок таблиці виведи першим рядком.
- Відповідай лише результатом, без пояснень.
{extra}"""


def render_page(pdf_path: str, page_no: int, dpi: int = 200,
                rotate_cw: int = 0, crop=None) -> bytes:
    """crop = (ліво, верх, право, низ) у частках 0..1 від повернутої сторінки."""
    doc = fitz.open(pdf_path)
    try:
        pix = doc[page_no - 1].get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72))
        img = Image.open(io.BytesIO(pix.tobytes("png")))
    finally:
        doc.close()
    if rotate_cw:
        img = img.rotate(-rotate_cw, expand=True)
    if crop:
        w, h = img.size
        l, t, r, b = crop
        img = img.crop((int(l * w), int(t * h), int(r * w), int(b * h)))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()

def extract_table(pdf_path: str, page_no: int, rotate_cw: int = 0,
                  extra: str = "", attempts: int = 4, crop=None) -> str:
    png = render_page(pdf_path, page_no, rotate_cw=rotate_cw, crop=crop)
    prompt = TABLE_PROMPT.format(extra=extra)

    models = [None]
    if os.getenv("PROVIDER", "gemini") == "gemini":
        models += [m.strip() for m in os.getenv("GEMINI_FALLBACK", "").split(",") if m.strip()]

    for model in models:
        delay = 5
        for i in range(attempts):
            try:
                return get_provider().generate(prompt, [("", png)],
                                               json_mode=False, model=model)
            except Exception as e:
                code = getattr(e, "code", None) or getattr(e, "status_code", None)
                if code not in RETRY_CODES:
                    raise
                if i < attempts - 1:
                    print(f"помилка {code}, повтор через {delay} с")
                    time.sleep(delay)
                    delay *= 2
    raise RuntimeError("Усі моделі перевантажені, спробуй пізніше")
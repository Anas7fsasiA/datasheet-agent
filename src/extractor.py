import json
import os
import re
import time

from dotenv import load_dotenv
from pydantic import ValidationError
from src.providers import get_provider
from src.schema import DatasheetData

load_dotenv()

KEYWORDS = [
    "supply voltage", "operating voltage", "vcc", "vdd", "clock", "mhz",
    "flash", "sram", "eeprom", "temperature", "i/o", "gpio", "adc",
    "resolution", "features", "electrical characteristics",
    "operating conditions", "device summary", "ordering information",
    "kbytes", "package", "pins", "lqfp",
]

PROMPT = """Ти витягуєш параметри з технічної документації мікроконтролера.
Нижче текст кількох сторінок (перед кожною вказано номер).

Цільовий пристрій: {target}.
{focus}
Документ може описувати кілька варіантів одразу (наприклад, значення "4/8/16/32K"
або "26/37/51/80 I/Os"). Порядок значень збігається з порядком варіантів
(пристроїв, об'ємів пам'яті або корпусів), які перелічені поруч. Обирай значення,
що відповідає цільовому пристрою. Для зіставлення використовуй позначення в назві
пристрою: літери й цифри в назві кодують об'єм пам'яті, корпус (кількість виводів)
і діапазон температур; розшифровку шукай у таблицях Device summary та Ordering
information цього ж документа. Значення інших варіантів не використовуй.
Якщо діапазон температур залежить від суфікса в назві (наприклад 6 або 7),
обирай значення для суфікса цільового пристрою.

Правила:
- Заповнюй тільки те, що явно сказано в тексті. Нічого не вигадуй.
- Якщо параметра немає: found=false, решта полів null.
- value це число, unit це одиниця (V, MHz, KB, C, bit, pcs).
- page це номер сторінки, evidence це ДОСЛІВНА коротка цитата з тексту.
- Пам'ять переводь у KB.
- Відповідай ТІЛЬКИ валідним JSON за схемою, без пояснень і без markdown.

Схема JSON:
{schema}

Текст:
{context}
"""

RETRY_CODES = {429, 500, 503}


def select_pages(pages: list[dict], top_n: int = 10, always_first: int = 2) -> list[dict]:
    """Відбір сторінок: різноманітність ключових слів + перші сторінки документа."""
    def score(p):
        t = p["text"].lower()
        distinct = sum(1 for k in KEYWORDS if k in t)
        total = sum(t.count(k) for k in KEYWORDS)
        return distinct * 10 + min(total, 20)  # частота має обмежений вплив

    first = pages[:always_first]
    rest = [p for p in pages if p not in first]
    best = sorted(rest, key=score, reverse=True)[: top_n - len(first)]
    return sorted(first + best, key=lambda p: p["page"])

LAST_MODEL = ""

def _model_name(model):
    provider = os.getenv("PROVIDER", "gemini")
    if provider == "gemini":
        return model or os.getenv("GEMINI_MODEL")
    if provider == "anthropic":
        return os.getenv("ANTHROPIC_MODEL")
    return os.getenv("OLLAMA_MODEL")

def call_llm(prompt: str, model: str | None = None) -> str:
    return get_provider().generate(prompt, json_mode=True, model=model)

def call_llm_retry(prompt: str, attempts: int = 4) -> str:
    """Повтори при 429/500/503; якщо модель не оживає, пробуємо запасну."""
    models = [None]  # None = основна модель з GEMINI_MODEL
    if os.getenv("PROVIDER", "gemini") == "gemini":
        models += [m.strip() for m in os.getenv("GEMINI_FALLBACK", "").split(",") if m.strip()]

    for model in models:
        delay = 5
        for i in range(attempts):
            try:
                text = call_llm(prompt, model)
                global LAST_MODEL
                LAST_MODEL = _model_name(model)
                print(f"Відповіла модель: {LAST_MODEL}")
                return text
            except Exception as e:
                code = getattr(e, "code", None) or getattr(e, "status_code", None)
                if code not in RETRY_CODES:
                    raise  # 404, 401 тощо показуємо одразу
                if i < attempts - 1:
                    print(f"[{model or 'основна'}] помилка {code}, повтор через {delay} с ({i + 1}/{attempts})")
                    time.sleep(delay)
                    delay *= 2
                else:
                    print(f"Модель {model or 'основна'} недоступна, пробую наступну")
    raise RuntimeError("Усі моделі перевантажені. Спробуй пізніше або змін PROVIDER у .env")


def clean_json(raw: str) -> str:
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
    return raw


def _norm(s: str) -> str:
    """Лишає тільки літери й цифри: ігнорує пробіли, |, тире, markdown."""
    return re.sub(r"[^0-9a-zа-яіїєґ]+", "", s.lower())

def _tokens(s: str) -> list[str]:
    """Слова й числа (з десятковою частиною) у нижньому регістрі."""
    return re.findall(r"\d+(?:[.,]\d+)?|[a-zа-яіїєґ]+", s.lower())


def _in_order(ev: list[str], page: list[str], slack: int = 6) -> bool:
    """Токени цитати мають іти на сторінці у тому ж порядку;
    між сусідніми допускається до `slack` зайвих токенів."""
    if not ev:
        return False
    for i, tok in enumerate(page):
        if tok != ev[0]:
            continue
        pos, ok = i, True
        for t in ev[1:]:
            window = page[pos + 1: pos + 2 + slack]
            if t in window:
                pos = pos + 1 + window.index(t)
            else:
                ok = False
                break
        if ok:
            return True
    return False

def _evidence_ok(evidence: str, page_tokens: list[str]) -> bool:
    """Кожен фрагмент цитати (між трикрапками) має знайтися на сторінці."""
    parts = [p for p in re.split(r"\.\.\.|…", evidence or "") if p.strip()]
    toks = [_tokens(p) for p in parts]
    toks = [t for t in toks if t]
    return bool(toks) and all(_in_order(t, page_tokens) for t in toks)

def verify_evidence(data: DatasheetData, pages: list[dict]) -> DatasheetData:
    """Якщо цитати немає в тексті сторінки, значення вважаємо недостовірним."""
    by_page = {p["page"]: _tokens(p["text"]) for p in pages}
    for name, field in data:
        if name == "device_name" or not field.found:
            continue
        if not _evidence_ok(field.evidence, by_page.get(field.page, [])):
            field.found = False
            field.evidence = f"[НЕ ПІДТВЕРДЖЕНО] {field.evidence}"
    return data


def extract(pages: list[dict], target: str, retries: int = 2,
            select: bool = True, focus: str = "", verify: bool = True) -> DatasheetData:
    chosen = select_pages(pages) if select else pages
    context = "\n\n".join(f"=== Сторінка {p['page']} ===\n{p['text']}" for p in chosen)
    schema = json.dumps(DatasheetData.model_json_schema(), ensure_ascii=False)
    prompt = PROMPT.format(schema=schema, context=context, target=target, focus=focus)

    last_error = None
    for _ in range(retries + 1):
        raw = call_llm_retry(prompt)  # помилки API піднімаються вгору
        try:
            data = DatasheetData.model_validate_json(clean_json(raw))
            return verify_evidence(data, chosen) if verify else data
        except (ValidationError, ValueError) as e:  # тільки поганий JSON
            last_error = e
            prompt += f"\n\nПопередня відповідь була некоректною: {e}. Виправ."
    raise RuntimeError(f"Модель не повернула валідний JSON: {last_error}")
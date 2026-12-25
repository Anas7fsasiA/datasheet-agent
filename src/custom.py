import re
from typing import Optional

from pydantic import BaseModel, ValidationError, field_validator

from src.agent import inspect_pdf
from src.doc_parser import parse_pages
from src.extractor import _evidence_ok, _tokens, call_llm_retry, clean_json
from src.table_extractor import render_page
from src.vision import ask_with_images


class Item(BaseModel):
    query: str
    found: bool = False
    value: Optional[str] = None
    unit: Optional[str] = None
    page: Optional[int] = None
    evidence: Optional[str] = None
    status: str = ""

    @field_validator("value", "evidence", mode="before")
    @classmethod
    def _to_text(cls, v):
        """Число стає рядком; керівні символи від неекранованих \\f, \\b, \\t, \\r
        у LaTeX (\\frac, \\beta, \\theta, \\rho) повертаються до вигляду слеш+літера."""
        if v is None:
            return None
        s = str(v)
        for bad, good in (("\x0c", "\\f"), ("\x08", "\\b"), ("\t", "\\t"), ("\r", "\\r")):
            s = s.replace(bad, good)
        return s


class CustomResult(BaseModel):
    items: list[Item]


PROMPT = """Ти витягуєш потрібну інформацію з технічного документа (українською або англійською).
{source}

Користувач шукає такі пункти:
{queries}

Для КОЖНОГО пункту поверни об'єкт з полями:
- query: пункт дослівно, як у списку;
- found: true або false;
- value: знайдене значення, формула або короткий текст; null, якщо не знайдено;
- unit: одиниця виміру або null;
- page: номер сторінки, де знайдено;
- evidence: {evidence_rule}

Правила:
- Нічого не вигадуй: якщо потрібного немає в наданих сторінках, found=false.
- Формули записуй у LaTeX між $...$.
- Формулу переписуй так, як вона надрукована, без спрощень і перетворень.
- У JSON кожен зворотний слеш записуй подвоєним.
- Відповідай ТІЛЬКИ валідним JSON виду {{"items": [...]}}, без пояснень.
{context}"""

ROT_PROMPT = ("Нижче чотири варіанти однієї сторінки з різними поворотами, пронумеровані 1, 2, 3, 4. "
              "У якому варіанті текст і таблиці стоять прямо й читаються звичайним чином "
              "(зліва направо, зверху вниз)? Відповідай однією цифрою: 1, 2, 3 або 4.")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower()).strip()


def parse_pages_spec(spec: str) -> list[int]:
    """'11-12' -> [11, 12]; '3,5,8-9' -> [3, 5, 8, 9]."""
    pages = []
    for part in spec.replace(" ", "").split(","):
        if not part:
            continue
        a, _, b = part.partition("-")
        pages += list(range(int(a), int(b or a) + 1))
    return sorted(set(pages))


def rank_by_queries(texts: list[str], queries: list[str]) -> list[int]:
    """Сторінки, де найбільше слів із запитів (за першими 5 літерами слова,
    щоб працювали відмінки: Вейбулла = Вейбулл)."""
    prefixes = set()
    for q in queries:
        for w in re.findall(r"[a-zа-яіїєґ0-9']{4,}", q.lower()):
            prefixes.add(w[:5])
    scored = []
    for i, t in enumerate(texts, start=1):
        low = t.lower()
        distinct = sum(1 for p in prefixes if p in low)
        total = sum(low.count(p) for p in prefixes)
        score = distinct * 10 + min(total, 20)
        if distinct:
            scored.append((score, i))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [p for _, p in scored]


KW_PROMPT = ("Для кожного пункту нижче напиши 3-5 англійських ключових слів або термінів, "
             "які можуть траплятися в технічному документі. "
             "Відповідай ТІЛЬКИ одним рядком слів через пробіл, без пояснень.\n{queries}")


def english_keywords(queries: list[str]) -> list[str]:
    """Переклад запитів на англійські ключові слова для пошуку сторінок."""
    try:
        raw = call_llm_retry(KW_PROMPT.format(queries="\n".join(queries)))
    except Exception:
        return []
    return re.findall(r"[a-z0-9']{4,}", raw.lower())


def auto_rotation(pdf_path: str, page: int) -> int:
    """Показує моделі 4 повороти сторінки й просить вибрати той, де текст прямий."""
    angles = (0, 90, 180, 270)
    images = [(f"Варіант {i}:", render_page(pdf_path, page, dpi=60, rotate_cw=rot))
              for i, rot in enumerate(angles, start=1)]
    raw = ask_with_images(ROT_PROMPT, images, json_mode=False)
    m = re.search(r"[1-4]", raw)
    if not m:
        print(f"  автоповорот: незрозуміла відповідь моделі {raw!r}, беру 0°")
        return 0
    return angles[int(m.group(0)) - 1]


def _align(items: list[Item], queries: list[str]) -> list[Item]:
    by_q = {_norm(i.query): i for i in items}
    out = []
    for idx, q in enumerate(queries):
        item = by_q.get(_norm(q))
        if item is None and len(items) == len(queries):
            item = items[idx]
        item = item or Item(query=q)
        item.query = q
        out.append(item)
    return out


def _ask_items(prompt: str, images=None, retries: int = 2) -> list[Item]:
    last = None
    for _ in range(retries + 1):
        raw = ask_with_images(prompt, images) if images else call_llm_retry(prompt)
        try:
            return CustomResult.model_validate_json(clean_json(raw)).items
        except (ValidationError, ValueError) as e:
            last = e
            prompt += (f"\n\nПопередня відповідь не розібралась як JSON: {e}. "
                       "Виправ: подвоюй зворотні слеші.")
    raise RuntimeError(f"Модель не повернула валідний JSON: {last}")


def _rank(item: Item) -> int:
    if item.found:
        return 2
    return 1 if item.value else 0


def run_custom(pdf_path: str, queries: list[str], pages: list[int] | None = None,
               vision: bool | None = None, rotate: int | None = None,
               per_round: int = 8, max_rounds: int = 2, log=print) -> dict:
    trace = []

    def note(msg):
        trace.append(msg)
        log(msg)

    queries = [q.strip() for q in queries if q.strip()]
    n_pages, kind, texts = inspect_pdf(pdf_path)
    note(f"Огляд: {n_pages} стор., тип: "
         f"{'текстовий' if kind == 'text' else 'скан (немає текстового шару)'}")

    if kind == "scan":
        vision = True
        if not pages:
            if n_pages <= per_round:
                # невеликий скан читаємо цілком: пошук сторінок за текстом неможливий
                pages = list(range(1, n_pages + 1))
                note(f"Скан без текстового шару: читаю всі {n_pages} стор. як зображення")
            else:
                note(f"Великий скан (понад {per_round} стор.): тексту для пошуку сторінок "
                     "немає. Вкажіть сторінки (наприклад 11-12), де шукати.")
                return {"items": [], "trace": trace, "kind": kind, "pages_read": []}
    elif vision is None:
        vision = False
    note("Режим читання: " + ("зображення сторінок (модель із зором)" if vision
                              else "текст сторінок"))

    ranked = rank_by_queries(texts, queries) if kind == "text" else []
    if kind == "text" and not pages and not ranked:
        kws = english_keywords(queries)
        if kws:
            note("Сторінки за словами запиту не знайдено, шукаю за англійськими "
                 "ключовими словами: " + " ".join(kws[:10]))
            ranked = rank_by_queries(texts, queries + [" ".join(kws)])
    if kind == "text" and not pages and not ranked:
        # запасний варіант: перші сторінки документа
        ranked = list(range(1, min(n_pages, per_round) + 1))
        note("Збігів за словами запиту не знайдено, читаю перші сторінки документа")
    final: list[Item] | None = None
    read: list[int] = []
    rotations: dict[int, int] = {}
    rounds = 1 if pages else max_rounds

    for rnd in range(1, rounds + 1):
        if pages:
            batch = [p for p in pages if 1 <= p <= n_pages]
        else:
            batch = [p for p in ranked if p not in read][:per_round]
        batch = sorted(batch)
        if not batch:
            note(f"Раунд {rnd}: нових сторінок для читання немає")
            break
        note(f"Раунд {rnd}: читаю сторінки {batch}")
        read += batch

        listing = "\n".join(f"{i}. {q}" for i, q in enumerate(queries, start=1))
        if vision:
            images = []
            for p in batch:
                if rotate is not None:
                    rot = rotate
                elif kind == "scan":
                    rot = auto_rotation(pdf_path, p)
                else:
                    rot = 0
                rotations[p] = rot
                images.append((f"Сторінка {p}:", render_page(pdf_path, p, rotate_cw=rot)))
            if kind == "scan" and rotate is None:
                note(f"Автоповорот сторінок: {rotations}")
            prompt = PROMPT.format(
                source="Нижче зображення сторінок; перед кожним вказано номер сторінки.",
                queries=listing, context="",
                evidence_rule="короткий фрагмент, який ти прочитав на зображенні")
            items = _align(_ask_items(prompt, images), queries)
            for it in items:
                if it.found:
                    it.status = "з зображення, перевірте вручну"
        else:
            read_pages = parse_pages(pdf_path, batch)
            context = "\n\n".join(f"=== Сторінка {p['page']} ===\n{p['text']}"
                                  for p in read_pages)
            prompt = PROMPT.format(
                source="Нижче текст сторінок; перед кожною вказано її номер.",
                queries=listing, context="Текст:\n" + context,
                evidence_rule="ДОСЛІВНА коротка цитата з тексту")
            items = _align(_ask_items(prompt), queries)
            toks = {p["page"]: _tokens(p["text"]) for p in read_pages}
            for it in items:
                if it.found and not _evidence_ok(it.evidence, toks.get(it.page, [])):
                    it.found = False
                    it.status = "не підтверджено"
                    it.evidence = f"[НЕ ПІДТВЕРДЖЕНО] {it.evidence}"
                elif it.found:
                    it.status = "знайдено"

        if final is None:
            final = items
        else:
            final = [new if _rank(new) > _rank(old) else old
                     for old, new in zip(final, items)]
        miss = [i.query for i in final if _rank(i) < 2]
        note(f"Раунд {rnd}: знайдено {len(final) - len(miss)} з {len(final)}")
        if not miss or pages:
            break

    for it in final or []:
        if not it.status:
            it.status = "не знайдено"
    return {"items": final or [], "trace": trace, "kind": kind, "pages_read": sorted(read)}
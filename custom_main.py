import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from src import extractor, vision
from src.custom import parse_pages_spec, run_custom

load_dotenv()

ap = argparse.ArgumentParser()
ap.add_argument("pdf")
ap.add_argument("--q", action="append", required=True,
                help="що шукати (можна вказати кілька разів)")
ap.add_argument("--pages", help="наприклад 11-12; обов'язково для сканів")
ap.add_argument("--vision", action="store_true",
                help="читати зображення сторінок (краще для формул)")
ap.add_argument("--rotate", type=int, choices=[0, 90, 180, 270],
                help="поворот у градусах; для сканів за замовчуванням визначається автоматично")
args = ap.parse_args()

pages = parse_pages_spec(args.pages) if args.pages else None
res = run_custom(args.pdf, args.q, pages=pages,
                 vision=True if args.vision else None, rotate=args.rotate)

lines = ["| Пункт | Значення | Сторінка | Статус |", "| --- | --- | --- | --- |"]
for it in res["items"]:
    value = (it.value or "—").replace("|", "\\|").replace("\n", " ")
    lines.append(f"| {it.query} | {value} {it.unit or ''} | {it.page or '—'} | {it.status} |")
md = "\n".join(lines)
print("\n" + md)

out = Path("data/custom")
out.mkdir(parents=True, exist_ok=True)
stem = Path(args.pdf).stem
(out / f"{stem}.md").write_text(md, encoding="utf-8")
(out / f"{stem}.json").write_text(json.dumps({
    "model": vision.LAST_MODEL or extractor.LAST_MODEL,
    "pages_read": res["pages_read"], "trace": res["trace"],
    "items": [i.model_dump() for i in res["items"]],
}, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\nЗбережено: data/custom/{stem}.md")
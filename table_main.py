import re
import sys
from pathlib import Path

from src.table_extractor import extract_table, render_page

if len(sys.argv) < 3:
    print("Використання: python table_main.py <pdf> <сторінка або діапазон> [поворот]")
    print("Приклад:      python table_main.py data/pdf/dstu2862.pdf 11-12 90")
    sys.exit()

pdf, spec = sys.argv[1], sys.argv[2]
rotate = int(sys.argv[3]) if len(sys.argv) > 3 else 0

m = re.fullmatch(r"(\d+)(?:-(\d+))?", spec)
if not m:
    sys.exit("Сторінка має бути числом або діапазоном, наприклад 11 або 11-12")
first = int(m.group(1))
last = int(m.group(2) or first)

out = Path("data/tables")
out.mkdir(parents=True, exist_ok=True)
stem = Path(pdf).stem

results = []
for page in range(first, last + 1):
    # зберігаємо картинку, яку бачить модель, щоб можна було перевірити
    (out / f"{stem}_p{page}.png").write_bytes(render_page(pdf, page, rotate_cw=rotate))

    extra = ""
    if page > first:
        extra = ("Це продовження таблиці з попередньої сторінки: збережи заголовки "
                 "стовпців як є і не повторюй заголовок таблиці.")
    print(f"Сторінка {page} ...")
    results.append(extract_table(pdf, page, rotate_cw=rotate, extra=extra))

md = "\n\n".join(results)
target = out / f"{stem}_p{spec}.md"
target.write_text(md, encoding="utf-8")
print(md)
print(f"\nЗбережено: {target}")
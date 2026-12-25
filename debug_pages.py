import json
import re
import sys

from src.extractor import select_pages

name, pattern = sys.argv[1], sys.argv[2]

with open(f"data/parsed/{name}.json", encoding="utf-8") as f:
    pages = json.load(f)

chosen = {p["page"] for p in select_pages(pages)}
print("Розпарсено сторінок:", len(pages))
print("Вибрані сторінки:", sorted(chosen))
print()

rx = re.compile(pattern, re.I)
for p in pages:
    hits = list(rx.finditer(p["text"]))
    if not hits:
        continue
    mark = "ВИБРАНА" if p["page"] in chosen else "не вибрана"
    print(f"стор. {p['page']:>3}  збігів: {len(hits):>2}  {mark}")
    for m in hits[:2]:
        s = max(0, m.start() - 70)
        e = min(len(p["text"]), m.end() + 70)
        print("      ...", p["text"][s:e].replace("\n", " "), "...")
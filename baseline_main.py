import sys
from pathlib import Path

from src.baseline import extract_by_rules

if len(sys.argv) < 2:
    print("Використання: python baseline_main.py <pdf> [<pdf> ...]")
    sys.exit()

out = Path("data/results")
out.mkdir(parents=True, exist_ok=True)
for pdf in sys.argv[1:]:
    data = extract_by_rules(pdf)
    path = out / f"{Path(pdf).stem}__regex.json"
    path.write_text(data.model_dump_json(indent=2, ensure_ascii=False), encoding="utf-8")
    found = sum(1 for n, f in data if n != "device_name" and f.found)
    print(f"{Path(pdf).name}: знайдено {found} з 10, збережено {path}")
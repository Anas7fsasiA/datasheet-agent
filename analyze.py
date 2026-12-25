import json
import sys
from pathlib import Path

from evaluate import classify

tag = sys.argv[1]
base = Path("data/experiments") / tag

for run_dir in sorted(base.glob("run*")):
    for res_file in sorted(run_dir.glob("*__*.json")):
        if res_file.name.endswith(".meta.json"):
            continue
        stem = res_file.name.split("__")[0]
        truth = json.loads(Path(f"data/truth/{stem}.json").read_text(encoding="utf-8"))
        result = json.loads(res_file.read_text(encoding="utf-8"))
        for field, expected in truth.items():
            status, got = classify(result[field], expected)
            if status != "OK":
                r = result[field]
                print(f"{run_dir.name} {stem} {field}: {status}, "
                      f"еталон={expected}, агент={got}, стор.={r.get('page')}")
                print(f"     цитата: {r.get('evidence')}")
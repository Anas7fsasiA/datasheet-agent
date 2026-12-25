import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from src import extractor
from src.agent_graph import run_agent

load_dotenv()

if len(sys.argv) < 3:
    print("Використання: python agent_main.py <pdf> <цільовий_пристрій>")
    sys.exit()

pdf, target = sys.argv[1], sys.argv[2]
res = run_agent(pdf, target)
if res["data"] is None:
    sys.exit()

out = Path("data/results")
out.mkdir(parents=True, exist_ok=True)
path = out / f"{Path(pdf).stem}__agent.json"
path.write_text(res["data"].model_dump_json(indent=2, ensure_ascii=False), encoding="utf-8")
path.with_suffix(".trace.json").write_text(json.dumps(
    {"model": extractor.LAST_MODEL, "pages_read": res["pages_read"], "trace": res["trace"]},
    ensure_ascii=False, indent=2), encoding="utf-8")
print("Збережено:", path)
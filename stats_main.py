"""Виклики моделі, час і якість агента з одним та двома раундами."""
import csv
import tempfile
import time
import json
from pathlib import Path

from evaluate import FIELDS, classify
from src import doc_parser, extractor
from src.agent_graph import run_agent

DOCS = {
    "atmega2560": "ATmega2560", "atmega328p": "ATmega328P", "attiny85": "ATtiny85",
    "esp32": "ESP32-D0WD", "msp430g2553": "MSP430G2553", "nrf52840": "nRF52840",
    "pic16f877a": "PIC16F877A", "rp2040": "RP2040", "stm32f103rbt7": "STM32F103RBT7",
}

calls = {"n": 0}
original = extractor.call_llm


def counted(prompt, model=None):
    calls["n"] += 1
    return original(prompt, model)


extractor.call_llm = counted

out = Path("data/experiments")
out.mkdir(parents=True, exist_ok=True)
rows = []
for rounds in (1, 2):
    for stem, target in DOCS.items():
        truth = json.loads(Path(f"data/truth/{stem}.json").read_text(encoding="utf-8"))
        calls["n"] = 0
        print(f"[раундів: {rounds}] {stem} ...")
        with tempfile.TemporaryDirectory() as tmp:     # без кешу: чесний час
            doc_parser.PARSED_DIR = Path(tmp)
            start = time.time()
            try:
                res = run_agent(f"data/pdf/{stem}.pdf", target,
                                max_rounds=rounds, log=lambda m: None)
            except Exception as e:
                print("   помилка:", e)
                continue
            seconds = round(time.time() - start, 1)
        data = res["data"].model_dump()
        fields = [f for f in FIELDS if f in truth]
        ok = sum(classify(data[f], truth[f])[0] == "OK" for f in fields)
        rows.append({"rounds": rounds, "doc": stem, "ok": ok, "total": len(fields),
                     "calls": calls["n"], "pages": len(res["pages_read"]),
                     "seconds": seconds, "model": extractor.LAST_MODEL})
        print("  ", rows[-1])
        with open(out / "stats.csv", "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

for rounds in (1, 2):
    part = [r for r in rows if r["rounds"] == rounds]
    if part:
        ok, total = sum(r["ok"] for r in part), sum(r["total"] for r in part)
        print(f"Раундів {rounds}: документів {len(part)}, правильно {ok}/{total} "
              f"({ok / total:.0%}), викликів на документ "
              f"{sum(r['calls'] for r in part) / len(part):.1f}, "
              f"час {sum(r['seconds'] for r in part) / len(part):.0f} с")
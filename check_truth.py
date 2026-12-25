"""Збирає з даташитів фрагменти зі сторінками для перевірки еталона."""
import json
import re
from pathlib import Path

import pymupdf

KEYS = {
    "supply_voltage": r"(operating|supply) voltage|\bV(CC|DD)\b[^\n]{0,40}\d",
    "max_clock_frequency": r"\d+\s*MHz",
    "flash_memory": r"flash",
    "sram": r"\bSRAM\b|data memory",
    "eeprom": r"EEPROM",
    "operating_temp": r"-\s?40[^\n]{0,30}(85|105|125)|temperature range",
    "gpio_count": r"I/O (lines|pins)|\d+\s*(GPIOs?|I/Os?)\b",
    "adc_resolution": r"\d+[- ]bit[^\n]{0,40}(ADC|A/D|analog)",
}

out = []
for truth_file in sorted(Path("data/truth").glob("*.json")):
    stem = truth_file.stem
    truth = json.loads(truth_file.read_text(encoding="utf-8"))
    doc = pymupdf.open(f"data/pdf/{stem}.pdf")
    pages = [" ".join(p.get_text().replace("\u2212", "-").replace("\u2013", "-").split())
             for p in doc]
    out.append(f"\n===== {stem} =====\nЕТАЛОН: {json.dumps(truth)}")
    for name, pattern in KEYS.items():
        found = 0
        for number, text in enumerate(pages, start=1):
            m = re.search(pattern, text, re.I)
            if m:
                piece = text[max(0, m.start() - 80): m.end() + 100]
                out.append(f"[{name}] с.{number}: {piece}")
                found += 1
                if found == 4:
                    break
    doc.close()

Path("data/check.txt").write_text("\n".join(out), encoding="utf-8")
print("Готово: data/check.txt")
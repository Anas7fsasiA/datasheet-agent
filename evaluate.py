import json
import os
import sys
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

FIELDS = [
    "supply_voltage_min", "supply_voltage_max", "max_clock_frequency",
    "flash_memory", "sram", "eeprom", "operating_temp_min",
    "operating_temp_max", "gpio_count", "adc_resolution",
]


def same(a, b) -> bool:
    return a is not None and abs(a - b) <= max(1e-6, 0.03 * abs(b))


def classify(r: dict, exp):
    """Повертає (статус, значення агента)."""
    rejected = (not r["found"]) and (r.get("evidence") or "").startswith("[НЕ ПІДТВЕРДЖЕНО]")
    if exp is None:
        return ("OK", None) if not r["found"] else ("FALSE_POS", r["value"])
    if r["found"]:
        return ("OK" if same(r["value"], exp) else "WRONG"), r["value"]
    if rejected:
        return ("REJ_OK" if same(r["value"], exp) else "REJ_BAD"), r["value"]
    return "MISSING", None


def main():
    provider = sys.argv[1] if len(sys.argv) > 1 else os.getenv("PROVIDER", "gemini")
    truth_dir, res_dir = Path("data/truth"), Path("data/results")
    total = defaultdict(int)
    print(f"Провайдер: {provider}\n")

    for truth_file in sorted(truth_dir.glob("*.json")):
        res_file = res_dir / f"{truth_file.stem}__{provider}.json"
        if not res_file.exists():
            print(f"[пропуск] немає результату для {truth_file.stem}")
            continue
        truth = json.loads(truth_file.read_text(encoding="utf-8"))
        result = json.loads(res_file.read_text(encoding="utf-8"))

        print(f"=== {truth_file.stem} ===")
        print(f"{'поле':<22}{'еталон':>10}{'агент':>10}  статус")
        local = defaultdict(int)
        for f in FIELDS:
            if f not in truth:
                continue
            status, got = classify(result[f], truth[f])
            print(f"{f:<22}{str(truth[f]):>10}{str(got):>10}  {status}")
            local[status] += 1
            local["total"] += 1
            if truth[f] is not None:
                local["present"] += 1
                if status == "OK":
                    local["TP"] += 1
        print(f"Точність: {local['OK']}/{local['total']} = {local['OK'] / local['total']:.0%}\n")
        for k, v in local.items():
            total[k] += v

    n = total["total"]
    if n:
        tp = total["TP"]
        fp = total["WRONG"] + total["FALSE_POS"]
        if tp + fp and total["present"]:
            print(f"Precision: {tp / (tp + fp):.0%}")
            print(f"Recall: {tp / total['present']:.0%}")
        print("=== ПІДСУМОК ===")
        print(f"Усього полів:                    {n}")
        print(f"Правильно (OK):                  {total['OK']} ({total['OK'] / n:.0%})")
        print(f"Неправильно (WRONG):             {total['WRONG']}")
        print(f"Не знайдено (MISSING):           {total['MISSING']}")
        print(f"Вигадано (FALSE_POS):            {total['FALSE_POS']}")
        print(f"Відхилено верифікатором, значення вірне (REJ_OK):  {total['REJ_OK']}")
        print(f"Відхилено верифікатором, значення хибне (REJ_BAD): {total['REJ_BAD']}")
        lenient = (total['OK'] + total['REJ_OK']) / n
        print(f"Точність, якби верифікатора не було: {lenient:.0%}")


if __name__ == "__main__":
    main()
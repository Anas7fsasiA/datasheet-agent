import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from src import extractor
from src.doc_parser import parse_pdf
from src.extractor import extract
load_dotenv()


def main():
    if len(sys.argv) < 3:
        print("Використання: python main.py <pdf> <цільовий_пристрій> [макс_сторінок]")
        print("Приклад:      python main.py data/pdf/atmega328p.pdf ATmega328P")
        return

    pdf_path, target = sys.argv[1], sys.argv[2]
    max_pages = int(sys.argv[3]) if len(sys.argv) > 3 else None
    provider = os.getenv("PROVIDER", "gemini")

    print(f"Парсинг {pdf_path} ...")
    pages = parse_pdf(pdf_path, max_pages=max_pages)
    print(f"Сторінок: {len(pages)}")

    print(f"Витягування даних ({provider}) ...")
    data = extract(pages, target=target)

    out_dir = Path("data/results")
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{Path(pdf_path).stem}__{provider}.json"
    out.write_text(data.model_dump_json(indent=2, ensure_ascii=False), encoding="utf-8")
    meta = {"model": extractor.LAST_MODEL, "provider": provider,
            "pdf": pdf_path, "target": target, "max_pages": max_pages}
    out.with_suffix(".meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Збережено: {out}")


if __name__ == "__main__":
    main()
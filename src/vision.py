import os
import time

from dotenv import load_dotenv
from src.extractor import RETRY_CODES
from src.providers import get_provider

load_dotenv()
LAST_MODEL = ""


def ask_with_images(prompt: str, images: list[tuple[str, bytes]],
                    json_mode: bool = True, attempts: int = 4) -> str:
    """images: список (підпис, png). Повтори при 429/500/503 і запасні моделі."""
    global LAST_MODEL
    provider = os.getenv("PROVIDER", "gemini")
    models = [None]
    if provider == "gemini":
        models += [m.strip() for m in os.getenv("GEMINI_FALLBACK", "").split(",") if m.strip()]

    for model in models:
        delay = 5
        for i in range(attempts):
            try:
                text = get_provider().generate(prompt, images, json_mode, model)
                LAST_MODEL = (model or os.getenv("GEMINI_MODEL")) if provider == "gemini" \
                    else os.getenv("ANTHROPIC_MODEL")
                return text
            except Exception as e:
                code = getattr(e, "code", None) or getattr(e, "status_code", None)
                if code not in RETRY_CODES:
                    raise
                if i < attempts - 1:
                    print(f"помилка {code}, повтор через {delay} с")
                    time.sleep(delay)
                    delay *= 2
    raise RuntimeError("Усі моделі перевантажені, спробуй пізніше")
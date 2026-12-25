"""Єдиний інтерфейс доступу до мовних моделей і три його реалізації."""
import base64
import os
from abc import ABC, abstractmethod

import requests
from dotenv import load_dotenv

load_dotenv()

Images = list[tuple[str, bytes]]        # (підпис, зображення PNG)


class LLMProvider(ABC):
    """Інтерфейс провайдера мовної моделі."""

    model_env: str                       # змінна середовища з назвою моделі

    def model_name(self) -> str | None:
        return os.getenv(self.model_env)

    @abstractmethod
    def generate(self, prompt: str, images: Images | None = None,
                 json_mode: bool = True, model: str | None = None) -> str:
        """Надсилає запит і повертає текст відповіді."""


class GeminiProvider(LLMProvider):
    model_env = "GEMINI_MODEL"

    def generate(self, prompt, images=None, json_mode=True, model=None):
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
        parts = []
        for label, png in images or []:
            if label:
                parts.append(label)
            parts.append(types.Part.from_bytes(data=png, mime_type="image/png"))
        parts.append(prompt)

        config = {"temperature": 0}
        if json_mode:
            config["response_mime_type"] = "application/json"

        resp = client.models.generate_content(
            model=model or self.model_name(),
            contents=parts if images else prompt,
            config=config)
        return resp.text


class ClaudeProvider(LLMProvider):
    model_env = "ANTHROPIC_MODEL"

    def generate(self, prompt, images=None, json_mode=True, model=None):
        import anthropic

        client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        content = prompt
        if images:
            content = []
            for label, png in images:
                if label:
                    content.append({"type": "text", "text": label})
                content.append({"type": "image", "source": {
                    "type": "base64", "media_type": "image/png",
                    "data": base64.b64encode(png).decode()}})
            content.append({"type": "text", "text": prompt})

        resp = client.messages.create(
            model=model or self.model_name(), max_tokens=4000, temperature=0,
            messages=[{"role": "user", "content": content}])
        return resp.content[0].text


class OllamaProvider(LLMProvider):
    model_env = "OLLAMA_MODEL"
    url = "http://localhost:11434/api/chat"

    def generate(self, prompt, images=None, json_mode=True, model=None):
        if images:
            raise ValueError("Для зображень потрібен PROVIDER=gemini або anthropic")
        payload = {
            "model": model or self.model_name(),
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "options": {"temperature": 0},
        }
        if json_mode:
            payload["format"] = "json"
        r = requests.post(self.url, json=payload, timeout=600)
        return r.json()["message"]["content"]


PROVIDERS: dict[str, type[LLMProvider]] = {
    "gemini": GeminiProvider,
    "anthropic": ClaudeProvider,
    "ollama": OllamaProvider,
}


def get_provider() -> LLMProvider:
    """Створює провайдера за змінною середовища PROVIDER."""
    name = os.getenv("PROVIDER", "gemini")
    if name not in PROVIDERS:
        raise ValueError(f"Невідомий PROVIDER: {name}")
    return PROVIDERS[name]()
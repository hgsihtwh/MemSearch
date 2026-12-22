"""Клиент языковой модели для описаний (MEM-47) и названий тем (MEM-48).

Любая модель с OpenAI-совместимым API агрегатора (решение 9 — Kimi; проверены Qwen 3.7 Plus
и 3.8 Flash через routerai.ru, research/summaries/README.md). Модель и адрес
задаются настройками окружения, поэтому Kimi меняется на DeepSeek или Qwen без правки кода:

    MEMSEARCH_LLM_BASE_URL   например https://<агрегатор>/v1
    MEMSEARCH_LLM_API_KEY    ключ агрегатора (не хранить в репозитории)
    MEMSEARCH_LLM_MODEL      имя модели у агрегатора, например moonshotai/kimi-k2
    MEMSEARCH_LLM_PRICE_IN   ₽ за 1 млн входных токенов (для подсчёта стоимости, необязательно)
    MEMSEARCH_LLM_PRICE_OUT  ₽ за 1 млн выходных токенов
    MEMSEARCH_LLM_REASONING  off — выключить «размышления» у моделей, которые думают перед
                             ответом (Qwen 3.7+ на routerai.ru): иначе каждый запрос
                             оплачивается как max_tokens токенов размышлений и идёт ~30 с

Без внешних зависимостей (urllib). Повторяет запрос при 429/5xx, сетевых ошибках и ответе
не в JSON. Любой сбой модели — ``RuntimeError``: на это рассчитывает ``ml.pipeline``.
"""

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field


@dataclass
class Usage:
    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def cost_rub(self, price_in, price_out):
        return (self.prompt_tokens * price_in + self.completion_tokens * price_out) / 1_000_000


@dataclass
class LLMClient:
    base_url: str
    api_key: str
    model: str
    temperature: float = 0.2
    max_tokens: int = 500
    timeout: float = 60.0
    retries: int = 4
    price_in: float = 0.0
    price_out: float = 0.0
    reasoning: bool = True
    usage: Usage = field(default_factory=Usage)

    @classmethod
    def from_env(cls, environ=os.environ):
        """Клиент из переменных окружения или None, если модель не настроена."""
        base, key, model = (
            environ.get("MEMSEARCH_LLM_BASE_URL"),
            environ.get("MEMSEARCH_LLM_API_KEY"),
            environ.get("MEMSEARCH_LLM_MODEL"),
        )
        if not (base and key and model):
            return None
        return cls(
            base_url=base.rstrip("/"),
            api_key=key,
            model=model,
            price_in=float(environ.get("MEMSEARCH_LLM_PRICE_IN") or 0),
            price_out=float(environ.get("MEMSEARCH_LLM_PRICE_OUT") or 0),
            reasoning=(environ.get("MEMSEARCH_LLM_REASONING") or "").lower() != "off",
        )

    def __call__(self, system, user):
        return self.chat([{"role": "system", "content": system}, {"role": "user", "content": user}])

    def chat(self, messages):
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        if not self.reasoning:
            payload["reasoning"] = {"enabled": False}
        body = json.dumps(payload).encode()
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )
        delay, data = 2.0, None
        for attempt in range(self.retries + 1):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    data = json.loads(response.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                if exc.code not in (429, 500, 502, 503, 504) or attempt == self.retries:
                    raise RuntimeError(f"LLM HTTP {exc.code}") from exc
            # OSError — URLError, таймаут и обрыв соединения; ValueError — ответ не JSON.
            except (OSError, http.client.HTTPException, ValueError) as exc:
                if attempt == self.retries:
                    raise RuntimeError("LLM unavailable") from exc
            time.sleep(delay)
            delay *= 2
        if not isinstance(data, dict):
            raise RuntimeError("LLM returned an unexpected answer")
        usage = data.get("usage") or {}
        self.usage.requests += 1
        self.usage.prompt_tokens += int(usage.get("prompt_tokens") or 0)
        self.usage.completion_tokens += int(usage.get("completion_tokens") or 0)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("LLM returned an unexpected answer") from exc
        if data["choices"][0].get("finish_reason") == "length":
            raise RuntimeError("LLM answer was cut off by max_tokens")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("LLM returned an empty answer")
        return content.strip()

    def cost_rub(self):
        return self.usage.cost_rub(self.price_in, self.price_out)

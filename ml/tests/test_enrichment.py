import io
import json
import urllib.error
from email.message import Message

import pytest

from ml import llm as llm_module
from ml.enrichment_db import match_topics
from ml.llm import LLMClient
from ml.summarize import build_prompt, normalize, summarize


def test_match_topics_keeps_ids_of_similar_topics_only():
    old = {10: {1, 2, 3, 4}, 11: {5, 6}, 12: {7, 8, 9}}
    new = {0: {1, 2, 3}, 1: {5, 6, 20, 21, 22}, 2: {7, 8, 9}}
    assert match_topics(old, new) == {0: 10, 2: 12}


def test_match_topics_is_one_to_one():
    assert match_topics({1: {1, 2}}, {0: {1, 2}, 1: {1, 2}}) == {0: 1}


def test_summary_prompt_and_normalization():
    assert build_prompt("#fyp", "", None) is None
    prompt = build_prompt("Рецепт сырников #пп", None, "300 г творога")
    assert prompt is not None
    assert "Рецепт сырников" in prompt and "#пп" not in prompt
    assert "Речи в ролике нет" in prompt
    answer = 'Описание: «Автор показывает рецепт. Нужен творог. Жарить пять минут. Подавать."'
    assert normalize(answer) == "Автор показывает рецепт. Нужен творог. Жарить пять минут."
    assert len(normalize("слово " * 200) or "") <= 401
    assert normalize("  ") is None


def test_summarize_calls_llm_only_when_there_is_input():
    calls = []

    def fake(system, user):
        calls.append(user)
        return "Ролик о тренировке ягодиц. #спорт"

    assert summarize(fake, "#fyp") is None and not calls
    assert summarize(fake, "Тренировка", "делаем мостик") == "Ролик о тренировке ягодиц."


def test_llm_client_from_env_and_retry(monkeypatch):
    assert LLMClient.from_env({}) is None
    client = LLMClient.from_env(
        {
            "MEMSEARCH_LLM_BASE_URL": "https://example.test/v1/",
            "MEMSEARCH_LLM_API_KEY": "k",
            "MEMSEARCH_LLM_MODEL": "kimi",
            "MEMSEARCH_LLM_PRICE_IN": "100",
            "MEMSEARCH_LLM_PRICE_OUT": "400",
        }
    )
    assert client is not None
    attempts = []

    def fake_urlopen(request, timeout):
        attempts.append(request.full_url)
        if len(attempts) == 1:
            raise urllib.error.HTTPError(request.full_url, 429, "slow down", Message(), None)
        body = {
            "choices": [{"message": {"content": " Тема "}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 10},
        }
        return io.BytesIO(json.dumps(body).encode())

    monkeypatch.setattr(llm_module.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(llm_module.time, "sleep", lambda s: None)
    assert client("s", "u") == "Тема"
    assert attempts == ["https://example.test/v1/chat/completions"] * 2
    assert client.cost_rub() == pytest.approx((1000 * 100 + 10 * 400) / 1e6)

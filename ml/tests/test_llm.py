import http.client
import json

import pytest

from ml import llm as llm_module
from ml.llm import LLMClient


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


def run(monkeypatch, environ):
    sent = []

    def fake_urlopen(request, timeout):
        sent.append(json.loads(request.data))
        return FakeResponse(
            {
                "choices": [{"message": {"content": " Ответ. "}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            }
        )

    monkeypatch.setattr(llm_module.urllib.request, "urlopen", fake_urlopen)
    client = LLMClient.from_env(environ)
    assert client is not None
    return client, client("system", "user"), sent[0]


ENV = {
    "MEMSEARCH_LLM_BASE_URL": "https://example.test/v1/",
    "MEMSEARCH_LLM_API_KEY": "k",
    "MEMSEARCH_LLM_MODEL": "qwen/qwen3.7-plus",
    "MEMSEARCH_LLM_PRICE_IN": "35",
    "MEMSEARCH_LLM_PRICE_OUT": "140",
}


def test_from_env_requires_all_settings():
    assert LLMClient.from_env({"MEMSEARCH_LLM_BASE_URL": "x"}) is None


def test_reasoning_is_left_to_the_model_by_default(monkeypatch):
    client, answer, body = run(monkeypatch, ENV)
    assert answer == "Ответ." and "reasoning" not in body
    assert client.base_url == "https://example.test/v1"
    assert round(client.cost_rub(), 6) == round((10 * 35 + 5 * 140) / 1_000_000, 6)


def test_reasoning_off_is_sent(monkeypatch):
    _, _, body = run(monkeypatch, {**ENV, "MEMSEARCH_LLM_REASONING": "off"})
    assert body["reasoning"] == {"enabled": False}


@pytest.mark.parametrize(
    "failure",
    [
        http.client.RemoteDisconnected("closed"),
        b"<html>502</html>",
        b'{"error": {}}',
        b"[]",
        b'{"choices": [{"finish_reason": "length", "message": {"content": "cut"}}]}',
    ],
)
def test_any_model_failure_is_runtime_error(monkeypatch, failure):
    class Raw(FakeResponse):
        def read(self):
            return self.payload

    def fake_urlopen(request, timeout):
        if isinstance(failure, Exception):
            raise failure
        return Raw(failure)

    monkeypatch.setattr(llm_module.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(RuntimeError):
        LLMClient("https://example.test", "k", "m", retries=0)("system", "user")

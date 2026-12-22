"""Краткое описание ролика (MEM-47): 1–3 предложения от языковой модели (Kimi по решению 9, проверен Qwen).

Модель получает подпись (название + описание), текст в кадре (OCR, MEM-58) и
транскрипт с пометкой, что это автоматическое распознавание. Промпт запрещает
додумывать: описывать только то, что есть во входных данных. Ролик без речи и без
текста в кадре описывается по подписи; если нет ничего — описание не создаётся
(``None``), чтобы не выдумывать.

Ответ модели нормализуется: убираются кавычки и префиксы вида «Описание:», длина
ограничивается тремя предложениями и ``MAX_CHARS`` символами.

Клиент — ``ml.llm.LLMClient`` (модель и адрес API задаются настройкой).
"""

import re

MAX_INPUT_CHARS = 6000
MAX_CHARS = 400
MAX_SENTENCES = 3

SYSTEM = (
    "Ты пишешь краткие описания коротких видео (TikTok, VK Клипы) для поиска в личной "
    "коллекции. Опиши, о чём ролик, в 1–3 предложениях на русском, нейтрально, в третьем "
    "лице, без эмодзи, хештегов и оценок. Используй ТОЛЬКО факты из входных данных: не "
    "добавляй имена, места, цифры и события, которых там нет. Распознанная речь может "
    "содержать ошибки — не цитируй явные ошибки распознавания. Если из данных ясен жанр "
    "(стендап, песня, рецепт, распаковка), назови его. Если есть только подпись, перескажи её "
    "кратко и не объясняй, что автор имел в виду. Ответь только описанием."
)

_HASHTAGS = re.compile(r"#[\wа-яё]+", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_PREFIX = re.compile(r"^(?:краткое\s+)?описание\s*:\s*", re.IGNORECASE)


def _clean(text):
    text = _HASHTAGS.sub(" ", text or "")
    text = re.sub(r"^Clip by @\S+$", "", text.strip())
    return re.sub(r"\s+", " ", text).strip()


def build_prompt(caption=None, transcript_text=None, ocr_text=None):
    """Текст запроса к модели или None, если описывать нечего."""
    caption, speech, ocr = _clean(caption), _clean(transcript_text), _clean(ocr_text)
    if not (caption or speech or ocr):
        return None
    budget = MAX_INPUT_CHARS
    parts = []
    for title, value in (
        ("Подпись автора", caption),
        ("Текст в кадре", ocr),
        ("Речь в ролике (автоматическое распознавание)", speech),
    ):
        if value:
            value = value[: max(budget, 0)]
            budget -= len(value)
            parts.append(f"{title}:\n{value}")
    if not speech:
        parts.append("Речи в ролике нет или она не распознана — опиши по остальным данным.")
    return "\n\n".join(parts)


def normalize(answer):
    """Привести ответ модели к 1–3 предложениям без кавычек и служебных префиксов."""
    text = re.sub(r"\s+", " ", answer or "").strip()
    text = _PREFIX.sub("", text).strip().strip("«»\"'").strip()
    text = _HASHTAGS.sub("", text).strip()
    if not text:
        return None
    sentences = [s for s in _SENTENCE_END.split(text) if s.strip()][:MAX_SENTENCES]
    text = " ".join(sentences)
    if len(text) > MAX_CHARS:
        cut = text[:MAX_CHARS].rsplit(" ", 1)[0].rstrip(",;:—- ")
        text = cut + "…"
    return text


def summarize(llm, caption=None, transcript_text=None, ocr_text=None):
    """Описание ролика или None (нечего описывать). Ошибки модели пробрасываются."""
    prompt = build_prompt(caption, transcript_text, ocr_text)
    if prompt is None:
        return None
    return normalize(llm(SYSTEM, prompt))

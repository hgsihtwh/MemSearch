import numpy as np
import pytest

pytest.importorskip("pymorphy3")

from ml.topics import _OBSCENE, extract_tags, fallback_name, hashtags, lemmatize, name_topics  # noqa: E402


def test_lemmatize_filters_noise_and_obscene_words():
    assert lemmatize("Доставай дозиметр, твой код @user https://x.ru") == [
        "доставать",
        "дозиметр",
        "код",
    ]
    assert lemmatize("дозиметр забанить", nouns_only=True) == ["дозиметр"]
    for word in ("сука", "ебать", "говнокод"):
        assert _OBSCENE.search(word)
    for word in ("учебник", "себя", "хлеб", "требование"):
        assert not _OBSCENE.search(word)


def test_hashtags_keep_dictionary_words_only():
    assert hashtags("#программирование #какнабратьмассу #мост250кг #fyp #Зал") == [
        "программирование",
        "зал",
    ]


def test_extract_tags_three_to_five_with_fallback():
    texts = {
        1: "рецепт сырник творог сковорода мука сахар яйцо",
        2: "тренировка зал штанга присед мышца",
        3: "кот",
    }
    vocabulary = {}

    def embed(terms):
        for term in terms:
            vocabulary.setdefault(term, np.random.default_rng(len(vocabulary)).normal(size=8))
        matrix = np.stack([vocabulary[t] for t in terms])
        return matrix / np.linalg.norm(matrix, axis=1, keepdims=True)

    vectors = {c: np.ones(8, dtype=np.float32) / np.sqrt(8) for c in texts}
    tags = extract_tags(texts, vectors, embed, fallback={3: ["животное", "питомец", "кошка"]})
    assert all(3 <= len(tags[c]) <= 5 for c in texts)
    assert len(set(tags[1])) == len(tags[1])


def test_topic_names_from_llm_with_fallback():
    topics = [{"topic_id": 0, "keywords": ["рецепт", "творог", "сырник"], "clip_ids": [1]}]
    name_topics(topics, {1: "Сырники"}, lambda s, u: "«Выпечка из творога».")
    assert topics[0]["name"] == "Выпечка из творога" and topics[0]["name_source"] == "auto"

    def broken(system, user):
        raise RuntimeError("down")

    previous = topics[0]["name"]
    name_topics(topics, {}, broken)
    assert topics[0]["name"] == previous  # сбой не портит готовое название
    del topics[0]["name"]
    name_topics(topics, {}, broken)
    assert (
        topics[0]["name"]
        == fallback_name(["рецепт", "творог", "сырник"])
        == ("Рецепт, творог, сырник")
    )


def test_parse_tags_normalizes_and_filters():
    from ml.topics import parse_tags

    answer = (
        'Вот: ["Рецепт", "творог", "#Выпечка", "главное", "очень длинный тег из слов", "творог"]'
    )
    assert parse_tags(answer) == ["рецепт", "творог", "выпечка"]
    assert parse_tags("не json") is None
    assert parse_tags('["один"]') is None  # меньше минимума


def test_refine_tags_passes_vocabulary_and_survives_errors():
    from ml.topics import refine_tags

    seen = {}

    def llm(system, user):
        seen["user"] = user
        return '["рецепт", "выпечка", "без сахара"]'

    tags = refine_tags(llm, "Сырники без сахара", ["сырник", "творог"], ["рецепт", "спорт"])
    assert tags == ["рецепт", "выпечка", "без сахара"]
    assert "Существующие теги: рецепт, спорт" in seen["user"]

    def broken(system, user):
        raise RuntimeError("429")

    assert refine_tags(broken, "x", ["a"]) is None


def test_propose_topics_drops_vague_and_duplicate_names():
    from ml.topics import propose_topics

    names = propose_topics(
        lambda system, user: '["Рецепты", "рецепты", "Разное", "Стендап и юмор"]', ["Сырники"]
    )
    assert names == ["Рецепты", "Стендап и юмор"]
    with pytest.raises(RuntimeError):
        propose_topics(lambda system, user: "не знаю", ["Сырники"])
    with pytest.raises(RuntimeError):
        propose_topics(lambda system, user: '[{"name": "Рецепты"}, {"name": "Юмор"}]', ["x"])


def test_choose_topic_returns_known_name_or_none():
    from ml.topics import choose_topic

    names = ["Рецепты", "Стендап и юмор"]
    assert choose_topic(lambda s, u: "«стендап и юмор».", "Комик", None, names) == names[1]
    assert choose_topic(lambda s, u: "Нет.", "Арбуз", None, names) is None
    with pytest.raises(RuntimeError):
        choose_topic(lambda s, u: "Музыка", "Песня", None, names)

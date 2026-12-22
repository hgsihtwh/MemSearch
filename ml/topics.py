"""Темы и теги коллекции (MEM-48): BERTopic поверх готовых векторов e5.

Ролик представлен средним вектором своих фрагментов (тех же, что в поиске; в БД —
``AVG(chunks.embedding)``), текстом — подпись + транскрипт. BERTopic: UMAP →
HDBSCAN → c-TF-IDF по леммам (pymorphy3). Ролики-выбросы HDBSCAN приписываются
ближайшей теме, если сходство с её центром не ниже ``OUTLIER_THRESHOLD``, иначе
остаются без темы (``topic_id = null``, схема enrichment это допускает).

Теги (3–5 на ролик): кандидаты — леммы и биграммы с высоким TF-IDF в ролике и его
хештеги; ранжируются сходством вектора кандидата с вектором ролика (как KeyBERT) с
MMR, чтобы теги не повторяли друг друга.

Названия тем: если задана языковая модель (``ml.llm``, любая модель через OpenAI-совместимый
API — тот же клиент, что в MEM-47), она получает ключевые слова и подписи роликов
темы; иначе название — три ключевых слова темы.

Зависимости (отдельное окружение, как sentence-transformers): ``bertopic``,
``umap-learn``, ``hdbscan``, ``pymorphy3``.
"""

import importlib
import json
import re
from collections import Counter
from functools import lru_cache

import numpy as np

SEED = 42
MIN_CLUSTER_SIZE = 3
OUTLIER_THRESHOLD = 0.80
TAGS_MIN, TAGS_MAX = 3, 5
KEYWORDS_PER_TOPIC = 8

# Служебные слова и слова-паразиты устной речи: в c-TF-IDF и тегах они только шум.
STOPWORDS = set(
    """
    а без более бы был была были было быть в вам вас весь во вот все всё всего всех вы где да
    даже для до его ее её если есть еще ещё же за здесь и из или им их к как ко когда кто ли
    либо мне может мы на надо наш не него нее неё нет ни них но ну о об однако он она они оно
    от очень по под при с со так также такой там те тем то того тоже той только том ты у уже
    хотя чего чей чем что чтобы чье чья эта эти это этот я свой который какой сам самый себя
    мой твой ваш наш тот один два три раз мочь сказать говорить знать хотеть стать делать
    просто вообще короче типа блин значит например короче ага угу ой эй давай давать вот-вот
    потом сейчас тут туда сюда очень много мало больше меньше всегда никогда иногда уж ведь
    вроде прям прямо реально кстати конечно наверное вот-так ладно окей ок хорошо нормально
    человек время год день штука вещь дело слово видео ролик тикток clip by the a an and of to
    in is it you i this that for on with be are was
    главное жизнь неделя минута секунда месяц январь февраль март апрель май июнь июль август
    сентябрь октябрь ноябрь декабрь понедельник вторник среда четверг пятница суббота
    воскресенье сегодня завтра вчера тема повод итог вопрос ответ момент часть случай место
    """.split()
)
_WORD = re.compile(r"[а-яёa-z][а-яёa-z\-]+", re.IGNORECASE)
_HASHTAG = re.compile(r"#([\wа-яё]+)", re.IGNORECASE)
_KEEP_POS = {"NOUN", "ADJF", "ADJS", "INFN", "VERB", None}  # None — латиница и неизвестные


@lru_cache(maxsize=1)
def _morph():
    # Необязательные тяжёлые зависимости подключаются лениво, как faster_whisper в transcribe.py.
    return importlib.import_module("pymorphy3").MorphAnalyzer()


# Мат и грубая лексика не годятся ни в теги, ни в ключевые слова темы.
_OBSCENE = re.compile(
    r"ху[йеёияю]|пизд|бля|говн|залуп|жоп|^(?:за|на|по|вы|от|до|раз|рас|у|при|про|съ|въ)?[её]б"
    r"|^сук[аи]?$|^муд[аои]"
)


@lru_cache(maxsize=200_000)
def _lemma(word):
    """(лемма, часть речи); часть речи None — латиница, "" — отброшенное слово."""
    if not re.match("[а-яё]", word):
        return word, None
    parse = _morph().parse(word)[0]
    lemma = parse.normal_form.replace("ё", "е")
    # Обрывки распознавания и опечатки («есл») pymorphy только угадывает — отбросить.
    if not _morph().word_is_known(word) or _OBSCENE.search(lemma):
        return lemma, ""
    return lemma, parse.tag.POS


_NOISE = re.compile(r"@\S+|https?://\S+|#(?:fyp|foryou|recommendations?|rec)\w*", re.IGNORECASE)


def lemmatize(text, nouns_only=False):
    """Леммы значимых слов текста без служебных слов, ников, ссылок и слов короче трёх букв."""
    lemmas = []
    for match in _WORD.finditer(_NOISE.sub(" ", (text or "")).lower()):
        lemma, pos = _lemma(match.group().strip("-"))
        if len(lemma) < 3 or lemma in STOPWORDS or pos not in _KEEP_POS:
            continue
        if nouns_only and pos not in {"NOUN", None}:
            continue
        if pos is None and len(lemma) > 15:  # склеенные латинские ники и хештеги
            continue
        lemmas.append(lemma)
    return lemmas


def hashtags(text):
    """Хештеги-слова подписи как кандидаты в теги: «#программирование» → «программирование».

    Склеенные фразы («#какнабратьмассу», «#ягодичныймост250кг») и ники тегами не берутся:
    у русского хештега лемма должна быть словарным существительным или прилагательным.
    """
    found = []
    for tag in _HASHTAG.findall(text or ""):
        tag = tag.lower().replace("ё", "е")
        if not 3 <= len(tag) <= 20 or tag in STOPWORDS or any(ch.isdigit() for ch in tag):
            continue
        lemma, pos = _lemma(tag)
        if pos in {"NOUN", "ADJF"} and lemma not in STOPWORDS:
            found.append(lemma)
    return list(dict.fromkeys(found))


def clip_vectors(chunk_vectors):
    """Средний нормированный вектор фрагментов каждого ролика: {clip: (n, dim)} → (clip, dim)."""
    result = {}
    for clip, matrix in chunk_vectors.items():
        mean = np.asarray(matrix, dtype=np.float64).mean(axis=0)
        result[clip] = (mean / np.linalg.norm(mean)).astype(np.float32)
    return result


def build_model(min_cluster_size=MIN_CLUSTER_SIZE, seed=SEED):
    BERTopic = importlib.import_module("bertopic").BERTopic
    ClassTfidfTransformer = importlib.import_module("bertopic.vectorizers").ClassTfidfTransformer
    HDBSCAN = importlib.import_module("hdbscan").HDBSCAN
    CountVectorizer = importlib.import_module("sklearn.feature_extraction.text").CountVectorizer
    UMAP = importlib.import_module("umap").UMAP

    return BERTopic(
        umap_model=UMAP(
            n_neighbors=8, n_components=5, min_dist=0.0, metric="cosine", random_state=seed
        ),
        hdbscan_model=HDBSCAN(
            min_cluster_size=min_cluster_size,
            min_samples=1,
            metric="euclidean",
            cluster_selection_method="leaf",
            prediction_data=True,
        ),
        vectorizer_model=CountVectorizer(
            analyzer=lambda text: lemmatize(text, nouns_only=True), min_df=2
        ),
        ctfidf_model=ClassTfidfTransformer(reduce_frequent_words=True),
        top_n_words=KEYWORDS_PER_TOPIC,
        calculate_probabilities=False,
        language="multilingual",  # с "english" BERTopic вырезает кириллицу из текстов
    )


def fit_topics(texts, vectors, min_cluster_size=MIN_CLUSTER_SIZE, seed=SEED):
    """Разбить ролики на темы.

    ``texts`` и ``vectors`` — словари {clip_id: текст / вектор}. Возвращает
    (темы по схеме topics.json без названий, {clip_id: topic_id | None}).
    """
    ids = sorted(texts)
    if set(ids) != set(vectors) or len(ids) < 2 * min_cluster_size:
        raise ValueError("texts and vectors must have the same, sufficiently many clip IDs")
    matrix = np.stack([vectors[i] for i in ids]).astype(np.float32)
    model = build_model(min_cluster_size, seed)
    labels, _ = model.fit_transform([texts[i] for i in ids], embeddings=matrix)
    labels = np.asarray(labels)
    centers = {}
    for label in sorted(set(labels) - {-1}):
        mean = matrix[labels == label].mean(axis=0)
        centers[label] = mean / np.linalg.norm(mean)
    assignment = {}
    for clip, label, vector in zip(ids, labels, matrix, strict=True):
        if label == -1 and centers:
            best = max(centers, key=lambda c: float(vector @ centers[c]))
            label = best if float(vector @ centers[best]) >= OUTLIER_THRESHOLD else -1
        assignment[clip] = None if label == -1 else int(label)
    topics = []
    for label in sorted(centers):
        words = [w for w, _ in (model.get_topic(int(label)) or []) if w][:KEYWORDS_PER_TOPIC]
        members = sorted(c for c, t in assignment.items() if t == label)
        if members:
            topics.append({"topic_id": int(label), "keywords": words, "clip_ids": members})
    # Номера тем — подряд с нуля, по убыванию размера (как в BERTopic), стабильно.
    topics.sort(key=lambda t: (-len(t["clip_ids"]), t["topic_id"]))
    renumber = {t["topic_id"]: n for n, t in enumerate(topics)}
    for topic in topics:
        topic["topic_id"] = renumber[topic["topic_id"]]
    assignment = {c: (None if t is None else renumber[t]) for c, t in assignment.items()}
    return topics, assignment


def _candidates(text, document_frequency, documents, limit=15):
    lemmas = lemmatize(text, nouns_only=True)
    counts = Counter(lemmas)
    counts.update(
        " ".join(pair) for pair in zip(lemmas, lemmas[1:], strict=False) if pair[0] != pair[1]
    )
    scored = {
        term: count * np.log(documents / document_frequency.get(term, 1))
        for term, count in counts.items()
        if document_frequency.get(term, 1) < max(2, documents * 0.3)
        and (" " not in term or count > 1)
    }
    ranked = sorted(scored, key=lambda term: (-scored[term], term))[:limit]
    return list(dict.fromkeys(hashtags(text) + ranked))


def extract_tags(
    texts,
    vectors,
    embed,
    n_min=TAGS_MIN,
    n_max=TAGS_MAX,
    diversity=0.5,
    fallback=None,
    targets=None,
):
    """3–5 тегов на ролик: кандидаты TF-IDF и хештеги, ранжирование KeyBERT + MMR.

    ``embed(list[str]) -> (n, dim)`` — нормированные векторы кандидатов (e5, ``query:``).
    ``fallback`` — {clip_id: [термины]} (ключевые слова темы ролика): добавляются в
    кандидаты, если своих слов у ролика мало (короткая подпись, нет речи).
    ``targets`` — для каких роликов считать теги (по умолчанию для всех); частоты слов
    всегда считаются по всей коллекции ``texts``, поэтому новому ролику передают её целиком.
    """
    documents = len(texts)
    document_frequency = Counter()
    for text in texts.values():
        lemmas = lemmatize(text, nouns_only=True)
        terms = set(lemmas) | {
            " ".join(p) for p in zip(lemmas, lemmas[1:], strict=False) if p[0] != p[1]
        }
        document_frequency.update(terms)
    targets = sorted(texts) if targets is None else list(targets)
    candidates = {c: _candidates(texts[c], document_frequency, documents) for c in targets}
    for clip, terms in candidates.items():
        if len(terms) < n_max and fallback and fallback.get(clip):
            terms.extend(t for t in fallback[clip] if t not in terms)
    unique = sorted({term for terms in candidates.values() for term in terms})
    table = dict(zip(unique, embed(unique), strict=True)) if unique else {}
    result = {}
    for clip, terms in candidates.items():
        if not terms:
            result[clip] = []
            continue
        matrix = np.stack([table[t] for t in terms])
        relevance = matrix @ vectors[clip]
        chosen = [int(np.argmax(relevance))]
        while len(chosen) < min(n_max, len(terms)):
            rest = [i for i in range(len(terms)) if i not in chosen]
            redundancy = (matrix[rest] @ matrix[chosen].T).max(axis=1)
            mmr = (1 - diversity) * relevance[rest] - diversity * redundancy
            chosen.append(rest[int(np.argmax(mmr))])
        tags = [terms[i] for i in chosen]
        # Отсечь хвост, заметно менее релевантный лучшему тегу, но оставить минимум n_min.
        floor = relevance[chosen[0]] - 0.08
        kept = [t for t, i in zip(tags, chosen, strict=True) if relevance[i] >= floor]
        result[clip] = tags[: max(n_min, len(kept))]
    return result


TAG_PROMPT = (
    "Ты подбираешь теги для коротких видео в приложении MemSearch: по тегам пользователь "
    "фильтрует свою коллекцию. Дано описание ролика, слова-кандидаты из его речи и подписи "
    "и уже существующие теги коллекции. Выбери от {n_min} до {n_max} тегов: о чём ролик "
    "(тема, предмет, жанр). Правила: строчными буквами, на русском (названия брендов и "
    "технологий — как пишутся), 1–2 слова, существительное в именительном падеже. "
    "Если подходит существующий тег — бери его дословно, чтобы теги повторялись между "
    "роликами. Не бери общие слова (жизнь, главное, вопрос), даты, месяцы, имена людей, "
    "ники и названия каналов. Ответь только JSON-массивом строк."
)
_TAG_OK = re.compile(r"^[a-zа-яё0-9][a-zа-яё0-9+#.\- ]{1,30}$")


def parse_tags(answer, n_min=TAGS_MIN, n_max=TAGS_MAX):
    """Теги из ответа модели (JSON-массив) или None, если ответ не годится."""
    text = (answer or "").strip()
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return None
    try:
        values = json.loads(text[start : end + 1])
    except ValueError:
        return None
    tags = []
    for value in values if isinstance(values, list) else []:
        tag = " ".join(str(value).lower().replace("ё", "е").split()).strip("#.,;: ")
        if (
            _TAG_OK.match(tag)
            and len(tag.split()) <= 2
            and tag not in STOPWORDS
            and tag not in tags
        ):
            tags.append(tag)
    tags = tags[:n_max]
    return tags if len(tags) >= n_min else None


def refine_tags(llm, summary, candidates, vocabulary=(), n_min=TAGS_MIN, n_max=TAGS_MAX):
    """Осмысленные теги от языковой модели из кандидатов ``extract_tags``; None при сбое.

    ``vocabulary`` — существующие теги коллекции (самые частые первыми): модель берёт их
    дословно, если подходят, поэтому одинаковые темы получают одинаковые теги.
    """
    user = (
        f"Описание: {(summary or '').strip()[:800]}\n"
        f"Кандидаты: {', '.join(candidates[:20])}\n"
        f"Существующие теги: {', '.join(list(vocabulary)[:80]) or 'нет'}"
    )
    try:
        answer = llm(TAG_PROMPT.format(n_min=n_min, n_max=n_max), user)
    except Exception:  # noqa: BLE001 — сбой модели: остаются теги extract_tags
        return None
    return parse_tags(answer, n_min, n_max)


TAXONOMY_PROMPT = (
    "Ты раскладываешь личную коллекцию коротких видео по темам в приложении MemSearch. По "
    "описаниям роликов составь список из {low}–{high} тем. Правила: название на русском, 1–3 "
    "слова, сразу понятно, что внутри (например «Рецепты», «Стендап и юмор»); темы не "
    "пересекаются; в каждой не меньше {size} роликов; учитывай и предмет, и жанр ролика. "
    "Нельзя: «Разное», «Другое», «Социальные проблемы», «Интересное». Ответь только "
    "JSON-массивом названий."
)
CHOOSE_PROMPT = (
    "Выбери тему для короткого видео из списка. Тема должна описывать, о чём ролик или какого "
    "он жанра: выступление комика — юмор, песня — музыка, даже если в них говорят о другом. "
    "Если ни одна тема не подходит по сути, ответь «нет». Ответь только названием из списка "
    "или словом «нет»."
)
_VAGUE = re.compile(r"\b(?:разн|друго|проч|интересн)", re.IGNORECASE)


def _plain(text):
    return " ".join(str(text).lower().replace("ё", "е").split()).strip("«»\"'.,;: ")


def propose_topics(llm, summaries, low=8, high=14, min_size=MIN_CLUSTER_SIZE):
    """Список названий тем коллекции по описаниям роликов; ``RuntimeError`` при сбое."""
    lines = "\n".join(f"- {' '.join(s.split())[:220]}" for s in summaries if s and s.strip())
    answer = llm(TAXONOMY_PROMPT.format(low=low, high=high, size=min_size), lines)
    try:
        values = json.loads(answer[answer.index("[") : answer.rindex("]") + 1])
    except ValueError as exc:
        raise RuntimeError("LLM returned no topic list") from exc
    names = {}
    for value in values:
        if not isinstance(value, str):
            continue
        name = " ".join(value.split()).strip("«»\"'. ")[:60]
        if name and not _VAGUE.search(name):
            names.setdefault(_plain(name), name)
    if len(names) < 2:
        raise RuntimeError("LLM returned too few topics")
    return list(names.values())[:high]


def choose_topic(llm, summary, caption, names):
    """Тема ролика из ``names`` или None, если ни одна не подходит; сбой — ``RuntimeError``."""
    user = (
        f"Темы: {'; '.join(names)}\n"
        f"Описание: {(summary or 'нет').strip()[:800]}\n"
        f"Подпись автора: {(caption or 'нет').strip()[:300]}"
    )
    answer = _plain(llm(CHOOSE_PROMPT, user))
    if answer == "нет":
        return None
    for name in names:
        if _plain(name) == answer:
            return name
    raise RuntimeError("LLM chose an unknown topic")


def fallback_name(keywords):
    return ", ".join(keywords[:3]).capitalize() if keywords else "Без названия"


NAME_PROMPT = (
    "Ты называешь тематические подборки коротких видео в приложении MemSearch. "
    "По ключевым словам и описаниям роликов придумай короткое понятное название темы "
    "на русском: 1–4 слова, без кавычек, эмодзи и точки в конце. Название должно описывать "
    "то общее, что есть у большинства роликов; не используй слова «разное», «разные темы», "
    "«контент», «видео». Ответь только названием."
)


def name_topics(topics, captions, llm=None):
    """Добавить ``name`` и ``name_source = auto``; ``llm(system, user) -> str`` или None.

    При сбое модели остаётся прежнее название темы, а у новой — ключевые слова.
    """
    for topic in topics:
        name = None
        if llm is not None:
            examples = "\n".join(
                f"- {(captions.get(c) or '').strip()[:300]}" for c in topic["clip_ids"][:8]
            )
            user = f"Ключевые слова: {', '.join(topic['keywords'])}\nРолики:\n{examples}"
            try:
                name = llm(NAME_PROMPT, user).strip().strip("«»\"'. ")[:60] or None
            except Exception:  # noqa: BLE001 — сбой модели не должен ломать пересчёт тем
                name = None
        topic["name"] = name or topic.get("name") or fallback_name(topic["keywords"])
        topic["name_source"] = "auto"
    return topics

"""MEM-48: темы и теги демонстрационной коллекции (BERTopic), результаты — файлами.

Векторы роликов строятся так же, как в индексе (фрагменты 10/5 с подписью, e5
``passage:``, среднее по ролику), поэтому совпадают с ``AVG(chunks.embedding)`` в БД.

    python research/topics/run_topics.py --model ПУТЬ_К_E5 --device cuda

Пишет topics.json (схема topics), enrichment/{id}.json (теги и тема; описание — MEM-47),
tags.csv для ручной проверки. Названия тем даёт языковая модель, если заданы
MEMSEARCH_LLM_* (см. ml/llm.py), иначе — ключевые слова.
"""

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ml.chunking import chunk_transcript  # noqa: E402
from ml.llm import LLMClient  # noqa: E402
from ml.topics import clip_vectors, extract_tags, fit_topics, name_topics  # noqa: E402

OUT = Path(__file__).resolve().parent
TRANSCRIPTS = ROOT / "research/transcription/transcripts"


def load():
    captions, transcripts = {}, {}
    with (ROOT / "research/collection/passport.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            captions[int(row["№"])] = row["Название / подпись"] or ""
    for path in TRANSCRIPTS.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        keys = ("clip_id", "model", "language", "duration", "segments")
        transcripts[data["clip_id"]] = {k: data[k] for k in keys}
    return captions, transcripts


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="intfloat/multilingual-e5-large")
    parser.add_argument("--device", default=None)
    args = parser.parse_args()
    from sentence_transformers import SentenceTransformer

    encoder = SentenceTransformer(args.model, device=args.device)

    def encode(texts, prefix):
        return encoder.encode(
            [prefix + t for t in texts],
            batch_size=32,
            normalize_embeddings=True,
            show_progress_bar=False,
        )

    captions, transcripts = load()
    texts, chunk_vectors = {}, {}
    for clip in sorted(captions):
        transcript = transcripts.get(clip) or {
            "clip_id": clip,
            "model": "-",
            "language": "-",
            "duration": 0,
            "segments": [],
        }
        chunks = chunk_transcript(transcript, captions[clip])["chunks"]
        if not chunks:
            continue
        texts[clip] = captions[clip] + "\n" + " ".join(s["text"] for s in transcript["segments"])
        chunk_vectors[clip] = encode([c["text"] for c in chunks], "passage: ")
    vectors = clip_vectors(chunk_vectors)

    topics, assignment = fit_topics(texts, vectors)
    llm = LLMClient.from_env()
    name_topics(topics, captions, llm)
    keywords = {t["topic_id"]: t["keywords"] for t in topics}
    fallback = {c: keywords.get(t, []) for c, t in assignment.items()}
    tags = extract_tags(texts, vectors, lambda terms: encode(terms, "query: "), fallback=fallback)

    (OUT / "topics.json").write_text(
        json.dumps(topics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    enrichment = OUT / "enrichment"
    enrichment.mkdir(exist_ok=True)
    for clip in sorted(texts):
        path = enrichment / f"{clip}.json"
        # Описание (MEM-47) и ручные теги лежат в том же файле и сохраняются.
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        manual = [t for t in saved.get("tags", []) if t.get("source") != "auto"]
        item = {
            "clip_id": clip,
            "summary": saved.get("summary"),
            "tags": manual + [{"name": t, "source": "auto"} for t in tags[clip]],
            "topic_id": assignment[clip],
        }
        path.write_text(json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    names = {t["topic_id"]: t["name"] for t in topics}
    with (OUT / "tags.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["№", "тема", "теги", "подпись", "проверка: теги", "проверка: тема"])
        for clip in sorted(texts):
            topic = assignment[clip]
            writer.writerow(
                [
                    clip,
                    "" if topic is None else names[topic],
                    ", ".join(tags[clip]),
                    captions[clip][:120].replace("\n", " "),
                    "",
                    "",
                ]
            )
    outliers = sum(t is None for t in assignment.values())
    print(f"роликов {len(texts)}, тем {len(topics)}, без темы {outliers}")
    for topic in topics:
        print(
            f"{topic['topic_id']:>2} [{len(topic['clip_ids'])}] {topic['name']}: "
            f"{', '.join(topic['keywords'][:6])}"
        )
    if llm:
        print(f"LLM: {llm.usage.requests} запросов, {llm.cost_rub():.2f} ₽")


if __name__ == "__main__":
    main()

"""MEM-48: чистка тегов и названий тем языковой моделью поверх BERTopic.

Первый проход (run_topics.py) давал теги-ключевые слова: много общих слов («главное»,
«октябрь»), имён и ников, почти без повторов между роликами (375 разных тегов на 91
ролик). Здесь модель (ml.topics.refine_tags) выбирает 3–5 осмысленных тегов из
кандидатов ролика, предпочитая уже выбранные для коллекции, а темы с
--rename-topics получают новые названия по описаниям роликов (MEM-47).

    # MEMSEARCH_LLM_* — см. ml/llm.py
    python -m research.topics.refine_tags

Меняет enrichment/{id}.json (tags с source = auto) и topics.json (name), пишет
tags_refined.csv «было → стало» для ручной проверки.
"""

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

from ml.llm import LLMClient
from ml.topics import _candidates, lemmatize, name_topics, refine_tags

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
ENRICHMENT = HERE / "enrichment"
TRANSCRIPTS = ROOT / "research/transcription/transcripts"
OCR = ROOT / "research/ocr/ocr"
ANSWER = "Ок? (да/нет, комментарий)"
NO_TOPIC = "— (без темы)"


def load_texts():
    texts = {}
    with (ROOT / "research/collection/passport.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            texts[int(row["№"])] = row["Название / подпись"] or ""
    for path in TRANSCRIPTS.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        texts[data["clip_id"]] += " " + " ".join(s["text"] for s in data["segments"])
    for path in OCR.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        texts[data["clip_id"]] += " " + " ".join(f["text"] for f in data["frames"])
    return texts


def save_review(rows, topics):
    """Обновить таблицу проверки; ответы по роликам с прежними тегами и темой сохраняются."""
    path = HERE / "tags_refined.csv"
    columns = ["№", "Теги было", "Теги стало", "Тема была", "Тема стала", ANSWER]
    table = {}
    if path.exists():
        with path.open(encoding="utf-8-sig", newline="") as f:
            table = {int(r["№"]): r for r in csv.DictReader(f)}
    names = {c: t["name"] for t in topics for c in t["clip_ids"]}
    for clip, old, new in rows:
        previous = table.get(clip, {})
        topic = names.get(clip, NO_TOPIC)
        same = (previous.get("Теги стало"), previous.get("Тема стала")) == (new, topic)
        table[clip] = {
            "№": clip,
            "Теги было": previous.get("Теги было") or old,
            "Теги стало": new,
            "Тема была": previous.get("Тема была") or topic,
            "Тема стала": topic,
            ANSWER: previous.get(ANSWER, "") if same else "",
        }
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, columns)
        writer.writeheader()
        writer.writerows(table[c] for c in sorted(table))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clips", type=int, nargs="+", help="пересчитать только эти ролики")
    parser.add_argument("--rename-topics", action="store_true", help="и названия тем")
    args = parser.parse_args()
    llm = LLMClient.from_env()
    if llm is None:
        print("MEMSEARCH_LLM_* must be set", file=sys.stderr)
        return 2
    texts = load_texts()
    items = {
        int(p.stem): json.loads(p.read_text(encoding="utf-8")) for p in ENRICHMENT.glob("*.json")
    }
    topics = json.loads((HERE / "topics.json").read_text(encoding="utf-8"))
    keywords = {c: t["keywords"] for t in topics for c in t["clip_ids"]}
    documents = len(texts)
    frequency = Counter()
    for text in texts.values():
        lemmas = lemmatize(text, nouns_only=True)
        frequency.update(
            set(lemmas)
            | {" ".join(p) for p in zip(lemmas, lemmas[1:], strict=False) if p[0] != p[1]}
        )
    # Ролики одной темы подряд: словарь тегов темы складывается раньше, теги повторяются.
    order = sorted(
        items, key=lambda c: (items[c].get("topic_id") is None, items[c].get("topic_id") or 0, c)
    )
    vocabulary, rows, failed = Counter(), [], []
    if args.clips:  # теги остальных роликов — готовый словарь коллекции
        order = [c for c in order if c in args.clips]
        for clip in items.keys() - set(args.clips):
            vocabulary.update(t["name"] for t in items[clip].get("tags", []))
    for clip in order:
        item = items[clip]
        old = [t["name"] for t in item.get("tags", []) if t.get("source") == "auto"]
        manual = [t for t in item.get("tags", []) if t.get("source") != "auto"]
        candidates = list(
            dict.fromkeys(
                old
                + _candidates(texts.get(clip, ""), frequency, documents)
                + keywords.get(clip, [])
            )
        )
        new = refine_tags(
            llm, item.get("summary"), candidates, [t for t, _ in vocabulary.most_common()]
        )
        if new is None:
            failed.append(clip)
            new = old
        vocabulary.update(new)
        item["tags"] = manual + [{"name": t, "source": "auto"} for t in new]
        rows.append((clip, ", ".join(old), ", ".join(new)))
        (ENRICHMENT / f"{clip}.json").write_text(
            json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    summaries = {c: items[c].get("summary") or "" for c in items}
    before = {t["topic_id"]: t["name"] for t in topics}
    auto = [t for t in topics if t.get("name_source", "auto") == "auto"]
    if args.rename_topics:
        name_topics(auto, summaries, llm)
    (HERE / "topics.json").write_text(
        json.dumps(topics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    save_review(rows, topics)
    report = {
        "clips": len(rows),
        "llm_failed": failed,
        "unique_before": len({t for _, o, _ in rows for t in o.split(", ") if t}),
        "unique_after": len(vocabulary),
        "shared_after": sum(1 for _, n in vocabulary.items() if n > 1),
        "top_after": vocabulary.most_common(30),
        "topics": [(before[t["topic_id"]], t["name"], len(t["clip_ids"])) for t in topics],
        "requests": llm.usage.requests,
        "cost_rub": round(llm.usage.cost_rub(llm.price_in, llm.price_out), 2),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

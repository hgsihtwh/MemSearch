"""MEM-48: темы коллекции языковой моделью вместо кластеров BERTopic.

На ручной проверке 22.12.2026 тема BERTopic подошла 7 роликам из 15: на 91 разнородном
ролике кластеры собираются по случайным словам. Здесь модель составляет список тем по
описаниям (MEM-47) и выбирает тему каждому ролику; ролик без подходящей темы остаётся
без неё, темы меньше ``MIN_CLUSTER_SIZE`` роликов расформировываются.

    # MEMSEARCH_LLM_* — см. ml/llm.py
    python -m research.topics.llm_topics
"""

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from ml.llm import LLMClient
from ml.topics import KEYWORDS_PER_TOPIC, MIN_CLUSTER_SIZE, choose_topic, propose_topics

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
ENRICHMENT = HERE / "enrichment"
ATTEMPTS = 3


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def assign(llm, items, captions, names):
    groups, failed = defaultdict(list), []
    for clip, item in sorted(items.items()):
        for _ in range(ATTEMPTS):
            try:
                name = choose_topic(llm, item.get("summary"), captions.get(clip), names)
                break
            except RuntimeError as exc:
                error = exc
        else:
            failed.append(f"{clip}: {error}")
            continue
        if name:
            groups[name].append(clip)
    return groups, failed


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    llm = LLMClient.from_env()
    if llm is None:
        print("MEMSEARCH_LLM_* must be set", file=sys.stderr)
        return 2
    llm.max_tokens = 600
    with (ROOT / "research/collection/passport.csv").open(encoding="utf-8-sig") as f:
        captions = {int(r["№"]): r["Название / подпись"] or "" for r in csv.DictReader(f)}
    items = {int(p.stem): json.loads(p.read_text("utf-8")) for p in ENRICHMENT.glob("*.json")}
    names = propose_topics(llm, [items[c].get("summary") for c in sorted(items)])
    print("темы:", names, flush=True)
    groups, failed = assign(llm, items, captions, names)
    small = [n for n in groups if len(groups[n]) < MIN_CLUSTER_SIZE]
    if small:  # ролики мелких тем получают шанс попасть в оставшиеся
        kept = [n for n in names if len(groups.get(n, [])) >= MIN_CLUSTER_SIZE]
        moved = {c: items[c] for n in small for c in groups.pop(n)}
        extra, more = assign(llm, moved, captions, kept)
        failed += more
        for name, clips in extra.items():
            groups[name] = sorted(groups[name] + clips)
    topics = []
    for number, (name, clips) in enumerate(
        sorted(groups.items(), key=lambda g: (-len(g[1]), g[0]))
    ):
        tags = Counter(t["name"] for c in clips for t in items[c].get("tags", []))
        topics.append(
            {
                "topic_id": number,
                "keywords": [t for t, _ in tags.most_common(KEYWORDS_PER_TOPIC)],
                "clip_ids": clips,
                "name": name,
                "name_source": "auto",
            }
        )
    if failed or not topics:  # не затирать готовую разметку результатом сбоя
        print(f"не сохранено; тем: {len(topics)}, сбои: {failed}", file=sys.stderr)
        return 1
    by_clip = {c: t["topic_id"] for t in topics for c in t["clip_ids"]}
    for clip, item in items.items():
        item["topic_id"] = by_clip.get(clip)
        dump(ENRICHMENT / f"{clip}.json", item)
    dump(HERE / "topics.json", topics)
    for topic in topics:
        print(topic["name"], len(topic["clip_ids"]), topic["clip_ids"])
    print(
        "без темы:",
        sorted(items.keys() - by_clip.keys()),
    )
    print("запросов:", llm.usage.requests, "| ₽:", round(llm.cost_rub(), 2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

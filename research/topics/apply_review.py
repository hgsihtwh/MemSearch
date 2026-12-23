"""MEM-47, MEM-48: перенести правки ручной проверки 22–23.12.2026 в enrichment/{id}.json.

Ответы проверяющего — ``review_answers.json`` (30 роликов: описание, теги, тема). Здесь
записано, что из них следует: какие теги убрать и добавить, какие описания исправить.
Запускать после refine_tags и llm_topics: пересчёт этих правок не знает.

    python -m research.topics.apply_review
"""

import csv
import json
from pathlib import Path

from research.topics.refine_tags import ANSWER, NO_TOPIC

HERE = Path(__file__).resolve().parent
REVIEW = HERE.parent / "summaries" / "review.csv"
COLUMN = "выдуманные факты (да/нет)"
TAGS_TABLE = HERE / "tags_refined.csv"
TAGS = {  # ролик: (убрать, добавить)
    14: (["гигиена"], ["феминизм", "гендерное неравенство"]),
    33: (["tensor"], []),
    44: ([], ["it"]),
    46: (["отношения"], ["спортзал"]),
    51: (["образование"], ["ии", "сериал"]),
    74: (["блогер"], ["стендап", "юмор"]),
    79: ([], ["путешествия", "отель"]),
}
TOPICS = {9: None, 51: None, 74: "Юмор и стендап"}  # None — подходящей темы нет
# Ролик 4 — про КБЖУ, 67 — про продукты для кожи: «Рецепты» для них узко.
RENAMED = {"Рецепты и кулинария": "Еда и питание"}
SUMMARIES = {
    56: "Ролик музыкального проекта «Творожный бизнес». В подписи автор хвалит слушателей и "
    "просит ЛЕЕ и Резинового успокоиться.",
    74: "Фрагмент стендапа: девушка из зала отвечает на вопрос о зависимостях и признаётся, что "
    "любит поесть, особенно шашлык. Комик шутит о парнях, которым придётся водить её по кафе.",
}


def update_tags_table(answers, topics):
    """Показать в таблице тегов итоговые теги и темы, отметить проверенные ролики."""
    with TAGS_TABLE.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    names = {c: t["name"] for t in topics for c in t["clip_ids"]}
    for row in rows:
        clip = int(row["№"])
        item = json.loads((HERE / "enrichment" / f"{clip}.json").read_text(encoding="utf-8"))
        row["Теги стало"] = ", ".join(t["name"] for t in item["tags"])
        row["Тема стала"] = names.get(clip, NO_TOPIC)
        if str(clip) in answers and not row[ANSWER]:
            row[ANSWER] = "проверено 23.12.2026"
    with TAGS_TABLE.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    answers = json.loads((HERE / "review_answers.json").read_text(encoding="utf-8"))
    for clip in sorted(TAGS.keys() | SUMMARIES.keys()):
        path = HERE / "enrichment" / f"{clip}.json"
        item = json.loads(path.read_text(encoding="utf-8"))
        remove, add = TAGS.get(clip, ([], []))
        names = [t["name"] for t in item["tags"]]
        item["tags"] = [t for t in item["tags"] if t["name"] not in remove]
        item["tags"] += [{"name": t, "source": "auto"} for t in add if t not in names]
        item["summary"] = SUMMARIES.get(clip, item["summary"])
        path.write_text(json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    path = HERE / "topics.json"
    topics = json.loads(path.read_text(encoding="utf-8"))
    for topic in topics:
        topic["name"] = RENAMED.get(topic["name"], topic["name"])
    for clip, name in TOPICS.items():
        for topic in topics:
            topic["clip_ids"] = sorted(
                set(topic["clip_ids"]) - {clip} | ({clip} if topic["name"] == name else set())
            )
        target = next((t["topic_id"] for t in topics if t["name"] == name), None)
        if name and target is None:
            raise SystemExit(f"темы «{name}» нет в topics.json")
        enrichment = HERE / "enrichment" / f"{clip}.json"
        item = json.loads(enrichment.read_text(encoding="utf-8")) | {"topic_id": target}
        enrichment.write_text(
            json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    path.write_text(json.dumps(topics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with REVIEW.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        clip = int(row["№"])
        answer = answers.get(str(clip))
        if clip in SUMMARIES:
            row["описание"], row[COLUMN] = SUMMARIES[clip], "нет (исправлено по замечанию)"
        elif answer:
            row[COLUMN] = "нет" if answer["summary"] == "ok" else "да"
    with REVIEW.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    update_tags_table(answers, topics)
    print(
        {k: sum(a.get(k) == "ok" for a in answers.values()) for k in ("summary", "tags", "topic")}
    )


if __name__ == "__main__":
    main()

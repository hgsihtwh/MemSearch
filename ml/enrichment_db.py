"""Запись тем, тегов и описаний в БД (MEM-47, MEM-48) по правилам docs/data-format:

* темы пересчитываются целиком; новая тема наследует ``id`` и название старой, если
  их составы роликов совпадают не меньше чем на ``MATCH_JACCARD`` (так сохраняются
  пользовательские названия ``name_source = user``, метки ``topic_tags`` и исключения);
* ролик, исключённый пользователем из темы (``topic_exclusions``), в неё не попадает;
* автоматические теги ролика заменяются, ручные (``source = user``) не трогаются;
* всё в одной транзакции; ролики блокируются по возрастанию ``id``.

Функции принимают asyncpg-соединение и внутренние ``clips.id`` (не номера паспорта).
"""

MATCH_JACCARD = 0.5


def match_topics(old, new, threshold=MATCH_JACCARD):
    """Сопоставить новые темы старым по составу роликов (жадно, по убыванию Jaccard).

    ``old`` — {old_id: set(clip_ids)}, ``new`` — {new_key: set(clip_ids)}.
    Возвращает {new_key: old_id} только для пар со сходством не ниже порога.
    """
    pairs = []
    for key, members in new.items():
        for old_id, old_members in old.items():
            union = members | old_members
            if union:
                score = len(members & old_members) / len(union)
                if score >= threshold:
                    pairs.append((score, old_id, key))
    pairs.sort(key=lambda p: (-p[0], p[1], str(p[2])))
    result, used = {}, set()
    for _, old_id, key in pairs:
        if key not in result and old_id not in used:
            result[key] = old_id
            used.add(old_id)
    return result


async def clip_vectors(connection, collection_id):
    """Средний вектор речи и подписи каждого ролика; если их нет — текста в кадре."""
    import numpy as np

    rows = await connection.fetch(
        "SELECT chunks.clip_id, AVG(chunks.embedding)::text AS vector FROM chunks "
        "JOIN clips ON clips.id = chunks.clip_id WHERE clips.collection_id = $1 "
        "AND chunks.embedding IS NOT NULL AND (chunks.source IN ('caption', 'speech') "
        "OR (chunks.source = 'ocr' AND NOT EXISTS (SELECT 1 FROM chunks c "
        "WHERE c.clip_id = chunks.clip_id AND c.source IN ('caption', 'speech')))) "
        "GROUP BY chunks.clip_id",
        collection_id,
    )
    result = {}
    for row in rows:
        vector = np.asarray([float(x) for x in row["vector"].strip("[]").split(",")])
        result[row["clip_id"]] = (vector / np.linalg.norm(vector)).astype(np.float32)
    return result


async def save_topics(connection, collection_id, topics):
    """Заменить темы коллекции; ``topics`` — схема topics.json с ``clip_ids`` = clips.id.

    Возвращает {topic_id из входа: id темы в БД}.
    """
    async with connection.transaction():
        await connection.execute(
            "SELECT id FROM clips WHERE collection_id = $1 ORDER BY id FOR UPDATE", collection_id
        )
        # Postgres не разрешает FOR UPDATE вместе с GROUP BY: сначала блокируем темы,
        # потом отдельно собираем участников (ролики уже заблокированы выше).
        await connection.execute(
            "SELECT id FROM topics WHERE collection_id = $1 ORDER BY id FOR UPDATE", collection_id
        )
        old_rows = await connection.fetch(
            "SELECT topics.id, topics.name_source, "
            "COALESCE(array_agg(clips.id) FILTER (WHERE clips.id IS NOT NULL), '{}') AS members "
            "FROM topics LEFT JOIN clips ON clips.topic_id = topics.id "
            "WHERE topics.collection_id = $1 GROUP BY topics.id",
            collection_id,
        )
        old = {r["id"]: set(r["members"]) for r in old_rows}
        user_named = {r["id"] for r in old_rows if r["name_source"] == "user"}
        new = {t["topic_id"]: set(t["clip_ids"]) for t in topics}
        matched = match_topics(old, new)
        excluded = {
            (r["topic_id"], r["clip_id"])
            for r in await connection.fetch(
                "SELECT topic_id, clip_id FROM topic_exclusions WHERE collection_id = $1",
                collection_id,
            )
        }
        ids = {}
        for topic in topics:
            old_id = matched.get(topic["topic_id"])
            if old_id is None:
                ids[topic["topic_id"]] = await connection.fetchval(
                    "INSERT INTO topics (collection_id, name, name_source, keywords) "
                    "VALUES ($1, $2, 'auto', $3) RETURNING id",
                    collection_id,
                    topic["name"],
                    topic["keywords"],
                )
            else:
                ids[topic["topic_id"]] = old_id
                await connection.execute(
                    "UPDATE topics SET keywords = $2, computed_at = now(), "
                    "name = CASE WHEN name_source = 'user' THEN name ELSE $3 END WHERE id = $1",
                    old_id,
                    topic["keywords"],
                    topic["name"],
                )
        stale = sorted(set(old) - set(ids.values()))
        await connection.execute(
            "UPDATE clips SET topic_id = NULL WHERE collection_id = $1", collection_id
        )
        for topic in topics:
            topic_id = ids[topic["topic_id"]]
            members = sorted(c for c in topic["clip_ids"] if (topic_id, c) not in excluded)
            await connection.execute(
                "UPDATE clips SET topic_id = $1 WHERE collection_id = $2 AND id = ANY($3::bigint[])",
                topic_id,
                collection_id,
                members,
            )
        # Старые темы без пары удаляются (ролики уже переназначены). Пользовательское
        # название такой темы теряется — её состав изменился больше чем наполовину.
        await connection.execute(
            "DELETE FROM topics WHERE collection_id = $1 AND id = ANY($2::int[])",
            collection_id,
            stale,
        )
        return {
            "ids": ids,
            "matched": len(matched),
            "deleted": len(stale),
            "kept_user_names": len(user_named & set(matched.values())),
        }


async def fill_topic_tags(connection, collection_id):
    """Темам без тегов дать до трёх самых частых тегов их роликов; заданные теги не меняются."""
    await connection.execute(
        "INSERT INTO topic_tags (topic_id, tag_id, collection_id) "
        "SELECT topic_id, tag_id, $1 FROM ("
        "SELECT c.topic_id, ct.tag_id, row_number() OVER ("
        "PARTITION BY c.topic_id ORDER BY count(*) DESC, ct.tag_id) AS place "
        "FROM clips c JOIN clip_tags ct ON ct.clip_id = c.id "
        "WHERE c.collection_id = $1 AND c.topic_id IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM topic_tags tt WHERE tt.topic_id = c.topic_id) "
        "GROUP BY c.topic_id, ct.tag_id HAVING count(*) > 1) ranked "
        "WHERE place <= 3 ON CONFLICT DO NOTHING",
        collection_id,
    )


async def save_tags(connection, collection_id, tags):
    """Заменить автоматические теги роликов: ``tags`` — {clips.id: [названия]}."""
    names = sorted({name for values in tags.values() for name in values})
    async with connection.transaction():
        clips = sorted(tags)
        locked = await connection.fetch(
            "SELECT id FROM clips WHERE collection_id = $1 AND id = ANY($2::bigint[]) "
            "ORDER BY id FOR UPDATE",
            collection_id,
            clips,
        )
        if len(locked) != len(clips):
            raise ValueError("clip not found in the selected collection")
        await connection.executemany(
            "INSERT INTO tags (collection_id, name) VALUES ($1, $2) "
            "ON CONFLICT (collection_id, name) DO NOTHING",
            [(collection_id, name) for name in names],
        )
        tag_ids = {
            r["name"]: r["id"]
            for r in await connection.fetch(
                "SELECT id, name FROM tags WHERE collection_id = $1 AND name = ANY($2::text[])",
                collection_id,
                names,
            )
        }
        await connection.execute(
            "DELETE FROM clip_tags WHERE clip_id = ANY($1::bigint[]) AND source = 'auto'", clips
        )
        await connection.executemany(
            "INSERT INTO clip_tags (clip_id, tag_id, source) VALUES ($1, $2, 'auto') "
            "ON CONFLICT (clip_id, tag_id) DO NOTHING",
            [(clip, tag_ids[name]) for clip, values in tags.items() for name in values],
        )
        await fill_topic_tags(connection, collection_id)
        # Теги, которые больше ни к чему не привязаны, удаляются.
        await connection.execute(
            "DELETE FROM tags WHERE collection_id = $1 "
            "AND NOT EXISTS (SELECT 1 FROM clip_tags WHERE clip_tags.tag_id = tags.id) "
            "AND NOT EXISTS (SELECT 1 FROM topic_tags WHERE topic_tags.tag_id = tags.id) "
            "AND NOT EXISTS (SELECT 1 FROM playlist_tags WHERE playlist_tags.tag_id = tags.id)",
            collection_id,
        )
    return {"clips": len(clips), "tags": len(names)}


async def save_summary(connection, collection_id, clip_id, summary):
    status = await connection.execute(
        "UPDATE clips SET summary = $3 WHERE collection_id = $1 AND id = $2",
        collection_id,
        clip_id,
        summary,
    )
    if status != "UPDATE 1":
        raise ValueError("clip not found in the selected collection")

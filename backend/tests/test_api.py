"""Маршруты API на настоящей PostgreSQL (MEMSEARCH_TEST_DB); без неё тесты пропускаются."""

import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app import links
from app.config import get_settings
from app.db import get_session
from app.errors import ApiError
from app.links import parse_url, resolve_url
from app.main import app
from app.media import card_title
from app.models import (
    AuthSession,
    Chunk,
    Clip,
    OneTimeToken,
    ProcessingJob,
    TelegramLogin,
    Topic,
    User,
)
from app.routers import accounts

DSN = os.environ.get("MEMSEARCH_TEST_DB", "")
needs_db = pytest.mark.skipif(not DSN, reason="не задана MEMSEARCH_TEST_DB")
PASSWORD = "test-password-1"
BOT = {"X-Bot-Token": "test-bot"}


class Env:
    def __init__(self, client: httpx.AsyncClient, session: AsyncSession) -> None:
        self.client = client
        self.session = session
        self.sent: list[tuple[str, str, str]] = []
        self.queued: list[tuple[int, str]] = []
        self.domain = f"{uuid.uuid4().hex}.example.com"

    async def register(self, name: str) -> tuple[dict[str, str], dict[str, Any]]:
        body = {"email": f"{name}@{self.domain}", "password": PASSWORD}
        response = await self.client.post("/auth/register", json=body)
        assert response.status_code == 201, response.text
        data = response.json()
        return {"Authorization": f"Bearer {data['access_token']}"}, data


Scenario = Callable[[Env], Awaitable[None]]


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[Scenario], None]:
    import asyncio

    async def no_limit(*_args: object) -> None:
        return None

    settings = get_settings()
    for field, value in {
        "bot_token": "test-bot",
        "admin_token": "test-admin",
        "telegram_bot_username": "test_bot",
        "storage_dir": str(tmp_path),
    }.items():
        monkeypatch.setattr(settings, field, value)
    monkeypatch.setattr(accounts, "limit", no_limit)
    monkeypatch.setattr("app.routers.telegram.limit", no_limit)

    async def main(scenario: Scenario) -> None:
        engine = create_async_engine(DSN, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)

        async def override() -> AsyncIterator[AsyncSession]:
            async with maker() as session:
                yield session

        app.dependency_overrides[get_session] = override
        transport = httpx.ASGITransport(app=app)
        base = "http://test/api/v1"
        started = datetime.now(UTC)
        async with httpx.AsyncClient(transport=transport, base_url=base) as client, maker() as s:
            env = Env(client, s)
            monkeypatch.setattr(accounts, "send_link", lambda *args: env.sent.append(args))
            monkeypatch.setattr(
                "app.tasks.enqueue_clip",
                lambda clip_id, queue="fast": env.queued.append((clip_id, queue)),
            )
            try:
                await scenario(env)
            finally:
                await s.rollback()
                # Удаляются только аккаунты этого теста, остальные данные базы не трогаем.
                await s.execute(delete(User).where(User.email.endswith(env.domain)))
                await s.execute(
                    delete(User).where(User.display_name == env.domain[:32], User.email.is_(None))
                )
                await s.execute(
                    delete(TelegramLogin).where(
                        TelegramLogin.user_id.is_(None),
                        TelegramLogin.expires_at > started,
                        TelegramLogin.status == "pending",
                    )
                )
                await s.commit()
        app.dependency_overrides.clear()
        await engine.dispose()

    return lambda scenario: asyncio.run(main(scenario))


@pytest.mark.parametrize(
    ("raw", "platform", "external_id"),
    [
        ("https://www.tiktok.com/@user.name/video/7300000000000000001?is=1", "tiktok",
         "7300000000000000001"),
        ("Смотри https://m.tiktok.com/@u/video/12/", "tiktok", "12"),
        ("https://vk.com/clip-123_456", "vk", "-123_456"),
        ("vk.ru/video12_34", "vk", "12_34"),
        ("https://vkvideo.ru/video-1_2", "vk", "-1_2"),
        ("https://vk.com/clips/user?z=clip-5_6%2Fabc", "vk", "-5_6"),
    ],
)  # fmt: skip
def test_parse_url(raw: str, platform: str, external_id: str) -> None:
    link = parse_url(raw)
    assert (link.platform, link.external_id) == (platform, external_id)


@pytest.mark.parametrize(
    "raw",
    [
        "https://youtube.com/watch?v=1",
        "https://tiktok.com.evil.test/@u/video/1",
        "https://user@vk.com/clip-1_2",
        "https://vk.com:8443/clip-1_2",
        "просто текст",
        "",
    ],
)
def test_parse_url_rejects(raw: str) -> None:
    with pytest.raises(ApiError):
        parse_url(raw)


def test_short_link_stays_on_tiktok(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    asked: list[str] = []
    target = "https://www.tiktok.com/@u/video/77?x=1"

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.host)
        return httpx.Response(302, headers={"location": target})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        links.httpx, "AsyncClient", lambda **_: real(transport=httpx.MockTransport(handler))
    )
    assert asyncio.run(resolve_url("https://vm.tiktok.com/abc/")).external_id == "77"
    target = "http://169.254.169.254/latest"
    with pytest.raises(ApiError):
        asyncio.run(resolve_url("https://vm.tiktok.com/abc/"))
    assert asked == ["vm.tiktok.com", "vm.tiktok.com"]


@needs_db
def test_account(run: Callable[[Scenario], None]) -> None:
    async def scenario(env: Env) -> None:
        c, email = env.client, f"nick@{env.domain}"
        headers, data = await env.register("nick")
        assert data["user"]["display_name"] == "nick"
        repeat = {"email": email.upper(), "password": PASSWORD}
        assert (await c.post("/auth/register", json=repeat)).status_code == 409
        assert (await c.post("/auth/login", json=repeat)).status_code == 200
        for wrong in ({"email": email, "password": "x"}, {"email": f"no@{env.domain}",
                                                          "password": "x"}):  # fmt: skip
            bad = await c.post("/auth/login", json=wrong)
            assert (bad.status_code, bad.json()["code"]) == (401, "unauthorized")
        assert (await c.get("/me")).status_code == 401
        renamed = await c.patch("/me", json={"display_name": "  Ник "}, headers=headers)
        assert renamed.json()["display_name"] == "Ник"
        blank = await c.patch("/me", json={"display_name": "  "}, headers=headers)
        assert (blank.status_code, blank.json()["code"]) == (422, "validation_error")

        old = {"refresh_token": data["refresh_token"]}
        fresh = (await c.post("/auth/refresh", json=old)).json()
        assert (await c.post("/auth/refresh", json=old)).status_code == 401
        assert (await c.get("/me", headers=headers)).status_code == 401
        headers = {"Authorization": f"Bearer {fresh['access_token']}"}

        known = await c.post("/auth/password/forgot", json={"email": email})
        unknown = await c.post("/auth/password/forgot", json={"email": f"no@{env.domain}"})
        assert known.status_code == 202 and known.json() == unknown.json()
        await c.post("/auth/password/forgot", json={"email": email})
        assert len(env.sent) == 1  # повтор раньше 45 секунд письма не шлёт
        first = env.sent[0][2]
        await env.session.execute(
            update(OneTimeToken)
            .where(OneTimeToken.email == email)
            .values(expires_at=datetime.now(UTC) + timedelta(minutes=20))
        )
        await env.session.commit()
        await c.post("/auth/password/forgot", json={"email": email})
        second = env.sent[1][2]
        new = "new-password-2"
        cancelled = await c.post("/auth/password/reset", json={"token": first, "password": new})
        assert (cancelled.status_code, cancelled.json()["code"]) == (400, "invalid_token")
        reset = {"token": second, "password": new}
        assert (await c.post("/auth/password/reset", json=reset)).status_code == 204
        assert (await c.post("/auth/password/reset", json=reset)).status_code == 400
        assert (await c.get("/me", headers=headers)).status_code == 401
        assert (await c.post("/auth/login", json=repeat)).status_code == 401
        again = (await c.post("/auth/login", json={"email": email, "password": new})).json()
        headers = {"Authorization": f"Bearer {again['access_token']}"}
        assert (await c.post("/auth/logout", headers=headers)).status_code == 204
        assert (await c.get("/me", headers=headers)).status_code == 401
        stored = await env.session.scalars(select(AuthSession.access_hash))
        assert again["access_token"] not in set(stored)

    run(scenario)


@needs_db
def test_clips(run: Callable[[Scenario], None]) -> None:
    async def scenario(env: Env) -> None:
        c = env.client
        mine, _ = await env.register("a")
        other, _ = await env.register("b")
        one, two = "https://vk.com/clip-1_1", "https://www.tiktok.com/@u/video/2"
        added = await c.post(
            "/clips", json={"urls": [one, one, two, "https://ya.ru"]}, headers=mine
        )
        assert added.status_code == 202
        items = added.json()["items"]
        assert [i["result"] for i in items] == ["added", "duplicate", "added", "error"]
        ids = sorted({items[0]["clip_id"], items[2]["clip_id"]})
        assert env.queued == [(i, "fast") for i in ids]
        jobs = await env.session.scalars(
            select(ProcessingJob).where(ProcessingJob.clip_id.in_(ids))
        )
        assert [(j.stage, j.queue) for j in jobs] == [("fast", "fast")] * 2
        checked = await c.post(
            "/clips/validate", json={"urls": [one, "https://vk.com/clip-9_9"]}, headers=mine
        )
        assert [i["result"] for i in checked.json()["items"]] == ["duplicate", "valid"]

        page = (await c.get("/clips?limit=1", headers=mine)).json()
        assert page["total"] == 2 and len(page["items"]) == 1
        after = {"limit": 1, "cursor": page["next_cursor"]}
        rest = (await c.get("/clips", params=after, headers=mine)).json()
        assert {page["items"][0]["id"], rest["items"][0]["id"]} == set(ids)
        assert rest["next_cursor"] is None
        for wrong in ({**after, "sort": "oldest"}, {"cursor": "мусор"}, {"platforms": "youtube"},
                      {"added_from": "2026-01-02T00:00:00Z", "added_to": "2026-01-01T00:00:00Z"},
                      {"limit": 101}):  # fmt: skip
            assert (await c.get("/clips", params=wrong, headers=mine)).status_code == 422
        vk = (await c.get("/clips?platforms=vk", headers=mine)).json()
        assert [i["platform"] for i in vk["items"]] == ["vk"]

        clip = items[0]["clip_id"]
        detail = (await c.get(f"/clips/{clip}", headers=mine)).json()
        assert detail["playback"]["embed_url"] == "https://vk.com/video_ext.php?oid=-1&id=1"
        assert detail["matches"] == [] and detail["searchable"] is False
        for method, path in (("GET", ""), ("DELETE", ""), ("POST", "/retry")):
            foreign = await c.request(method, f"/clips/{clip}{path}", headers=other)
            assert foreign.status_code == 404, path
        listed = await c.get(f"/clips/statuses?ids={ids[0]},{ids[1]}", headers=mine)
        assert [i["id"] for i in listed.json()] == ids
        hidden = await c.get(f"/clips/statuses?ids={ids[0]}", headers=other)
        assert hidden.json() == []

        assert (await c.post(f"/clips/{clip}/retry", headers=mine)).status_code == 409
        await env.session.execute(update(Clip).where(Clip.id == clip).values(status="failed"))
        await env.session.commit()
        retried = await c.post(f"/clips/{clip}/retry", headers=mine)
        assert (retried.status_code, retried.json()["status"]) == (202, "queued")

        tag = (await c.post(f"/clips/{clip}/tags", json={"name": "#Еда"}, headers=mine)).json()
        assert (tag["name"], tag["source"]) == ("еда", "user")
        found = await c.get(f"/clips?tag_ids={tag['id']}&tag_mode=all", headers=mine)
        assert [i["id"] for i in found.json()["items"]] == [clip]
        assert (await c.get(f"/clips?tag_ids={tag['id']}", headers=other)).status_code == 404
        listed = (await c.get("/tags?q=ед", headers=mine)).json()
        assert listed == [{"id": tag["id"], "name": "еда", "clips": 1}]
        removed = await c.delete(f"/clips/{clip}/tags/{tag['id']}", headers=mine)
        assert removed.status_code == 204
        assert (await c.get("/tags", headers=mine)).json() == []

        storage = Path(get_settings().storage_dir)
        (storage / "abc.jpg").write_bytes(b"jpg")
        (storage.parent / "secret.jpg").write_bytes(b"secret")
        await env.session.execute(
            update(Clip).where(Clip.id == clip).values(thumbnail_key="abc.jpg")
        )
        await env.session.commit()
        assert (await c.get("/thumbnails/abc.jpg")).content == b"jpg"
        for bad in ("..%2Fsecret.jpg", "%2E%2E/secret.jpg", "..%5Csecret.jpg", "none.jpg"):
            assert (await c.get(f"/thumbnails/{bad}")).status_code == 404
        assert (await c.delete(f"/clips/{clip}", headers=mine)).status_code == 204
        assert not (storage / "abc.jpg").exists()

        done = await c.patch("/collection", json={"onboarding_done": True}, headers=mine)
        assert done.json()["onboarding_done"] is True
        assert done.json()["stats"]["clips"] == 1
        no = await c.request("DELETE", "/collection", json={"confirm": False}, headers=mine)
        assert no.status_code == 422
        yes = await c.request("DELETE", "/collection", json={"confirm": True}, headers=mine)
        assert yes.status_code == 204
        assert (await c.get("/collection", headers=mine)).json()["stats"]["clips"] == 0
        assert (await c.get("/me", headers=mine)).status_code == 200

    run(scenario)


@needs_db
def test_groups(run: Callable[[Scenario], None]) -> None:
    async def scenario(env: Env) -> None:
        c = env.client
        mine, _ = await env.register("a")
        other, _ = await env.register("b")
        urls = [f"https://vk.com/clip-1_{n}" for n in range(1, 4)]
        added = (await c.post("/clips", json={"urls": urls}, headers=mine)).json()["items"]
        ids = [i["clip_id"] for i in added]
        collection_id = uuid.UUID((await c.get("/collection", headers=mine)).json()["id"])
        topic = await env.session.scalar(
            insert(Topic).values(collection_id=collection_id, name="Кухня").returning(Topic.id)
        )
        await env.session.execute(update(Clip).where(Clip.id.in_(ids)).values(topic_id=topic))
        await env.session.commit()
        tag = (await c.post(f"/clips/{ids[0]}/tags", json={"name": "еда"}, headers=mine)).json()

        made = await c.post(
            "/playlists", json={"name": "Моё", "tag_ids": [tag["id"]]}, headers=mine
        )
        assert made.status_code == 201 and made.json()["tag_ids"] == [tag["id"]]
        path = f"/playlists/{made.json()['id']}"
        for _ in range(2):
            assert (await c.put(f"{path}/clips/{ids[0]}", headers=mine)).status_code == 204
        assert (await c.get(path, headers=mine)).json()["clips"] == 1
        assert (await c.get(path, headers=other)).status_code == 404
        assert (await c.put(f"{path}/clips/{ids[0]}", headers=other)).status_code == 404
        inside = await c.get(f"/clips?playlist_id={made.json()['id']}", headers=mine)
        assert inside.json()["total"] == 1

        groups = (await c.get("/groups?limit=1", headers=mine)).json()
        assert (groups["total"], groups["items"][0]["kind"]) == (2, "auto")
        assert groups["items"][0]["clips"] == 3
        after = {"limit": 1, "cursor": groups["next_cursor"]}
        second = (await c.get("/groups", params=after, headers=mine)).json()
        assert (second["items"][0]["kind"], second["next_cursor"]) == ("manual", None)
        assert (await c.get("/topics", params=after, headers=mine)).status_code == 422
        tagged = (await c.get(f"/groups?tag_ids={tag['id']}", headers=mine)).json()
        assert [g["kind"] for g in tagged["items"]] == ["manual"]

        for wrong in ({}, {"name": None}, {"name": "x", "extra": 1}):
            assert (await c.patch(f"/topics/{topic}", json=wrong, headers=mine)).status_code == 422
        named = await c.patch(f"/topics/{topic}", json={"name": "Еда"}, headers=mine)
        assert (named.json()["name"], named.json()["name_source"]) == ("Еда", "user")
        assert (
            await c.patch(f"/topics/{topic}", json={"name": "x"}, headers=other)
        ).status_code == 404
        for _ in range(2):
            excluded = await c.delete(f"/topics/{topic}/clips/{ids[1]}", headers=mine)
            assert excluded.status_code == 204
        assert (await c.get("/topics", headers=mine)).json()["items"][0]["clips"] == 2
        assert (await c.delete(f"{path}/clips/{ids[0]}", headers=mine)).status_code == 204
        assert (await c.delete(path, headers=mine)).status_code == 204
        assert (await c.get(f"/clips/{ids[0]}", headers=mine)).status_code == 200

    run(scenario)


@needs_db
def test_telegram_and_bot(run: Callable[[Scenario], None]) -> None:
    async def scenario(env: Env) -> None:
        c, telegram_id = env.client, uuid.uuid4().int % 10**15 + 1
        person = {
            "telegram_user_id": telegram_id,
            "username": "tester",
            "display_name": env.domain[:32],
        }

        async def login() -> dict[str, str]:
            begun = (await c.post("/auth/telegram")).json()
            path, token = f"/auth/telegram/{begun['id']}", begun["poll_token"]
            header = {"X-Telegram-Login-Token": token}
            assert (await c.get(path)).status_code == 401
            assert (await c.get(path, headers=header)).json() == {"status": "pending"}
            assert (await c.post(f"{path}/confirm", json=person)).status_code == 401
            ok = await c.post(f"{path}/confirm", json=person, headers=BOT)
            assert ok.status_code == 204
            assert (await c.post(f"{path}/confirm", json=person, headers=BOT)).status_code == 400
            approved = (await c.get(path, headers=header)).json()
            assert (await c.get(path, headers=header)).json() == {"status": "consumed"}
            return {"Authorization": f"Bearer {approved['session']['access_token']}"}

        first, mine = await login(), await login()
        me = (await c.get("/me", headers=mine)).json()
        assert me["email"] is None and me == (await c.get("/me", headers=first)).json()

        clips = {"telegram_user_id": telegram_id, "urls": ["https://vk.com/clip-1_1"]}
        assert (await c.post("/bot/clips", json=clips, headers=BOT)).status_code == 404
        code = (await c.post("/telegram/link-code", headers=mine)).json()["code"]
        link = {"code": code, "telegram_user_id": telegram_id, "username": "tester"}
        linked = await c.post("/telegram/link", json=link, headers=BOT)
        assert linked.status_code == 200 and linked.json()["connected"] is True
        assert (await c.post("/telegram/link", json=link, headers=BOT)).status_code == 404
        sent = await c.post("/bot/clips", json=clips, headers=BOT)
        assert (sent.status_code, sent.json()["items"][0]["result"]) == (202, "added")

        stranger, _ = await env.register("b")
        code = (await c.post("/telegram/link-code", headers=stranger)).json()["code"]
        taken = await c.post("/telegram/link", json={**link, "code": code}, headers=BOT)
        assert taken.status_code == 409
        assert (await c.delete("/telegram/link", headers=mine)).status_code == 204
        assert (await c.post("/bot/clips", json=clips, headers=BOT)).status_code == 404

        email = f"tg@{env.domain}"
        busy = await c.post("/me/email-code", json={"email": f"b@{env.domain}"}, headers=mine)
        assert busy.status_code == 409
        asked = await c.post("/me/email-code", json={"email": email}, headers=mine)
        assert asked.status_code == 202
        body = {"email": email, "password": PASSWORD, "token": env.sent[-1][2]}
        assert (await c.post("/me/password", json=body, headers=mine)).json()["email"] == email
        entered = await c.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert entered.json()["user"]["id"] == me["id"]

    run(scenario)


@needs_db
def test_import_and_admin(run: Callable[[Scenario], None]) -> None:
    async def scenario(env: Env) -> None:
        c = env.client
        mine, _ = await env.register("a")
        other, _ = await env.register("b")
        body = {"platform": "vk", "scope": "all", "total": 3}
        started = (await c.post("/imports", json=body, headers=mine)).json()
        assert (await c.post("/imports", json=body, headers=mine)).json()["id"] == started["id"]
        path = f"/imports/{started['id']}/batches"
        batch = {"urls": ["https://vk.com/clip-1_1", "https://vk.com/clip-1_2"], "cursor": "c1"}
        assert (await c.post(path, json=batch, headers=other)).status_code == 404
        sent = (await c.post(path, json=batch, headers=mine)).json()
        assert (sent["added"], sent["skipped"], sent["sent"], sent["cursor"]) == (2, 0, 2, "c1")
        assert {queue for _, queue in env.queued} == {"full"}
        assert (await c.post(path, json=batch, headers=mine)).json()["skipped"] == 2
        assert (await c.post(path, json={"urls": []}, headers=mine)).status_code == 422
        end = await c.post(path, json={"urls": [], "finished": True}, headers=mine)
        assert end.json()["status"] == "done"
        connections = (await c.get("/collection", headers=mine)).json()["connections"]
        assert connections["extension"]["last_import_at"] is not None

        assert (await c.get("/admin/jobs", headers=mine)).status_code == 401
        admin = {"X-Admin-Token": "test-admin"}
        jobs = (await c.get("/admin/jobs?limit=2", headers=admin)).json()
        assert len(jobs) == 2 and "queue" not in jobs[0]
        feedback = await c.get("/admin/feedback", headers=admin)
        assert feedback.headers["content-type"].startswith("text/csv")

    run(scenario)


@needs_db
def test_out_of_range_values_are_client_errors(run: Callable[[Scenario], None]) -> None:
    async def scenario(env: Env) -> None:
        headers, _ = await env.register("bounds")
        for path, body in (
            ("/playlists", {"name": "a\x00b"}),
            (
                "/search/feedback",
                {
                    "q": "кот",
                    "query_id": str(uuid.uuid4()),
                    "clip_id": 2**63,
                    "position": 1,
                    "relevant": True,
                },
            ),
        ):
            response = await env.client.post(path, json=body, headers=headers)
            assert response.status_code == 422, response.text
            assert response.json()["code"] == "validation_error"

    run(scenario)


@needs_db
def test_demo_is_closed_when_disabled(
    run: Callable[[Scenario], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario(env: Env) -> None:
        monkeypatch.setattr(get_settings(), "demo_mode", False)
        assert (await env.client.post("/auth/demo")).status_code == 404

    run(scenario)


@needs_db
def test_demo_opens_seeded_collection(
    run: Callable[[Scenario], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario(env: Env) -> None:
        email = f"demo@{env.domain}"
        monkeypatch.setattr(accounts, "DEMO_EMAIL", email)
        monkeypatch.setattr("app.routers.clips.DEMO_EMAIL", email)
        monkeypatch.setattr(get_settings(), "demo_mode", True)
        await env.register("demo")
        answer = await env.client.post("/auth/demo")
        assert answer.status_code == 200
        headers = {"Authorization": f"Bearer {answer.json()['access_token']}"}
        assert (await env.client.get("/me", headers=headers)).json()["email"] == email
        cleared = await env.client.request(
            "DELETE", "/collection", json={"confirm": True}, headers=headers
        )
        assert cleared.status_code == 403

    run(scenario)


@needs_db
def test_search_and_card(run: Callable[[Scenario], None], monkeypatch: pytest.MonkeyPatch) -> None:
    """Поиск на готовых векторах: ML-сервис не нужен, запрос получает вектор первого ролика."""

    def unit(size: int, axis: int) -> list[float]:
        return [1.0 if i == axis else 0.0 for i in range(size)]

    async def vectors(_query: str) -> tuple[list[float], list[float]]:
        return unit(1024, 0), unit(512, 0)

    monkeypatch.setattr("app.routers.search.query_vectors", vectors)

    async def scenario(env: Env) -> None:
        headers, _ = await env.register("search")
        stranger, _ = await env.register("other")
        empty = await env.client.post("/search", json={"q": "сырники"}, headers=headers)
        assert empty.status_code == 200
        assert (empty.json()["total"], empty.json()["items"]) == (0, [])

        urls = [f"https://vk.com/clip-1_{n}" for n in (1, 2)]
        added = await env.client.post("/clips", json={"urls": urls}, headers=headers)
        first, second = (item["clip_id"] for item in added.json()["items"])
        for axis, clip_id, text in ((0, first, "рецепт сырников"), (1, second, "ремонт")):
            env.session.add(
                Chunk(
                    clip_id=clip_id,
                    source="speech",
                    ordinal=0,
                    start=5.0,
                    end=15.0,
                    text=text,
                    embedding=unit(1024, axis),
                )
            )
        await env.session.commit()

        body = {"q": "сырники", "limit": 1}
        page = (await env.client.post("/search", json=body, headers=headers)).json()
        assert page["total"] == 2
        hit = page["items"][0]
        assert (hit["clip"]["id"], hit["position"]) == (first, 1)
        assert (hit["match"]["source"], hit["match"]["start"], hit["match"]["end"]) == (
            "speech",
            5.0,
            15.0,
        )
        assert hit["match"]["quote"] == "рецепт сырников"
        assert hit["match"]["highlights"] == [[7, 15]]

        card = await env.client.get(f"/clips/{first}", params={"q": "сырники"}, headers=headers)
        assert card.status_code == 200
        assert card.json()["matches"][0]["start"] == 5.0

        # Текст в кадре лежит в базе, но показывается и ищется только с USE_OCR.
        env.session.add(
            Chunk(
                clip_id=second,
                source="ocr",
                ordinal=1,
                start=1.0,
                end=1.0,
                text="ОНИ",
                embedding=unit(1024, 0),
            )
        )
        await env.session.commit()
        for enabled in (False, True):
            monkeypatch.setattr(get_settings(), "use_ocr", enabled)
            found = await env.client.post("/search", json={"q": "они"}, headers=headers)
            sources = {item["match"]["source"] for item in found.json()["items"]}
            assert ("ocr" in sources) is enabled
            card = await env.client.get(f"/clips/{second}", params={"q": "они"}, headers=headers)
            assert bool(card.json()["frame_texts"]) is enabled
            assert ("ocr" in {m["source"] for m in card.json()["matches"]}) is enabled
        monkeypatch.setattr(get_settings(), "use_ocr", False)

        only_tiktok = {"q": "сырники", "platforms": ["tiktok"]}
        filtered = await env.client.post("/search", json=only_tiktok, headers=headers)
        assert filtered.json()["total"] == 0

        assert (await env.client.get(f"/clips/{first}", headers=stranger)).status_code == 404
        foreign = await env.client.post("/search", json={"q": "сырники"}, headers=stranger)
        assert foreign.json()["total"] == 0
        blank = await env.client.post("/search", json={"q": "  "}, headers=headers)
        assert blank.status_code == 422

    run(scenario)


@pytest.mark.parametrize(
    ("title", "caption", "summary", "expected"),
    [
        ("Clip by @a", "Clip by @a", "Женщина готовит суп. Потом ест.", "Женщина готовит суп"),
        ("Clip by @a", "Вход через сайт! Подробнее ниже", None, "Вход через сайт!"),
        ("Старое", "История #мемы Дальше текст", "Описание", "История"),
        ("Название ролика", "#хештег", None, "Название ролика"),
        ("Clip by @a", None, None, "Clip by @a"),
    ],
)
def test_card_title(title: str, caption: str | None, summary: str | None, expected: str) -> None:
    assert card_title(title, caption, summary) == expected

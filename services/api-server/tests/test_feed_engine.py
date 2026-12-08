"""Движок: первая страница пишет снимок, курсор читает его, без снимка пересобирает от сида,
старый курсор → 410, источник проектов собирает карточку."""
import asyncio
import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.config import settings
from app.models.feed import FeedProjectItem
from app.services.feed.arrange import arrange
from app.services.feed.engine import FeedEngine, FeedExpired
from app.services.feed.projects_source import ProjectsFeedSource, build_project_item
from app.services.feed.ranking import Candidate, score_candidates
from app.services.feed.session import (
    FeedSnapshot,
    InvalidCursor,
    decode_cursor,
    encode_cursor,
    feed_created_at_ms,
    new_feed_id,
    save_snapshot,
    snapshot_key,
)

NOW = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)


class FakeSource:
    entity_type = "project"
    algo = "projects_v1"

    def __init__(self, n=30):
        self.n = n
        self.candidate_calls = 0
        self.card_kinds = []

    async def candidates(self, kind, *, feed_id):
        self.candidate_calls += 1
        return [Candidate(id=i, author_key=f"a{i % 5}", quality_score=float(i), created_at=NOW,
                          impressions_30d=1000, views_30d=50, manual_rank=None)
                for i in range(1, self.n + 1)]

    def score(self, candidates, *, now):
        # Та же формула, которой движок считал балл раньше: поведение
        # остальных тестов движка не меняется.
        return score_candidates(candidates, now=now,
                                tau_days=settings.FEED_FRESHNESS_TAU_DAYS,
                                smoothing=settings.ANALYTICS_CTR_MIN_IMPRESSIONS)

    def random_order(self, kind):
        return False

    async def cards(self, ids, start_position, *, kind):
        self.card_kinds.append(kind)
        return [{"id": i, "position": start_position + k} for k, i in enumerate(ids)]


def fake_redis():
    store = {}
    redis = AsyncMock()
    redis.set = AsyncMock(side_effect=lambda k, v, ex=None: store.__setitem__(k, v))
    redis.get = AsyncMock(side_effect=lambda k: store.get(k))
    redis.store = store
    return redis


@pytest.mark.asyncio
async def test_first_page_saves_snapshot_and_returns_cursor():
    redis = fake_redis()
    engine = FeedEngine(redis, now=lambda: NOW)
    page = await engine.first_page(FakeSource(), "design", limit=10, device_id="d", account_id=None)
    assert len(page.items) == 10
    assert [it["position"] for it in page.items] == list(range(10))
    snap = json.loads(redis.store[snapshot_key(page.feed_id)])
    assert snap["kind"] == "design" and snap["device_id"] == "d" and len(snap["ids"]) == 30
    assert decode_cursor(page.next_cursor) == (page.feed_id, "design", 10)


@pytest.mark.asyncio
async def test_pages_do_not_overlap_and_end_with_null_cursor():
    redis = fake_redis()
    engine = FeedEngine(redis, now=lambda: NOW)
    src = FakeSource(25)
    first = await engine.first_page(src, "design", limit=10, device_id=None, account_id=None)
    second = await engine.next_page(src, first.next_cursor, limit=10)
    third = await engine.next_page(src, second.next_cursor, limit=10)
    seen = [it["id"] for p in (first, second, third) for it in p.items]
    assert len(seen) == len(set(seen)) == 25
    assert third.next_cursor is None
    assert src.candidate_calls == 1  # страницы читают снимок, а не ранжируют заново


@pytest.mark.asyncio
async def test_limit_is_per_request_and_offset_absolute():
    redis = fake_redis()
    engine = FeedEngine(redis, now=lambda: NOW)
    src = FakeSource(40)
    first = await engine.first_page(src, "design", limit=30, device_id=None, account_id=None)
    second = await engine.next_page(src, first.next_cursor, limit=5)
    assert [it["position"] for it in second.items] == [30, 31, 32, 33, 34]
    assert decode_cursor(second.next_cursor)[2] == 35


@pytest.mark.asyncio
async def test_missing_snapshot_young_feed_is_rebuilt_from_seed():
    redis = fake_redis()
    engine = FeedEngine(redis, now=lambda: NOW)
    src = FakeSource(20)
    first = await engine.first_page(src, "design", limit=5, device_id=None, account_id=None)
    redis.store.clear()  # Redis «упал»
    second = await engine.next_page(src, first.next_cursor, limit=5)
    ids_first = [it["id"] for it in first.items]
    assert not set(ids_first) & {it["id"] for it in second.items}
    assert src.candidate_calls == 2
    assert snapshot_key(first.feed_id) in redis.store  # пересобранный снимок сохранён


@pytest.mark.asyncio
async def test_rebuild_reproduces_the_order_even_when_the_clock_moved():
    """Свежесть считается по времени из feed_id, поэтому пересборка через час
    даёт тот же порядок, а не почти тот же."""
    redis = fake_redis()
    src = FakeSource(40)
    clock = [NOW]
    engine = FeedEngine(redis, now=lambda: clock[0])
    first = await engine.first_page(src, "design", limit=40, device_id=None, account_id=None)
    order = [it["id"] for it in first.items]

    redis.store.clear()
    clock[0] = NOW + timedelta(hours=1)
    rebuilt = await engine.next_page(src, encode_cursor(first.feed_id, "design", 0), limit=40)
    assert [it["id"] for it in rebuilt.items] == order


@pytest.mark.asyncio
async def test_old_cursor_without_snapshot_is_expired():
    redis = fake_redis()
    engine = FeedEngine(redis, now=lambda: NOW)
    old_id = new_feed_id(now_ms=int((NOW - timedelta(hours=3)).timestamp() * 1000))
    with pytest.raises(FeedExpired):
        await engine.next_page(FakeSource(), encode_cursor(old_id, "design", 10), limit=10)


@pytest.mark.asyncio
async def test_garbage_cursor_is_invalid():
    engine = FeedEngine(fake_redis(), now=lambda: NOW)
    with pytest.raises(InvalidCursor):
        await engine.next_page(FakeSource(), "zzz", limit=10)


@pytest.mark.asyncio
async def test_cursor_with_unknown_kind_is_invalid_not_a_crash():
    """kind приехал из курсора — незнакомое значение это битый курсор, а не 500."""
    engine = FeedEngine(fake_redis(), now=lambda: NOW)

    class StrictSource(FakeSource):
        async def candidates(self, kind, *, feed_id):
            raise ValueError(f"Неизвестный kind: {kind!r}")

    cursor = encode_cursor(new_feed_id(now_ms=int(NOW.timestamp() * 1000)), "kitchen", 0)
    with pytest.raises(InvalidCursor):
        await engine.next_page(StrictSource(), cursor, limit=10)


@pytest.mark.asyncio
async def test_cursor_with_empty_kind_is_invalid():
    with pytest.raises(InvalidCursor):
        decode_cursor(encode_cursor("19a2b3c4d5e-0123456789ab", "", 0))


@pytest.mark.asyncio
async def test_empty_candidates_give_empty_page():
    engine = FeedEngine(fake_redis(), now=lambda: NOW)
    page = await engine.first_page(FakeSource(0), "landscape", limit=10, device_id=None, account_id=None)
    assert page.items == [] and page.next_cursor is None


def test_build_project_item_specialist_author():
    row = {
        "id": 5, "name": "Дом", "description": "…", "type": "design_project", "is_idea": False,
        "created_by_admin": False, "author_name": None, "specialist_id": 17,
        "specialist_name": "Анна", "specialist_avatar": "https://s3/a.webp", "specialist_is_verified": True,
        "images": [{"url": "https://s3/1.jpg", "thumbnail_url": "https://s3/1_thumb512.webp"}],
        "attributes": [{"type_id": 1, "type_name": "Общая площадь (м²)", "value": "84"}],
        "product_count": 2,
    }
    item = build_project_item(row, position=3)
    assert item["kind"] == "design" and item["title"] == "Дом" and item["position"] == 3
    assert item["author"] == {"type": "specialist", "id": 17, "name": "Анна",
                              "avatar_url": "https://s3/a.webp", "is_verified": True}
    assert item["share_url"].startswith("https://") and "/i/" in item["share_url"]
    assert item["share_code"] and item["product_count"] == 2
    # Ключи, которые репозиторий кладёт в jsonb_build_object, должны совпадать
    # с тем, что ждёт Pydantic-модель ответа — иначе это 500 на каждой карточке с фото.
    validated = FeedProjectItem(**item)
    assert validated.images[0].thumbnail_url.endswith("_thumb512.webp")
    assert validated.attributes[0].type_name == "Общая площадь (м²)"


def test_build_project_item_platform_author():
    row = {"id": 6, "name": "Интерьер", "description": None, "type": "design_project", "is_idea": True,
           "created_by_admin": True, "author_name": "Редакция", "specialist_id": None,
           "specialist_name": None, "specialist_avatar": None, "specialist_is_verified": False,
           "images": [], "attributes": [], "product_count": 0}
    item = build_project_item(row, position=0)
    assert item["kind"] == "interior"
    assert item["author"]["type"] == "platform" and item["author"]["id"] is None
    assert item["author"]["name"] == "Редакция" and item["author"]["is_verified"] is True


@pytest.mark.asyncio
async def test_projects_source_maps_rows_to_candidates():
    repo = MagicMock()
    repo.list_project_candidates = AsyncMock(return_value=[
        {"id": 1, "created_at": NOW, "specialist_id": 9, "created_by_admin": False,
         "priority_rank": 2, "quality_score": 55.0, "impressions_30d": 10, "views_30d": 1},
        {"id": 2, "created_at": NOW, "specialist_id": None, "created_by_admin": True,
         "priority_rank": None, "quality_score": 0.0, "impressions_30d": 0, "views_30d": 0},
    ])
    src = ProjectsFeedSource(repo)
    cands = await src.candidates("interior", feed_id="1a08-test")
    repo.list_project_candidates.assert_awaited_once_with(project_type=None, is_idea=True)
    assert cands[0].author_key == "specialist:9" and cands[0].manual_rank == 2
    assert cands[1].author_key == "platform" and cands[1].quality_score == 0.0


@pytest.mark.asyncio
async def test_projects_source_rejects_unknown_kind():
    src = ProjectsFeedSource(MagicMock())
    with pytest.raises(ValueError):
        await src.candidates("kitchen", feed_id="1a08-test")


@pytest.mark.asyncio
async def test_missing_middle_card_does_not_shift_following_positions():
    """Проект 2 удалён между снимком и запросом — карточка 3 должна остаться на
    своём месте в снимке (2), а не съехать на 1 из-за enumerate по rows."""
    repo = MagicMock()
    repo.get_project_cards = AsyncMock(return_value=[
        {"id": 1, "name": "A", "images": [], "attributes": [], "product_count": 0},
        {"id": 3, "name": "C", "images": [], "attributes": [], "product_count": 0},
    ])
    src = ProjectsFeedSource(repo)
    cards = await src.cards([1, 2, 3], start_position=0, kind="design")
    assert [(c["id"], c["position"]) for c in cards] == [(1, 0), (3, 2)]


@pytest.mark.asyncio
async def test_engine_asks_the_source_for_scores_and_passes_the_session_seed():
    """Формулу знает источник, а не движок: у товаров она своя.

    Сид сессии тоже уезжает в источник: холодная выборка товаров делается от
    feed_id, иначе все люди получали бы одни и те же новинки.
    """
    class RecordingSource(FakeSource):
        def __init__(self):
            super().__init__(n=30)
            self.score_calls = 0
            self.seeds: list[str] = []

        async def candidates(self, kind, *, feed_id):
            self.seeds.append(feed_id)
            return await super().candidates(kind, feed_id=feed_id)

        def score(self, candidates, *, now):
            self.score_calls += 1
            # Обратный порядок по id: если движок считает балл сам, тест упадёт.
            return {c.id: float(-c.id) for c in candidates}

    source = RecordingSource()
    engine = FeedEngine(fake_redis(), now=lambda: NOW)
    page = await engine.first_page(source, "design", limit=5, device_id=None, account_id=None)
    assert source.score_calls == 1
    assert source.seeds == [page.feed_id]
    # Внутри окна FEED_SHUFFLE_WINDOW раскладка перемешивает, поэтому сравниваем
    # множеством: балл источника обратный по id, так что первое окно — это id
    # 1..5. Формула проектов (балл растёт с quality_score = i) дала бы 26..30.
    assert {item["id"] for item in page.items} == {1, 2, 3, 4, 5}


class MixedSource(FakeSource):
    """Тёплые и холодные вперемешку, два автора: раскладке есть что делать."""

    async def candidates(self, kind, *, feed_id):
        self.candidate_calls += 1
        return [Candidate(id=i, author_key=f"a{i % 2}", quality_score=float(i % 7) * 10, created_at=NOW,
                          impressions_30d=1000 if i % 3 else 0, views_30d=i, manual_rank=None)
                for i in range(1, self.n + 1)]


@pytest.mark.asyncio
async def test_rank_gives_the_same_ids_as_a_direct_arrange_call():
    """arrange уехал в поток, но порядок обязан совпасть с прямым вызовом побайтово."""
    src = MixedSource(60)
    engine = FeedEngine(fake_redis(), now=lambda: NOW)
    page = await engine.first_page(src, "design", limit=60, device_id=None, account_id=None)

    candidates = await src.candidates("design", feed_id=page.feed_id)
    ranked_at = datetime.fromtimestamp(feed_created_at_ms(page.feed_id) / 1000, UTC)
    expected = arrange(
        candidates,
        src.score(candidates, now=ranked_at),
        page.feed_id,
        explore_min_impressions=settings.FEED_EXPLORE_MIN_IMPRESSIONS,
        explore_every=settings.FEED_EXPLORE_EVERY,
        window=settings.FEED_SHUFFLE_WINDOW,
        max_same_author_run=settings.FEED_MAX_SAME_AUTHOR_RUN,
    )
    assert [it["id"] for it in page.items] == expected


@pytest.mark.asyncio
async def test_engine_passes_the_sources_random_order_to_arrange():
    """Случайный режим включает источник по табу; пересборка снимка его повторяет."""
    class RandomSource(FakeSource):
        def random_order(self, kind):
            return kind == "interior"

    src = RandomSource(30)
    redis = fake_redis()
    engine = FeedEngine(redis, now=lambda: NOW)
    page = await engine.first_page(src, "interior", limit=30, device_id=None, account_id=None)

    candidates = await src.candidates("interior", feed_id=page.feed_id)
    expected = arrange(
        candidates, {}, page.feed_id,
        explore_min_impressions=settings.FEED_EXPLORE_MIN_IMPRESSIONS,
        explore_every=settings.FEED_EXPLORE_EVERY,
        window=settings.FEED_SHUFFLE_WINDOW,
        max_same_author_run=settings.FEED_MAX_SAME_AUTHOR_RUN,
        random_order=True,
    )
    assert [it["id"] for it in page.items] == expected

    redis.store.clear()
    rebuilt = await engine.next_page(src, encode_cursor(page.feed_id, "interior", 0), limit=30)
    assert [it["id"] for it in rebuilt.items] == expected


def test_projects_source_randomizes_only_interior():
    src = ProjectsFeedSource(MagicMock())
    assert src.random_order("interior") is True
    assert not any(src.random_order(k) for k in ("design", "architecture", "landscape"))


@pytest.mark.asyncio
async def test_arrange_runs_off_the_event_loop():
    """Раскладка — синхронный CPU до сотни миллисекунд на пуле товаров: в поток."""
    real_to_thread = asyncio.to_thread
    offloaded = []

    async def spy(fn, *args, **kwargs):
        offloaded.append(fn)
        return await real_to_thread(fn, *args, **kwargs)

    engine = FeedEngine(fake_redis(), now=lambda: NOW)
    with patch("app.services.feed.engine.asyncio.to_thread", spy):
        await engine.first_page(FakeSource(), "design", limit=5, device_id=None, account_id=None)
    assert offloaded == [arrange]


@pytest.mark.asyncio
async def test_first_page_writes_the_sources_entity_type_into_the_snapshot():
    redis = fake_redis()
    engine = FeedEngine(redis, now=lambda: NOW)
    page = await engine.first_page(FakeSource(), "design", limit=5, device_id=None, account_id=None)
    assert json.loads(redis.store[snapshot_key(page.feed_id)])["entity_type"] == "project"


@pytest.mark.asyncio
async def test_a_snapshot_of_another_feed_is_an_invalid_cursor():
    """Курсор товарной ленты, присланный в ленту проектов, — не наш курсор, а не 200
    с проектами, у которых случайно те же id."""
    redis = fake_redis()
    feed_id = new_feed_id(now_ms=int(NOW.timestamp() * 1000))
    await save_snapshot(redis, FeedSnapshot(feed_id=feed_id, kind="recommended", algo="products_v1",
                                            ids=[1, 2, 3], device_id=None, account_id=None,
                                            entity_type="product"), 7200)
    src = FakeSource()
    engine = FeedEngine(redis, now=lambda: NOW)
    with pytest.raises(InvalidCursor):
        await engine.next_page(src, encode_cursor(feed_id, "recommended", 1), limit=10)
    assert src.candidate_calls == 0


@pytest.mark.asyncio
async def test_a_snapshot_written_before_entity_type_existed_is_served():
    """Живые курсоры пережили деплой: снимок без поля принимается как есть."""
    redis = fake_redis()
    feed_id = new_feed_id(now_ms=int(NOW.timestamp() * 1000))
    redis.store[snapshot_key(feed_id)] = json.dumps({
        "feed_id": feed_id, "kind": "design", "algo": "projects_v1", "ids": [5, 6, 7],
        "device_id": None, "account_id": None,
    })
    src = FakeSource()
    page = await FeedEngine(redis, now=lambda: NOW).next_page(src, encode_cursor(feed_id, "design", 1), limit=10)
    assert [it["id"] for it in page.items] == [6, 7]
    assert src.candidate_calls == 0


def test_project_candidates_leave_out_masters_but_keep_authorless_projects():
    from app.repositories.feed import _CANDIDATES_SQL

    # IS DISTINCT FROM, а не `<>`: у админского проекта автора нет, s.role = NULL.
    assert "s.role IS DISTINCT FROM 'master'" in _CANDIDATES_SQL

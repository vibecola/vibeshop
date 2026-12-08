"""Юнит-тесты приёма сессий чтения статьи (POST /analytics/article-reads).

Главное, что здесь проверяется, — глубина считается СЕРВЕРОМ по карте длины
статьи, а не принимается от клиента, и считается в словах, а не в блоках и не
в пикселях.
"""

import json
from datetime import UTC, datetime

import pytest

from app.config import settings
from app.models.article_reads import ArticleReadBatch, ArticleReadSession
from app.services.article_reads import _STREAM, ArticleReadTracker
from app.utils.article_text import block_word_counts, blocks_text

DEVICE_ID = "11111111-1111-1111-1111-111111111111"
EVENT_ID = "22222222-2222-2222-2222-222222222222"

# Статья из четырёх блоков: 10 слов, картинка (0), 30 слов, 10 слов. Всего 50.
CONTENT = {
    "blocks": [
        {"type": "paragraph", "data": {"text": " ".join(["слово"] * 10)}},
        {"type": "image", "data": {"file": {"url": "http://x/y.jpg"}}},
        {"type": "paragraph", "data": {"text": " ".join(["слово"] * 30)}},
        {"type": "paragraph", "data": {"text": " ".join(["слово"] * 10)}},
    ]
}


class FakeRedis:
    """Кеша нет: mget всегда промахивается, set глотает."""

    def __init__(self) -> None:
        self.records: list[dict[str, str]] = []

    async def mget(self, *keys):
        return [None] * len(keys)

    async def set(self, *args, **kwargs) -> None:
        return None

    async def xadd_many(self, name, records, maxlen=None, approximate=True) -> int:
        assert name == _STREAM
        self.records.extend(records)
        return len(records)


class FakePool:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows

    async def fetch(self, *args, **kwargs):
        return self.rows


def session(**overrides) -> ArticleReadSession:
    data = {
        "event_id": EVENT_ID,
        "article_id": 77,
        "started_at": datetime.now(UTC),
        "active_ms": 60_000,
        "max_block_index": 3,
        "source": "feed",
    }
    data.update(overrides)
    return ArticleReadSession(**data)


def batch(*sessions: ArticleReadSession) -> ArticleReadBatch:
    return ArticleReadBatch(device_id=DEVICE_ID, sessions=list(sessions or (session(),)))


def tracker(content=CONTENT) -> tuple[ArticleReadTracker, FakeRedis]:
    redis = FakeRedis()
    pool = FakePool([{"id": 77, "content": json.dumps(content)}])
    return ArticleReadTracker(redis, pool), redis


# --- карта длины -------------------------------------------------------------


def test_block_word_counts_matches_reading_minutes_source():
    """Обе метрики читают один и тот же текст: числитель и знаменатель дроби."""
    assert block_word_counts(CONTENT) == [10, 0, 30, 10]
    assert len(blocks_text(CONTENT).split()) == 50


def test_cumulative_map_shape():
    """[0, w0, w0+w1, ...] — длина len(blocks)+1, последний элемент это всего."""
    assert ArticleReadTracker._cumulative(CONTENT) == [0, 10, 10, 40, 50]


# --- глубина -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_depth_is_measured_in_words_not_blocks():
    """Дойдя до 2-го блока из 4 (индекс 1), читатель прочитал 10 слов из 50.

    По номеру блока это выглядело бы как «половина статьи» — блоки разного
    размера, и именно поэтому глубина считается в словах.
    """
    t, redis = tracker()
    await t.track(
        batch(session(max_block_index=1)), user_id=None, account_id=None
    )

    assert float(redis.records[0]["engagement"]) == pytest.approx(0.2)


@pytest.mark.asyncio
async def test_depth_full_article():
    t, redis = tracker()
    await t.track(batch(session(max_block_index=3)), user_id=None, account_id=None)

    fields = redis.records[0]
    assert float(fields["engagement"]) == 1.0
    assert fields["counted"] == "1"
    attributes = json.loads(fields["attributes"])
    assert attributes["completed"] is True
    assert attributes["words_read"] == 50
    assert attributes["total_words"] == 50


@pytest.mark.asyncio
async def test_block_index_beyond_article_is_clamped():
    """Статью отредактировали между чтением и отправкой — блока уже нет."""
    t, redis = tracker()
    await t.track(batch(session(max_block_index=999)), user_id=None, account_id=None)

    assert float(redis.records[0]["engagement"]) == 1.0


@pytest.mark.asyncio
async def test_article_without_text_is_fully_read():
    """Галерея: делить не на что, и объявлять её непрочитанной неверно."""
    t, redis = tracker(content={"blocks": [{"type": "image", "data": {}}]})
    await t.track(batch(session(max_block_index=0)), user_id=None, account_id=None)

    assert float(redis.records[0]["engagement"]) == 1.0


# --- правдоподобие -----------------------------------------------------------


@pytest.mark.asyncio
async def test_scroll_to_end_is_not_counted_but_is_stored():
    """50 слов за 3.1 секунды — почти 1000 слов/мин, но это ещё правдоподобно.

    А вот длинная статья, пролистанная за то же время, — уже нет. Проверяем
    именно порог скорости: сессия сохраняется, но не засчитывается.
    """
    long_content = {"blocks": [{"type": "paragraph", "data": {"text": " ".join(["слово"] * 5000)}}]}
    t, redis = tracker(content=long_content)
    await t.track(
        batch(session(max_block_index=0, active_ms=10_000)),
        user_id=None, account_id=None,
    )

    fields = redis.records[0]
    assert fields["counted"] == "0"
    # Глубина при этом честная: она о тексте, а не о доверии к сессии.
    assert float(fields["engagement"]) == 1.0
    # Дочитыванием такое не считается, хотя доскроллено до конца.
    assert json.loads(fields["attributes"])["completed"] is False


@pytest.mark.asyncio
async def test_too_short_session_is_not_counted():
    """Открыл и сразу закрыл — это `view`, он уже посчитан отдельным событием."""
    t, redis = tracker()
    await t.track(
        batch(session(active_ms=settings.ARTICLE_READ_MIN_ACTIVE_MS - 1)),
        user_id=None, account_id=None,
    )

    assert redis.records[0]["counted"] == "0"


# --- существование статьи ----------------------------------------------------


@pytest.mark.asyncio
async def test_unknown_article_is_dropped():
    """Нет статьи — нет знаменателя. Единственное, что отбрасывается совсем.

    FK между mydb и БД аналитики не существует, и это единственная проверка
    существования article_id.
    """
    redis = FakeRedis()
    t = ArticleReadTracker(redis, FakePool([]))
    result = await t.track(batch(), user_id=None, account_id=None)

    assert result == {"received": 1, "stored": 0, "counted": 0}
    assert redis.records == []


# --- поля события ------------------------------------------------------------


@pytest.mark.asyncio
async def test_event_fields():
    t, redis = tracker()
    await t.track(
        batch(session(scroll_percent=88)), user_id=None, account_id=555
    )

    fields = redis.records[0]
    assert fields["entity_type"] == "article"
    assert fields["action"] == "article_read"
    assert fields["entity_id"] == "77"
    assert fields["event_id"] == EVENT_ID
    assert fields["device_id"] == DEVICE_ID
    assert fields["source"] == "feed"
    assert "user_id" not in fields

    attributes = json.loads(fields["attributes"])
    assert attributes["scroll_percent"] == 88
    assert attributes["max_block_index"] == 3
    assert attributes["active_ms"] == 60_000
    # account_id мобильного customer — в attributes, а не в колонку user_id:
    # там id из mydb, это другая последовательность.
    assert attributes["account_id"] == 555


@pytest.mark.asyncio
async def test_unknown_source_becomes_other_and_keeps_the_session():
    """Незнакомая поверхность больше не выбрасывает сессию.

    `source` входит в первичный ключ `action_daily`, поэтому произвольная строка
    туда попасть не должна — но и терять дочитывание из-за неё нельзя: новая
    сборка приложения может завести поверхность раньше, чем о ней узнает
    бэкенд. Значение заменяется на `other`, оригинал остаётся в сырье.
    """
    t, redis = tracker()
    result = await t.track(
        batch(session(source="telepathy")), user_id=None, account_id=None
    )

    assert result["stored"] == 1
    fields = redis.records[0]
    assert fields["source"] == "other"
    assert json.loads(fields["attributes"])["source_raw"] == "telepathy"

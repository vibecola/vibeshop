"""Тесты приёма видео-просмотров: длительность из БД, порог, правдоподобие,
капы (личность / устройство / адрес), бюджет, веса."""
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.config import settings
from app.models.video_views import VideoViewSession
from app.services.video_views import VideoViewTracker

_DEVICE = uuid4()


def _session(**overrides) -> VideoViewSession:
    """Сессия, которая по умолчанию проходит все рубежи (при duration 10 с)."""
    data = {
        "view_id": uuid4(),
        "video_post_id": 1,
        "started_at": datetime.now(UTC) - timedelta(seconds=30),
        "watched_ms": 9000,
        "max_position_ms": 9000,
        "loops": 0,
        "completed": False,
        "source": "feed",
        "device_id": _DEVICE,
    }
    data.update(overrides)
    return VideoViewSession(**data)


def _make_redis(*, slots: list[bool] | None = None, budget: int = 1000,
                ip_totals: list[int] | None = None):
    """Redis-заглушка.

    По умолчанию set_nx_many ведёт себя как настоящий SET NX — помнит
    поставленные ключи, — иначе тесты капов проверяли бы заглушку, а не логику.
    """
    redis = MagicMock()
    seen: set[str] = set()

    def _nx(keys, ex):
        if slots is not None:
            return slots
        # Ключ за ключом, а не пачкой: команды в пайплайне выполняются
        # последовательно, и повтор ключа внутри одной пачки уже не проходит.
        result = []
        for key in keys:
            result.append(key not in seen)
            seen.add(key)
        return result

    redis.xadd = AsyncMock(return_value="1-1")
    redis.get = AsyncMock(return_value=None)
    redis.set = AsyncMock(return_value=None)
    redis.mget = AsyncMock(side_effect=lambda *keys: [None] * len(keys))
    redis.set_nx_many = AsyncMock(side_effect=_nx)
    redis.incrby_with_ttl = AsyncMock(return_value=budget)
    redis.incrby_many = AsyncMock(
        side_effect=lambda items, ex: ip_totals if ip_totals is not None
        else [1] * len(items)
    )
    return redis


def _make_pool(created_at: datetime | None = None, duration_seconds: int | None = 10):
    """Пул, отдающий длительность на любое запрошенное видео.

    duration_seconds=None — видео не найдено (нет, удалено или не 'ready').
    """
    pool = MagicMock()
    pool.fetchrow = AsyncMock(
        return_value={"created_at": created_at} if created_at else None
    )
    pool.fetch = AsyncMock(
        side_effect=lambda _q, ids: (
            [] if duration_seconds is None
            else [{"id": i, "duration_seconds": duration_seconds} for i in ids]
        )
    )
    return pool


def _fields_of(redis) -> list[dict]:
    return [call.args[1] for call in redis.xadd.await_args_list]


# --------------------------------------------------------------------------- #
# Рубеж 1: длительность и существование видео
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_unknown_video_is_dropped_entirely():
    """Событие про несуществующее (или неготовое) видео хранить незачем — FK
    между mydb и БД аналитики нет, и это единственная проверка id."""
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool(duration_seconds=None))

    result = await tracker.track([_session()], user_id=None, account_id=None)

    assert result == {"received": 1, "stored": 0, "counted": 0}
    redis.xadd.assert_not_awaited()


@pytest.mark.asyncio
async def test_threshold_uses_db_duration_not_client_claim():
    """Порог считается по длительности из БД: клиент её вообще не присылает,
    иначе заявленные «3 секунды» превращали бы любой свайп в просмотр."""
    redis = _make_redis()
    # Ролик 2 с — короткий, порог 50%, то есть 1 секунда.
    tracker = VideoViewTracker(redis, _make_pool(duration_seconds=2))

    result = await tracker.track(
        [_session(watched_ms=1200, max_position_ms=1200)], user_id=None, account_id=None
    )

    assert result["counted"] == 1
    assert json.loads(_fields_of(redis)[0]["attributes"])["duration_ms"] == 2000


@pytest.mark.asyncio
async def test_db_duration_is_cached():
    redis = _make_redis()
    redis.mget = AsyncMock(side_effect=lambda *keys: ["10000"] * len(keys))
    pool = _make_pool()
    tracker = VideoViewTracker(redis, pool)

    await tracker.track([_session()], user_id=None, account_id=None)

    pool.fetch.assert_not_awaited()


# --------------------------------------------------------------------------- #
# Рубеж 2-3: порог и правдоподобие
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_qualified_session_is_counted():
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    result = await tracker.track([_session()], user_id=None, account_id=None)

    assert result == {"received": 1, "stored": 1, "counted": 1}
    assert _fields_of(redis)[0]["counted"] == "1"


@pytest.mark.asyncio
async def test_short_watch_is_stored_but_not_counted():
    """Свайп мимо — это не просмотр, но событие сохраняется: watch time автора
    складывается и из таких, а стёртого события в разборе накрутки не хватит."""
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    result = await tracker.track(
        [_session(watched_ms=1200, max_position_ms=1200)], user_id=None, account_id=None
    )

    assert result == {"received": 1, "stored": 1, "counted": 0}
    assert _fields_of(redis)[0]["counted"] == "0"


@pytest.mark.asyncio
async def test_implausible_session_is_dropped_entirely():
    """watched_ms больше, чем ролик мог проиграть, — событие не сохраняется."""
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    result = await tracker.track(
        [_session(watched_ms=10 * 60 * 1000, loops=0)], user_id=None, account_id=None
    )

    assert result == {"received": 1, "stored": 0, "counted": 0}
    redis.xadd.assert_not_awaited()


@pytest.mark.asyncio
async def test_loops_make_long_watch_plausible():
    """Зритель перезапускал ролик сам: watched_ms штатно кратно длительности."""
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    result = await tracker.track(
        [_session(watched_ms=29000, loops=2)], user_id=None, account_id=None
    )

    assert result["stored"] == 1
    assert result["counted"] == 1


@pytest.mark.asyncio
async def test_stale_session_is_dropped():
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    old = datetime.now(UTC) - timedelta(
        seconds=settings.VIDEO_VIEW_MAX_AGE_SECONDS + 3600
    )
    result = await tracker.track([_session(started_at=old)], user_id=None, account_id=None)

    assert result["stored"] == 0


# --------------------------------------------------------------------------- #
# Рубеж 4-6: капы и бюджет
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_hourly_cap_marks_repeat_as_not_counted():
    """Второй просмотр того же видео в окне сохраняется, но не засчитывается."""
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    result = await tracker.track([_session(), _session()], user_id=None, account_id=None)

    assert result == {"received": 2, "stored": 2, "counted": 1}
    assert [f["counted"] for f in _fields_of(redis)] == ["1", "0"]


@pytest.mark.asyncio
async def test_new_device_does_not_reset_account_cap():
    """Ключевое: device_id меняется бесплатно, поэтому в кап авторизованного
    зрителя он не входит — иначе залогиненный накрутчик получал бы при весе 1.0
    больше, чем аноним."""
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    result = await tracker.track(
        [_session(device_id=uuid4()), _session(device_id=uuid4())],
        user_id=None, account_id=7,
    )

    assert result["counted"] == 1


@pytest.mark.asyncio
async def test_device_cap_is_independent_of_account():
    """Обратная сторона: у устройства свой кап, и он проверяется вместе с капом
    личности — одно устройство не отдаёт два просмотра одного ролика в час,
    даже если аккаунты разные."""
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    first = await tracker.track([_session()], user_id=None, account_id=7)
    second = await tracker.track([_session()], user_id=None, account_id=8)

    assert first["counted"] == 1
    assert second["counted"] == 0


@pytest.mark.asyncio
async def test_ip_cap_zeroes_batch_over_limit():
    """Ротация device_id обнуляет капы личности и устройства, но не адрес."""
    over = settings.VIDEO_VIEW_IP_CAP_PER_VIDEO + 1
    redis = _make_redis(ip_totals=[over])
    tracker = VideoViewTracker(redis, _make_pool())

    result = await tracker.track(
        [_session(device_id=uuid4())], user_id=None, account_id=None, ip="10.0.0.1"
    )

    assert result == {"received": 1, "stored": 1, "counted": 0}


@pytest.mark.asyncio
async def test_ip_cap_tolerates_shared_address():
    """За одним адресом сидит CGNAT оператора — до потолка просмотры с него
    засчитываются, иначе выкосило бы живых зрителей."""
    redis = _make_redis(ip_totals=[settings.VIDEO_VIEW_IP_CAP_PER_VIDEO])
    tracker = VideoViewTracker(redis, _make_pool())

    result = await tracker.track(
        [_session(device_id=uuid4())], user_id=None, account_id=None, ip="10.0.0.1"
    )

    assert result["counted"] == 1


@pytest.mark.asyncio
async def test_mature_account_is_exempt_from_ip_cap():
    """Иначе потолок пришлось бы задирать под CGNAT сотовых операторов: за
    одним адресом тысячи абонентов, и на популярном ролике кап резал бы живых
    зрителей. Личность зрелого аккаунта дефицитна и так — один просмотр в час."""
    over = settings.VIDEO_VIEW_IP_CAP_PER_VIDEO + 1
    redis = _make_redis(ip_totals=[over])
    pool = _make_pool(created_at=datetime.now(UTC) - timedelta(days=30))
    tracker = VideoViewTracker(redis, pool)

    result = await tracker.track(
        [_session()], user_id=None, account_id=7, ip="10.0.0.1"
    )

    assert result["counted"] == 1
    redis.incrby_many.assert_not_awaited()


@pytest.mark.asyncio
async def test_fresh_account_is_not_exempt_from_ip_cap():
    """Свежая регистрация от устройства не отличается — иначе обход капа стоил
    бы одного заведённого аккаунта."""
    over = settings.VIDEO_VIEW_IP_CAP_PER_VIDEO + 1
    redis = _make_redis(ip_totals=[over])
    pool = _make_pool(created_at=datetime.now(UTC) - timedelta(days=1))
    tracker = VideoViewTracker(redis, pool)

    result = await tracker.track(
        [_session()], user_id=None, account_id=7, ip="10.0.0.1"
    )

    assert result["counted"] == 0


@pytest.mark.asyncio
async def test_ip_is_hashed_and_never_leaves_in_event():
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    await tracker.track([_session()], user_id=None, account_id=None, ip="10.0.0.1")

    key = redis.incrby_many.await_args.args[0][0][0]
    assert "10.0.0.1" not in key
    assert "10.0.0.1" not in json.dumps(_fields_of(redis)[0])


@pytest.mark.asyncio
async def test_time_budget_overflow_zeroes_whole_batch():
    """Скрипт шлёт события быстрее, чем идёт время: за час нельзя посмотреть
    больше часа видео."""
    over = int(
        settings.VIDEO_VIEW_TIME_BUDGET_WINDOW_SECONDS
        * 1000
        * settings.VIDEO_VIEW_TIME_BUDGET_RATIO
    ) + 1
    redis = _make_redis(budget=over)
    tracker = VideoViewTracker(redis, _make_pool())

    result = await tracker.track([_session(), _session()], user_id=None, account_id=None)

    assert result == {"received": 2, "stored": 2, "counted": 0}


@pytest.mark.asyncio
async def test_time_budget_counts_sessions_already_capped():
    """Бюджет считает и то, что срезал кап: иначе оставалась бы лазейка
    «крути одно видео, накручивай остальные»."""
    redis = _make_redis(slots=[False, False])
    tracker = VideoViewTracker(redis, _make_pool())

    await tracker.track(
        [_session(watched_ms=9000), _session(watched_ms=9000)],
        user_id=None, account_id=None,
    )

    redis.incrby_with_ttl.assert_awaited_once()
    assert redis.incrby_with_ttl.await_args.args[1] == 18000


@pytest.mark.asyncio
async def test_redis_down_does_not_lose_events():
    """Без Redis накрутку всё равно не отловить, а статистику живых зрителей
    терять хуже — капы отвечают fail-open, бюджет отсутствует."""
    redis = _make_redis()
    redis.set_nx_many = AsyncMock(side_effect=lambda keys, ex: [True] * len(keys))
    redis.incrby_with_ttl = AsyncMock(return_value=None)
    redis.incrby_many = AsyncMock(side_effect=lambda items, ex: [None] * len(items))
    tracker = VideoViewTracker(redis, _make_pool())

    result = await tracker.track(
        [_session()], user_id=None, account_id=None, ip="10.0.0.1"
    )

    assert result["counted"] == 1


# --------------------------------------------------------------------------- #
# Веса и идентичность
# --------------------------------------------------------------------------- #


def test_device_id_is_required():
    """Без device_id все анонимные зрители сливались бы в одного, и часовой кап
    резал бы живой трафик вместо накрутки."""
    with pytest.raises(ValidationError):
        VideoViewSession(
            view_id=uuid4(), video_post_id=1, started_at=datetime.now(UTC),
            watched_ms=9000, max_position_ms=9000,
        )


@pytest.mark.asyncio
async def test_device_view_is_devalued():
    """device_id подделывается бесплатно — обесцениваем, а не отвергаем."""
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    await tracker.track([_session()], user_id=None, account_id=None)

    fields = _fields_of(redis)[0]
    assert float(fields["weight"]) == settings.VIDEO_VIEW_WEIGHT_DEVICE
    assert json.loads(fields["attributes"])["anchor_type"] == "device"


@pytest.mark.asyncio
async def test_mature_account_gets_full_weight():
    redis = _make_redis()
    pool = _make_pool(created_at=datetime.now(UTC) - timedelta(days=30))
    tracker = VideoViewTracker(redis, pool)

    await tracker.track([_session()], user_id=None, account_id=7)

    assert float(_fields_of(redis)[0]["weight"]) == settings.VIDEO_VIEW_WEIGHT_USER
    # Зрелость необратима — кешируется, чтобы не спрашивать БД на каждый батч.
    assert any(
        call.args[0].startswith("vv:mature:") for call in redis.set.await_args_list
    )


@pytest.mark.asyncio
async def test_fresh_account_weighs_as_bare_device():
    """Иначе накрутка сводится к скрипту, заводящему аккаунты прямо сейчас."""
    redis = _make_redis()
    pool = _make_pool(created_at=datetime.now(UTC) - timedelta(days=1))
    tracker = VideoViewTracker(redis, pool)

    await tracker.track([_session()], user_id=None, account_id=7)

    assert float(_fields_of(redis)[0]["weight"]) == settings.VIDEO_VIEW_WEIGHT_DEVICE
    assert not any(
        call.args[0].startswith("vv:mature:") for call in redis.set.await_args_list
    )


@pytest.mark.asyncio
async def test_mature_account_cached_skips_db():
    redis = _make_redis()
    redis.get = AsyncMock(return_value="1")
    pool = _make_pool()
    tracker = VideoViewTracker(redis, pool)

    await tracker.track([_session()], user_id=None, account_id=7)

    pool.fetchrow.assert_not_awaited()
    assert float(_fields_of(redis)[0]["weight"]) == settings.VIDEO_VIEW_WEIGHT_USER


@pytest.mark.asyncio
async def test_cabinet_user_id_goes_to_column_account_id_to_attributes():
    """id из mydb и из customer.oauth_accounts — разные последовательности;
    в одной колонке они склеились бы в несуществующего человека."""
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    await tracker.track([_session()], user_id=42, account_id=None)

    fields = _fields_of(redis)[0]
    assert fields["user_id"] == "42"
    assert "account_id" not in json.loads(fields["attributes"])


# --------------------------------------------------------------------------- #
# Сигналы для ретроспективного разбора
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_engagement_is_separate_multiplier_from_weight():
    """weight — доверие к зрителю, engagement — качество просмотра. Слитые в
    одно число, они не дают отличить накрутку от просто скучного ролика."""
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    # Ролик 10 с, досмотрено 4 — порог пройден, но досмотр меньше половины.
    await tracker.track(
        [_session(watched_ms=4000, max_position_ms=4000)], user_id=None, account_id=None
    )

    fields = _fields_of(redis)[0]
    assert float(fields["engagement"]) == 0.4
    assert float(fields["weight"]) == settings.VIDEO_VIEW_WEIGHT_DEVICE


@pytest.mark.asyncio
async def test_engagement_is_capped_at_one_for_looped_playback():
    """Зацикленность учтена в loops и watch time; досмотренности выше единицы
    не бывает."""
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    await tracker.track([_session(watched_ms=29000, loops=2)], user_id=None, account_id=None)

    assert float(_fields_of(redis)[0]["engagement"]) == 1.0


@pytest.mark.asyncio
async def test_event_carries_client_signals():
    """Время получения пачки, сеть и сборка — то, что задним числом не
    восстановить ниоткуда."""
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    await tracker.track(
        [_session(sound_on=True)], user_id=None, account_id=None,
        ip="203.0.113.77",
        # Готовым словарём из client_meta.read: платформу и город нормализует
        # он, а не трекер, иначе видео-поток клал бы в ключ вечного агрегата
        # breakdown_daily произвольную строку.
        client={"app_version": "1.4.2", "platform": "android", "city_id": "77"},
    )

    attrs = json.loads(_fields_of(redis)[0]["attributes"])
    assert attrs["subnet"] == "203.0.113.0/24"
    assert attrs["app_version"] == "1.4.2"
    assert attrs["platform"] == "android"
    assert attrs["city_id"] == "77"
    assert attrs["sound_on"] is True
    # Разница с started_at (30 с назад) — сигнал живого клиента против скрипта.
    assert attrs["received_ms"] > int(_session().started_at.timestamp() * 1000)


@pytest.mark.asyncio
async def test_full_ip_never_reaches_the_event():
    """В событии — подсеть; полный адрес живёт только как хеш в ключе Redis."""
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    await tracker.track([_session()], user_id=None, account_id=None, ip="203.0.113.77")

    assert "203.0.113.77" not in json.dumps(_fields_of(redis)[0])


@pytest.mark.asyncio
async def test_client_signals_are_optional():
    """Отсутствующие сигналы не кладутся вовсе: пустой ключ в JSONB ничем не
    лучше отсутствующего, а запросам мешает.

    Обрезка длины проверяется там, где она и живёт, — в client_meta
    (tests/test_client_meta.py): трекер получает уже готовый словарь.
    """
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    await tracker.track([_session()], user_id=None, account_id=None)

    attrs = json.loads(_fields_of(redis)[0]["attributes"])
    assert "app_version" not in attrs
    assert "platform" not in attrs
    assert "subnet" not in attrs
    assert "sound_on" not in attrs


@pytest.mark.asyncio
async def test_event_carries_video_specifics_in_attributes():
    redis = _make_redis()
    tracker = VideoViewTracker(redis, _make_pool())

    session = _session(watched_ms=25000, loops=2, completed=True, max_position_ms=9500)
    await tracker.track([session], user_id=None, account_id=None)

    fields = _fields_of(redis)[0]
    assert fields["event_id"] == str(session.view_id)
    assert fields["action"] == "video_view"
    attrs = json.loads(fields["attributes"])
    assert attrs["watched_ms"] == 25000
    assert attrs["loops"] == 2
    assert attrs["completed"] is True
    assert attrs["max_position_ms"] == 9500

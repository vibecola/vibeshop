"""Кабинет аналитики компании.

Проверяется главное: права (аналитика их не проверяет и не может), склейка двух
источников — сервиса аналитики и `orders.orders`, — и правило «доли нет там, где
нет знаменателя».
"""
from datetime import date
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from app.config import settings
from app.models.company_analytics import Period
from app.models.users import UserType
from app.repositories.company_analytics import CompanyAnalyticsRepository
from app.services.company_analytics import CompanyAnalyticsService, _rate

COMPANY_ID = 5
OWNER = {"id": 77, "user_type": UserType.COMPANY}
STRANGER = {"id": 78, "user_type": UserType.COMPANY}
ADMIN = {"id": 1, "user_type": UserType.ADMIN}

PERIOD = Period(date_from=date(2026, 7, 1), date_to=date(2026, 7, 31), days=31)


def make_service(**repo_overrides) -> CompanyAnalyticsService:
    repo = AsyncMock()
    repo.get_owner_user_id.return_value = OWNER["id"]
    repo.get_product_ids.return_value = [101, 102]
    repo.find_product_ids.return_value = [101, 102]
    repo.get_video_post_ids.return_value = [9]
    repo.get_product_cards.return_value = {
        101: {"name": "Диван", "sku": "DV-1", "price": 15000, "unit": "шт", "image_url": None},
    }
    repo.get_product_card.return_value = {
        "id": 101, "name": "Диван", "sku": "DV-1", "price": 15000,
        "unit": "шт", "image_url": None, "is_published": True,
    }
    repo.get_video_card.return_value = {
        "id": 9, "title": "Укладка плитки", "poster_url": "https://s3/p.webp",
        "duration_seconds": 74, "is_published": True,
    }
    repo.get_video_cards.return_value = {
        9: {"title": "Укладка плитки", "poster_url": "https://s3/p.webp",
            "duration_seconds": 74, "is_published": True},
    }
    repo.get_orders_summary.return_value = {"count": 4, "total_kopecks": 1_234_500}
    repo.get_product_counts.return_value = {"total": 2, "published": 1, "drafts": 1}
    for key, value in repo_overrides.items():
        getattr(repo, key).return_value = value
    return CompanyAnalyticsService(repo)


def summary_payload(
    *, views=0, impressions=0, actions=None, uniques=None, positions=None, **metrics
):
    return {
        "metrics": {
            "views": views,
            "card_impressions": impressions,
            "actions": actions or {},
            **metrics,
        },
        "by_source": {},
        "positions": positions or {},
        **({"uniques": uniques} if uniques else {}),
    }


# --------------------------------------------------------------------------- #
# Права
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_stranger_cannot_read_company_analytics():
    """Единственная проверка прав во всей цепочке живёт здесь.

    Сервис аналитики отвечает про любой entity_id — если пропустить чужого тут,
    он получит чужие числа целиком.
    """
    service = make_service()
    with pytest.raises(HTTPException) as exc:
        await service.get_overview(COMPANY_ID, STRANGER, PERIOD)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_missing_company_is_404_not_403():
    """404 на несуществующую — чтобы ручка не работала перебором id."""
    service = make_service(get_owner_user_id=None)
    with pytest.raises(HTTPException) as exc:
        await service.get_overview(COMPANY_ID, STRANGER, PERIOD)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_admin_reads_any_company():
    service = make_service()
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=summary_payload())
        result = await service.get_overview(COMPANY_ID, ADMIN, PERIOD)
    assert result.period.days == 31


# --------------------------------------------------------------------------- #
# Что уезжает в аналитику
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_analytics_receives_only_own_entity_ids():
    """Список id — это и есть вся изоляция компаний друг от друга."""
    service = make_service()
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=summary_payload())
        await service.get_overview(COMPANY_ID, OWNER, PERIOD)

    calls = client.summary.call_args_list
    by_type = {c.kwargs["entity_type"]: c.kwargs["entity_ids"] for c in calls}
    assert by_type["company"] == [COMPANY_ID]
    assert by_type["product"] == [101, 102]
    assert by_type["video_post"] == [9]


@pytest.mark.asyncio
async def test_company_without_products_does_not_call_analytics_with_empty_list():
    """Пустой набор ручка отвергает, а компания без товаров — штатное состояние."""
    service = make_service(
        get_product_ids=[], get_video_post_ids=[],
        get_product_counts={"total": 0, "published": 0, "drafts": 0},
    )
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=summary_payload())
        result = await service.get_overview(COMPANY_ID, OWNER, PERIOD)

    called_types = [c.kwargs["entity_type"] for c in client.summary.call_args_list]
    assert called_types == ["company"]
    assert result.products.objects == 0
    assert result.products.views == 0


# --------------------------------------------------------------------------- #
# Доли и пороги
# --------------------------------------------------------------------------- #

def test_rate_below_threshold_is_none_not_zero():
    """«CTR 50% на двух показах» — не метрика; прочерк честнее нуля."""
    assert _rate(1, 2, 100) is None
    assert _rate(0, 0, 100) is None
    assert _rate(25, 100, 100) == 0.25


def test_rate_zero_numerator_is_real_zero():
    """А вот 0 из 500 — это настоящий ноль, и прятать его нельзя."""
    assert _rate(0, 500, 100) == 0.0


@pytest.mark.asyncio
async def test_ctr_appears_only_above_threshold():
    service = make_service()
    payload = summary_payload(views=30, impressions=1000, actions={"contacts_click": 7})
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=payload)
        result = await service.get_overview(COMPANY_ID, OWNER, PERIOD)

    assert result.profile.ctr == 0.03
    assert result.profile.contacts_clicks == 7


# --------------------------------------------------------------------------- #
# Воронка и два источника
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_funnel_stops_at_checkout_and_orders_stay_beside_it():
    """Воронка заканчивается оформлением, заказы едут отдельным полем.

    Шаги воронки считаются по событиям приложения, а `orders` — по таблице
    заказов, куда попадают и веб, и правки менеджера. Пятым шагом это давало бы
    долю с чужим числителем, поэтому заказы стоят рядом, а не внутри.
    """
    service = make_service()
    payload = summary_payload(
        views=200, impressions=5000,
        actions={"add_to_cart": 40, "checkout_started": 12},
    )
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=payload)
        result = await service.get_overview(COMPANY_ID, OWNER, PERIOD)

    steps = {s.key: s.value for s in result.funnel}
    assert steps["card_impressions"] == 5000
    assert steps["views"] == 200
    assert steps["add_to_cart"] == 40
    assert steps["checkout_started"] == 12
    assert "orders" not in steps
    assert result.orders.count == 4
    assert result.orders.total_kopecks == 1_234_500
    # Первый шаг не с чем сравнивать — доли у него нет.
    assert result.funnel[0].rate_from_previous is None
    assert result.funnel[1].rate_from_previous == 0.04


@pytest.mark.asyncio
async def test_funnel_rate_needs_a_base():
    """Доля перехода не считается от горстки событий на прошлом шаге.

    «50% дошли до оформления» на двух добавлениях в корзину — не результат, а
    шум, и стоит он в самом заметном месте экрана. Тот же порог у воронок
    специалиста, число одно на оба кабинета.
    """
    service = make_service()
    payload = summary_payload(
        views=settings.ANALYTICS_FUNNEL_MIN_BASE, impressions=5000,
        actions={"add_to_cart": 2, "checkout_started": 1},
    )
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=payload)
        result = await service.get_overview(COMPANY_ID, OWNER, PERIOD)

    steps = {s.key: s for s in result.funnel}
    # Открытий ровно на пороге — доля «положили в корзину» считается.
    assert steps["add_to_cart"].rate_from_previous is not None
    # А в корзину положили дважды: доля оформления от них не считается вовсе.
    # Прочерк, а не ноль: ноль означал бы «никто не пошёл оформлять».
    assert steps["checkout_started"].rate_from_previous is None
    assert steps["checkout_started"].value == 1


@pytest.mark.asyncio
async def test_video_retention_counts_from_player_starts():
    """У видео `views` — досмотр, знаменатель удержания — запуски плеера."""
    service = make_service()

    async def fake_summary(*, entity_type, **kwargs):
        if entity_type == "video_post":
            return summary_payload(views=300, impressions=0, video_impressions=1000)
        return summary_payload()

    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(side_effect=fake_summary)
        result = await service.get_overview(COMPANY_ID, OWNER, PERIOD)

    assert result.video_posts.video_impressions == 1000
    assert result.video_posts.retention == 0.3
    # CTR карточки при этом не считается — показов не было.
    assert result.video_posts.ctr is None


# --------------------------------------------------------------------------- #
# Период
# --------------------------------------------------------------------------- #

def test_period_rejects_reversed_range():
    service = make_service()
    with pytest.raises(HTTPException) as exc:
        service.resolve_period(date(2026, 8, 1), date(2026, 7, 1))
    assert exc.value.status_code == 400


def test_period_rejects_too_long_range():
    service = make_service()
    with pytest.raises(HTTPException) as exc:
        service.resolve_period(date(2020, 1, 1), date(2026, 1, 1))
    assert exc.value.status_code == 400


def test_period_defaults_to_last_30_days():
    service = make_service()
    period = service.resolve_period(None, date(2026, 7, 31))
    assert period.date_from == date(2026, 7, 2)
    assert period.days == 30


# --------------------------------------------------------------------------- #
# Топ товаров
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_unknown_sort_is_400_not_503():
    """Отвергнуть кривую сортировку должны мы, а не чужой сервис.

    Иначе пользователь увидел бы «аналитика недоступна» вместо «нет такой
    сортировки», а в логах лежал бы ложный признак сбоя аналитики.
    """
    service = make_service()
    with pytest.raises(HTTPException) as exc:
        await service.get_products(COMPANY_ID, OWNER, PERIOD, "; DROP TABLE", 20)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_products_top_joins_names_from_mydb():
    """Названий и цен в аналитике нет и быть не должно — она хранит только id."""
    service = make_service()
    items = [{
        "entity_id": 101,
        "metrics": {"views": 300, "card_impressions": 2000,
                    "actions": {"add_to_cart": 45, "favorite_added": 6}},
    }]
    with patch("app.services.company_analytics.analytics_client") as client:
        client.top = AsyncMock(return_value=items)
        result = await service.get_products(COMPANY_ID, OWNER, PERIOD, "views", 20)

    row = result.items[0]
    assert row.product_id == 101
    assert row.name == "Диван"
    assert row.sku == "DV-1"
    assert row.price == 15000
    assert row.ctr == 0.15
    assert row.cart_rate == 0.15
    assert row.favorites_added == 6


@pytest.mark.asyncio
async def test_significance_threshold_applies_only_to_share_sorts():
    """Для «топ по просмотрам» порог прятал бы живые товары с малым числом показов."""
    service = make_service()
    with patch("app.services.company_analytics.analytics_client") as client:
        client.top = AsyncMock(return_value=[])

        await service.get_products(COMPANY_ID, OWNER, PERIOD, "views", 20)
        assert client.top.call_args.kwargs["min_card_impressions"] == 0

        await service.get_products(COMPANY_ID, OWNER, PERIOD, "low_ctr", 20)
        assert client.top.call_args.kwargs["min_card_impressions"] > 0

        await service.get_products(COMPANY_ID, OWNER, PERIOD, "low_cart", 20)
        assert client.top.call_args.kwargs["min_views"] > 0


@pytest.mark.asyncio
async def test_products_offset_pages_without_overlap():
    """Вторая страница продолжает первую, а не повторяет её.

    Ручка аналитики не умеет offset, поэтому страница режется здесь — из
    одного и того же упорядоченного набора. Спрашивать у аналитики
    `limit=offset+limit` и брать хвост было бы тем же самым, но без `total`,
    а без него страницы нечем нарисовать.
    """
    service = make_service(find_product_ids=[101, 102, 103, 104])
    rows = [
        {"entity_id": pid, "metrics": {"views": 10, "card_impressions": 100,
                                       "actions": {"add_to_cart": 1}}}
        for pid in (101, 102, 103, 104)
    ]
    with patch("app.services.company_analytics.analytics_client") as client:
        client.top = AsyncMock(return_value=rows)
        first = await service.get_products(
            COMPANY_ID, OWNER, PERIOD, "views", 2, offset=0
        )
        second = await service.get_products(
            COMPANY_ID, OWNER, PERIOD, "views", 2, offset=2
        )

    assert [r.product_id for r in first.items] == [101, 102]
    assert [r.product_id for r in second.items] == [103, 104]
    assert first.total == second.total == 4, "total — весь набор, а не размер страницы"


@pytest.mark.asyncio
async def test_products_q_filters_by_name_and_sku():
    """Поиск отсекает товары ДО похода в аналитику.

    Аналитика не знает ни названий, ни артикулов — она хранит id и счётчики.
    Поэтому запрос уходит в mydb, а в аналитику едет уже суженный список id.
    """
    service = make_service(find_product_ids=[102])
    with patch("app.services.company_analytics.analytics_client") as client:
        client.top = AsyncMock(return_value=[])
        await service.get_products(COMPANY_ID, OWNER, PERIOD, "views", 20, q="дв-1")

    service.repo.find_product_ids.assert_awaited_once_with(COMPANY_ID, "дв-1")
    assert client.top.call_args.kwargs["entity_ids"] == [102]


@pytest.mark.asyncio
async def test_products_search_sql_covers_name_and_sku_with_parameters():
    """Ищем по обоим полям, и строка пользователя едет параметром.

    Артикул набирают чаще названия — по нему товар и находят на складе.
    `company_id` стоит в WHERE, а не сверяется потом на питоне: иначе поиск
    сначала прочитал бы чужие строки.
    """
    repo = CompanyAnalyticsRepository(AsyncMock())
    repo.pool.fetch.return_value = []
    await repo.find_product_ids(COMPANY_ID, "дв-1")

    sql, *args = repo.pool.fetch.call_args.args
    assert "name" in sql and "sku" in sql
    assert "company_id = $1" in sql
    assert "дв-1" not in sql, "строка пользователя не склеивается в SQL"
    assert COMPANY_ID in args
    assert any("дв-1" in str(a) for a in args)


@pytest.mark.asyncio
async def test_products_sort_unseen_returns_catalog_products_with_no_impressions():
    """«Не показывались» — это разность каталога и того, что видела аналитика.

    Список приходит из аналитики, поэтому товар без единого события не
    попадает в него вовсе — а это первый товар, о котором надо знать. Отдельной
    ручки в сервисе аналитики для этого не нужно: полный набор id и так собран
    на каждый запрос.
    """
    service = make_service(
        find_product_ids=[101, 102, 103],
        get_product_cards={
            103: {"name": "Кресло", "sku": "KR-9", "price": None,
                  "unit": None, "image_url": None},
        },
    )
    seen = [
        {"entity_id": 101, "metrics": {"views": 10, "card_impressions": 100,
                                       "actions": {}}},
        {"entity_id": 102, "metrics": {"views": 1, "card_impressions": 5,
                                       "actions": {}}},
    ]
    with patch("app.services.company_analytics.analytics_client") as client:
        client.top = AsyncMock(return_value=seen)
        result = await service.get_products(COMPANY_ID, OWNER, PERIOD, "unseen", 20)

    assert [r.product_id for r in result.items] == [103]
    assert result.total == 1
    assert result.items[0].name == "Кресло"
    # Спрашиваем весь каталог: любой меньший limit оставил бы часть товаров
    # «невиданными» только потому, что они не влезли в топ.
    assert client.top.call_args.kwargs["limit"] == 3
    assert client.top.call_args.kwargs["min_card_impressions"] == 0


@pytest.mark.asyncio
async def test_products_unseen_rows_have_zero_counters_and_null_rates():
    """Два разных вида пустоты в одной строке, и смешивать их нельзя.

    Показов правда не было — счётчики честные нули. А доля не «ноль
    процентов», а не определена: делить не на что.
    """
    service = make_service(
        find_product_ids=[103],
        get_product_cards={
            103: {"name": "Кресло", "sku": "KR-9", "price": None,
                  "unit": None, "image_url": None},
        },
    )
    with patch("app.services.company_analytics.analytics_client") as client:
        client.top = AsyncMock(return_value=[])
        result = await service.get_products(COMPANY_ID, OWNER, PERIOD, "unseen", 20)

    row = result.items[0]
    assert row.card_impressions == 0
    assert row.views == 0
    assert row.add_to_cart == 0
    assert row.favorites_added == 0
    assert row.ctr is None, "ноль показов — не нулевая доля, а её отсутствие"
    assert row.cart_rate is None


# --------------------------------------------------------------------------- #
# График
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_timeline_rejects_unknown_scope():
    service = make_service()
    with pytest.raises(HTTPException) as exc:
        await service.get_timeline(COMPANY_ID, OWNER, PERIOD, "everything")
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_timeline_returns_only_days_with_events():
    """Пропуски достраивает клиент: гонять нули за каждый день периода незачем."""
    service = make_service()
    days = [
        {"day": "2026-07-01", "metrics": {"views": 3, "card_impressions": 40,
                                          "actions": {"contacts_click": 1}}},
        {"day": "2026-07-05", "metrics": {"views": 1, "card_impressions": 10,
                                          "actions": {}}},
    ]
    with patch("app.services.company_analytics.analytics_client") as client:
        client.timeline = AsyncMock(return_value=days)
        result = await service.get_timeline(COMPANY_ID, OWNER, PERIOD, "profile")

    assert [p.day for p in result.points] == [date(2026, 7, 1), date(2026, 7, 5)]
    assert result.points[0].contacts_clicks == 1
    assert result.points[1].contacts_clicks == 0


@pytest.mark.asyncio
async def test_catalog_counts_come_from_mydb_not_a_list_endpoint():
    """Состав каталога считается запросом, а не листингом товаров.

    Списочной ручки у товаров нет и не будет — листингом занимается Typesense,
    а `GET /api/products/` отвечает 405. Кабинету нужны три числа, и агрегатный
    запрос дешевле любого списка.
    """
    service = make_service(
        get_product_counts={"total": 120, "published": 95, "drafts": 25}
    )
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=summary_payload())
        result = await service.get_overview(COMPANY_ID, OWNER, PERIOD)

    assert result.products.objects == 120
    assert result.products.published == 95
    assert result.products.drafts == 25


# --------------------------------------------------------------------------- #
# Сравнение с предыдущим периодом
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_compare_is_off_by_default():
    """Без запроса сравнение не считается: это удвоение работы ради дельты."""
    service = make_service()
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=summary_payload())
        result = await service.get_overview(COMPANY_ID, OWNER, PERIOD)

    assert result.previous is None
    assert client.summary.await_count == 3  # профиль, товары, видео


@pytest.mark.asyncio
async def test_compare_previous_shifts_period_by_its_own_length():
    """Период сдвигается на свою длину — сравнивать 31 день с 30 нельзя."""
    service = make_service()
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=summary_payload(views=10, impressions=200))
        result = await service.get_overview(COMPANY_ID, OWNER, PERIOD, compare=True)

    assert result.previous is not None
    assert result.previous.period.days == PERIOD.days
    assert result.previous.period.date_from == date(2026, 5, 31)
    assert result.previous.period.date_to == date(2026, 6, 30)
    # Заказы за прошлый период спрашиваются отдельно и по сдвинутым датам.
    ranges = {c.args[1:] for c in service.repo.get_orders_summary.call_args_list}
    assert (date(2026, 5, 31), date(2026, 6, 30)) in ranges


# --------------------------------------------------------------------------- #
# Страница одного товара
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_foreign_product_is_404():
    """Чужой товар — 404, а не 403: подтверждать его существование незачем."""
    service = make_service(get_product_card=None)
    with pytest.raises(HTTPException) as exc:
        await service.get_product(COMPANY_ID, OWNER, 999, PERIOD)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_product_position_needs_its_own_denominator():
    """Средняя позиция делится на события С ПОЗИЦИЕЙ, а не на все.

    Позицию несут не все события: деля на общее число, мы занижали бы среднюю
    ровно там, где данных меньше всего, — и молча.
    """
    service = make_service()
    own = summary_payload(
        views=214, impressions=2140,
        actions={"add_to_cart": 12, "favorite_added": 9, "share": 3},
        positions={"impression": {"sum": 8560, "count": 1712, "total": 2140}},
    )

    async def fake_summary(*, entity_ids, **kwargs):
        return own if entity_ids == [101] else summary_payload(views=100, impressions=2000)

    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(side_effect=fake_summary)
        # Каталожный ранг ходит в `top`; здесь он не проверяется.
        client.top = AsyncMock(return_value=[])
        result = await service.get_product(COMPANY_ID, OWNER, 101, PERIOD)

    assert result.position.average == 5.0
    assert result.position.events_with_position == 1712
    assert result.position.events_total == 2140
    assert result.totals.ctr == 0.1
    assert result.totals.shares == 3
    assert result.product.name == "Диван"
    # Сравнение — с каталогом за ТОТ ЖЕ период.
    assert result.catalog_average.ctr == 0.05


@pytest.mark.asyncio
async def test_position_absent_is_none_not_zero():
    """Нет позиций — прочерк. Ноль читался бы как «первое место»."""
    service = make_service()
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=summary_payload(views=5, impressions=50))
        # Каталожный ранг ходит в `top`; здесь он не проверяется.
        client.top = AsyncMock(return_value=[])
        result = await service.get_product(COMPANY_ID, OWNER, 101, PERIOD)

    assert result.position.average is None
    assert result.position.events_with_position == 0


@pytest.mark.asyncio
async def test_product_compare_previous_returns_previous_totals():
    """?compare=previous добавляет итоги за предыдущее окно той же длины.

    Считать вторым запросом с клиента нельзя: два окна разъезжаются на границе
    суток, поэтому границы выводятся здесь из одного `period`.
    """
    service = make_service()
    current = summary_payload(
        views=214, impressions=2140,
        actions={"add_to_cart": 12, "favorite_added": 9},
    )
    previous = summary_payload(
        views=100, impressions=1000,
        actions={"add_to_cart": 4, "favorite_added": 2},
    )

    async def fake_summary(*, entity_ids, date_from, **kwargs):
        if entity_ids != [101]:
            return summary_payload(views=100, impressions=2000)
        return previous if date_from == "2026-05-31" else current

    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(side_effect=fake_summary)
        # Каталожный ранг ходит в `top`; здесь он не проверяется.
        client.top = AsyncMock(return_value=[])
        result = await service.get_product(
            COMPANY_ID, OWNER, 101, PERIOD, compare=True
        )

    assert result.previous is not None
    assert result.previous.card_impressions == 1000
    assert result.previous.views == 100
    assert result.previous.add_to_cart == 4
    assert result.previous.favorites_added == 2
    # Итоги текущего периода сравнением не задеты.
    assert result.totals.card_impressions == 2140


@pytest.mark.asyncio
async def test_product_without_compare_has_null_previous():
    """Без запроса сравнение не считается — лишний поход в аналитику."""
    service = make_service()
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=summary_payload(views=5, impressions=50))
        # Каталожный ранг ходит в `top`; здесь он не проверяется.
        client.top = AsyncMock(return_value=[])
        result = await service.get_product(COMPANY_ID, OWNER, 101, PERIOD)

    assert result.previous is None
    assert client.summary.await_count == 2  # свой товар и каталог


def top_row(entity_id, *, views=0, impressions=0, cart=0, visible_ms=0):
    """Строка выдачи `top` — то же, что отдаёт сервис аналитики по товару."""
    return {
        "entity_id": entity_id,
        "metrics": {
            "views": views,
            "card_impressions": impressions,
            "card_visible_ms": visible_ms,
            "actions": {"add_to_cart": cart},
        },
    }


@pytest.mark.asyncio
async def test_product_catalog_rank_counts_only_products_with_rate():
    """Медиана и ранг считаются по товарам с определённой долей.

    Товар без показов не ноль, а неизвестное: он не попадает ни в знаменатель
    ранга, ни в выборку медианы. Иначе «12-й из 340» считался бы от числа
    строк в каталоге, а медиана съезжала бы вниз ровно на тех товарах, про
    которые мы не знаем ничего.
    """
    service = make_service(get_product_ids=[101, 102, 103, 104])
    rows = [
        top_row(103, views=300, impressions=1000, cart=30, visible_ms=2_000_000),
        top_row(101, views=200, impressions=1000, cart=20, visible_ms=1_000_000),
        top_row(102, views=100, impressions=1000, cart=5, visible_ms=1_500_000),
        top_row(104),
    ]
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=summary_payload(views=100, impressions=2000))
        client.top = AsyncMock(return_value=rows)
        result = await service.get_product(COMPANY_ID, OWNER, 101, PERIOD)

    rank = result.catalog_rank
    assert rank.total == 3, "товар без показов в знаменатель не идёт"
    assert rank.rank == 2
    assert rank.median_ctr == 0.2
    assert rank.median_cart_rate == 0.1
    assert rank.median_visible_ms_per_impression == 1500.0
    # Порог значимости просим и у самой ручки: обе стороны понимают
    # «доля определена» одинаково.
    assert (
        client.top.call_args.kwargs["min_card_impressions"]
        == settings.ANALYTICS_CTR_MIN_IMPRESSIONS
    )


@pytest.mark.asyncio
async def test_product_absent_from_top_has_no_rank_but_keeps_total():
    """Мало показов — прочерк, а не последнее место.

    Товара нет в выдаче, потому что его доля не определена; сказать «340-й из
    340» значило бы выдать отсутствие данных за худший результат.
    """
    service = make_service(get_product_ids=[101, 102, 103])
    rows = [
        top_row(102, views=300, impressions=1000, cart=30, visible_ms=2_000_000),
        top_row(103, views=100, impressions=1000, cart=10, visible_ms=1_000_000),
    ]
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=summary_payload(views=100, impressions=2000))
        client.top = AsyncMock(return_value=rows)
        result = await service.get_product(COMPANY_ID, OWNER, 101, PERIOD)

    assert result.catalog_rank.rank is None
    assert result.catalog_rank.total == 2
    assert result.catalog_rank.median_ctr == 0.2


@pytest.mark.asyncio
async def test_catalog_rank_empty_when_nothing_to_compare_with():
    """Ни одной определённой доли — сравнивать не с чем, и чисел быть не должно."""
    service = make_service()
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value=summary_payload(views=5, impressions=50))
        client.top = AsyncMock(return_value=[])
        result = await service.get_product(COMPANY_ID, OWNER, 101, PERIOD)

    assert result.catalog_rank.total == 0
    assert result.catalog_rank.rank is None
    assert result.catalog_rank.median_ctr is None
    assert result.catalog_rank.median_visible_ms_per_impression is None


# --------------------------------------------------------------------------- #
# Ролики
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_video_retention_curve_and_two_denominators():
    """Удержание — от запусков плеера, досмотры до конца — от просмотров."""
    service = make_service()
    own = summary_payload(
        views=1210, impressions=5400, video_impressions=1820,
        watch_time_ms=33_900_000, completions=262,
        reached_25=1090, reached_50=742, reached_75=415, reached_100=262,
        loops_sum=190, sound_on_count=496,
        actions={"share": 31},
    )

    async def fake_summary(*, entity_ids, **kwargs):
        return own if entity_ids == [9] else summary_payload()

    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(side_effect=fake_summary)
        result = await service.get_video(COMPANY_ID, OWNER, 9, PERIOD)

    assert result.totals.retention == round(1210 / 1820, 4)
    assert result.totals.completion_rate == round(262 / 1210, 4)
    assert result.totals.avg_watch_ms == 33_900_000 // 1210
    assert result.totals.loops == 190
    assert result.totals.sound_on_rate == round(496 / 1210, 4)
    assert result.totals.shares == 31
    # Кривая накопительная: каждая корзина не меньше следующей.
    curve = result.retention_curve
    assert curve.base == 1210
    assert curve.reached_25 >= curve.reached_50 >= curve.reached_75 >= curve.reached_100
    assert result.video.duration_ms == 74_000


@pytest.mark.asyncio
async def test_foreign_video_is_404():
    service = make_service(get_video_card=None)
    with pytest.raises(HTTPException) as exc:
        await service.get_video(COMPANY_ID, OWNER, 4471, PERIOD)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_video_retention_sort_gets_its_own_threshold():
    """Порог удержания считается по запускам — это его знаменатель."""
    service = make_service()
    with patch("app.services.company_analytics.analytics_client") as client:
        client.top = AsyncMock(return_value=[])

        await service.get_videos(COMPANY_ID, OWNER, PERIOD, "views", 20)
        assert client.top.call_args.kwargs["min_video_impressions"] == 0

        await service.get_videos(COMPANY_ID, OWNER, PERIOD, "retention", 20)
        assert client.top.call_args.kwargs["min_video_impressions"] > 0


@pytest.mark.asyncio
async def test_videos_unknown_sort_is_400():
    service = make_service()
    with pytest.raises(HTTPException) as exc:
        await service.get_videos(COMPANY_ID, OWNER, PERIOD, "ctr", 20)
    assert exc.value.status_code == 400


# --------------------------------------------------------------------------- #
# Разрезы
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_breakdown_folds_rows_by_action_and_total():
    service = make_service()
    rows = [
        {"action": "contacts_click", "value": "phone", "count": 40},
        {"action": "contacts_click", "value": "telegram", "count": 12},
        {"action": "view", "value": "phone", "count": 5},
    ]
    with patch("app.services.company_analytics.analytics_client") as client:
        client.breakdown = AsyncMock(return_value=rows)
        result = await service.get_breakdown(
            COMPANY_ID, OWNER, PERIOD, "contact_method", "profile", None
        )

    assert [v.value for v in result.total] == ["phone", "telegram"]
    assert result.total[0].count == 45
    assert result.by_action["contacts_click"][0].value == "phone"


@pytest.mark.asyncio
async def test_breakdown_contact_resolves_labels_from_profile():
    """Разрез по контактам приезжает id, а на экран уходит подпись компании.

    Одинаковые подписи складываются: «Другое» у компании легко заведено дважды,
    и присваивание вместо сложения потеряло бы один из контактов. Контакт, уже
    удалённый из профиля, остаётся в агрегате навсегда — показываем это прямо, а
    не голым id, гадать над которым владельцу нечем.
    """
    service = make_service(
        get_contact_labels={"1": "ВКонтакте", "2": "Макс", "3": "Макс"},
    )
    rows = [
        {"action": "contacts_click", "value": "1", "count": 31},
        {"action": "contacts_click", "value": "2", "count": 10},
        {"action": "contacts_click", "value": "3", "count": 8},
        {"action": "contacts_click", "value": "77", "count": 4},
    ]
    with patch("app.services.company_analytics.analytics_client") as client:
        client.breakdown = AsyncMock(return_value=rows)
        result = await service.get_breakdown(
            COMPANY_ID, OWNER, PERIOD, "contact", "profile", None
        )

    assert [(v.value, v.count) for v in result.total] == [
        ("ВКонтакте", 31),
        ("Макс", 18),
        ("Удалённый контакт", 4),
    ]
    assert result.by_action["contacts_click"][1].value == "Макс"


@pytest.mark.asyncio
async def test_breakdown_contact_does_not_read_labels_without_rows():
    """Пустой разрез не ходит в БД за подписями — подставлять их некуда."""
    service = make_service(get_contact_labels={})
    with patch("app.services.company_analytics.analytics_client") as client:
        client.breakdown = AsyncMock(return_value=[])
        await service.get_breakdown(
            COMPANY_ID, OWNER, PERIOD, "contact", "profile", None
        )

    service.repo.get_contact_labels.assert_not_awaited()


@pytest.mark.asyncio
async def test_share_channel_is_not_a_dimension_we_expose():
    """«Куда поделились» мы знать не можем — в событии лежит пункт меню.

    Отказ здесь намеренный: подписать этот счётчик как «куда отправили ссылку»
    значило бы выдать выбор пункта меню за факт доставки.
    """
    service = make_service()
    with pytest.raises(HTTPException) as exc:
        await service.get_breakdown(
            COMPANY_ID, OWNER, PERIOD, "share_channel", "profile", None
        )
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_breakdown_sends_only_own_entity_ids():
    """Та же изоляция, что и везде: список id — единственная защита."""
    service = make_service()
    with patch("app.services.company_analytics.analytics_client") as client:
        client.breakdown = AsyncMock(return_value=[])
        await service.get_breakdown(COMPANY_ID, OWNER, PERIOD, "city", "products", None)

    assert client.breakdown.call_args.kwargs["entity_ids"] == [101, 102]
    assert client.breakdown.call_args.kwargs["entity_type"] == "product"


@pytest.mark.asyncio
async def test_products_ask_analytics_for_the_whole_catalog():
    """Каталог целиком уезжает в аналитику одним запросом, без усечения.

    Просим весь набор, а не страницу: иначе нечем посчитать, сколько всего
    строк под фильтром. Каталог из 240 товаров когда-то упирался в потолок
    ручки (тогда он был 200) и возвращал ошибку, а кабинет показывал пустой
    список: числа есть, а на экране их нет.
    """
    catalog = list(range(1, 241))
    service = make_service(find_product_ids=catalog)
    with patch("app.services.company_analytics.analytics_client") as client:
        client.top = AsyncMock(return_value=[])
        await service.get_products(COMPANY_ID, OWNER, PERIOD, "views", 20)

    assert client.top.call_args.kwargs["limit"] == len(catalog)


@pytest.mark.asyncio
async def test_products_limit_never_exceeds_analytics_ceiling():
    """Каталог больше потолка ручки обрезается на нашей стороне.

    Потолок проверяется подменённым, а не настоящим: смысл теста в правиле, а
    не в числе, и настоящее значение стоит десятками тысяч, ради которых
    пришлось бы строить такой же список.
    """
    catalog = list(range(1, 301))
    service = make_service(find_product_ids=catalog)
    with (
        patch("app.services.company_analytics.ANALYTICS_TOP_MAX", 100),
        patch("app.services.company_analytics.analytics_client") as client,
    ):
        client.top = AsyncMock(return_value=[])
        await service.get_products(COMPANY_ID, OWNER, PERIOD, "views", 20)

    assert client.top.call_args.kwargs["limit"] == 100


@pytest.mark.asyncio
async def test_catalog_rank_limit_never_exceeds_analytics_ceiling():
    """То же на странице товара: сравнение с каталогом просит топ по CTR."""
    catalog = list(range(1, 301))
    service = make_service(find_product_ids=catalog)
    service.repo.get_product_ids.return_value = catalog
    service.repo.get_product_card.return_value = {"name": "Диван", "is_published": True}
    with (
        patch("app.services.company_analytics.ANALYTICS_TOP_MAX", 100),
        patch("app.services.company_analytics.analytics_client") as client,
    ):
        client.summary = AsyncMock(return_value={})
        client.top = AsyncMock(return_value=[])
        await service.get_product(COMPANY_ID, OWNER, 1, PERIOD)

    assert client.top.call_args.kwargs["limit"] == 100


@pytest.mark.asyncio
async def test_unseen_asks_analytics_in_chunks_and_keeps_every_seen_id():
    """«Не показывались» опрашивает аналитику пачками, без усечения.

    Здесь потолок нельзя применить как усечение: непрочитанный хвост
    показанных товаров превратился бы в товары «без единого показа», то есть
    ровно в тот список, ради которого сортировка и существует. Пачки остаются
    даже теперь, когда потолок ручки выше любого живого каталога: они ничего
    не стоят, пока пачка одна, и оказываются единственной защитой, если
    каталог его перерастёт.
    """
    catalog = list(range(1, 301))
    service = make_service(find_product_ids=catalog)
    # Показывали по одному товару из каждой пачки: 1 из первой, 101 из второй.
    seen_by_chunk = {1: [{"entity_id": 1}], 101: [{"entity_id": 101}]}
    with (
        patch("app.services.company_analytics.ANALYTICS_TOP_MAX", 100),
        patch("app.services.company_analytics.analytics_client") as client,
    ):
        client.top = AsyncMock(
            side_effect=lambda **kw: seen_by_chunk.get(kw["entity_ids"][0], [])
        )
        result = await service.get_products(COMPANY_ID, OWNER, PERIOD, "unseen", 20)

    assert client.top.await_count == 3, "три пачки по сто на 300 товаров"
    assert all(
        call.kwargs["limit"] <= 100 for call in client.top.await_args_list
    )
    assert result.total == 298, "оба показанных товара исключены, а не один"
    assert 1 not in [r.product_id for r in result.items]


@pytest.mark.asyncio
async def test_visible_median_ignores_products_that_never_reported_time():
    """Ноль миллисекунд на экране — «не измеряли», а не «нисколько».

    Показ длиной в ноль миллисекунд невозможен: поле не прислал продюсер.
    Товары с нулём в выборку медианы не идут — иначе мерка, с которой
    сравнивают время карточки на экране, состояла бы из неизмеренного.
    """
    service = make_service(find_product_ids=[101, 102, 103])
    rows = [
        top_row(101, views=20, impressions=100, visible_ms=0),
        top_row(102, views=20, impressions=100, visible_ms=120_000),
        top_row(103, views=20, impressions=100, visible_ms=100_000),
    ]
    service.repo.get_product_ids.return_value = [101, 102, 103]
    service.repo.get_product_card.return_value = {"name": "Диван", "is_published": True}
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value={})
        client.top = AsyncMock(return_value=rows)
        result = await service.get_product(COMPANY_ID, OWNER, 102, PERIOD)

    # Медиана двух измеренных (1200 и 1000 мс на показ), а не трёх со стоящим
    # посередине нулём.
    assert result.catalog_rank.median_visible_ms_per_impression == 1100.0


@pytest.mark.asyncio
async def test_visible_median_is_none_when_nobody_reported_time():
    """Никто не прислал время — прочерк, а не ноль."""
    service = make_service(find_product_ids=[101, 102])
    rows = [
        top_row(101, views=20, impressions=100, visible_ms=0),
        top_row(102, views=20, impressions=100, visible_ms=0),
    ]
    service.repo.get_product_ids.return_value = [101, 102]
    service.repo.get_product_card.return_value = {"name": "Диван", "is_published": True}
    with patch("app.services.company_analytics.analytics_client") as client:
        client.summary = AsyncMock(return_value={})
        client.top = AsyncMock(return_value=rows)
        result = await service.get_product(COMPANY_ID, OWNER, 101, PERIOD)

    assert result.catalog_rank.median_visible_ms_per_impression is None

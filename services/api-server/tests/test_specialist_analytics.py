"""Кабинет аналитики специалиста.

Проверяется то же главное, что и у компании: права (аналитика их не проверяет и
не может), изоляция через список id, правило «доли нет там, где нет
знаменателя», — плюс то, что есть только здесь: идеи не смешиваются с
портфолио, а воронка проекта кончается избранным, потому что дальше у работы
шагов не существует.
"""
from datetime import date
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.config import settings
from app.models.specialist_analytics import Period
from app.models.users import UserType
from app.services.specialist_analytics import SpecialistAnalyticsService, _rate

SPECIALIST_ID = 12
OWNER = {"id": 90, "user_type": UserType.SPECIALIST}
STRANGER = {"id": 91, "user_type": UserType.SPECIALIST}
COMPANY = {"id": 92, "user_type": UserType.COMPANY}
ADMIN = {"id": 1, "user_type": UserType.ADMIN}

PERIOD = Period(date_from=date(2026, 7, 1), date_to=date(2026, 7, 30), days=30)

CARD = {
    "id": 501, "name": "Квартира на Мира", "type": "design_project",
    "is_active": True, "is_published": True, "is_idea": False,
    "created_at": None, "thumbnail_url": "https://s3/p.webp", "product_count": 7,
}


def make_service(**repo_overrides) -> SpecialistAnalyticsService:
    repo = AsyncMock()
    repo.get_owner_user_id.return_value = OWNER["id"]
    repo.get_specialist_id_by_user.return_value = SPECIALIST_ID
    repo.get_project_ids.return_value = [501, 502]
    repo.find_project_ids.return_value = [501, 502]
    repo.get_project_counts.return_value = {
        "total": 2, "published": 1, "drafts": 1, "ideas": 3,
    }
    repo.get_project_cards.return_value = {501: CARD, 502: {**CARD, "id": 502}}
    repo.get_project_card.return_value = CARD
    repo.get_project_products.return_value = []
    repo.get_contact_labels.return_value = {}
    for key, value in repo_overrides.items():
        getattr(repo, key).return_value = value
    return SpecialistAnalyticsService(repo)


def summary_payload(*, views=0, impressions=0, actions=None, positions=None, **metrics):
    return {
        "metrics": {
            "views": views,
            "card_impressions": impressions,
            "actions": actions or {},
            **metrics,
        },
        "by_source": {},
        "positions": positions or {},
    }


# --------------------------------------------------------------------------- #
# Права
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_stranger_cannot_read_specialist_analytics(monkeypatch):
    """Единственная проверка прав во всей цепочке живёт в сервисе.

    Сервис аналитики отвечает про любой entity_id — пропустив чужого тут, он
    получил бы чужие числа целиком.
    """
    service = make_service()
    with pytest.raises(HTTPException) as exc:
        await service.get_overview(SPECIALIST_ID, STRANGER, PERIOD)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_company_account_is_refused_too():
    """Компания не «начальник» специалиста: у неё свой кабинет и свои числа."""
    service = make_service()
    with pytest.raises(HTTPException) as exc:
        await service.get_overview(SPECIALIST_ID, COMPANY, PERIOD)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_missing_specialist_is_404_not_403():
    """404 на несуществующую карточку — чтобы ручка не работала перебором id."""
    service = make_service(get_owner_user_id=None)
    with pytest.raises(HTTPException) as exc:
        await service.get_overview(SPECIALIST_ID, OWNER, PERIOD)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_admin_reads_any_specialist(monkeypatch):
    service = make_service()
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary",
        AsyncMock(return_value=summary_payload()),
    )
    result = await service.get_overview(SPECIALIST_ID, ADMIN, PERIOD)
    assert result.period == PERIOD


# --------------------------------------------------------------------------- #
# Изоляция: в аналитику уезжают только свои id
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_analytics_receives_only_own_entity_ids(monkeypatch):
    summary = AsyncMock(return_value=summary_payload())
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary", summary
    )
    await make_service().get_overview(SPECIALIST_ID, OWNER, PERIOD)

    calls = {c.kwargs["entity_type"]: c.kwargs["entity_ids"] for c in summary.call_args_list}
    assert calls["specialist"] == [SPECIALIST_ID]
    assert calls["project"] == [501, 502]


@pytest.mark.asyncio
async def test_specialist_without_projects_does_not_call_analytics_with_empty_list(
    monkeypatch,
):
    """Пустой список ручка отвергает намеренно — а портфолио без работ штатно."""
    summary = AsyncMock(return_value=summary_payload())
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary", summary
    )
    service = make_service(get_project_ids=[])
    await service.get_overview(SPECIALIST_ID, OWNER, PERIOD)

    types = [c.kwargs["entity_type"] for c in summary.call_args_list]
    assert types == ["specialist"]


@pytest.mark.asyncio
async def test_ideas_are_not_counted_as_portfolio(monkeypatch):
    """Идеи — соседний раздел кабинета, и в `objects` их быть не должно."""
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary",
        AsyncMock(return_value=summary_payload()),
    )
    result = await make_service().get_overview(SPECIALIST_ID, OWNER, PERIOD)
    assert result.projects.objects == 2
    assert result.projects.ideas == 3


# --------------------------------------------------------------------------- #
# Доли
# --------------------------------------------------------------------------- #

def test_rate_below_threshold_is_none_not_zero():
    assert _rate(1, 5, settings.ANALYTICS_CTR_MIN_IMPRESSIONS) is None


def test_rate_zero_numerator_is_real_zero():
    """Ноль открытий на тысяче показов — факт, а не отсутствие данных."""
    assert _rate(0, 1000, settings.ANALYTICS_CTR_MIN_IMPRESSIONS) == 0.0


@pytest.mark.asyncio
async def test_profile_ctr_appears_only_above_threshold(monkeypatch):
    below = summary_payload(views=3, impressions=10)
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary",
        AsyncMock(return_value=below),
    )
    result = await make_service().get_overview(SPECIALIST_ID, OWNER, PERIOD)
    assert result.profile.ctr is None

    above = summary_payload(views=200, impressions=1000)
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary",
        AsyncMock(return_value=above),
    )
    result = await make_service().get_overview(SPECIALIST_ID, OWNER, PERIOD)
    assert result.profile.ctr == 0.2


# --------------------------------------------------------------------------- #
# Воронки
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_profile_funnel_ends_with_contacts(monkeypatch):
    """Дальше контактов путь уходит в телефон, где нас нет — шага «заказ» нет."""
    payload = summary_payload(
        views=100, impressions=1000, actions={"contacts_click": 25}
    )
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary",
        AsyncMock(return_value=payload),
    )
    result = await make_service().get_overview(SPECIALIST_ID, OWNER, PERIOD)

    assert [s.key for s in result.profile_funnel] == [
        "card_impressions", "views", "contacts_clicks",
    ]
    assert result.profile_funnel[0].rate_from_previous is None
    assert result.profile_funnel[2].value == 25
    # Доля считается от предыдущего шага, а не от показов.
    assert result.profile_funnel[2].rate_from_previous == 0.25


@pytest.mark.asyncio
async def test_projects_funnel_ends_with_favorites(monkeypatch):
    """Проект нельзя купить: сильнейшее действие над работой — сохранить её."""
    payload = summary_payload(
        views=40, impressions=400, actions={"favorite_added": 8}
    )
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary",
        AsyncMock(return_value=payload),
    )
    result = await make_service().get_overview(SPECIALIST_ID, OWNER, PERIOD)
    assert [s.key for s in result.projects_funnel] == [
        "card_impressions", "views", "favorites_added",
    ]
    assert result.projects_funnel[2].rate_from_previous == 0.2


@pytest.mark.asyncio
async def test_funnel_rate_needs_a_base(monkeypatch):
    """Доля перехода не считается от горстки событий на прошлом шаге.

    Два открытия профиля и один клик по контактам — это «50%», то есть самое
    убедительное число на экране, собранное из трёх событий. Экран объясняет
    такой прочерк словами («считать не от чего»), и до порога он обещал то,
    чего в коде не было.
    """
    payload = summary_payload(
        views=2, impressions=settings.ANALYTICS_FUNNEL_MIN_BASE,
        actions={"contacts_click": 1},
    )
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary",
        AsyncMock(return_value=payload),
    )
    result = await make_service().get_overview(SPECIALIST_ID, OWNER, PERIOD)

    # Показов ровно на пороге — доля открытий считается.
    assert result.profile_funnel[1].rate_from_previous is not None
    # А открытий всего два: доля клика по контактам от них не считается вовсе,
    # и это прочерк, а не ноль — ноль означал бы «никто не нажал».
    assert result.profile_funnel[2].rate_from_previous is None
    assert result.profile_funnel[2].value == 1


# --------------------------------------------------------------------------- #
# Разрезы графика
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scope, expected",
    [
        ("projects", None),
        ("projects_with_products", True),
        ("projects_without_products", False),
    ],
)
async def test_timeline_scope_splits_portfolio_by_products(
    monkeypatch, scope, expected
):
    """Разрез графика доезжает до набора id, а не только до подписи на экране.

    «Сборный интерьер» — это работа с привязанными товарами, и своего поля у
    признака нет: он выводится из `project_products`. Если разрез не дойдёт до
    `get_project_ids`, переключатель на экране будет менять подпись над одним и
    тем же рядом чисел — худший вид неправды, потому что заметить его нечем.
    """
    service = make_service()
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.timeline",
        AsyncMock(return_value=[]),
    )
    await service.get_timeline(SPECIALIST_ID, OWNER, PERIOD, scope)

    service.repo.get_project_ids.assert_awaited_with(
        SPECIALIST_ID, has_products=expected
    )


@pytest.mark.asyncio
async def test_timeline_rejects_unknown_scope():
    """Неизвестный разрез — 400 от нас, а не 503 из аналитики."""
    with pytest.raises(HTTPException) as error:
        await make_service().get_timeline(
            SPECIALIST_ID, OWNER, PERIOD, "projects_with_discount"
        )
    assert error.value.status_code == 400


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
    period = make_service().resolve_period(None, date(2026, 7, 30))
    assert period.days == settings.ANALYTICS_REPORT_DEFAULT_DAYS
    assert period.date_from == date(2026, 7, 1)


# --------------------------------------------------------------------------- #
# Список работ
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_unknown_sort_is_400_not_503():
    """Отвергнутая сортировка — наша 400, а не 503 «аналитика недоступна»."""
    service = make_service()
    with pytest.raises(HTTPException) as exc:
        await service.get_projects(SPECIALIST_ID, OWNER, PERIOD, "nope", 20)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_projects_top_joins_names_from_mydb(monkeypatch):
    top = AsyncMock(return_value=[
        {"entity_id": 501, "metrics": {
            "card_impressions": 1000, "views": 250,
            "actions": {"favorite_added": 12, "share": 3},
        }},
    ])
    monkeypatch.setattr("app.services.specialist_analytics.analytics_client.top", top)

    result = await make_service().get_projects(SPECIALIST_ID, OWNER, PERIOD, "views", 20)
    row = result.items[0]
    assert row.name == "Квартира на Мира"
    assert row.product_count == 7
    assert row.ctr == 0.25
    assert row.shares == 3
    assert result.total == 1


@pytest.mark.asyncio
async def test_significance_threshold_applies_only_to_rate_sorts(monkeypatch):
    top = AsyncMock(return_value=[])
    monkeypatch.setattr("app.services.specialist_analytics.analytics_client.top", top)
    service = make_service()

    await service.get_projects(SPECIALIST_ID, OWNER, PERIOD, "views", 20)
    assert top.call_args.kwargs["min_card_impressions"] == 0

    await service.get_projects(SPECIALIST_ID, OWNER, PERIOD, "low_ctr", 20)
    assert (
        top.call_args.kwargs["min_card_impressions"]
        == settings.ANALYTICS_CTR_MIN_IMPRESSIONS
    )


@pytest.mark.asyncio
async def test_unseen_rows_have_zero_counters_and_null_rate(monkeypatch):
    """Показов правда не было — ноль честный; доля не определена, значит прочерк."""
    top = AsyncMock(return_value=[{"entity_id": 502, "metrics": {}}])
    monkeypatch.setattr("app.services.specialist_analytics.analytics_client.top", top)

    result = await make_service().get_projects(SPECIALIST_ID, OWNER, PERIOD, "unseen", 20)
    assert [row.project_id for row in result.items] == [501]
    assert result.total == 1
    assert result.items[0].card_impressions == 0
    assert result.items[0].ctr is None


@pytest.mark.asyncio
async def test_search_narrows_ids_before_analytics(monkeypatch):
    top = AsyncMock(return_value=[])
    monkeypatch.setattr("app.services.specialist_analytics.analytics_client.top", top)
    service = make_service(find_project_ids=[502])

    # Строку подрезает роутер, а сервис получает её уже готовой — сюда и
    # передаём ровно то, что дойдёт до репозитория.
    await service.get_projects(SPECIALIST_ID, OWNER, PERIOD, "views", 20, q="мира")
    service.repo.find_project_ids.assert_awaited_once_with(
        SPECIALIST_ID, "мира", include_ideas=False, project_type=None
    )
    assert top.call_args.kwargs["entity_ids"] == [502]


@pytest.mark.asyncio
async def test_empty_search_result_does_not_reach_analytics(monkeypatch):
    top = AsyncMock(return_value=[])
    monkeypatch.setattr("app.services.specialist_analytics.analytics_client.top", top)
    service = make_service(find_project_ids=[])

    result = await service.get_projects(SPECIALIST_ID, OWNER, PERIOD, "views", 20, q="x")
    assert result.items == []
    assert result.total == 0
    top.assert_not_awaited()


# --------------------------------------------------------------------------- #
# Одна работа
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_foreign_project_is_404(monkeypatch):
    service = make_service(get_project_card=None)
    with pytest.raises(HTTPException) as exc:
        await service.get_project(SPECIALIST_ID, OWNER, 999, PERIOD)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_project_position_needs_its_own_denominator(monkeypatch):
    """Средняя позиция считается по событиям, у которых позиция была."""
    payload = summary_payload(
        views=50, impressions=500,
        positions={"impression": {"sum": 900, "count": 300, "total": 500}},
    )
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary",
        AsyncMock(return_value=payload),
    )
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.top",
        AsyncMock(return_value=[]),
    )
    result = await make_service().get_project(SPECIALIST_ID, OWNER, 501, PERIOD)
    assert result.position.average == 3.0
    assert result.position.events_with_position == 300
    assert result.position.events_total == 500


@pytest.mark.asyncio
async def test_project_position_absent_is_none_not_zero(monkeypatch):
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary",
        AsyncMock(return_value=summary_payload()),
    )
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.top",
        AsyncMock(return_value=[]),
    )
    result = await make_service().get_project(SPECIALIST_ID, OWNER, 501, PERIOD)
    assert result.position.average is None


@pytest.mark.asyncio
async def test_project_compare_shifts_period_by_its_own_length(monkeypatch):
    summary = AsyncMock(return_value=summary_payload())
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary", summary
    )
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.top",
        AsyncMock(return_value=[]),
    )
    result = await make_service().get_project(
        SPECIALIST_ID, OWNER, 501, PERIOD, compare=True
    )
    assert result.previous is not None
    shifted = [
        c.kwargs for c in summary.call_args_list
        if c.kwargs["date_from"] != str(PERIOD.date_from)
    ]
    assert shifted[0]["date_from"] == "2026-06-01"
    assert shifted[0]["date_to"] == "2026-06-30"


@pytest.mark.asyncio
async def test_project_without_compare_has_null_previous(monkeypatch):
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary",
        AsyncMock(return_value=summary_payload()),
    )
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.top",
        AsyncMock(return_value=[]),
    )
    result = await make_service().get_project(SPECIALIST_ID, OWNER, 501, PERIOD)
    assert result.previous is None


@pytest.mark.asyncio
async def test_idea_is_ranked_among_ideas_not_projects(monkeypatch):
    """Идея сравнивается с идеями: это другой раздел с другой аудиторией."""
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary",
        AsyncMock(return_value=summary_payload()),
    )
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.top",
        AsyncMock(return_value=[]),
    )
    service = make_service(get_project_card={**CARD, "is_idea": True})
    await service.get_project(SPECIALIST_ID, OWNER, 501, PERIOD)
    service.repo.get_project_ids.assert_awaited_with(SPECIALIST_ID, is_idea=True)


@pytest.mark.asyncio
async def test_portfolio_rank_counts_only_projects_with_rate(monkeypatch):
    """Работа без определённой доли не входит ни в ранг, ни в медиану."""
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary",
        AsyncMock(return_value=summary_payload(views=50, impressions=500)),
    )
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.top",
        AsyncMock(return_value=[
            {"entity_id": 502, "metrics": {"card_impressions": 1000, "views": 300}},
            {"entity_id": 501, "metrics": {"card_impressions": 500, "views": 50}},
            # Ниже порога — доля не определена, в сравнение не идёт.
            {"entity_id": 503, "metrics": {"card_impressions": 4, "views": 4}},
        ]),
    )
    result = await make_service().get_project(SPECIALIST_ID, OWNER, 501, PERIOD)
    assert result.portfolio_rank.rank == 2
    assert result.portfolio_rank.total == 2
    assert result.portfolio_rank.median_ctr == 0.2


@pytest.mark.asyncio
async def test_project_products_carry_no_numbers(monkeypatch):
    """Переход «из проекта в товар» приписать работе нечем — чисел в строке нет."""
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.summary",
        AsyncMock(return_value=summary_payload()),
    )
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.top",
        AsyncMock(return_value=[]),
    )
    service = make_service(get_project_products=[
        {"id": 7, "name": "Диван", "sku": "DV-1", "price": 15000, "unit": "шт",
         "thumbnail_url": None, "company_name": "Мебель"},
    ])
    result = await service.get_project(SPECIALIST_ID, OWNER, 501, PERIOD)
    assert result.products[0].company_name == "Мебель"
    assert not any(
        field.startswith(("views", "card_"))
        for field in type(result.products[0]).model_fields
    )


# --------------------------------------------------------------------------- #
# График и разрезы
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_timeline_returns_only_days_with_events(monkeypatch):
    """Пропуски достраивает клиент: день без событий в агрегате не существует."""
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.timeline",
        AsyncMock(return_value=[
            {"day": "2026-07-02", "metrics": {
                "card_impressions": 10, "views": 3,
                "actions": {"contacts_click": 1},
            }},
        ]),
    )
    result = await make_service().get_timeline(SPECIALIST_ID, OWNER, PERIOD, "profile")
    assert len(result.points) == 1
    assert result.points[0].contacts_clicks == 1


@pytest.mark.asyncio
async def test_breakdown_rejects_unknown_dimension():
    service = make_service()
    with pytest.raises(HTTPException) as exc:
        await service.get_breakdown(SPECIALIST_ID, OWNER, PERIOD, "share_channel", "profile")
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_breakdown_contact_resolves_labels_and_folds_duplicates(monkeypatch):
    """Две строки, схлопнувшиеся в одну подпись, складываются, а не затирают друг друга."""
    monkeypatch.setattr(
        "app.services.specialist_analytics.analytics_client.breakdown",
        AsyncMock(return_value=[
            {"value": "1", "action": "contacts_click", "count": 4},
            {"value": "2", "action": "contacts_click", "count": 6},
            {"value": "3", "action": "contacts_click", "count": 1},
        ]),
    )
    service = make_service(get_contact_labels={"1": "Другое", "2": "Другое"})
    result = await service.get_breakdown(
        SPECIALIST_ID, OWNER, PERIOD, "contact", "profile"
    )
    values = {row.value: row.count for row in result.total}
    assert values["Другое"] == 10
    # Контакт, которого больше нет в профиле, остаётся видимым под своей меткой.
    assert values["Удалённый контакт"] == 1


# --------------------------------------------------------------------------- #
# Статьи и ролики
#
# Отчёт по ним считает `ContentAnalyticsService` — тот же, что админский экран
# контента. Проверяется здесь ровно то, чего он не знает и знать не может: чьи
# это объекты. Расчёт долей и порогов проверять второй раз незачем, он один.
# --------------------------------------------------------------------------- #

def make_content_service(**repo_overrides):
    """Сервис с подставным расчётом контента: интересен только набор id."""
    service = make_service(**repo_overrides)
    service.content = AsyncMock()
    return service


@pytest.mark.asyncio
async def test_stranger_cannot_read_specialist_articles():
    service = make_content_service()
    with pytest.raises(HTTPException) as exc:
        await service.get_articles(SPECIALIST_ID, STRANGER, PERIOD)
    assert exc.value.status_code == 403
    service.content.build_articles.assert_not_awaited()


@pytest.mark.asyncio
async def test_stranger_cannot_read_specialist_videos():
    service = make_content_service()
    with pytest.raises(HTTPException) as exc:
        await service.get_videos(SPECIALIST_ID, STRANGER, PERIOD)
    assert exc.value.status_code == 403
    service.content.build_videos.assert_not_awaited()


@pytest.mark.asyncio
async def test_articles_report_gets_only_own_ids():
    """Изоляция здесь — это список id, ровно как у работ."""
    service = make_content_service()
    service.repo.get_article_ids.return_value = [7, 9]
    await service.get_articles(SPECIALIST_ID, OWNER, PERIOD)
    service.repo.get_article_ids.assert_awaited_once_with(SPECIALIST_ID, False)
    service.content.build_articles.assert_awaited_once_with(
        [7, 9], PERIOD, "views", False
    )


@pytest.mark.asyncio
async def test_videos_report_gets_only_own_ids():
    service = make_content_service()
    service.repo.get_video_ids.return_value = [3]
    await service.get_videos(SPECIALIST_ID, OWNER, PERIOD, "retention", True)
    service.repo.get_video_ids.assert_awaited_once_with(SPECIALIST_ID, True)
    service.content.build_videos.assert_awaited_once_with(
        [3], PERIOD, "retention", True
    )


@pytest.mark.asyncio
async def test_foreign_article_is_404_and_never_reaches_analytics():
    """Чужая статья отвечает так же, как несуществующая.

    403 здесь сообщал бы, что такая статья есть и она чья-то, — ответ на
    вопрос, которого не задавали.
    """
    service = make_content_service()
    service.repo.owns_article.return_value = False
    with pytest.raises(HTTPException) as exc:
        await service.get_article(SPECIALIST_ID, OWNER, 777, PERIOD)
    assert exc.value.status_code == 404
    service.content.get_article.assert_not_awaited()


@pytest.mark.asyncio
async def test_foreign_video_is_404_and_never_reaches_analytics():
    service = make_content_service()
    service.repo.owns_video.return_value = False
    with pytest.raises(HTTPException) as exc:
        await service.get_video(SPECIALIST_ID, OWNER, 555, PERIOD)
    assert exc.value.status_code == 404
    service.content.get_video.assert_not_awaited()


@pytest.mark.asyncio
async def test_own_article_reaches_the_report():
    service = make_content_service()
    service.repo.owns_article.return_value = True
    await service.get_article(SPECIALIST_ID, OWNER, 42, PERIOD)
    service.content.get_article.assert_awaited_once_with(42, PERIOD)


@pytest.mark.asyncio
async def test_unknown_content_sort_is_400_not_503():
    """Опечатка в сортировке — наш 400, а не «аналитика недоступна» из Go."""
    service = make_content_service()
    with pytest.raises(HTTPException) as exc:
        await service.get_articles(SPECIALIST_ID, OWNER, PERIOD, "loudness")
    assert exc.value.status_code == 400
    service.repo.get_article_ids.assert_not_awaited()

    with pytest.raises(HTTPException) as exc:
        await service.get_videos(SPECIALIST_ID, OWNER, PERIOD, "loudness")
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_admin_reads_specialist_content():
    service = make_content_service()
    await service.get_articles(SPECIALIST_ID, ADMIN, PERIOD)
    service.content.build_articles.assert_awaited_once()

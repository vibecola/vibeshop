"""Кабинет аналитики специалиста: права, период, склейка `mydb` и аналитики.

Экран отвечает на два вопроса, и они устроены по-разному.

  * **Визитка.** Показы карточки специалиста в ленте и поиске, открытия
    профиля, нажатия на контакты. Объект здесь ровно один — сам специалист, —
    поэтому у него есть охват (`uniques`): уникальные не складываются, и
    считать их можно только когда объект один.
  * **Проекты.** Показы карточек работ, открытия, избранное, репосты. Это
    МНОЖЕСТВО объектов, свёрнутое в один ряд, и охвата у него нет по той же
    причине, по которой он есть у визитки.

Нижних шагов воронки, какие есть у компании, здесь не существует: проект нельзя
положить в корзину и нельзя заказать. Придумывать им замену («переходы из
проекта в товар») нечем — такой переход приезжает как `view` товара с
`source='project'`, без id конкретной работы.

Проверка прав живёт целиком здесь: внутренний API аналитики отвечает про любой
`entity_id`, и всё, что стоит между чужими числами и клиентом, — резолв списка
id по `specialist_id` в этом файле.
"""
from __future__ import annotations

import asyncio
import statistics
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status

from app.clients import analytics as analytics_client
from app.config import settings
from app.models.content_analytics import (
    ArticleAnalyticsResponse,
    ArticlesResponse,
    VideoContentAnalyticsResponse,
    VideosResponse,
)
from app.models.specialist_analytics import (
    BreakdownValue,
    FunnelStep,
    Period,
    PortfolioRank,
    Position,
    ProjectAnalyticsResponse,
    ProjectCard,
    ProjectComparison,
    ProjectProductRow,
    ProjectRow,
    ProjectsSummary,
    ProjectTimelinePoint,
    ProjectTimelineResponse,
    ProjectTotals,
    SpecialistBreakdownResponse,
    SpecialistOverviewComparison,
    SpecialistOverviewResponse,
    SpecialistProfileMetrics,
    SpecialistProjectsResponse,
    SpecialistTimelinePoint,
    SpecialistTimelineResponse,
    Uniques,
)
from app.models.users import UserType
from app.repositories.content_analytics import ContentAnalyticsRepository
from app.repositories.specialist_analytics import SpecialistAnalyticsRepository
from app.services.content_analytics import (
    ARTICLE_SORTS,
    VIDEO_SORTS,
    ContentAnalyticsService,
)
from app.utils.logging import get_logger

logger = get_logger("services.specialist_analytics")

# Разрезы графика. `projects` — множество объектов, свёрнутое в один ряд:
# «сколько показов набрало всё портфолио за день». Разложить его обратно по
# работам нельзя, для этого есть список.
#
# Два последних делят портфолио по наличию привязанных товаров: «сборный
# интерьер» — работа, из которой можно собрать корзину, обычный проект — работа,
# которую только смотрят. Это разные предложения покупателю и разное поведение
# на карточке, а в одном ряду они дают среднее, по которому не видно ни одного
# из них. Своего поля у признака нет: он выводится из `project_products` и
# меняется ровно тогда, когда специалист привязал первый товар.
SCOPES = (
    "profile",
    "projects",
    "projects_with_products",
    "projects_without_products",
)

# Сортировки списка работ. Пробрасываются в сервис аналитики как есть, и там же
# лежит белый список — здесь он продублирован, чтобы 400 приходил от нас с
# понятным текстом, а не 503 «аналитика недоступна» из-за отвергнутой
# сортировки.
#
# `unseen` — единственная, которой в сервисе аналитики нет и не будет: она про
# работы, которых там НЕТ вовсе. Считается вычитанием (см. `_unseen_page`).
PROJECT_SORTS = (
    "views", "card_impressions", "ctr", "low_ctr", "unseen",
)

# Измерения разрезов. `share_channel` в списке нет намеренно, по той же причине,
# что в кабинете компании: в нём лежит пункт, который человек ткнул в системном
# меню, — не адресат и не факт доставки.
BREAKDOWN_DIMENSIONS = (
    "city", "platform", "contact", "contact_method", "contact_action",
)

# Потолок `limit` у ручки топа в сервисе аналитики (`MaxTopLimit` в reports.go).
# Продублирован, потому что мы просим у неё не страницу, а весь набор: иначе
# нечем посчитать ни `total`, ни разность для `unseen`.
ANALYTICS_TOP_MAX = 20_000

# Подпись контакта, которого больше нет в профиле. Строка в агрегате переживает
# удаление, и показать голый id значило бы предложить человеку гадать: нажатия
# были, а на что — неизвестно.
_DELETED_CONTACT_LABEL = "Удалённый контакт"


class SpecialistAnalyticsService:
    def __init__(
        self,
        repo: SpecialistAnalyticsRepository,
        content: ContentAnalyticsService | None = None,
    ) -> None:
        self.repo = repo
        # Статьи и ролики считает тот же сервис, что и админский экран контента.
        # Своя копия расчёта означала бы, что «средняя глубина чтения» в
        # кабинете и в админке однажды посчитается по-разному, и спорить о том,
        # какое из двух чисел настоящее, будет не с чем. Отличие кабинета ровно
        # одно — набор id, и он собирается здесь, после проверки владельца.
        self.content = content or ContentAnalyticsService(
            ContentAnalyticsRepository(repo.pool)
        )

    # ------------------------------------------------------------------ #
    # Права и период
    # ------------------------------------------------------------------ #

    async def _authorize(self, specialist_id: int, current_user: dict) -> None:
        """Отчёт видят владелец карточки и админ.

        404, а не 403, для несуществующей карточки — обычная защита от перебора
        id. Для чужой существующей — 403: скрывать факт существования
        специалиста бессмысленно, его карточка публичная.

        Компанию сюда не пускаем даже её собственную: у компании свой кабинет
        аналитики, а специалист компании не подчинён — это отдельный аккаунт со
        своим профилем.
        """
        owner_id = await self.repo.get_owner_user_id(specialist_id)
        if owner_id is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Специалист не найден")
        if current_user["user_type"] == UserType.ADMIN:
            return
        if owner_id != current_user["id"]:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "Нет доступа к аналитике специалиста"
            )

    @staticmethod
    def resolve_period(date_from: date | None, date_to: date | None) -> Period:
        """Период отчёта с проверками. Правила те же, что в кабинете компании.

        Верхняя граница по умолчанию — сегодня по МОСКВЕ, а не по UTC: сервис
        аналитики режет сутки в том же поясе, и «сегодня», посчитанное иначе, в
        три часа ночи запрашивало бы день, которого в агрегате ещё нет.
        """
        today = _today_msk()
        if date_to is None:
            date_to = today
        if date_from is None:
            date_from = date_to - timedelta(days=settings.ANALYTICS_REPORT_DEFAULT_DAYS - 1)
        if date_from > date_to:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "Начало периода позже его конца"
            )
        days = (date_to - date_from).days + 1
        if days > settings.ANALYTICS_REPORT_MAX_DAYS:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Период больше {settings.ANALYTICS_REPORT_MAX_DAYS} дней",
            )
        return Period(date_from=date_from, date_to=date_to, days=days)

    async def resolve_own_specialist_id(self, current_user: dict) -> int:
        """id карточки текущего пользователя.

        Нужен маршруту `/specialists/me/analytics/*`: кабинет знает свой id и
        так, но ходить за ним отдельным запросом перед каждым отчётом —
        лишний круг, а зашивать его в адрес клиента значит раздавать наружу
        внутренний идентификатор без нужды.
        """
        specialist_id = await self.repo.get_specialist_id_by_user(current_user["id"])
        if specialist_id is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "У пользователя нет карточки специалиста"
            )
        return specialist_id

    # ------------------------------------------------------------------ #
    # Сводка
    # ------------------------------------------------------------------ #

    async def get_overview(
        self, specialist_id: int, current_user: dict, period: Period,
        compare: bool = False,
    ) -> SpecialistOverviewResponse:
        await self._authorize(specialist_id, current_user)

        project_ids = await self.repo.get_project_ids(specialist_id)
        counts = await self.repo.get_project_counts(specialist_id)

        current = await self._overview_block(specialist_id, project_ids, counts, period)

        previous = None
        if compare:
            # Тот же расчёт за сдвинутый назад диапазон той же длины. Считается
            # на сервере, а не вторым запросом с клиента, ровно ради того, чтобы
            # два периода не разъехались: границы выводятся из одного `period`.
            #
            # Оговорка: набор работ берётся СЕГОДНЯШНИЙ. Проект, удалённый после
            # прошлого периода, в сравнение не попадёт — иначе дельта сравнивала
            # бы разное портфолио, и «падение показов» означало бы уборку в нём.
            shifted = _shift_back(period)
            block = await self._overview_block(
                specialist_id, project_ids, counts, shifted
            )
            previous = SpecialistOverviewComparison(
                period=shifted,
                profile=block["profile"],
                projects=block["projects"],
            )

        return SpecialistOverviewResponse(
            period=period,
            profile=current["profile"],
            projects=current["projects"],
            profile_funnel=self._profile_funnel(current["profile"]),
            projects_funnel=self._projects_funnel(current["projects"]),
            by_source=current["by_source"],
            previous=previous,
        )

    async def _overview_block(
        self, specialist_id: int, project_ids: list[int], counts: dict, period: Period,
    ) -> dict:
        """Сводка за один период — всё, что зависит от дат.

        Отдельным методом ради сравнения периодов: сдвинутый назад диапазон
        считается ровно тем же кодом, и разойтись правилам подсчёта негде.

        Два запроса в аналитику, а не один: у ручки один `entity_type` на вызов,
        и склеивать разнородные наборы на её стороне значило бы учить её понятию
        «специалист», которого у неё нет.
        """
        profile_summary, projects_summary = await asyncio.gather(
            analytics_client.summary(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type="specialist", entity_ids=[specialist_id],
                # Охват считается только для одного объекта — здесь он один.
                unique_action="view",
            ),
            self._summary_or_empty("project", project_ids, period),
        )
        return {
            "profile": self._profile(profile_summary),
            "projects": self._projects(projects_summary, counts),
            "by_source": profile_summary.get("by_source") or {},
        }

    async def _summary_or_empty(
        self, entity_type: str, entity_ids: list[int], period: Period
    ) -> dict:
        """Сводка по набору объектов; пустой набор в аналитику не отправляется.

        Ручка отвергает пустой список намеренно (запрос без объектов — почти
        всегда ошибка вызывающего), а специалист без единой работы — штатное
        состояние, и падать на нём отчёт не должен.
        """
        if not entity_ids:
            return {}
        return await analytics_client.summary(
            date_from=str(period.date_from), date_to=str(period.date_to),
            entity_type=entity_type, entity_ids=entity_ids,
        )

    @staticmethod
    def _profile(summary: dict) -> SpecialistProfileMetrics:
        metrics = summary.get("metrics") or {}
        actions = metrics.get("actions") or {}
        impressions = metrics.get("card_impressions", 0)
        views = metrics.get("views", 0)

        uniques = None
        if raw := summary.get("uniques"):
            uniques = Uniques(
                devices_per_day_avg=round(raw["devices_per_day_avg"], 1),
                devices_per_day_max=raw["devices_per_day_max"],
                users_per_day_avg=round(raw["users_per_day_avg"], 1),
                users_per_day_max=raw["users_per_day_max"],
                # Ключей может не быть: аналитика могла быть развёрнута без
                # миграции 019, и тогда честнее ноль, чем падение всей сводки.
                accounts_per_day_avg=round(raw.get("accounts_per_day_avg", 0), 1),
                accounts_per_day_max=raw.get("accounts_per_day_max", 0),
            )

        return SpecialistProfileMetrics(
            card_impressions=impressions,
            views=views,
            ctr=_rate(views, impressions, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
            contacts_clicks=actions.get("contacts_click", 0),
            favorites_added=actions.get("favorite_added", 0),
            favorites_removed=actions.get("favorite_removed", 0),
            shares=actions.get("share", 0),
            uniques=uniques,
        )

    @staticmethod
    def _projects(summary: dict, counts: dict) -> ProjectsSummary:
        metrics = summary.get("metrics") or {}
        actions = metrics.get("actions") or {}
        impressions = metrics.get("card_impressions", 0)
        views = metrics.get("views", 0)
        return ProjectsSummary(
            objects=counts["total"],
            published=counts["published"],
            drafts=counts["drafts"],
            ideas=counts["ideas"],
            card_impressions=impressions,
            views=views,
            ctr=_rate(views, impressions, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
            favorites_added=actions.get("favorite_added", 0),
            shares=actions.get("share", 0),
        )

    @staticmethod
    def _profile_funnel(profile: SpecialistProfileMetrics) -> list[FunnelStep]:
        """Воронка визитки — три шага и ни одного придуманного.

        Дальше клика по контактам путь уходит в телефон и мессенджер, где нас
        нет. Дорисовывать четвёртым шагом «заказы» было бы обещанием измерять
        то, чего мы не видим.
        """
        return _funnel([
            ("card_impressions", "Показы карточки", profile.card_impressions),
            ("views", "Открытия профиля", profile.views),
            ("contacts_clicks", "Клики по контактам", profile.contacts_clicks),
        ])

    @staticmethod
    def _projects_funnel(projects: ProjectsSummary) -> list[FunnelStep]:
        """Воронка портфолио. Последний шаг — избранное, а не заказ.

        Проект нельзя купить, и «сохранил работу» это самое сильное действие,
        которое у него вообще есть.
        """
        return _funnel([
            ("card_impressions", "Показы работ", projects.card_impressions),
            ("views", "Открытия работ", projects.views),
            ("favorites_added", "В избранное", projects.favorites_added),
        ])

    # ------------------------------------------------------------------ #
    # График
    # ------------------------------------------------------------------ #

    async def get_timeline(
        self, specialist_id: int, current_user: dict, period: Period, scope: str
    ) -> SpecialistTimelineResponse:
        await self._authorize(specialist_id, current_user)
        if scope not in SCOPES:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Неизвестный разрез {scope!r}; допустимы: {', '.join(SCOPES)}",
            )

        entity_type, entity_ids = await self._resolve_scope(specialist_id, scope)

        days = []
        if entity_ids:
            days = await analytics_client.timeline(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type=entity_type, entity_ids=entity_ids,
            )

        points = []
        for day in days:
            metrics = day.get("metrics") or {}
            actions = metrics.get("actions") or {}
            points.append(SpecialistTimelinePoint(
                day=day["day"],
                card_impressions=metrics.get("card_impressions", 0),
                views=metrics.get("views", 0),
                contacts_clicks=actions.get("contacts_click", 0),
                favorites_added=actions.get("favorite_added", 0),
                shares=actions.get("share", 0),
            ))

        return SpecialistTimelineResponse(period=period, scope=scope, points=points)

    # ------------------------------------------------------------------ #
    # Список работ
    # ------------------------------------------------------------------ #

    async def get_projects(
        self, specialist_id: int, current_user: dict, period: Period,
        sort: str, limit: int, offset: int = 0, q: str | None = None,
        include_ideas: bool = False, project_type: str | None = None,
    ) -> SpecialistProjectsResponse:
        """Строки списка работ: страница, поиск и работы без единого показа.

        Набор id собирается в `mydb` и уже суженный поиском уезжает в аналитику
        — там нет ни названий, ни типов, фильтровать нечем.
        """
        await self._authorize(specialist_id, current_user)
        if sort not in PROJECT_SORTS:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Неизвестная сортировка {sort!r}; допустимы: {', '.join(PROJECT_SORTS)}",
            )

        project_ids = await self.repo.find_project_ids(
            specialist_id, q, include_ideas=include_ideas, project_type=project_type
        )
        if not project_ids:
            return SpecialistProjectsResponse(
                period=period, sort=sort, items=[], total=0
            )

        if sort == "unseen":
            page_ids, total = await self._unseen_page(project_ids, period, limit, offset)
            cards = await self.repo.get_project_cards(page_ids)
            return SpecialistProjectsResponse(
                period=period, sort=sort, total=total,
                items=[_unseen_row(pid, cards.get(pid) or {}) for pid in page_ids],
            )

        # Порог значимости — только для сортировок по долям. Для «топ по
        # открытиям» он просто прятал бы работы, у которых показов мало, а
        # открытий достаточно.
        min_impressions = 0
        if sort in ("ctr", "low_ctr"):
            min_impressions = settings.ANALYTICS_CTR_MIN_IMPRESSIONS

        # Спрашиваем весь набор, а не страницу: `offset` ручка аналитики не
        # умеет, а `total` нужен целиком — иначе клиенту нечем решить, есть ли
        # следующая страница.
        items = await analytics_client.top(
            date_from=str(period.date_from), date_to=str(period.date_to),
            entity_type="project", entity_ids=project_ids,
            sort=sort, limit=min(len(project_ids), ANALYTICS_TOP_MAX),
            min_card_impressions=min_impressions,
        )

        page = items[offset:offset + limit]
        cards = await self.repo.get_project_cards([i["entity_id"] for i in page])

        rows = [
            _project_row(item["entity_id"], cards.get(item["entity_id"]) or {},
                         item.get("metrics") or {})
            for item in page
        ]
        return SpecialistProjectsResponse(
            period=period, sort=sort, items=rows, total=len(items),
        )

    async def _unseen_page(
        self, project_ids: list[int], period: Period, limit: int, offset: int,
    ) -> tuple[list[int], int]:
        """Работы, о которых аналитика за период не знает ничего.

        Считается вычитанием, а не новой ручкой в сервисе аналитики: там лежат
        только сущности, по которым были события, и спросить «а кого у вас нет»
        у неё нельзя в принципе. Полный набор id и так собран на каждый запрос,
        так что разность — тот же поход, что и топ.

        Порогов значимости здесь нет намеренно: порог прячет работу с малым
        числом показов, а нам нужны те, у кого показов не было вовсе, — с
        порогом они смешались бы с отсеянными.
        """
        seen: set[int] = set()
        for start in range(0, len(project_ids), ANALYTICS_TOP_MAX):
            chunk = project_ids[start:start + ANALYTICS_TOP_MAX]
            rows = await analytics_client.top(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type="project", entity_ids=chunk,
                sort="card_impressions", limit=len(chunk),
                # Ноль проставлен явно, хотя он и по умолчанию: порог здесь —
                # смысловая ошибка, а не настройка, и это должно быть видно на
                # месте вызова.
                min_card_impressions=0,
            )
            seen.update(row["entity_id"] for row in rows)
        unseen = [pid for pid in project_ids if pid not in seen]
        return unseen[offset:offset + limit], len(unseen)

    # ------------------------------------------------------------------ #
    # Страница одной работы
    # ------------------------------------------------------------------ #

    async def get_project(
        self, specialist_id: int, current_user: dict, project_id: int, period: Period,
        compare: bool = False,
    ) -> ProjectAnalyticsResponse:
        """Итоги по работе плюс то, с чем их сравнивать.

        404 на чужую работу, а не 403: в отличие от карточки специалиста, она
        публична не всегда (черновик виден только автору), и подтверждать её
        существование перебором id незачем.
        """
        await self._authorize(specialist_id, current_user)

        card = await self.repo.get_project_card(specialist_id, project_id)
        if card is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Проект не найден")

        project_ids = await self.repo.get_project_ids(
            specialist_id, is_idea=bool(card.get("is_idea"))
        )
        # Идея сравнивается с идеями, а проект с проектами: это два разных
        # раздела с разной аудиторией, и «пятый из сорока» в смешанном списке
        # не отвечал бы ни на один вопрос.
        shifted = _shift_back(period) if compare else None

        requests = [
            analytics_client.summary(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type="project", entity_ids=[project_id],
            ),
            self._portfolio_rank(project_ids, project_id, period),
            self.repo.get_project_products(project_id),
        ]
        if shifted is not None:
            requests.append(analytics_client.summary(
                date_from=str(shifted.date_from), date_to=str(shifted.date_to),
                entity_type="project", entity_ids=[project_id],
            ))
        own, rank, products, *rest = await asyncio.gather(*requests)

        metrics = own.get("metrics") or {}
        actions = metrics.get("actions") or {}
        impressions = metrics.get("card_impressions", 0)
        views = metrics.get("views", 0)

        return ProjectAnalyticsResponse(
            period=period,
            project=_project_card(project_id, card),
            totals=ProjectTotals(
                card_impressions=impressions,
                views=views,
                ctr=_rate(views, impressions, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
                favorites_added=actions.get("favorite_added", 0),
                favorites_removed=actions.get("favorite_removed", 0),
                shares=actions.get("share", 0),
                card_visible_ms=metrics.get("card_visible_ms", 0),
            ),
            position=_position(own, "impression"),
            portfolio_rank=rank,
            products=[
                ProjectProductRow(
                    product_id=row["id"],
                    name=row.get("name"),
                    sku=row.get("sku"),
                    price=float(row["price"]) if row.get("price") is not None else None,
                    unit=row.get("unit"),
                    thumbnail_url=row.get("thumbnail_url"),
                    company_name=row.get("company_name"),
                )
                for row in products
            ],
            by_source=own.get("by_source") or {},
            previous=_project_comparison(rest[0]) if rest else None,
        )

    async def _portfolio_rank(
        self, project_ids: list[int], project_id: int, period: Period
    ) -> PortfolioRank:
        """Место работы среди своих же и медианы по ним.

        В сравнение идут только работы, у которых доля определена. Работа без
        показов — не ноль, а неизвестное: в знаменателе ранга она завышала бы
        «из скольких», а в выборке медианы тянула бы её вниз тем, чего мы не
        измеряли. Порог тот же, что у `_rate`, и запрашивается у самой ручки,
        чтобы обе стороны понимали «доля определена» одинаково.
        """
        if not project_ids:
            return PortfolioRank()

        rows = await analytics_client.top(
            date_from=str(period.date_from), date_to=str(period.date_to),
            entity_type="project", entity_ids=project_ids,
            sort="ctr", limit=min(len(project_ids), ANALYTICS_TOP_MAX),
            min_card_impressions=settings.ANALYTICS_CTR_MIN_IMPRESSIONS,
        )

        ranked: list[int] = []
        ctrs: list[float] = []
        visible: list[float] = []
        for row in rows:
            metrics = row.get("metrics") or {}
            impressions = metrics.get("card_impressions", 0)
            views = metrics.get("views", 0)
            ctr = _rate(views, impressions, settings.ANALYTICS_CTR_MIN_IMPRESSIONS)
            if ctr is None:
                continue
            ranked.append(row["entity_id"])
            ctrs.append(ctr)
            # Ноль здесь означает «не измеряли», а не «карточка была на экране
            # нисколько»: показ длиной в ноль миллисекунд невозможен — поле
            # просто не прислал продюсер (старые сборки шлют показ без
            # `visible_ms`). Такие работы в выборку медианы не идут, иначе
            # мерка, с которой сравнивают время на экране, состояла бы из
            # неизмеренного.
            card_visible_ms = metrics.get("card_visible_ms", 0)
            if card_visible_ms > 0:
                visible.append(card_visible_ms / impressions)

        return PortfolioRank(
            # Порядок задан сортировкой ручки по доле открытий, поэтому ранг —
            # это просто место в списке; своей сортировки здесь нет, иначе она
            # разошлась бы с той, по которой отобраны строки.
            rank=ranked.index(project_id) + 1 if project_id in ranked else None,
            total=len(ranked),
            median_ctr=round(statistics.median(ctrs), 4) if ctrs else None,
            median_visible_ms_per_impression=(
                round(statistics.median(visible)) if visible else None
            ),
        )

    async def get_project_timeline(
        self, specialist_id: int, current_user: dict, project_id: int, period: Period
    ) -> ProjectTimelineResponse:
        await self._authorize(specialist_id, current_user)

        card = await self.repo.get_project_card(specialist_id, project_id)
        if card is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Проект не найден")

        days = await analytics_client.timeline(
            date_from=str(period.date_from), date_to=str(period.date_to),
            entity_type="project", entity_ids=[project_id],
        )
        points = []
        for day in days:
            metrics = day.get("metrics") or {}
            actions = metrics.get("actions") or {}
            points.append(ProjectTimelinePoint(
                day=day["day"],
                card_impressions=metrics.get("card_impressions", 0),
                views=metrics.get("views", 0),
                favorites_added=actions.get("favorite_added", 0),
                shares=actions.get("share", 0),
            ))
        return ProjectTimelineResponse(period=period, points=points)

    # ------------------------------------------------------------------ #
    # Разрезы
    # ------------------------------------------------------------------ #

    async def get_breakdown(
        self, specialist_id: int, current_user: dict, period: Period,
        dimension: str, scope: str, action: str | None = None,
    ) -> SpecialistBreakdownResponse:
        await self._authorize(specialist_id, current_user)
        if dimension not in BREAKDOWN_DIMENSIONS:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Неизвестное измерение {dimension!r}; "
                f"допустимы: {', '.join(BREAKDOWN_DIMENSIONS)}",
            )
        if scope not in SCOPES:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Неизвестный разрез {scope!r}; допустимы: {', '.join(SCOPES)}",
            )

        entity_type, entity_ids = await self._resolve_scope(specialist_id, scope)
        rows = []
        if entity_ids:
            rows = await analytics_client.breakdown(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type=entity_type, entity_ids=entity_ids,
                dimension=dimension, action=action or "",
            )

        # Подписи берутся один раз на весь ответ, а не на строку: контактов у
        # человека десяток, а строк в разрезе — по одной на каждый день-действие.
        labels: dict[str, str] = {}
        if dimension == "contact" and rows:
            labels = await self.repo.get_contact_labels(specialist_id)

        by_action: dict[str, dict[str, int]] = {}
        totals: dict[str, int] = {}
        for row in rows:
            value = row["value"]
            if dimension == "contact":
                value = labels.get(value, _DELETED_CONTACT_LABEL)
            action_values = by_action.setdefault(row["action"], {})
            # Складываем, а не присваиваем: после подстановки подписей два разных
            # id могут схлопнуться в одно значение — «Другое» человек легко
            # заводит дважды, — и присваивание потеряло бы одно из них.
            action_values[value] = action_values.get(value, 0) + row["count"]
            totals[value] = totals.get(value, 0) + row["count"]

        return SpecialistBreakdownResponse(
            period=period,
            scope=scope,
            dimension=dimension,
            total=_sorted_values(totals),
            by_action={a: _sorted_values(v) for a, v in by_action.items()},
        )

    async def _resolve_scope(self, specialist_id: int, scope: str) -> tuple[str, list[int]]:
        """Разрез экрана → тип объекта и список id для аналитики.

        Список id — это и есть изоляция специалистов друг от друга: аналитика
        отвечает про любой entity_id и проверить владельца не может.
        """
        if scope == "profile":
            return "specialist", [specialist_id]
        has_products: bool | None = None
        if scope == "projects_with_products":
            has_products = True
        elif scope == "projects_without_products":
            has_products = False
        return "project", await self.repo.get_project_ids(
            specialist_id, has_products=has_products
        )

    # ------------------------------------------------------------------ #
    # Статьи и ролики
    #
    # Специалист публикует не только работы: у него есть статьи и ролики, и до
    # сих пор про них не отвечал никто. Числа по ним лежали в тех же дневных
    # агрегатах с самого начала (`reads`, `read_depth_sum`, `completions`,
    # корзины удержания), читать их было негде.
    #
    # Считает всё это `ContentAnalyticsService` — тот же, что админский экран
    # контента. Здесь только две вещи, которых он знать не может: чьи это
    # объекты и можно ли смотреть конкретный.
    # ------------------------------------------------------------------ #

    async def get_articles(
        self, specialist_id: int, current_user: dict, period: Period,
        sort: str = "views", published_only: bool = False,
    ) -> ArticlesResponse:
        await self._authorize(specialist_id, current_user)
        if sort not in ARTICLE_SORTS:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Неизвестная сортировка {sort!r}; допустимы: {', '.join(ARTICLE_SORTS)}",
            )
        article_ids = await self.repo.get_article_ids(specialist_id, published_only)
        return await self.content.build_articles(
            article_ids, period, sort, published_only
        )

    async def get_article(
        self, specialist_id: int, current_user: dict, article_id: int, period: Period,
    ) -> ArticleAnalyticsResponse:
        await self._authorize(specialist_id, current_user)
        # Чужая статья отвечает так же, как несуществующая. Она публична сама по
        # себе, но её отчёт — нет, и «403» здесь сообщал бы, что такая статья
        # есть и она чья-то: ответ на вопрос, которого не задавали.
        if not await self.repo.owns_article(specialist_id, article_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Статья не найдена")
        return await self.content.get_article(article_id, period)

    async def get_videos(
        self, specialist_id: int, current_user: dict, period: Period,
        sort: str = "views", published_only: bool = False,
    ) -> VideosResponse:
        await self._authorize(specialist_id, current_user)
        if sort not in VIDEO_SORTS:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Неизвестная сортировка {sort!r}; допустимы: {', '.join(VIDEO_SORTS)}",
            )
        video_ids = await self.repo.get_video_ids(specialist_id, published_only)
        return await self.content.build_videos(video_ids, period, sort, published_only)

    async def get_video(
        self, specialist_id: int, current_user: dict, video_id: int, period: Period,
    ) -> VideoContentAnalyticsResponse:
        await self._authorize(specialist_id, current_user)
        if not await self.repo.owns_video(specialist_id, video_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Ролик не найден")
        return await self.content.get_video(video_id, period)


# --------------------------------------------------------------------------- #
# Свободные функции
# --------------------------------------------------------------------------- #

def _project_card(project_id: int, card: dict) -> ProjectCard:
    return ProjectCard(
        project_id=project_id,
        name=card.get("name"),
        type=card.get("type"),
        is_published=bool(card.get("is_published")),
        is_active=bool(card.get("is_active", True)),
        is_idea=bool(card.get("is_idea")),
        thumbnail_url=card.get("thumbnail_url"),
        product_count=card.get("product_count") or 0,
        created_at=card.get("created_at"),
    )


def _project_row(project_id: int, card: dict, metrics: dict) -> ProjectRow:
    """Строка списка работ. Единственное место, где считается её доля.

    Одна функция на список и на карточку значит, что CTR в таблице и на экране
    работы не могут разойтись.
    """
    actions = metrics.get("actions") or {}
    impressions = metrics.get("card_impressions", 0)
    views = metrics.get("views", 0)
    return ProjectRow(
        **_project_card(project_id, card).model_dump(),
        card_impressions=impressions,
        views=views,
        ctr=_rate(views, impressions, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
        favorites_added=actions.get("favorite_added", 0),
        shares=actions.get("share", 0),
    )


def _unseen_row(project_id: int, card: dict) -> ProjectRow:
    """Строка работы без показов: нули у счётчиков, прочерк у доли.

    Это два разных вида пустоты в одной строке. Показов правда не было — значит,
    ноль здесь честный. А доля не «ноль процентов», а не определена: делить не
    на что, и `0%` читалось бы как «показывали, но никто не открыл» —
    противоположное утверждение.
    """
    return ProjectRow(
        **_project_card(project_id, card).model_dump(),
        card_impressions=0,
        views=0,
        ctr=None,
        favorites_added=0,
        shares=0,
    )


def _project_comparison(summary: dict) -> ProjectComparison:
    metrics = summary.get("metrics") or {}
    actions = metrics.get("actions") or {}
    return ProjectComparison(
        card_impressions=metrics.get("card_impressions", 0),
        views=metrics.get("views", 0),
        favorites_added=actions.get("favorite_added", 0),
        shares=actions.get("share", 0),
    )


def _funnel(steps: list[tuple[str, str, int]]) -> list[FunnelStep]:
    """Шаги воронки с долей от предыдущего шага.

    Доля считается от ПРЕДЫДУЩЕГО шага, а не от первого: вопрос «сколько
    открывших нажали контакты» — про переход, а не про путь целиком, и делить
    его на показы значило бы отвечать на другой вопрос.

    У доли есть порог: ниже `ANALYTICS_FUNNEL_MIN_BASE` событий на предыдущем
    шаге она не считается вовсе. Два открытия профиля и один клик по контактам —
    это «50%», то есть самое убедительное число на экране, собранное из трёх
    событий. Экран такой прочерк уже умеет объяснять словами («считать не от
    чего»), и раньше он врал ровно в обратную сторону: подсказка обещала порог,
    которого в коде не было.
    """
    out: list[FunnelStep] = []
    previous: int | None = None
    for key, label, value in steps:
        out.append(FunnelStep(
            key=key, label=label, value=value,
            rate_from_previous=_rate(
                value, previous, settings.ANALYTICS_FUNNEL_MIN_BASE
            ),
        ))
        previous = value
    return out


def _sorted_values(counts: dict[str, int]) -> list[BreakdownValue]:
    """Значения измерения по убыванию — порядок и есть ответ на экране."""
    return [
        BreakdownValue(value=value, count=count)
        for value, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def _position(summary: dict, action: str) -> Position:
    """Средняя позиция по одному действию.

    `None` при `count == 0` — это «позиций не присылали», а не «первое место».
    Продюсер нумерует с единицы ровно для того, чтобы отсутствие поля нельзя
    было прочитать как ноль, и терять это различие на чтении нельзя.
    """
    raw = (summary.get("positions") or {}).get(action) or {}
    count = raw.get("count", 0)
    return Position(
        average=round(raw.get("sum", 0) / count, 2) if count else None,
        events_with_position=count,
        events_total=raw.get("total", 0),
    )


def _shift_back(period: Period) -> Period:
    """Предыдущий период такой же длины, вплотную к текущему.

    Сдвиг на `days`, а не «прошлый календарный месяц»: длина обязана совпадать,
    иначе дельта сравнивает 30 дней с 31 и показывает рост там, где его нет.
    """
    shift = timedelta(days=period.days)
    return Period(
        date_from=period.date_from - shift,
        date_to=period.date_to - shift,
        days=period.days,
    )


def _today_msk() -> date:
    """Сегодня в том поясе, в котором сервис аналитики режет сутки.

    Через zoneinfo, а не фиксированным +3: смещение это знание о правилах
    страны, и менять его пришлось бы правкой исходника.
    """
    return datetime.now(ZoneInfo("Europe/Moscow")).date()


def _rate(numerator: int, denominator: int | None, minimum: int) -> float | None:
    """Доля с порогом значимости. Ниже порога — None, а не ноль.

    Ноль означал бы «никто не открыл», а на самом деле это «показов было
    столько, что доля ничего не значит». Разница видна на экране: 0.0 рисуется
    как честный ноль, отсутствие — как прочерк.
    """
    if not denominator or denominator < minimum:
        return None
    return round(numerator / denominator, 4)

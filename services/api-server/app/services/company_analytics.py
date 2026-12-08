"""Кабинет аналитики компании: права, сборка периода, склейка двух источников.

Экран собирается из ДВУХ источников, и это не временное состояние:

  * сервис аналитики — верх воронки (показы, открытия, корзина, оформление) с
    разрезом по `source` и по дням;
  * `orders.orders` — заказы и деньги.

Стыка по событию между ними нет и не будет: заказы в аналитику сознательно не
переезжают, чтобы не заводить второе число про выручку. Поэтому нижний шаг
воронки приходит из своей таблицы, и сходиться с `order_created` в аналитике он
не обязан — там события с их `source`, здесь строки заказов с их судьбой.

Проверка прав живёт целиком здесь: сервис аналитики отвечает про любой
`entity_id`, и всё, что стоит между чужими числами и клиентом, — резолв списка
id по `company_id` в этом файле.
"""
import asyncio
import statistics
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status

from app.clients import analytics as analytics_client
from app.config import settings
from app.models.company_analytics import (
    BreakdownResponse,
    BreakdownValue,
    CatalogAverage,
    CatalogRank,
    CompanyOverviewResponse,
    CompanyProductsResponse,
    CompanyTimelineResponse,
    CompanyVideosResponse,
    FunnelStep,
    OrdersSummary,
    OverviewComparison,
    Period,
    Position,
    ProductAnalyticsResponse,
    ProductCard,
    ProductComparison,
    ProductRow,
    ProductsSummary,
    ProductTimelinePoint,
    ProductTimelineResponse,
    ProductTotals,
    ProfileMetrics,
    TimelinePoint,
    Uniques,
    VideoAnalyticsResponse,
    VideoCard,
    VideoRow,
    VideoSummary,
    VideoTimelinePoint,
    VideoTimelineResponse,
    VideoTotals,
    build_retention_curve,
)
from app.models.users import UserType
from app.repositories.company_analytics import CompanyAnalyticsRepository
from app.utils.logging import get_logger

logger = get_logger("services.company_analytics")

# Разрезы графика. Товары и видео — это МНОЖЕСТВО объектов, свёрнутое в один
# ряд: «сколько показов набрал весь каталог за день». Разложить его обратно по
# товарам нельзя, для этого есть топ.
SCOPES = ("profile", "products", "video_posts")

# Сортировки топа. Пробрасываются в сервис аналитики как есть, и там же лежит
# белый список — здесь он продублирован, чтобы 400 приходил от нас с понятным
# текстом, а не 503 «аналитика недоступна» из-за отвергнутой сортировки.
# `unseen` в этом списке — единственная сортировка, которой в сервисе аналитики
# нет и не будет: она про товары, которых там НЕТ вовсе. Считается вычитанием
# (см. `get_products`), поэтому в аналитику уезжает под другим именем.
PRODUCT_SORTS = (
    "views", "card_impressions", "add_to_cart", "ctr", "low_ctr", "low_cart",
    "unseen",
)

# Потолок `limit` у ручки топа в сервисе аналитики: `MaxTopLimit` в reports.go.
# Продублирован здесь, потому что мы просим у неё не страницу, а весь набор:
# иначе нечем посчитать ни `total`, ни разность для `unseen`.
#
# Раньше там стояло 200, и каталог в 240 товаров получал от аналитики ошибку,
# а кабинет показывал пустой список. Теперь потолок равен потолку на список
# entity_ids, то есть весь каталог проходит целиком. Пачки ниже всё равно
# остались: они дёшевы, когда пачка одна, и оказываются единственной защитой,
# если каталог когда-нибудь перерастёт и это число.
ANALYTICS_TOP_MAX = 20_000

# Сортировки списка роликов. `views` у видео — ДОСМОТРЫ, а не открытия карточки,
# поэтому «топ по просмотрам» и «топ по запускам» это два разных вопроса, и оба
# в списке.
VIDEO_SORTS = (
    "views", "video_impressions", "card_impressions",
    "retention", "completions", "watch_time_ms",
)

# Измерения разрезов. `share_channel` в списке НЕТ намеренно, и это не пробел:
# в нём лежит пункт, который человек ткнул в системном меню, — не адресат и не
# факт доставки. Между «выбрал WhatsApp» и «ссылка дошла до покупателя» стоит
# всё: передумал, закрыл шторку, отправил сам себе. Подписать этот счётчик как
# «куда отправили ссылку» значило бы выдать выбор пункта меню за результат.
# Честное про шеринг отдаётся и так: число нажатий «поделиться» (`totals.shares`)
# и отдельно приходы по ссылке (открытия с `source='share'` в `by_source`).
BREAKDOWN_DIMENSIONS = (
    "city", "platform", "contact", "contact_method", "contact_action",
)

# Подпись контакта, которого больше нет в профиле. Строка в агрегате переживает
# удаление, и показать голый id значило бы предложить компании гадать: нажатия
# были, а на что — неизвестно.
_DELETED_CONTACT_LABEL = "Удалённый контакт"


class CompanyAnalyticsService:
    def __init__(self, repo: CompanyAnalyticsRepository) -> None:
        self.repo = repo

    # ------------------------------------------------------------------ #
    # Права и период
    # ------------------------------------------------------------------ #

    async def _authorize(self, company_id: int, current_user: dict) -> None:
        """Отчёт видят владелец компании и админ.

        404, а не 403, для несуществующей компании — обычная защита от перебора
        id. Для чужой существующей — 403: скрывать факт существования компании
        бессмысленно, её карточка публичная.
        """
        owner_id = await self.repo.get_owner_user_id(company_id)
        if owner_id is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Компания не найдена")
        if current_user["user_type"] == UserType.ADMIN:
            return
        if owner_id != current_user["id"]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Нет доступа к аналитике компании")

    @staticmethod
    def resolve_period(date_from: date | None, date_to: date | None) -> Period:
        """Период отчёта с проверками.

        Верхняя граница по умолчанию — сегодня по МОСКВЕ, а не по UTC: сервис
        аналитики режет сутки в том же поясе, и «сегодня», посчитанное иначе,
        в три часа ночи запрашивало бы день, которого в агрегате ещё нет.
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

    # ------------------------------------------------------------------ #
    # Сводка
    # ------------------------------------------------------------------ #

    async def get_overview(
        self, company_id: int, current_user: dict, period: Period,
        compare: bool = False,
    ) -> CompanyOverviewResponse:
        await self._authorize(company_id, current_user)

        product_ids, video_ids = await asyncio.gather(
            self.repo.get_product_ids(company_id),
            self.repo.get_video_post_ids(company_id),
        )
        counts = await self.repo.get_product_counts(company_id)

        current = await self._overview_block(
            company_id, product_ids, video_ids, counts, period
        )

        previous = None
        if compare:
            # Тот же расчёт за сдвинутый назад диапазон той же длины. Считается
            # на сервере, а не вторым запросом с клиента, ровно ради того, чтобы
            # два периода не разъехались: границы здесь выводятся из одного
            # `period`, а не собираются на клиенте дважды.
            #
            # Оговорка: набор объектов берётся СЕГОДНЯШНИЙ. Товар, удалённый
            # после прошлого периода, в сравнение не попадёт — иначе дельта
            # сравнивала бы разный ассортимент и «падение показов» означало бы
            # чистку каталога.
            shifted = _shift_back(period)
            block = await self._overview_block(
                company_id, product_ids, video_ids, counts, shifted
            )
            previous = OverviewComparison(
                period=shifted,
                profile=block["profile"],
                products=block["products"],
                video_posts=block["videos"],
                orders=OrdersSummary(**block["orders"]),
            )

        return CompanyOverviewResponse(
            period=period,
            profile=current["profile"],
            funnel=self._funnel(current["profile"], current["products"]),
            orders=OrdersSummary(**current["orders"]),
            products=current["products"],
            video_posts=current["videos"],
            by_source=current["by_source"],
            previous=previous,
        )

    async def _overview_block(
        self, company_id: int, product_ids: list[int], video_ids: list[int],
        counts: dict, period: Period,
    ) -> dict:
        """Сводка за один период — всё, что зависит от дат.

        Отдельным методом ради сравнения периодов: сдвинутый назад диапазон
        считается ровно тем же кодом, и разойтись правилам подсчёта негде.

        Профиль, товары, видео и заказы независимы — считаются параллельно. Три
        запроса в аналитику вместо одного «дай всё»: у ручки один entity_type на
        вызов, и склеивать разнородные наборы на её стороне значило бы учить её
        понятию «компания», которого у неё нет.
        """
        company_summary, products_summary, video_summary, orders = await asyncio.gather(
            analytics_client.summary(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type="company", entity_ids=[company_id], unique_action="view",
            ),
            self._summary_or_empty("product", product_ids, period),
            self._summary_or_empty("video_post", video_ids, period),
            self.repo.get_orders_summary(company_id, period.date_from, period.date_to),
        )
        return {
            "profile": self._profile(company_summary),
            "products": self._products(products_summary, counts),
            "videos": self._videos(video_summary, len(video_ids)),
            "orders": orders,
            "by_source": company_summary.get("by_source") or {},
        }

    async def _summary_or_empty(
        self, entity_type: str, entity_ids: list[int], period: Period
    ) -> dict:
        """Сводка по набору объектов; пустой набор в аналитику не отправляется.

        Ручка отвергает пустой список намеренно (запрос без объектов — почти
        всегда ошибка вызывающего), а компания без единого товара — штатное
        состояние, и падать на ней отчёт не должен.
        """
        if not entity_ids:
            return {}
        return await analytics_client.summary(
            date_from=str(period.date_from), date_to=str(period.date_to),
            entity_type=entity_type, entity_ids=entity_ids,
        )

    def _profile(self, summary: dict) -> ProfileMetrics:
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

        return ProfileMetrics(
            card_impressions=impressions,
            views=views,
            ctr=_rate(views, impressions, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
            contacts_clicks=actions.get("contacts_click", 0),
            favorites_added=actions.get("favorite_added", 0),
            favorites_removed=actions.get("favorite_removed", 0),
            checkout_started=actions.get("checkout_started", 0),
            uniques=uniques,
        )

    def _products(self, summary: dict, counts: dict) -> ProductsSummary:
        metrics = summary.get("metrics") or {}
        actions = metrics.get("actions") or {}
        impressions = metrics.get("card_impressions", 0)
        views = metrics.get("views", 0)
        cart = actions.get("add_to_cart", 0)
        return ProductsSummary(
            objects=counts["total"],
            published=counts["published"],
            drafts=counts["drafts"],
            card_impressions=impressions,
            views=views,
            ctr=_rate(views, impressions, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
            add_to_cart=cart,
            favorites_added=actions.get("favorite_added", 0),
            cart_rate=_rate(cart, views, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
        )

    def _videos(self, summary: dict, objects: int) -> VideoSummary:
        metrics = summary.get("metrics") or {}
        impressions = metrics.get("card_impressions", 0)
        views = metrics.get("views", 0)
        starts = metrics.get("video_impressions", 0)
        return VideoSummary(
            objects=objects,
            card_impressions=impressions,
            views=views,
            ctr=_rate(views, impressions, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
            video_impressions=starts,
            watch_time_ms=metrics.get("watch_time_ms", 0),
            completions=metrics.get("completions", 0),
            # Удержание считается от запусков плеера, а не от показов карточки:
            # у видео `views` это досмотр, и делить его на показы значило бы
            # смешивать два разных знаменателя.
            retention=_rate(views, starts, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
        )

    @staticmethod
    def _funnel(
        profile: ProfileMetrics, products: ProductsSummary
    ) -> list[FunnelStep]:
        """Воронка компании — четыре шага, все из аналитики приложения.

        Товарные показы и открытия берутся ИЗ ТОВАРОВ, а не из профиля: путь к
        заказу идёт через карточку товара, а не через страницу компании. Профиль
        со своим CTR живёт отдельным блоком — там своя воронка, до контактов.

        Заказов пятым шагом здесь нет, и это не пробел. Числа шагов приходят из
        аналитики, то есть только из приложения, а `orders.count` — из таблицы
        заказов, где есть и веб, и правки менеджера. Заказ, оформленный не через
        приложение, попал бы в числитель без своего знаменателя, и доля
        «довели заказ до конца» могла бы перевалить за 100% — на экране, внизу
        которого написано «здесь только то, что покупатели делали в приложении».
        Заказы остаются рядом с воронкой отдельной строкой (`orders` в ответе):
        число то же самое, но не выдаёт себя за долю перехода.

        У доли перехода есть порог: ниже `ANALYTICS_FUNNEL_MIN_BASE` событий на
        предыдущем шаге она не считается. «50% дошли до оформления» на двух
        добавлениях в корзину — это не результат, а шум, и стоит он на экране в
        самом заметном месте. Тот же порог у воронок специалиста.
        """
        steps = [
            ("card_impressions", "Показы товаров", products.card_impressions),
            ("views", "Открытия карточек", products.views),
            ("add_to_cart", "В корзину", products.add_to_cart),
            ("checkout_started", "Начато оформление", profile.checkout_started),
        ]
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

    # ------------------------------------------------------------------ #
    # График
    # ------------------------------------------------------------------ #

    async def get_timeline(
        self, company_id: int, current_user: dict, period: Period, scope: str
    ) -> CompanyTimelineResponse:
        await self._authorize(company_id, current_user)
        if scope not in SCOPES:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Неизвестный разрез {scope!r}; допустимы: {', '.join(SCOPES)}",
            )

        entity_type, entity_ids = await self._resolve_scope(company_id, scope)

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
            points.append(TimelinePoint(
                day=day["day"],
                card_impressions=metrics.get("card_impressions", 0),
                views=metrics.get("views", 0),
                contacts_clicks=actions.get("contacts_click", 0),
                add_to_cart=actions.get("add_to_cart", 0),
                checkout_started=actions.get("checkout_started", 0),
                watch_time_ms=metrics.get("watch_time_ms", 0),
            ))

        return CompanyTimelineResponse(period=period, scope=scope, points=points)

    # ------------------------------------------------------------------ #
    # Топ товаров
    # ------------------------------------------------------------------ #

    async def get_products(
        self, company_id: int, current_user: dict, period: Period,
        sort: str, limit: int, offset: int = 0, q: str | None = None,
    ) -> CompanyProductsResponse:
        """Строки списка товаров: страница, поиск и товары без единого показа.

        Набор id собирается в `mydb` и уже суженный поиском уезжает в
        аналитику — там нет ни названий, ни артикулов, фильтровать нечем.
        """
        await self._authorize(company_id, current_user)
        if sort not in PRODUCT_SORTS:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Неизвестная сортировка {sort!r}; допустимы: {', '.join(PRODUCT_SORTS)}",
            )

        product_ids = await self.repo.find_product_ids(company_id, q)
        if not product_ids:
            return CompanyProductsResponse(period=period, sort=sort, items=[], total=0)

        if sort == "unseen":
            page_ids, total = await self._unseen_page(product_ids, period, limit, offset)
            cards = await self.repo.get_product_cards(page_ids)
            return CompanyProductsResponse(
                period=period, sort=sort, total=total,
                items=[self._unseen_row(pid, cards.get(pid) or {}) for pid in page_ids],
            )

        # Порог значимости — только для сортировок по долям. Для «топ по
        # просмотрам» он бы просто прятал товары, у которых показов мало, а
        # просмотров достаточно.
        min_impressions = 0
        min_views = 0
        if sort in ("ctr", "low_ctr"):
            min_impressions = settings.ANALYTICS_CTR_MIN_IMPRESSIONS
        elif sort == "low_cart":
            min_views = settings.ANALYTICS_CTR_MIN_IMPRESSIONS

        # Спрашиваем весь набор, а не страницу: `offset` ручка аналитики не
        # умеет, а `total` нужен целиком — иначе клиенту нечем решить, есть ли
        # следующая страница. Потолок здесь — размер каталога компании, тот же,
        # что уже уезжает списком id.
        items = await analytics_client.top(
            date_from=str(period.date_from), date_to=str(period.date_to),
            entity_type="product", entity_ids=product_ids,
            sort=sort, limit=min(len(product_ids), ANALYTICS_TOP_MAX),
            min_card_impressions=min_impressions, min_views=min_views,
        )

        page = items[offset:offset + limit]
        cards = await self.repo.get_product_cards([i["entity_id"] for i in page])

        rows = []
        for item in page:
            metrics = item.get("metrics") or {}
            actions = metrics.get("actions") or {}
            impressions = metrics.get("card_impressions", 0)
            views = metrics.get("views", 0)
            cart = actions.get("add_to_cart", 0)
            card = cards.get(item["entity_id"]) or {}
            rows.append(ProductRow(
                product_id=item["entity_id"],
                name=card.get("name"),
                sku=card.get("sku"),
                price=float(card["price"]) if card.get("price") is not None else None,
                unit=card.get("unit"),
                image_url=card.get("image_url"),
                card_impressions=impressions,
                views=views,
                ctr=_rate(views, impressions, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
                add_to_cart=cart,
                cart_rate=_rate(cart, views, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
                favorites_added=actions.get("favorite_added", 0),
            ))

        return CompanyProductsResponse(
            period=period, sort=sort, items=rows, total=len(items),
        )

    async def _unseen_page(
        self, product_ids: list[int], period: Period, limit: int, offset: int,
    ) -> tuple[list[int], int]:
        """Товары каталога, о которых аналитика за период не знает ничего.

        Считается вычитанием, а не новой ручкой в сервисе аналитики: там лежат
        только те сущности, по которым были события, и спросить «а кого у вас
        нет» у неё нельзя в принципе. Полный набор id компании и так собран на
        каждый запрос, так что разность — это ровно тот же поход, что и топ.

        Порогов значимости здесь нет намеренно: порог прячет товар с малым
        числом показов, а нам нужны те, у кого показов не было вовсе, — с
        порогом они смешались бы с отсеянными.

        Порядок — тот, в котором id пришли из `mydb`, то есть по названию:
        сортировать этот список по числам нечем, все числа в нём нулевые.
        """
        # Спрашиваем пачками по потолку ручки, а не одним запросом на весь
        # каталог. Усечение здесь недопустимо в принципе: непрочитанный хвост
        # «показанных» превратился бы в товары «без единого показа» — то есть
        # ровно в тот список, ради которого сортировка и существует. Пачка
        # ограничена и по числу id, и по `limit`, поэтому каждая возвращает всё
        # своё целиком, а порядок разности берётся из `mydb` и от порядка
        # ответов не зависит.
        seen: set[int] = set()
        for start in range(0, len(product_ids), ANALYTICS_TOP_MAX):
            chunk = product_ids[start:start + ANALYTICS_TOP_MAX]
            seen_rows = await analytics_client.top(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type="product", entity_ids=chunk,
                sort="card_impressions", limit=len(chunk),
                # Ноль проставлен явно, хотя он и по умолчанию: порог здесь —
                # смысловая ошибка, а не настройка, и это должно быть видно
                # на месте вызова.
                min_card_impressions=0,
            )
            seen.update(row["entity_id"] for row in seen_rows)
        unseen = [pid for pid in product_ids if pid not in seen]
        return unseen[offset:offset + limit], len(unseen)

    @staticmethod
    def _unseen_row(product_id: int, card: dict) -> ProductRow:
        """Строка товара без показов: нули у счётчиков, прочерк у долей.

        Это два разных вида пустоты в одной строке. Показов правда не было —
        значит, ноль здесь честный. А доля не «ноль процентов», а не
        определена: делить не на что, и `0%` читалось бы как «показывали, но
        никто не открыл» — противоположное утверждение.
        """
        return ProductRow(
            product_id=product_id,
            name=card.get("name"),
            sku=card.get("sku"),
            price=float(card["price"]) if card.get("price") is not None else None,
            unit=card.get("unit"),
            image_url=card.get("image_url"),
            card_impressions=0,
            views=0,
            ctr=None,
            add_to_cart=0,
            cart_rate=None,
            favorites_added=0,
        )


    # ------------------------------------------------------------------ #
    # Страница одного товара
    # ------------------------------------------------------------------ #

    async def get_product(
        self, company_id: int, current_user: dict, product_id: int, period: Period,
        compare: bool = False,
    ) -> ProductAnalyticsResponse:
        """Итоги по товару плюс то, с чем их сравнивать.

        404 на чужой товар, а не 403: в отличие от компании, чья карточка
        публична, принадлежность товара поставщику — не то, что стоит
        подтверждать перебором id.
        """
        await self._authorize(company_id, current_user)

        card = await self.repo.get_product_card(company_id, product_id)
        if card is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Товар не найден")

        product_ids = await self.repo.get_product_ids(company_id)
        # Предыдущее окно строится тем же `_shift_back`, что и у сводки: две
        # арифметики по датам разъехались бы на первой же правке, и дельта
        # товара перестала бы совпадать с дельтой на сводной за тот же период.
        shifted = _shift_back(period) if compare else None
        requests = [
            analytics_client.summary(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type="product", entity_ids=[product_id],
            ),
            self._summary_or_empty("product", product_ids, period),
            self._catalog_rank_products(product_ids, product_id, period),
        ]
        if shifted is not None:
            requests.append(analytics_client.summary(
                date_from=str(shifted.date_from), date_to=str(shifted.date_to),
                entity_type="product", entity_ids=[product_id],
            ))
        own, catalog, catalog_rank, *rest = await asyncio.gather(*requests)

        metrics = own.get("metrics") or {}
        actions = metrics.get("actions") or {}
        impressions = metrics.get("card_impressions", 0)
        views = metrics.get("views", 0)
        cart = actions.get("add_to_cart", 0)

        return ProductAnalyticsResponse(
            period=period,
            product=ProductCard(
                product_id=product_id,
                name=card.get("name"),
                sku=card.get("sku"),
                price=float(card["price"]) if card.get("price") is not None else None,
                unit=card.get("unit"),
                image_url=card.get("image_url"),
                is_published=bool(card.get("is_published")),
            ),
            totals=ProductTotals(
                card_impressions=impressions,
                views=views,
                ctr=_rate(views, impressions, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
                add_to_cart=cart,
                cart_rate=_rate(cart, views, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
                favorites_added=actions.get("favorite_added", 0),
                favorites_removed=actions.get("favorite_removed", 0),
                shares=actions.get("share", 0),
                card_visible_ms=metrics.get("card_visible_ms", 0),
            ),
            position=_position(own, "impression"),
            catalog_average=self._catalog_average_products(catalog),
            catalog_rank=catalog_rank,
            by_source=own.get("by_source") or {},
            previous=self._product_comparison(rest[0]) if rest else None,
        )

    @staticmethod
    def _product_comparison(summary: dict) -> ProductComparison:
        """Итоги товара за прошлое окно — четыре счётчика и ничего сверх.

        Долей здесь нет намеренно: доля за прошлый период отдельного смысла не
        несёт, а рядом с текущей читалась бы как вторая метрика того же ряда.
        """
        metrics = summary.get("metrics") or {}
        actions = metrics.get("actions") or {}
        return ProductComparison(
            card_impressions=metrics.get("card_impressions", 0),
            views=metrics.get("views", 0),
            add_to_cart=actions.get("add_to_cart", 0),
            favorites_added=actions.get("favorite_added", 0),
        )

    async def _catalog_rank_products(
        self, product_ids: list[int], product_id: int, period: Period
    ) -> CatalogRank:
        """Место товара среди своих же товаров и медианы по ним.

        Почему не сумма каталога: отношение итогов — это доля одного товара
        размером со всю компанию, и один хит с 50 000 показов задаёт её
        целиком. Ранг отвечает на вопрос, который поставщик и задаёт, — «этот
        товар лучше или хуже остальных моих».

        В сравнение идут только товары, у которых доля определена. Товар без
        показов — не ноль, а неизвестное: в знаменателе ранга он завышал бы
        «из скольких», а в выборке медианы тянул бы её вниз тем, чего мы не
        измеряли. Порог тот же, что у `_rate`, и запрашивается у самой ручки,
        чтобы обе стороны понимали «доля определена» одинаково.
        """
        if not product_ids:
            return CatalogRank()

        rows = await analytics_client.top(
            date_from=str(period.date_from), date_to=str(period.date_to),
            entity_type="product", entity_ids=product_ids,
            sort="ctr", limit=min(len(product_ids), ANALYTICS_TOP_MAX),
            min_card_impressions=settings.ANALYTICS_CTR_MIN_IMPRESSIONS,
        )

        ranked: list[int] = []
        ctrs: list[float] = []
        cart_rates: list[float] = []
        visible: list[float] = []
        for row in rows:
            metrics = row.get("metrics") or {}
            actions = metrics.get("actions") or {}
            impressions = metrics.get("card_impressions", 0)
            views = metrics.get("views", 0)
            ctr = _rate(views, impressions, settings.ANALYTICS_CTR_MIN_IMPRESSIONS)
            if ctr is None:
                continue
            ranked.append(row["entity_id"])
            ctrs.append(ctr)
            cart_rate = _rate(
                actions.get("add_to_cart", 0), views,
                settings.ANALYTICS_CTR_MIN_IMPRESSIONS,
            )
            if cart_rate is not None:
                cart_rates.append(cart_rate)
            # Ноль здесь означает «не измеряли», а не «карточка была на экране
            # нисколько»: показ, длившийся ноль миллисекунд, невозможен — поле
            # просто не прислал продюсер (старые сборки шлют показ без
            # `visible_ms`). Такие товары в выборку медианы не идут, иначе
            # мерка, с которой сравнивают время на экране, состояла бы из
            # неизмеренного.
            card_visible_ms = metrics.get("card_visible_ms", 0)
            if card_visible_ms > 0:
                visible.append(card_visible_ms / impressions)

        return CatalogRank(
            # Порядок задан сортировкой ручки по доле открытий, поэтому ранг —
            # это просто место в списке; своей сортировки здесь нет, иначе она
            # разошлась бы с той, по которой отобраны строки.
            rank=ranked.index(product_id) + 1 if product_id in ranked else None,
            total=len(ranked),
            median_ctr=round(statistics.median(ctrs), 4) if ctrs else None,
            median_cart_rate=(
                round(statistics.median(cart_rates), 4) if cart_rates else None
            ),
            median_visible_ms_per_impression=(
                round(statistics.median(visible), 1) if visible else None
            ),
        )

    def _catalog_average_products(self, summary: dict) -> CatalogAverage:
        """Средние по каталогу за ТОТ ЖЕ период — иначе сравнение врёт.

        Это те же суммы, что уже показывает сводка, поэтому стоят одного запроса,
        а не прохода по товарам.
        """
        metrics = summary.get("metrics") or {}
        actions = metrics.get("actions") or {}
        impressions = metrics.get("card_impressions", 0)
        views = metrics.get("views", 0)
        return CatalogAverage(
            ctr=_rate(views, impressions, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
            cart_rate=_rate(
                actions.get("add_to_cart", 0), views, settings.ANALYTICS_CTR_MIN_IMPRESSIONS
            ),
            position_average=_position(summary, "impression").average,
        )

    async def get_product_timeline(
        self, company_id: int, current_user: dict, product_id: int, period: Period
    ) -> ProductTimelineResponse:
        """График по одному товару.

        `scope` здесь не нужен: объект один. Все четыре метрики приходят сразу —
        переключение метрики на экране не должно стоить второго запроса.
        """
        await self._authorize(company_id, current_user)
        if await self.repo.get_product_card(company_id, product_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Товар не найден")

        days = await analytics_client.timeline(
            date_from=str(period.date_from), date_to=str(period.date_to),
            entity_type="product", entity_ids=[product_id],
        )

        points = []
        for day in days:
            metrics = day.get("metrics") or {}
            actions = metrics.get("actions") or {}
            points.append(ProductTimelinePoint(
                day=day["day"],
                card_impressions=metrics.get("card_impressions", 0),
                views=metrics.get("views", 0),
                add_to_cart=actions.get("add_to_cart", 0),
                favorites_added=actions.get("favorite_added", 0),
            ))
        return ProductTimelineResponse(period=period, product_id=product_id, points=points)

    # ------------------------------------------------------------------ #
    # Ролики
    # ------------------------------------------------------------------ #

    async def get_videos(
        self, company_id: int, current_user: dict, period: Period, sort: str, limit: int
    ) -> CompanyVideosResponse:
        await self._authorize(company_id, current_user)
        if sort not in VIDEO_SORTS:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Неизвестная сортировка {sort!r}; допустимы: {', '.join(VIDEO_SORTS)}",
            )

        video_ids = await self.repo.get_video_post_ids(company_id)
        if not video_ids:
            return CompanyVideosResponse(period=period, sort=sort, items=[])

        # Порог значимости — только для удержания, и по ЗАПУСКАМ плеера: это его
        # знаменатель. Для «топа по досмотрам» он прятал бы живые ролики.
        min_video_impressions = (
            settings.ANALYTICS_CTR_MIN_IMPRESSIONS if sort == "retention" else 0
        )

        items = await analytics_client.top(
            date_from=str(period.date_from), date_to=str(period.date_to),
            entity_type="video_post", entity_ids=video_ids,
            sort=sort, limit=limit,
            min_video_impressions=min_video_impressions,
        )

        cards = await self.repo.get_video_cards([i["entity_id"] for i in items])

        rows = []
        for item in items:
            metrics = item.get("metrics") or {}
            starts = metrics.get("video_impressions", 0)
            views = metrics.get("views", 0)
            card = cards.get(item["entity_id"]) or {}
            rows.append(VideoRow(
                video_post_id=item["entity_id"],
                title=card.get("title"),
                cover_url=card.get("poster_url"),
                duration_ms=_duration_ms(card.get("duration_seconds")),
                is_published=bool(card.get("is_published")),
                card_impressions=metrics.get("card_impressions", 0),
                video_impressions=starts,
                views=views,
                retention=_rate(views, starts, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
                completions=metrics.get("completions", 0),
                watch_time_ms=metrics.get("watch_time_ms", 0),
            ))
        return CompanyVideosResponse(period=period, sort=sort, items=rows)

    async def get_video(
        self, company_id: int, current_user: dict, video_post_id: int, period: Period
    ) -> VideoAnalyticsResponse:
        await self._authorize(company_id, current_user)

        card = await self.repo.get_video_card(company_id, video_post_id)
        if card is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Ролик не найден")

        video_ids = await self.repo.get_video_post_ids(company_id)
        own, catalog = await asyncio.gather(
            analytics_client.summary(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type="video_post", entity_ids=[video_post_id],
            ),
            self._summary_or_empty("video_post", video_ids, period),
        )

        metrics = own.get("metrics") or {}
        actions = metrics.get("actions") or {}
        starts = metrics.get("video_impressions", 0)
        views = metrics.get("views", 0)
        watch_time = metrics.get("watch_time_ms", 0)

        return VideoAnalyticsResponse(
            period=period,
            video=VideoCard(
                video_post_id=video_post_id,
                title=card.get("title"),
                cover_url=card.get("poster_url"),
                duration_ms=_duration_ms(card.get("duration_seconds")),
                is_published=bool(card.get("is_published")),
            ),
            totals=VideoTotals(
                card_impressions=metrics.get("card_impressions", 0),
                video_impressions=starts,
                views=views,
                # Удержание — от запусков плеера, досмотры до конца — от
                # засчитанных просмотров. Два разных знаменателя, и оба нужны:
                # первое отвечает «не обманывает ли обложка», второе — «доснимаем
                # ли мы до конца».
                retention=_rate(views, starts, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
                completions=metrics.get("completions", 0),
                completion_rate=_rate(
                    metrics.get("completions", 0), views,
                    settings.ANALYTICS_CTR_MIN_IMPRESSIONS,
                ),
                watch_time_ms=watch_time,
                avg_watch_ms=watch_time // views if views else 0,
                loops=metrics.get("loops_sum", 0),
                sound_on_rate=_rate(
                    metrics.get("sound_on_count", 0), views,
                    settings.ANALYTICS_CTR_MIN_IMPRESSIONS,
                ),
                shares=actions.get("share", 0),
            ),
            # Знаменатель кривой — засчитанные просмотры, а не запуски плеера:
            # корзины заполняются по тем же сессиям, что и views.
            retention_curve=build_retention_curve(metrics, views),
            position=_position(own, "impression"),
            catalog_average=self._catalog_average_videos(catalog),
            by_source=own.get("by_source") or {},
        )

    def _catalog_average_videos(self, summary: dict) -> CatalogAverage:
        metrics = summary.get("metrics") or {}
        starts = metrics.get("video_impressions", 0)
        views = metrics.get("views", 0)
        return CatalogAverage(
            retention=_rate(views, starts, settings.ANALYTICS_CTR_MIN_IMPRESSIONS),
            completion_rate=_rate(
                metrics.get("completions", 0), views, settings.ANALYTICS_CTR_MIN_IMPRESSIONS
            ),
            position_average=_position(summary, "impression").average,
        )

    async def get_video_timeline(
        self, company_id: int, current_user: dict, video_post_id: int, period: Period
    ) -> VideoTimelineResponse:
        await self._authorize(company_id, current_user)
        if await self.repo.get_video_card(company_id, video_post_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Ролик не найден")

        days = await analytics_client.timeline(
            date_from=str(period.date_from), date_to=str(period.date_to),
            entity_type="video_post", entity_ids=[video_post_id],
        )

        points = [
            VideoTimelinePoint(
                day=day["day"],
                card_impressions=(day.get("metrics") or {}).get("card_impressions", 0),
                video_impressions=(day.get("metrics") or {}).get("video_impressions", 0),
                views=(day.get("metrics") or {}).get("views", 0),
                watch_time_ms=(day.get("metrics") or {}).get("watch_time_ms", 0),
            )
            for day in days
        ]
        return VideoTimelineResponse(
            period=period, video_post_id=video_post_id, points=points
        )

    # ------------------------------------------------------------------ #
    # Разрезы
    # ------------------------------------------------------------------ #

    async def get_breakdown(
        self, company_id: int, current_user: dict, period: Period,
        dimension: str, scope: str, action: str | None,
    ) -> BreakdownResponse:
        """Разрез по одному измерению: город, платформа, контакт, способ, действие.

        Пересечений («показы из Ростова на iPhone») здесь нет и не будет:
        измерения в агрегате складываются, а не перемножаются. Это цена того, что
        таблица не растёт декартовым произведением, и менять её мы не собираемся.

        `contact` приходит из аналитики идентификаторами и подписывается здесь —
        компания видит собственные названия контактов, включая произвольные из
        «Другое», и никакой классификации по каналам для этого не нужно.
        """
        await self._authorize(company_id, current_user)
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

        entity_type, entity_ids = await self._resolve_scope(company_id, scope)
        rows = []
        if entity_ids:
            rows = await analytics_client.breakdown(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type=entity_type, entity_ids=entity_ids,
                dimension=dimension, action=action or "",
            )

        # Подписи берутся один раз на весь ответ, а не на строку: контактов у
        # компании десяток, а строк в разрезе — по одной на каждый день-действие.
        labels: dict[str, str] = {}
        if dimension == "contact" and rows:
            labels = await self.repo.get_contact_labels(company_id)

        by_action: dict[str, dict[str, int]] = {}
        totals: dict[str, int] = {}
        for row in rows:
            value = row["value"]
            if dimension == "contact":
                value = labels.get(value, _DELETED_CONTACT_LABEL)
            action_values = by_action.setdefault(row["action"], {})
            # Складываем, а не присваиваем: после подстановки подписей два разных
            # id могут схлопнуться в одно значение — «Другое» у компании легко
            # заведено дважды, — и присваивание потеряло бы одно из них.
            action_values[value] = action_values.get(value, 0) + row["count"]
            totals[value] = totals.get(value, 0) + row["count"]

        return BreakdownResponse(
            period=period,
            scope=scope,
            dimension=dimension,
            total=_sorted_values(totals),
            by_action={a: _sorted_values(v) for a, v in by_action.items()},
        )

    async def _resolve_scope(self, company_id: int, scope: str) -> tuple[str, list[int]]:
        """Разрез экрана → тип объекта и список id для аналитики.

        Список id — это и есть изоляция компаний друг от друга: аналитика
        отвечает про любой entity_id и проверить владельца не может.
        """
        if scope == "profile":
            return "company", [company_id]
        if scope == "products":
            return "product", await self.repo.get_product_ids(company_id)
        return "video_post", await self.repo.get_video_post_ids(company_id)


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


def _duration_ms(duration_seconds: int | None) -> int | None:
    """Длительность в миллисекундах — в тех же единицах, что watch time.

    В БД она в секундах (целых), а весь плеерный контракт миллисекундный;
    переводить на клиенте значило бы раздать это знание всем клиентам сразу.
    """
    return duration_seconds * 1000 if duration_seconds is not None else None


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

    Через zoneinfo, а не фиксированным +3: Москва живёт без перевода часов с
    2014 года, но зашитое смещение — это знание о правилах страны в коде, и
    менять его пришлось бы правкой исходника. База берётся из пакета `tzdata`
    (он в зависимостях ради этого): в Windows и в slim-образах системной нет.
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

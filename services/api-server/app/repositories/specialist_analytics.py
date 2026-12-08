"""Данные из `mydb`, нужные кабинету аналитики специалиста.

Тот же приём, что в `repositories/company_analytics.py`, и по той же причине:
сервис аналитики отвечает про любой `entity_id` и о владельцах не знает — FK
между базами не существует, а `specialist_id` в агрегаты не денормализован
намеренно. Принадлежность резолвится здесь, и в аналитику уезжает уже готовый
список id.

Отличие от компании ровно одно, и оно про идеи. Проект и идея лежат в одной
таблице `mydb.projects` и различаются флагом `is_idea`; в кабинете это два
разных раздела с разными экранами, поэтому наборы id собираются раздельно.
Слитый набор дал бы отчёт, в котором «показы портфолио» включают показы идей —
число, которое не соответствует ни одному экрану кабинета.
"""
from __future__ import annotations

import asyncpg

# Формула «виден ли ролик в ленте» — одна на все отчёты. Своя копия здесь
# однажды объявила бы опубликованным то, чего в ленте нет.
from app.repositories.content_analytics import video_published
from app.utils.logging import get_logger

logger = get_logger("repositories.specialist_analytics")


def _like_contains(q: str) -> str:
    """Строка поиска → шаблон ILIKE «где-то внутри», со снятыми джокерами.

    `%` и `_` в пользовательском вводе — обычные символы, а в LIKE это джокеры:
    без экранирования поиск по «_» вернул бы всё портфолио. Экранирующий символ
    `!`, а не обратный слэш, — чтобы одно и то же экранирование не приходилось
    писать дважды, в питоне и в SQL-литерале. Копия правила из
    `repositories/company_analytics.py`: разъехаться им нельзя, это поведение
    поиска на двух соседних экранах.
    """
    escaped = q.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


# Обложка проекта — первое изображение по тому же порядку, каким его показывает
# список портфолио (`repositories/projects.py`). Разойдись они, у одного проекта
# в двух разделах кабинета были бы разные картинки.
_THUMBNAIL_SQL = """
    (SELECT COALESCE(pi.thumbnail_url, pi.image_url)
       FROM mydb.project_images pi
      WHERE pi.project_id = p.id
      ORDER BY pi.sort_order ASC NULLS LAST, pi.id ASC
      LIMIT 1)
"""


class SpecialistAnalyticsRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    # ------------------------------------------------------------------ #
    # Права
    # ------------------------------------------------------------------ #

    async def get_owner_user_id(self, specialist_id: int) -> int | None:
        """user_id владельца карточки; None — специалиста нет или он удалён.

        Удалённый специалист отвечает так же, как несуществующий: его отчёт
        никому не принадлежит, и открывать его бывшему владельцу незачем.
        """
        return await self.pool.fetchval(
            """
            SELECT user_id FROM mydb.specialists
            WHERE id = $1 AND deleted_at IS NULL
            """,
            specialist_id,
        )

    async def get_specialist_id_by_user(self, user_id: int) -> int | None:
        """id карточки по пользователю — для маршрутов, где id в пути не пришёл."""
        return await self.pool.fetchval(
            """
            SELECT id FROM mydb.specialists
            WHERE user_id = $1 AND deleted_at IS NULL
            """,
            user_id,
        )

    # ------------------------------------------------------------------ #
    # Наборы id
    # ------------------------------------------------------------------ #

    async def get_project_ids(
        self,
        specialist_id: int,
        *,
        is_idea: bool = False,
        has_products: bool | None = None,
    ) -> list[int]:
        """id живых проектов (или идей) специалиста.

        Удалённые исключены: их карточек в приложении нет, а показы, набранные
        до удаления, в отчёте о текущем портфолио только мешают.

        `has_products` делит портфолио на две части: работы, к которым привязаны
        товары («сборный интерьер»), и работы без них. Отдельного поля под это
        нет и заводить его здесь нечего — признак выводится из
        `mydb.project_products`, то есть меняется в ту же секунду, когда
        специалист привязал первый товар. `None` — не делить, вернуть всё.
        """
        products = ""
        if has_products is True:
            products = (
                " AND EXISTS (SELECT 1 FROM mydb.project_products pp"
                " WHERE pp.project_id = projects.id)"
            )
        elif has_products is False:
            products = (
                " AND NOT EXISTS (SELECT 1 FROM mydb.project_products pp"
                " WHERE pp.project_id = projects.id)"
            )

        rows = await self.pool.fetch(
            f"""
            SELECT id FROM mydb.projects
            WHERE specialist_id = $1 AND deleted_at IS NULL AND is_idea = $2
              {products}
            ORDER BY id
            """,
            specialist_id,
            is_idea,
        )
        return [r["id"] for r in rows]

    async def find_project_ids(
        self,
        specialist_id: int,
        q: str | None = None,
        *,
        include_ideas: bool = False,
        project_type: str | None = None,
    ) -> list[int]:
        """id проектов под фильтры списка.

        Поиск идёт здесь, а не в аналитике: там нет ни названий, ни описаний —
        только счётчики по id. Набор сужается до похода в аналитику, поэтому
        «нашлось три проекта» стоит одного запроса к ней, а не выборки всего
        портфолио с последующей фильтрацией.

        Порядок — по названию: у списка «без единого показа» все числа нулевые,
        и сортировать его нечем, а порядок всё равно обязан быть устойчивым
        между страницами.
        """
        conditions = ["p.specialist_id = $1", "p.deleted_at IS NULL"]
        params: list = [specialist_id]

        if not include_ideas:
            conditions.append("p.is_idea = false")
        if project_type:
            params.append(project_type)
            conditions.append(f"p.type = ${len(params)}")
        if q:
            params.append(_like_contains(q))
            conditions.append(f"p.name ILIKE ${len(params)} ESCAPE '!'")

        rows = await self.pool.fetch(
            f"""
            SELECT p.id FROM mydb.projects p
            WHERE {" AND ".join(conditions)}
            ORDER BY p.name ASC, p.id ASC
            """,
            *params,
        )
        return [r["id"] for r in rows]

    # ------------------------------------------------------------------ #
    # Карточки
    # ------------------------------------------------------------------ #

    async def get_project_counts(self, specialist_id: int) -> dict:
        """Сколько у специалиста работ: всего, опубликовано, черновики, идеи.

        Считается агрегатным запросом, а не длиной списка: списочной ручки у
        проектов нет и не будет — перечислениями занимается Typesense, — а
        кабинету нужны не сами проекты, а четыре числа.

        Идеи отделены от портфолио: это соседний раздел кабинета, и класть их в
        `objects` значило бы обещать показы того, чего на экране портфолио нет.
        """
        row = await self.pool.fetchrow(
            """
            SELECT
                count(*) FILTER (WHERE NOT is_idea)                       AS total,
                count(*) FILTER (WHERE NOT is_idea AND is_published)      AS published,
                count(*) FILTER (WHERE NOT is_idea AND NOT is_published)  AS drafts,
                count(*) FILTER (WHERE is_idea)                           AS ideas
            FROM mydb.projects
            WHERE specialist_id = $1 AND deleted_at IS NULL
            """,
            specialist_id,
        )
        return {
            "total": row["total"] or 0,
            "published": row["published"] or 0,
            "drafts": row["drafts"] or 0,
            "ideas": row["ideas"] or 0,
        }

    async def get_project_cards(self, project_ids: list[int]) -> dict[int, dict]:
        """Подписи строк: название, тип, обложка, статус, число товаров.

        `product_count` считается подзапросом, а не вторым походом: строк на
        экране два десятка, и запрос на каждую превратил бы список в N+1.
        """
        if not project_ids:
            return {}
        rows = await self.pool.fetch(
            f"""
            SELECT
                p.id,
                p.name,
                p.type,
                p.is_active,
                p.is_published,
                p.is_idea,
                p.created_at,
                {_THUMBNAIL_SQL} AS thumbnail_url,
                (SELECT count(*) FROM mydb.project_products pp
                  WHERE pp.project_id = p.id) AS product_count
            FROM mydb.projects p
            WHERE p.id = ANY($1::bigint[]) AND p.deleted_at IS NULL
            """,
            project_ids,
        )
        return {r["id"]: dict(r) for r in rows}

    async def get_project_card(self, specialist_id: int, project_id: int) -> dict | None:
        """Карточка ОДНОГО проекта, с проверкой владельца в самом запросе.

        Фильтр по `specialist_id` стоит здесь, а не в сервисе, намеренно: это
        единственное место, где чужой проект отсекается от отчёта, и вынеси его
        на уровень выше — забыть о нём стало бы возможно.
        """
        row = await self.pool.fetchrow(
            f"""
            SELECT
                p.id,
                p.name,
                p.type,
                p.is_active,
                p.is_published,
                p.is_idea,
                p.created_at,
                {_THUMBNAIL_SQL} AS thumbnail_url,
                (SELECT count(*) FROM mydb.project_products pp
                  WHERE pp.project_id = p.id) AS product_count
            FROM mydb.projects p
            WHERE p.id = $1 AND p.specialist_id = $2 AND p.deleted_at IS NULL
            """,
            project_id,
            specialist_id,
        )
        return dict(row) if row else None

    async def get_project_products(self, project_id: int) -> list[dict]:
        """Товары интерьера — список для карточки проекта.

        Название компании едет рядом, потому что товар в проекте чужой: он
        принадлежит поставщику, и без подписи строка отвечает «что», не отвечая
        «чьё». Числа по этим товарам не собираются здесь сознательно — см.
        `ProjectProductRow`.
        """
        rows = await self.pool.fetch(
            """
            SELECT
                pr.id,
                pr.name,
                pr.sku,
                pr.price,
                pr.unit,
                c.name AS company_name,
                (
                    SELECT COALESCE(pi.thumbnail_url, pi.image_url)
                    FROM mydb.product_images pi
                    WHERE pi.product_id = pr.id
                    ORDER BY pi.sort_order ASC NULLS LAST, pi.id ASC
                    LIMIT 1
                ) AS thumbnail_url
            FROM mydb.project_products pp
            JOIN mydb.products pr ON pr.id = pp.product_id
            LEFT JOIN mydb.companies c ON c.id = pr.company_id
            WHERE pp.project_id = $1 AND pr.deleted_at IS NULL
            ORDER BY pr.name ASC
            """,
            project_id,
        )
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ #
    # Статьи и ролики специалиста
    #
    # Здесь собираются только НАБОРЫ id: подписи объектов уже умеет собирать
    # `repositories/content_analytics.py`, и вторая копия того же SQL разошлась
    # бы с первой на первом же новом поле карточки. Владение проверяется ровно
    # этим набором — в аналитику уезжает список, собранный по специалисту, и
    # чужой статьи в нём нет по построению.
    # ------------------------------------------------------------------ #

    async def get_article_ids(
        self, specialist_id: int, published_only: bool = False
    ) -> list[int]:
        """id статей специалиста.

        Удалённые исключены всегда, снятые с публикации — остаются: тысяча
        прочтений не перестаёт быть фактом оттого, что статью убрали из ленты.
        Админские статьи сюда не попадают: у них `specialist_id` пустой.
        """
        rows = await self.pool.fetch(
            f"""
            SELECT id FROM mydb.articles
            WHERE specialist_id = $1 AND deleted_at IS NULL
              {"AND is_published" if published_only else ""}
            ORDER BY id
            """,
            specialist_id,
        )
        return [r["id"] for r in rows]

    async def owns_article(self, specialist_id: int, article_id: int) -> bool:
        """Владелец ли он этой статье. Отдельный запрос, а не поиск по набору.

        Набор пришлось бы забирать целиком ради одной проверки, а карточка
        статьи открывается по прямой ссылке — в том числе на статью, которой у
        специалиста нет вовсе.
        """
        return bool(
            await self.pool.fetchval(
                """
                SELECT 1 FROM mydb.articles
                WHERE id = $1 AND specialist_id = $2 AND deleted_at IS NULL
                """,
                article_id,
                specialist_id,
            )
        )

    async def get_video_ids(
        self, specialist_id: int, published_only: bool = False
    ) -> list[int]:
        """id роликов специалиста.

        Автор у ролика полиморфный, поэтому фильтр парный: `author_type` вместе
        с `author_id`. Без типа ролик компании с тем же номером попал бы в
        отчёт специалиста — id идут из разных последовательностей и совпадают
        сплошь и рядом.
        """
        rows = await self.pool.fetch(
            f"""
            SELECT id FROM mydb.video_posts
            WHERE author_type = 'specialist' AND author_id = $1
              AND deleted_at IS NULL
              {f"AND {video_published('video_posts')}" if published_only else ""}
            ORDER BY id
            """,
            specialist_id,
        )
        return [r["id"] for r in rows]

    async def owns_video(self, specialist_id: int, video_id: int) -> bool:
        return bool(
            await self.pool.fetchval(
                """
                SELECT 1 FROM mydb.video_posts
                WHERE id = $1 AND author_type = 'specialist' AND author_id = $2
                  AND deleted_at IS NULL
                """,
                video_id,
                specialist_id,
            )
        )

    async def get_contact_labels(self, specialist_id: int) -> dict[str, str]:
        """id контакта → его подпись, ключом строка (в агрегате значения текстовые).

        Разрез собирается по id, а не по подписи: подпись человек пишет сам, и в
        ключе вечной таблицы «Ватсап», «whatsapp» и «WhatsApp » были бы тремя
        позициями одного контакта, а переименование раздваивало бы историю.
        Подстановка на чтении — значит, показывается всегда текущая подпись.

        Фильтр по `specialist_id` здесь и есть изоляция: id чужого контакта
        просто не найдётся, и чужая подпись в отчёт не попадёт.
        """
        rows = await self.pool.fetch(
            "SELECT id, name FROM mydb.specialist_contacts WHERE specialist_id = $1",
            specialist_id,
        )
        return {str(r["id"]): r["name"] for r in rows}

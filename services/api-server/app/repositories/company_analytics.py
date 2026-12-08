"""Данные из `mydb`/`orders`, нужные кабинету аналитики компании.

Аналитика хранится в чужой БД, где нет и не может быть понятия «чей объект»:
FK между базами не существует, а `company_id` в агрегаты не денормализован
намеренно — показы вообще не ходят в БД на приёме. Поэтому принадлежность
резолвится здесь, и результат едет в сервис аналитики явным списком id.

Отсюда же берутся заказы: `orders.orders` — единственный источник истины по
деньгам, и дублировать его в аналитику мы отказались сознательно.
"""
from datetime import date

import asyncpg

from app.utils.logging import get_logger

logger = get_logger("repositories.company_analytics")

# Тот же пояс, в котором сервис аналитики режет сутки (internal/aggday).
# Если считать заказы по UTC, а показы по Москве, «за 7 августа» в двух блоках
# одного экрана означало бы разные интервалы, и воронка не сходилась бы на
# последнем шаге по причине, которую невозможно найти глазами.
_DAY_TZ = "Europe/Moscow"


def _like_contains(q: str) -> str:
    """Строка поиска → шаблон ILIKE «где-то внутри», со снятыми джокерами.

    `%` и `_` в пользовательском вводе — обычные символы (артикулы вида
    `DV_1` встречаются каждый день), а в LIKE это джокеры: без экранирования
    поиск по «_» вернул бы весь каталог. Экранирующий символ `!`, а не
    обратный слэш, — чтобы одно и то же экранирование не приходилось писать
    дважды, в питоне и в SQL-литерале.
    """
    escaped = q.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


class CompanyAnalyticsRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def get_owner_user_id(self, company_id: int) -> int | None:
        """user_id владельца компании; None — компании нет."""
        return await self.pool.fetchval(
            "SELECT user_id FROM mydb.companies WHERE id = $1", company_id
        )

    async def get_product_ids(self, company_id: int) -> list[int]:
        """id живых товаров компании.

        Удалённые исключены: их карточек в приложении нет, а показы, набранные
        до удаления, в отчёте о текущем ассортименте только мешают.
        """
        rows = await self.pool.fetch(
            """
            SELECT id FROM mydb.products
            WHERE company_id = $1 AND deleted_at IS NULL
            ORDER BY id
            """,
            company_id,
        )
        return [r["id"] for r in rows]

    async def find_product_ids(
        self, company_id: int, q: str | None = None
    ) -> list[int]:
        """id живых товаров компании под поиском, порядок — по названию.

        Поиск живёт здесь, а не в аналитике: там нет ни названий, ни артикулов
        и быть не должно — она хранит id и счётчики. Значит, отсечь товары надо
        ДО похода туда, иначе пришлось бы фильтровать уже готовый топ и терять
        строки страницы.

        Ищем по названию И по артикулу: артикул набирают чаще названия — по
        нему товар находят на складе и в чужой накладной.

        `company_id` стоит в WHERE, а не сверяется потом на питоне: иначе
        запрос сначала прочитал бы чужие строки. Строка пользователя едет
        параметром, а `%` и `_` в ней экранируются (`_like_contains`) — иначе
        один символ из поиска превращал бы запрос в «показать всё».

        Порядок по названию задан здесь, а не выбирается вызывающим: он нужен
        сортировке `unseen`, где аналитика ничего не упорядочивает — товаров
        там нет вовсе.
        """
        if q:
            rows = await self.pool.fetch(
                r"""
                SELECT id FROM mydb.products
                WHERE company_id = $1 AND deleted_at IS NULL
                  AND (name ILIKE $2 ESCAPE '!' OR sku ILIKE $2 ESCAPE '!')
                ORDER BY name NULLS LAST, id
                """,
                company_id, _like_contains(q),
            )
        else:
            rows = await self.pool.fetch(
                """
                SELECT id FROM mydb.products
                WHERE company_id = $1 AND deleted_at IS NULL
                ORDER BY name NULLS LAST, id
                """,
                company_id,
            )
        return [r["id"] for r in rows]

    async def get_video_post_ids(self, company_id: int) -> list[int]:
        """id роликов компании. Автор полиморфный — фильтр по паре тип+id.

        Проверка `author_type` обязательна: id компаний и специалистов идут из
        разных последовательностей и совпадают сплошь и рядом, так что без неё
        в отчёт компании попали бы чужие ролики.
        """
        rows = await self.pool.fetch(
            """
            SELECT id FROM mydb.video_posts
            WHERE author_type = 'company' AND author_id = $1 AND deleted_at IS NULL
            ORDER BY id
            """,
            company_id,
        )
        return [r["id"] for r in rows]

    async def get_contact_labels(self, company_id: int) -> dict[str, str]:
        """id контакта → его подпись, ключом строка (в агрегате значения текстовые).

        Разрез по контактам собирается по id, а не по подписи: подпись владелец
        пишет свободным текстом, и в ключе вечной таблицы «Ватсап», «whatsapp» и
        «WhatsApp » были бы тремя позициями одного контакта, а переименование
        раздваивало бы историю. Подпись подставляется на чтении — то есть
        показывается всегда текущая.

        Фильтр по `company_id` здесь и есть изоляция: id чужого контакта просто
        не найдётся, и в отчёт чужая подпись не попадёт.
        """
        rows = await self.pool.fetch(
            "SELECT id, name FROM mydb.company_contacts WHERE company_id = $1",
            company_id,
        )
        return {str(r["id"]): r["name"] for r in rows}

    async def get_product_counts(self, company_id: int) -> dict:
        """Сколько у компании товаров: всего, опубликовано, черновики.

        Считается здесь, а не запросом списка на клиенте: списочной ручки у
        товаров нет и не будет — листингом занимается Typesense, а `GET
        /api/products/` отвечает 405 (там остался только POST). Кабинету при
        этом нужны не сами товары, а три числа, и агрегатный запрос дешевле
        любого списка.

        Удалённые не считаются: карточек в приложении у них нет, и в сводке
        «сколько у меня товаров» они были бы враньём.
        """
        row = await self.pool.fetchrow(
            """
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE is_published) AS published
            FROM mydb.products
            WHERE company_id = $1 AND deleted_at IS NULL
            """,
            company_id,
        )
        total, published = row["total"], row["published"]
        return {"total": total, "published": published, "drafts": total - published}

    async def get_product_cards(self, product_ids: list[int]) -> dict[int, dict]:
        """Карточки для строк топа: название, артикул, цена, превью.

        Отдельным запросом после аналитики, а не join'ом: в аналитике этих полей
        нет и быть не должно — она хранит id и счётчики. Список уже усечён до N
        строк топа, поэтому запрос дешёвый.

        Превью — первое изображение по `sort_order` с откатом на полный файл:
        в списке оно 48px, полноразмерное фото там ни к чему.
        """
        if not product_ids:
            return {}
        rows = await self.pool.fetch(
            """
            SELECT p.id, p.name, p.sku, p.price, p.unit,
                   (SELECT coalesce(i.thumbnail_url, i.image_url)
                      FROM mydb.product_images i
                     WHERE i.product_id = p.id
                     ORDER BY i.sort_order, i.id
                     LIMIT 1) AS image_url
            FROM mydb.products p
            WHERE p.id = ANY($1::int[])
            """,
            product_ids,
        )
        return {r["id"]: dict(r) for r in rows}

    async def get_product_card(self, company_id: int, product_id: int) -> dict | None:
        """Карточка ОДНОГО товара с проверкой владения. None — чужой или нет.

        Проверка владения и чтение карточки — один запрос: разделив их, мы
        получили бы окно, в котором товар успевает сменить компанию, и отчёт
        показал бы чужие числа под своим названием. `company_id` в WHERE, а не в
        сравнении на питоне, по той же причине.

        Удалённые не отдаются: страницы такого товара в кабинете нет, а показы,
        набранные до удаления, отвечали бы на вопрос, которого никто не задавал.
        """
        row = await self.pool.fetchrow(
            """
            SELECT p.id, p.name, p.sku, p.price, p.unit, p.is_published,
                   (SELECT coalesce(i.thumbnail_url, i.image_url)
                      FROM mydb.product_images i
                     WHERE i.product_id = p.id
                     ORDER BY i.sort_order, i.id
                     LIMIT 1) AS image_url
            FROM mydb.products p
            WHERE p.id = $1 AND p.company_id = $2 AND p.deleted_at IS NULL
            """,
            product_id, company_id,
        )
        return dict(row) if row else None

    async def get_video_cards(self, video_post_ids: list[int]) -> dict[int, dict]:
        """Карточки роликов для строк списка.

        `is_published` собирается здесь, а не отдаётся тремя флагами: снаружи
        нужен ответ «виден ли ролик в ленте», и он ровно такой же, как в
        `app/typesense/visibility.py`. Два разных определения публичности
        однажды разъедутся, поэтому формула повторяется буквально.
        """
        if not video_post_ids:
            return {}
        rows = await self.pool.fetch(
            """
            SELECT id, title, poster_url, duration_seconds,
                   (status = 'ready' AND is_verified AND is_active) AS is_published
            FROM mydb.video_posts
            WHERE id = ANY($1::bigint[]) AND deleted_at IS NULL
            """,
            video_post_ids,
        )
        return {r["id"]: dict(r) for r in rows}

    async def get_video_card(self, company_id: int, video_post_id: int) -> dict | None:
        """Карточка одного ролика с проверкой владения. None — чужой или нет.

        Фильтр по паре `author_type` + `author_id`: id компаний и специалистов
        идут из разных последовательностей и совпадают сплошь и рядом, так что
        без типа компания открыла бы отчёт по ролику специалиста с тем же id.
        """
        row = await self.pool.fetchrow(
            """
            SELECT id, title, poster_url, duration_seconds,
                   (status = 'ready' AND is_verified AND is_active) AS is_published
            FROM mydb.video_posts
            WHERE id = $1
              AND author_type = 'company' AND author_id = $2
              AND deleted_at IS NULL
            """,
            video_post_id, company_id,
        )
        return dict(row) if row else None

    async def get_orders_summary(
        self, company_id: int, date_from: date, date_to: date
    ) -> dict:
        """Заказы компании за период: сколько и на какую сумму.

        Отменённые НЕ исключаются: это число про «сколько заказов создано», то
        есть про низ той же воронки, что показы и корзина. Выкинув отмены, мы
        получили бы конверсию, у которой числитель посчитан по одному правилу, а
        знаменатель по другому. Финансовый разрез — это отчёт по заказам, и он
        живёт в своём разделе.

        Сумма в копейках целым числом: в аналитике она едет так же, и два
        одинаковых числа на экране не должны отличаться округлением.
        """
        row = await self.pool.fetchrow(
            f"""
            SELECT count(*) AS count,
                   coalesce(sum(round(coalesce(total_amount, 0) * 100)), 0)::bigint
                       AS total_kopecks
            FROM orders.orders
            WHERE company_id = $1
              AND deleted_at IS NULL
              AND (created_at AT TIME ZONE '{_DAY_TZ}')::date BETWEEN $2 AND $3
            """,
            company_id, date_from, date_to,
        )
        return {"count": row["count"], "total_kopecks": row["total_kopecks"]}

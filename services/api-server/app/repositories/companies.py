
from datetime import time as dt_time

import asyncpg

from app.exceptions import (
    CompanyExists,
    CompanyForbidden,
    CompanyNotFound,
    CompanyPhoneConflict,
    DatabaseError,
)
from app.models import CompanyCreate, CompanyUpdate
from app.repositories.notification_settings import new_order_cell_sql
from app.utils.logging import get_logger

logger = get_logger("repositories.companies")

_ORDER_EMAIL_SQL = new_order_cell_sql("c.user_id", "email")

# Класс advisory-локов для сериализации мутаций филиалов/телефонов одной компании:
# инвариант «в городе с филиалами нет городских номеров» нельзя выразить констрейнтом,
# поэтому конкурентные create_branch / replace_phones берут xact-лок на company_id.
_BRANCH_PHONE_LOCK_CLASS = 119


class CompanyRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    # --- Create ---
    async def create(self, company: CompanyCreate, user_id: int) -> int:
        """Создает новую компанию"""
        query = """
            INSERT INTO mydb.companies (name, is_nationwide, user_id)
            VALUES ($1, $2, $3)
            RETURNING id
        """
        try:
            company_id = await self.pool.fetchval(query, company.name, company.is_nationwide, user_id)
            logger.info(f"Company created | id: {company_id}, name: {company.name}, user_id: {user_id}")
            return company_id
        except asyncpg.UniqueViolationError as e:
            if 'name' in str(e):
                raise CompanyExists(f"Название '{company.name}' уже занято")
            raise CompanyExists("Компания с такими параметрами уже существует")
        except Exception as e:
            logger.error(f"Database error in create_company: {e}")
            raise DatabaseError("Ошибка базы данных при создании компании")

    # Публичная видимость компании: опубликована, верифицирована и аккаунт
    # владельца жив. Последнее — не дубль Typesense, а вторая половина того же
    # правила: удаление аккаунта снимает компанию с выдачи, но карточка
    # остаётся доступной по прямой ссылке, пока is_published/is_verified не
    # тронуты (soft_delete_user их не трогает — иначе восстановление в грейсе
    # не вернуло бы прежнее состояние). Владелец и админ видят карточку и
    # после удаления: первому нужен экран восстановления, второму — модерация.
    _PUBLIC_SQL = """
        c.is_published = true AND c.is_verified = true
        AND NOT EXISTS (
            SELECT 1 FROM mydb.users u
            WHERE u.id = c.user_id AND u.deleted_at IS NOT NULL
        )
    """

    # --- Read ---
    async def get_all(
        self,
        user_id: int | None = None,
        is_admin: bool = False,
        limit: int = 30,
        offset: int = 0
    ) -> list[asyncpg.Record]:
        """Возвращает список всех компаний с пагинацией."""
        query = f"""
            SELECT c.id, c.name, c.description, c.about, c.logo, c.logo_thumbnail,
                   c.is_active, c.is_nationwide, c.is_published, c.is_verified, c.priority_rank,
                   {_ORDER_EMAIL_SQL} AS order_email_notifications,
                       c.user_id,
                   c.work_days, c.work_hours_from, c.work_hours_to
            FROM mydb.companies c
            WHERE ($2::boolean = true)
               OR ({self._PUBLIC_SQL})
               OR ($1::int IS NOT NULL AND c.user_id = $1)
            ORDER BY c.id DESC
            LIMIT $3 OFFSET $4
        """
        return await self.pool.fetch(query, user_id, is_admin, limit, offset)

    async def get_brief_by_ids(self, company_ids: list[int]) -> list[asyncpg.Record]:
        """Название и логотип пачкой id — подписи для отчётов.

        Без фильтра по публикации и владельцу, в отличие от get_all/get_by_id:
        вызывающий уже проверил права (сейчас это админский отчёт об установках),
        а компания, снятая с публикации, установки по своей ссылке не теряет —
        потерялась бы только её подпись, и строка отчёта осталась бы с голым id.

        Отсутствующие id молча не возвращаются: компанию могли удалить уже после
        установки, и это нормальное состояние отчёта, а не ошибка.
        """
        if not company_ids:
            return []
        query = """
            SELECT c.id, c.name, c.logo, c.logo_thumbnail
            FROM mydb.companies c
            WHERE c.id = ANY($1::int[])
        """
        try:
            return await self.pool.fetch(query, company_ids)
        except Exception as e:
            logger.error(f"Database error in get_brief_by_ids: {e}")
            raise DatabaseError("Ошибка базы данных при получении компаний")

    async def get_by_ref_token(self, ref_token: str) -> asyncpg.Record | None:
        """id и название компании по токену из партнёрской ссылки.

        Зовётся из двух мест партнёрского контура: обработчика постбэка
        AppMetrica (ему нужен только id) и редиректа `/r/{ref}` (ему нужно ещё
        и название — оно едет дальше в ссылку AppMetrica параметром
        `company_name`, чтобы партнёр узнавал свою ссылку в рекламном кабинете,
        а установка в отчёте получала подпись). Оба пути лежат на запросе
        внешнего пользователя, который ждёт ответа, — отсюда особенности ниже.

        Фильтров по публикации и активности нет по той же причине, что и у
        соседа: снятая с публикации компания свои переходы не теряет — ссылка
        на неё уже разошлась по чужим креативам.
        """
        query = """
            SELECT c.id, c.name
            FROM mydb.companies c
            WHERE c.ref_token = $1
        """
        try:
            return await self.pool.fetchrow(query, ref_token)
        except Exception as e:
            logger.error(f"Database error in get_by_ref_token: {e}")
            raise DatabaseError("Ошибка базы данных при разборе партнёрской ссылки")

    async def get_by_id(
        self, company_id: int, user_id: int | None = None, is_admin: bool = False
    ) -> asyncpg.Record | None:
        """Возвращает компанию по ID.

        Админу дополнительно возвращается login (username), email для входа
        связанного пользователя и ref_token — непрозрачный идентификатор
        компании в партнёрской ссылке AppMetrica.

        ref_token строго под is_admin, и это не косметика. Смысл токена ровно в
        том, что чужую ссылку нельзя угадать; отдай его публичная ручка
        компании — и весь набор токенов вычитывается обходом каталога, то есть
        миграция 156 не даёт ничего.
        """
        admin_columns = (
            "(SELECT u.username FROM mydb.users u WHERE u.id = c.user_id) AS login, "
            "(SELECT u.email FROM mydb.users u WHERE u.id = c.user_id) AS login_email, "
            "(SELECT u.deleted_at FROM mydb.users u WHERE u.id = c.user_id) AS account_deleted_at, "
            "(SELECT u.anonymized_at FROM mydb.users u WHERE u.id = c.user_id) AS account_anonymized_at, "
            "c.ref_token,"
            if is_admin
            else ""
        )
        query = f"""
            SELECT c.id, c.name, c.description, c.about, c.logo, c.logo_thumbnail,
                   c.is_active, c.is_nationwide, c.is_published, c.is_verified, c.priority_rank,
                   {_ORDER_EMAIL_SQL} AS order_email_notifications,
                       c.user_id,
                   {admin_columns}
                   c.work_days, c.work_hours_from, c.work_hours_to
            FROM mydb.companies c
            WHERE c.id = $1
              AND (
                  ($3::boolean = true)
                  OR ({self._PUBLIC_SQL})
                  OR ($2::int IS NOT NULL AND c.user_id = $2)
              )
        """
        return await self.pool.fetchrow(query, company_id, user_id, is_admin)

    async def get_by_user_id(self, user_id: int) -> asyncpg.Record:
        """Возвращает компанию по ID пользователя"""
        query = f"""
            SELECT id, name, description, about, logo, logo_thumbnail,
                   is_active, is_nationwide, is_published, is_verified, priority_rank,
                   {new_order_cell_sql("companies.user_id", "email")} AS order_email_notifications,
                       user_id,
                   work_days, work_hours_from, work_hours_to
            FROM mydb.companies
            WHERE user_id = $1
        """
        row = await self.pool.fetchrow(query, user_id)
        if not row:
            raise CompanyNotFound(f"Компания с user_id {user_id} не найдена")
        return row

    async def get_id_by_user_id(self, user_id: int) -> int:
        query = "SELECT id FROM mydb.companies WHERE user_id = $1"
        company_id = await self.pool.fetchval(query, user_id)
        if company_id is None:
            raise CompanyNotFound(f"Компания с user_id {user_id} не найдена")
        return company_id

    # --- Import drop-off token ---
    async def get_id_by_import_token(self, token: str) -> int | None:
        """Возвращает company_id по токену приёмника импорта или None."""
        query = "SELECT id FROM mydb.companies WHERE import_token = $1"
        return await self.pool.fetchval(query, token)

    async def get_import_token(self, company_id: int) -> str | None:
        """Текущий токен приёмника импорта компании (или None, если не выдан)."""
        query = "SELECT import_token FROM mydb.companies WHERE id = $1"
        return await self.pool.fetchval(query, company_id)

    async def set_import_token(self, company_id: int, token: str) -> None:
        """Записывает (или перевыпускает) токен приёмника импорта компании."""
        query = "UPDATE mydb.companies SET import_token = $2 WHERE id = $1"
        await self.pool.execute(query, company_id, token)

    # --- Update ---
    async def update(
        self,
        company: CompanyUpdate,
        company_id: int,
        user_id: int,
        is_admin: bool = False,
        exclude: set[str] | None = None,
    ) -> int:
        """Обновляет компанию (динамически). `exclude` — поля, которые живут не в companies."""
        company_data = company.model_dump(exclude_unset=True, exclude={"city_ids"} | (exclude or set()))

        # Разворачиваем work_hours в три отдельные колонки БД
        if "work_hours" in company_data:
            wh = company_data.pop("work_hours")
            if wh is not None:
                company_data["work_days"] = wh.get("days", [])
                company_data["work_hours_from"] = dt_time.fromisoformat(wh["from_"]) if wh.get("from_") else None
                company_data["work_hours_to"] = dt_time.fromisoformat(wh["to"]) if wh.get("to") else None
            else:
                company_data["work_days"] = None
                company_data["work_hours_from"] = None
                company_data["work_hours_to"] = None

        if not company_data:
            # Менять нечего, но право на запись всё равно проверяем: без этого
            # пустой PATCH возвращал карточку чужой компании в обход WHERE
            # user_id ниже.
            if not is_admin:
                owns = await self.pool.fetchval(
                    "SELECT 1 FROM mydb.companies WHERE id = $1 AND user_id = $2",
                    company_id,
                    user_id,
                )
                if not owns:
                    raise CompanyForbidden("Компания не найдена или нет прав для редактирования")
            return company_id

        update_clauses = []
        values = []

        for field, value in company_data.items():
            update_clauses.append(f"{field} = ${len(values) + 1}")
            values.append(value)

        id_param_idx = len(values) + 1
        values.append(company_id)

        where_sql = f"WHERE id = ${id_param_idx}"

        if not is_admin:
            user_param_idx = len(values) + 1
            where_sql += f" AND user_id = ${user_param_idx}"
            values.append(user_id)

        query = f"""
            UPDATE mydb.companies
            SET {", ".join(update_clauses)}
            {where_sql}
            RETURNING id
        """

        try:
            updated_id = await self.pool.fetchval(query, *values)
            if not updated_id:
                logger.warning(f"Update failed (not found or forbidden) | id: {company_id}, user: {user_id}")
                raise CompanyForbidden("Компания не найдена или нет прав для редактирования")

            logger.info(f"Company updated | id: {updated_id}, fields: {list(company_data.keys())}")
            return updated_id
        except asyncpg.UniqueViolationError as e:
            if 'name' in str(e):
                raise CompanyExists("Название компании уже занято")
            raise CompanyExists("Компания с такими параметрами уже существует")
        except (CompanyForbidden, CompanyExists):
            raise
        except Exception as e:
            logger.error(f"Database error in update_company: {e}")
            raise DatabaseError("Ошибка базы данных при обновлении компании")

    # --- Delete ---
    async def import_state(self, company_id: int) -> str:
        """Можно ли компании импортировать: `live`, `deleted` или `missing`.

        `deleted` — аккаунт владельца удалён, и это состояние не кончается с
        месяцем на восстановление: строка компании остаётся (её держат заказы),
        а пользователь обезличивается, но `deleted_at` у него стоит по-прежнему.
        """
        row = await self.pool.fetchrow(
            """
            SELECT u.deleted_at
              FROM mydb.companies c
              LEFT JOIN mydb.users u ON u.id = c.user_id
             WHERE c.id = $1
            """,
            company_id,
        )
        if row is None:
            return "missing"
        return "deleted" if row["deleted_at"] is not None else "live"

    async def logo_in_use(self, url: str) -> bool:
        """Стоит ли этот файл логотипом хоть у одной компании.

        Удалённые компании считаются: аккаунт можно восстановить, и логотип ему
        понадобится. Зовётся после смены ссылки, поэтому «у себя» отдельно не
        исключается — если компания загрузила тот же файл заново, ключ совпал,
        и ответ «да» как раз и не даёт стереть только что привязанное.
        """
        return await self.pool.fetchval(
            "SELECT EXISTS (SELECT 1 FROM mydb.companies WHERE logo = $1 OR logo_thumbnail = $1)",
            url,
        )

    async def delete(self, company_id: int, user_id: int | None = None):
        """Soft delete компании. user_id=None -> админ."""
        query = "SELECT mydb.soft_delete_company($1)"
        if user_id is not None:
            check_query = "SELECT 1 FROM mydb.companies WHERE id = $1 AND user_id = $2"
            exists = await self.pool.fetchval(check_query, company_id, user_id)
            if not exists:
                raise CompanyForbidden("Компания не найдена или нет прав для удаления")

        res = await self.pool.fetchval(query, company_id)
        if not res:
            if user_id is None:
                raise CompanyForbidden("Компания не найдена или уже удалена")

        logger.info(f"Company deleted (soft) | id: {company_id}, user: {user_id}")
        return company_id

    async def restore(self, company_id: int, user_id: int | None = None):
        """Restore компании. user_id=None -> админ."""
        query = "SELECT mydb.restore_company($1)"
        if user_id is not None:
            check_query = "SELECT 1 FROM mydb.companies WHERE id = $1 AND user_id = $2"
            exists = await self.pool.fetchval(check_query, company_id, user_id)
            if not exists:
                raise CompanyForbidden("Компания не найдена или нет прав")

        res = await self.pool.fetchval(query, company_id)
        if not res:
            if user_id is None:
                raise CompanyForbidden("Компания не найдена")

        logger.info(f"Company restored | id: {company_id}, user: {user_id}")
        return company_id
    async def set_cities(self, company_id: int, city_ids: list[int]):
        """Синхронизирует города для компании (атомарно: добавляет новые, удаляет лишние).

        Города компании — это рынки, на которых она продаёт (фильтр в Typesense),
        и они не связаны с физическим расположением филиалов: город филиала
        вычисляется из его координат. Городские телефоны убираемых городов
        становятся телефонами уровня компании.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT pg_advisory_xact_lock($1, $2)", _BRANCH_PHONE_LOCK_CLASS, company_id
                )
                # Получаем текущие города в бд
                current_cities_query = "SELECT city_id FROM mydb.city_company WHERE company_id = $1"
                rows = await conn.fetch(current_cities_query, company_id)
                current_city_ids = {row['city_id'] for row in rows}

                new_city_ids = set(city_ids)

                to_add = new_city_ids - current_city_ids
                to_remove = current_city_ids - new_city_ids

                if to_remove:
                    # Городские номера убираемых городов -> уровень компании
                    await conn.execute(
                        """
                        UPDATE mydb.company_phones SET city_id = NULL
                        WHERE company_id = $1 AND city_id = ANY($2::int[])
                        """,
                        company_id,
                        list(to_remove),
                    )
                    delete_query = "DELETE FROM mydb.city_company WHERE company_id = $1 AND city_id = ANY($2::int[])"
                    await conn.execute(delete_query, company_id, list(to_remove))

                if to_add:
                    # Используем UNNEST для вставки нескольких строк одним запросом
                    insert_query = """
                        INSERT INTO mydb.city_company (company_id, city_id)
                        SELECT $1, unnest($2::int[])
                    """
                    await conn.execute(insert_query, company_id, list(to_add))
        return True

    async def get_cities(self, company_id: int) -> list[dict]:
        """Получить список городов (id, name), в которых работает компания"""
        query = """
            SELECT c.id, c.name
            FROM mydb.cities c
            JOIN mydb.city_company cc ON c.id = cc.city_id
            WHERE cc.company_id = $1
        """
        rows = await self.pool.fetch(query, company_id)
        return [dict(row) for row in rows]

    # --- Priority rank ---

    async def set_priority_ranks(self, ids: list[int]) -> list[tuple[int, int | None]]:
        """
        Задаёт кураторский порядок выдачи: компании из ids получают priority_rank
        по порядку массива (1 = первый), остальные ранее ранжированные — сбрасываются в NULL.

        Возвращает (id, priority_rank) всех затронутых компаний — новый ранг нужен
        для точечного обновления company_priority_rank в документах их товаров
        в Typesense (без него пришлось бы гонять company_id обратно в БД).
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                cleared_rows = await conn.fetch(
                    """
                    UPDATE mydb.companies SET priority_rank = NULL
                    WHERE priority_rank IS NOT NULL AND NOT (id = ANY($1::int[]))
                    RETURNING id, priority_rank
                    """,
                    ids,
                )
                ranked_rows = await conn.fetch(
                    """
                    UPDATE mydb.companies AS c SET priority_rank = data.rank
                    FROM unnest($1::int[]) WITH ORDINALITY AS data(id, rank)
                    WHERE c.id = data.id
                    RETURNING c.id, c.priority_rank
                    """,
                    ids,
                )
        return [(r["id"], r["priority_rank"]) for r in cleared_rows] + [
            (r["id"], r["priority_rank"]) for r in ranked_rows
        ]

    # --- Contacts ---

    async def get_contacts(self, company_id: int) -> list[dict]:
        """Получить все контакты компании."""
        query = """
            SELECT id, company_id, name, value, created_at
            FROM mydb.company_contacts
            WHERE company_id = $1
            ORDER BY id
        """
        rows = await self.pool.fetch(query, company_id)
        return [dict(r) for r in rows]

    async def count_contacts(self, company_id: int) -> int:
        return await self.pool.fetchval(
            "SELECT COUNT(*) FROM mydb.company_contacts WHERE company_id = $1",
            company_id,
        )

    async def add_contacts(self, company_id: int, contacts: list[dict]) -> list[dict]:
        """Пакетно вставить контакты компании."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                rows = await conn.fetch(
                    """
                    INSERT INTO mydb.company_contacts (company_id, name, value)
                    SELECT $1, c.name, c.value
                    FROM unnest($2::text[], $3::text[]) AS c(name, value)
                    RETURNING id, company_id, name, value, created_at
                    """,
                    company_id,
                    [c["name"] for c in contacts],
                    [c["value"] for c in contacts],
                )
        return [dict(r) for r in rows]

    async def replace_contacts(self, company_id: int, contacts: list[dict]) -> list[dict]:
        """Полностью заменить контакты компании."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "DELETE FROM mydb.company_contacts WHERE company_id = $1",
                    company_id,
                )
                if not contacts:
                    return []
                rows = await conn.fetch(
                    """
                    INSERT INTO mydb.company_contacts (company_id, name, value)
                    SELECT $1, c.name, c.value
                    FROM unnest($2::text[], $3::text[]) AS c(name, value)
                    RETURNING id, company_id, name, value, created_at
                    """,
                    company_id,
                    [c["name"] for c in contacts],
                    [c["value"] for c in contacts],
                )
        return [dict(r) for r in rows]

    async def delete_contact(self, contact_id: int, company_id: int) -> bool:
        """Удалить контакт. Возвращает True если удалён."""
        result = await self.pool.execute(
            "DELETE FROM mydb.company_contacts WHERE id = $1 AND company_id = $2",
            contact_id,
            company_id,
        )
        return int(result.split()[-1]) > 0

    # --- Branches (точки/филиалы) ---

    _BRANCH_COLUMNS = """
        b.id, b.company_id, b.city_id, ci.name AS city_name, b.name, b.address,
        ST_Y(b.address_geo::geometry)::float8 AS address_lat,
        ST_X(b.address_geo::geometry)::float8 AS address_lon,
        b.created_at
    """

    async def get_branches(self, company_id: int) -> list[dict]:
        """Список филиалов компании (в порядке добавления)."""
        query = f"""
            SELECT {self._BRANCH_COLUMNS}
            FROM mydb.company_branches b
            LEFT JOIN mydb.cities ci ON ci.id = b.city_id
            WHERE b.company_id = $1
            ORDER BY b.id
        """
        rows = await self.pool.fetch(query, company_id)
        return [dict(r) for r in rows]

    async def get_branches_nearby(
        self,
        company_id: int,
        lat: float,
        lon: float,
        radius_m: float,
        limit: int,
    ) -> list[dict]:
        """Ближайшие филиалы компании в радиусе radius_m метров от точки (lat, lon).

        Отсортированы по возрастанию расстояния; филиалы без координат исключены.
        Фильтр (ST_DWithin) и сортировка (KNN `<->`) идут по GIST-индексу address_geo.
        """
        query = f"""
            WITH origin AS (
                SELECT ST_SetSRID(ST_MakePoint($2::float8, $3::float8), 4326)::geography AS g
            )
            SELECT {self._BRANCH_COLUMNS},
                ROUND((ST_Distance(b.address_geo, o.g) / 1000.0)::numeric, 2)::float8 AS distance_km
            FROM mydb.company_branches b
            CROSS JOIN origin o
            LEFT JOIN mydb.cities ci ON ci.id = b.city_id
            WHERE b.company_id = $1
              AND b.address_geo IS NOT NULL
              AND ST_DWithin(b.address_geo, o.g, $4::float8)
            ORDER BY b.address_geo <-> o.g
            LIMIT $5
        """
        rows = await self.pool.fetch(query, company_id, lon, lat, radius_m, limit)
        return [dict(r) for r in rows]

    async def get_company_city_ids(self, company_id: int) -> set[int]:
        """Множество id городов, в которых работает компания."""
        rows = await self.pool.fetch(
            "SELECT city_id FROM mydb.city_company WHERE company_id = $1", company_id
        )
        return {r["city_id"] for r in rows}

    async def get_city_origin(self, city_id: int) -> dict | None:
        """Центр города как точка отсчёта. None, если города нет в справочнике.

        `lat`/`lon` = NULL, если координаты города ещё не заполнены.
        """
        row = await self.pool.fetchrow(
            """
            SELECT ST_Y(center::geometry)::float8 AS lat,
                   ST_X(center::geometry)::float8 AS lon
            FROM mydb.cities
            WHERE id = $1
            """,
            city_id,
        )
        return dict(row) if row else None

    async def count_branches(self, company_id: int) -> int:
        """Количество филиалов компании."""
        return await self.pool.fetchval(
            "SELECT COUNT(*) FROM mydb.company_branches WHERE company_id = $1", company_id
        )

    async def get_company_branch_ids(self, company_id: int) -> set[int]:
        """Множество id филиалов компании."""
        rows = await self.pool.fetch(
            "SELECT id FROM mydb.company_branches WHERE company_id = $1", company_id
        )
        return {r["id"] for r in rows}

    async def get_cities_with_branches(self, company_id: int) -> set[int]:
        """Множество city_id, в которых у компании есть хотя бы один филиал."""
        rows = await self.pool.fetch(
            "SELECT DISTINCT city_id FROM mydb.company_branches "
            "WHERE company_id = $1 AND city_id IS NOT NULL",
            company_id,
        )
        return {r["city_id"] for r in rows}

    async def create_branch(self, company_id: int, branch: dict) -> dict:
        """Создать филиал. branch: {name, address:{value,lat,lon}}.

        Город филиала не приходит от клиента — его выводит city_id_for_point()
        из координат. Городские телефоны получившегося города перевешиваются
        на филиал (в городе с филиалами городских номеров не бывает).
        """
        addr = branch["address"]
        try:
            async with self.pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute(
                        "SELECT pg_advisory_xact_lock($1, $2)",
                        _BRANCH_PHONE_LOCK_CLASS,
                        company_id,
                    )
                    row = await conn.fetchrow(
                        f"""
                        WITH pt AS (
                            SELECT ST_SetSRID(
                                ST_MakePoint($4::float8, $5::float8), 4326
                            )::geography AS g
                        ),
                        ins AS (
                            INSERT INTO mydb.company_branches
                                (company_id, city_id, name, address, address_geo)
                            SELECT $1, mydb.city_id_for_point(pt.g), $2, $3, pt.g
                            FROM pt
                            RETURNING *
                        )
                        SELECT {self._BRANCH_COLUMNS}
                        FROM ins b
                        LEFT JOIN mydb.cities ci ON ci.id = b.city_id
                        """,
                        company_id,
                        branch.get("name"),
                        addr["value"],
                        addr["lon"],
                        addr["lat"],
                    )
                    if row["city_id"] is not None:
                        await self._reattach_city_phones(
                            conn, company_id, row["city_id"], row["id"]
                        )
        except asyncpg.ForeignKeyViolationError as e:
            if "company_id" in str(e):
                raise CompanyNotFound("Компания не найдена")
            raise
        return dict(row)

    @staticmethod
    async def _reattach_city_phones(conn, company_id: int, city_id: int, branch_id: int):
        """Перевесить городские номера города на филиал (город получил филиал)."""
        await conn.execute(
            """
            UPDATE mydb.company_phones SET branch_id = $3, city_id = NULL
            WHERE company_id = $1 AND city_id = $2
            """,
            company_id,
            city_id,
            branch_id,
        )

    async def update_branch(self, company_id: int, branch_id: int, branch: dict) -> dict | None:
        """Обновить филиал (частично). Возвращает обновлённый филиал или None, если не найден."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT pg_advisory_xact_lock($1, $2)",
                    _BRANCH_PHONE_LOCK_CLASS,
                    company_id,
                )
                exists = await conn.fetchval(
                    "SELECT 1 FROM mydb.company_branches WHERE id = $1 AND company_id = $2",
                    branch_id,
                    company_id,
                )
                if not exists:
                    return None

                clauses = []
                values = []
                if "name" in branch:
                    clauses.append(f"name = ${len(values) + 1}")
                    values.append(branch["name"])
                address_changed = branch.get("address") is not None
                if address_changed:
                    addr = branch["address"]
                    clauses.append(f"address = ${len(values) + 1}")
                    values.append(addr["value"])
                    clauses.append(
                        f"address_geo = ST_SetSRID(ST_MakePoint(${len(values) + 1}::float8, "
                        f"${len(values) + 2}::float8), 4326)::geography"
                    )
                    values.append(addr["lon"])
                    values.append(addr["lat"])
                    # Город — производная от новой точки
                    clauses.append("city_id = mydb.city_id_for_point(ST_SetSRID("
                                   f"ST_MakePoint(${len(values) - 1}::float8, "
                                   f"${len(values)}::float8), 4326)::geography)")

                if clauses:
                    values.append(branch_id)
                    await conn.execute(
                        f"UPDATE mydb.company_branches SET {', '.join(clauses)} "
                        f"WHERE id = ${len(values)}",
                        *values,
                    )

                # Филиал переехал в город -> городские номера этого города к нему
                if address_changed:
                    new_city_id = await conn.fetchval(
                        "SELECT city_id FROM mydb.company_branches WHERE id = $1", branch_id
                    )
                    if new_city_id is not None:
                        await self._reattach_city_phones(
                            conn, company_id, new_city_id, branch_id
                        )

                row = await conn.fetchrow(
                    f"""
                    SELECT {self._BRANCH_COLUMNS}
                    FROM mydb.company_branches b
                    LEFT JOIN mydb.cities ci ON ci.id = b.city_id
                    WHERE b.id = $1
                    """,
                    branch_id,
                )
        return dict(row)

    async def delete_branch(self, company_id: int, branch_id: int) -> bool:
        """Удалить филиал (телефоны уходят каскадом). True если удалён."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT pg_advisory_xact_lock($1, $2)",
                    _BRANCH_PHONE_LOCK_CLASS,
                    company_id,
                )
                result = await conn.execute(
                    "DELETE FROM mydb.company_branches WHERE id = $1 AND company_id = $2",
                    branch_id,
                    company_id,
                )
        return int(result.split()[-1]) > 0

    # --- Phones ---

    _PHONE_SELECT = """
        SELECT p.id, p.company_id, p.value, p.name, p.branch_id, p.city_id,
               ci.name AS city_name, p.created_at
        FROM mydb.company_phones p
        LEFT JOIN mydb.cities ci ON ci.id = p.city_id
        WHERE p.company_id = $1
        ORDER BY p.id
    """

    async def get_services(self, company_id: int) -> list[dict]:
        """Опубликованные услуги компании в порядке показа — для карточки.
        Черновики видны только в кабинете (`/companies/me/services`). Запрос
        живёт в repositories/company_services.py — здесь только вход."""
        from app.repositories.company_services import CompanyServicesRepository

        return await CompanyServicesRepository(self.pool).get_for_company(
            company_id, include_drafts=False
        )

    async def get_phones(self, company_id: int) -> list[dict]:
        """Список телефонов компании с именем города (если привязан)."""
        rows = await self.pool.fetch(self._PHONE_SELECT, company_id)
        return [dict(r) for r in rows]

    async def replace_phones(self, company_id: int, phones: list[dict]) -> list[dict]:
        """Полностью заменить телефоны компании. phones: [{value, name, branch_id, city_id}].

        Инварианты уровней перепроверяются внутри транзакции под advisory-локом —
        сервисная валидация вне транзакции может проиграть гонку с create_branch.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "SELECT pg_advisory_xact_lock($1, $2)",
                    _BRANCH_PHONE_LOCK_CLASS,
                    company_id,
                )
                await conn.execute(
                    "DELETE FROM mydb.company_phones WHERE company_id = $1", company_id
                )
                if phones:
                    await conn.execute(
                        """
                        INSERT INTO mydb.company_phones (company_id, value, name, branch_id, city_id)
                        SELECT $1, x.value, x.name, x.branch_id, x.city_id
                        FROM unnest($2::text[], $3::text[], $4::int[], $5::int[])
                             AS x(value, name, branch_id, city_id)
                        """,
                        company_id,
                        [p["value"] for p in phones],
                        [p.get("name") for p in phones],
                        [p.get("branch_id") for p in phones],
                        [p.get("city_id") for p in phones],
                    )
                    await self._check_phone_invariants(conn, company_id)
                rows = await conn.fetch(self._PHONE_SELECT, company_id)
        return [dict(r) for r in rows]

    @staticmethod
    async def _check_phone_invariants(conn, company_id: int):
        """Проверка привязок телефонов внутри транзакции replace_phones."""
        foreign_branch = await conn.fetchval(
            """
            SELECT EXISTS(
                SELECT 1 FROM mydb.company_phones p
                JOIN mydb.company_branches b ON b.id = p.branch_id
                WHERE p.company_id = $1 AND b.company_id <> $1
            )
            """,
            company_id,
        )
        if foreign_branch:
            raise CompanyPhoneConflict("Филиал не принадлежит компании")
        bad_city = await conn.fetchval(
            """
            SELECT EXISTS(
                SELECT 1 FROM mydb.company_phones p
                WHERE p.company_id = $1 AND p.city_id IS NOT NULL
                  AND NOT EXISTS(
                      SELECT 1 FROM mydb.city_company cc
                      WHERE cc.company_id = $1 AND cc.city_id = p.city_id
                  )
            )
            """,
            company_id,
        )
        if bad_city:
            raise CompanyPhoneConflict("Город не входит в города компании")
        city_with_branch = await conn.fetchval(
            """
            SELECT EXISTS(
                SELECT 1 FROM mydb.company_phones p
                JOIN mydb.company_branches b
                  ON b.company_id = p.company_id AND b.city_id = p.city_id
                WHERE p.company_id = $1 AND p.city_id IS NOT NULL
            )
            """,
            company_id,
        )
        if city_with_branch:
            raise CompanyPhoneConflict("В городе есть филиалы — привяжите номер к филиалу")

    # --- Лента каталога: выбранные товары ---

    async def get_feed_featured(self, company_id: int) -> list[int]:
        rows = await self.pool.fetch(
            """
            SELECT p.id
            FROM mydb.products p
            JOIN mydb.productgroup pg ON pg.id = p.group_id
            WHERE pg.company_id = $1
              AND p.feed_featured_at IS NOT NULL
              AND p.deleted_at IS NULL
              AND pg.deleted_at IS NULL
            ORDER BY p.feed_featured_at, p.id
            """,
            company_id,
        )
        return [int(r["id"]) for r in rows]

    async def foreign_product_ids(self, company_id: int, product_ids: list[int]) -> list[int]:
        """Те из product_ids, что не являются живыми товарами компании."""
        rows = await self.pool.fetch(
            """
            SELECT x.id
            FROM unnest($2::int[]) AS x(id)
            WHERE NOT EXISTS (
                SELECT 1
                FROM mydb.products p
                JOIN mydb.productgroup pg ON pg.id = p.group_id
                WHERE p.id = x.id
                  AND pg.company_id = $1
                  AND p.deleted_at IS NULL
                  AND pg.deleted_at IS NULL
            )
            ORDER BY x.id
            """,
            company_id,
            product_ids,
        )
        return [int(r["id"]) for r in rows]

    async def set_feed_featured(self, company_id: int, product_ids: list[int]) -> list[int]:
        """Заменить выбор компании. Уже выбранные сохраняют время выбора."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    """
                    UPDATE mydb.products p SET feed_featured_at = NULL
                    FROM mydb.productgroup pg
                    WHERE pg.id = p.group_id
                      AND pg.company_id = $1
                      AND p.feed_featured_at IS NOT NULL
                      AND NOT (p.id = ANY($2::int[]))
                    """,
                    company_id,
                    product_ids,
                )
                await conn.execute(
                    """
                    UPDATE mydb.products p SET feed_featured_at = now()
                    FROM mydb.productgroup pg
                    WHERE pg.id = p.group_id
                      AND pg.company_id = $1
                      AND p.id = ANY($2::int[])
                      AND p.feed_featured_at IS NULL
                    """,
                    company_id,
                    product_ids,
                )
        return await self.get_feed_featured(company_id)

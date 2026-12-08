from collections import defaultdict

import asyncpg

# SQL-фрагменты для подсчёта непрочитанных сообщений в тикете `t`.
# Роли и имена колонок здесь статические, а id читателя приходит плейсхолдером
# ($1, $2) — интерполируется номер параметра, не значение, так что инъекции нет.
#
# Позиция прочтения лежит в support.ticket_reads: одна строка на
# (тикет, читатель, роль). До миграции 160 админская позиция была ОДНА на
# тикет (tickets.assignee_last_read_id), поэтому счётчик в очереди считался по
# позиции исполнителя, а не того, кто смотрит: в неназначенном тикете он не
# обнулялся никогда, а после передачи новый исполнитель наследовал чужую.


def _unread_expr(*, reader: str, reader_role: str, author_role: str) -> str:
    """Сколько сообщений в тикете `t` читатель `reader` ещё не видел.

    Считаются сообщения противоположной стороны: служебные ('system' —
    например «тикет передан другому админу») носят информационный характер и
    не попадают в счётчик ни у кого.
    """
    return f"""
    (
        SELECT COUNT(*)
        FROM support.messages m
        WHERE m.ticket_id = t.id
          AND m.deleted_at IS NULL
          AND m.author_role = '{author_role}'
          AND m.id > COALESCE((
                SELECT r.last_read_id
                FROM support.ticket_reads r
                WHERE r.ticket_id = t.id
                  AND r.reader_id = {reader}
                  AND r.reader_role = '{reader_role}'
          ), 0)
    )
    """


def _user_unread_expr(reader: str) -> str:
    """Непрочитанные ответы поддержки для автора тикета."""
    return _unread_expr(reader=reader, reader_role="user", author_role="admin")


def _admin_unread_expr(reader: str) -> str:
    """Непрочитанные сообщения пользователя для конкретного администратора."""
    return _unread_expr(reader=reader, reader_role="admin", author_role="user")


def _peer_read_expr(*, peer_id_column: str, peer_role: str) -> str:
    """Докуда дочитал собеседник — для галочек «прочитано» у отправителя.

    Если собеседника ещё нет (тикет не назначен, `t.assigned_to IS NULL`),
    подзапрос не находит строк и отдаёт NULL — галочки не рисуются.
    """
    return f"""
    (
        SELECT r.last_read_id
        FROM support.ticket_reads r
        WHERE r.ticket_id = t.id
          AND r.reader_id = {peer_id_column}
          AND r.reader_role = '{peer_role}'
    )
    """


# Последнее не удалённое сообщение тикета — вторая строка в списке обращений,
# как в мессенджере. Отдельным LATERAL, а не подзапросом на каждое поле: их два
# (текст и чья реплика), и два коррелированных подзапроса читали бы одну и ту же
# строку дважды.
#
# Удалённые пропускаются намеренно: «Сообщение удалено» в превью — это
# напоминание о том, чего человек как раз не должен видеть в списке. Тогда
# превью показывает предыдущее сообщение, а время строки остаётся своим
# (`last_message_at` удаление не двигает) — расхождение осознанное и меньшее из
# зол.
#
# Пустой текст при заполненной роли значит «сообщение было только из фотографий»:
# отдельного флага для этого нет, и он не нужен — клиенту достаточно этой пары,
# чтобы подписать строку «Фотография».
_LAST_MESSAGE_JOIN = """
LEFT JOIN LATERAL (
    SELECT m.body, m.author_role
    FROM support.messages m
    WHERE m.ticket_id = t.id AND m.deleted_at IS NULL
    ORDER BY m.id DESC
    LIMIT 1
) lastmsg ON TRUE
"""

# Перевод строки в превью съел бы всю высоту строки списка, поэтому пробельные
# последовательности схлопываются здесь же, до обрезки: обрезав сначала, мы
# отмеряли бы 120 символов вместе с ними.
_LAST_MESSAGE_COLUMNS = r"""
    left(btrim(regexp_replace(COALESCE(lastmsg.body, ''), '\s+', ' ', 'g')), 120)
        AS last_message_preview,
    lastmsg.author_role AS last_message_author_role
"""


def _author_name_expr(uid: str) -> str:
    """SQL-выражение отображаемого имени автора по его user-id (компания/специалист/логин).

    `uid` — это колонка-источник (например, t.user_id), не пользовательский ввод.
    """
    return f"""
    COALESCE(
        (SELECT c.name FROM mydb.companies c WHERE c.user_id = {uid}),
        (SELECT s.full_name FROM mydb.specialists s WHERE s.user_id = {uid}),
        (SELECT NULLIF(u.username, '') FROM mydb.users u WHERE u.id = {uid}),
        (SELECT u.email FROM mydb.users u WHERE u.id = {uid}),
        'Пользователь'
    )
    """


def _author_kind_expr(uid: str) -> str:
    """SQL-выражение роли автора: company | expert | master | admin | user."""
    return f"""
    COALESCE(
        (SELECT CASE u.user_type
            WHEN 'company' THEN 'company'
            WHEN 'admin' THEN 'admin'
            WHEN 'specialist' THEN COALESCE(
                (SELECT s.role FROM mydb.specialists s WHERE s.user_id = {uid}), 'expert')
            ELSE 'user'
         END
         FROM mydb.users u WHERE u.id = {uid}),
        'user'
    )
    """


class SupportRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    @staticmethod
    async def _insert_media(conn, message_id: int, image_urls: list[str]) -> None:
        """Вставляет строки медиа для сообщения, sort_order = индекс."""
        for index, url in enumerate(image_urls):
            await conn.execute(
                """
                INSERT INTO support.media (message_id, url, sort_order)
                VALUES ($1, $2, $3)
                """,
                message_id,
                url,
                index,
            )

    @staticmethod
    async def _load_media(conn, message_ids: list[int]) -> dict[int, list[dict]]:
        """Загружает медиа для всех сообщений ОДНИМ запросом и группирует по message_id."""
        if not message_ids:
            return {}
        rows = await conn.fetch(
            """
            SELECT message_id, url, thumbnail_url, sort_order
            FROM support.media
            WHERE message_id = ANY($1::bigint[])
            ORDER BY message_id, sort_order
            """,
            message_ids,
        )
        grouped: dict[int, list[dict]] = defaultdict(list)
        for row in rows:
            grouped[row["message_id"]].append(dict(row))
        return grouped

    async def create_ticket(
        self,
        *,
        user_id: int,
        title: str,
        body: str,
        image_urls: list[str],
    ) -> dict:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                ticket = await conn.fetchrow(
                    """
                    INSERT INTO support.tickets (user_id, title, status, last_message_at)
                    VALUES ($1, $2, 'new', NOW())
                    RETURNING *
                    """,
                    user_id,
                    title,
                )
                message = await conn.fetchrow(
                    """
                    INSERT INTO support.messages (ticket_id, author_id, author_role, body)
                    VALUES ($1, $2, 'user', $3)
                    RETURNING id
                    """,
                    ticket["id"],
                    user_id,
                    body,
                )
                await self._insert_media(conn, message["id"], image_urls)
                return dict(ticket)

    async def get_ticket(self, ticket_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            "SELECT * FROM support.tickets WHERE id = $1",
            ticket_id,
        )
        return dict(row) if row else None

    async def get_message(self, message_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            "SELECT * FROM support.messages WHERE id = $1",
            message_id,
        )
        return dict(row) if row else None

    async def list_user_tickets(self, *, user_id: int, status_filter: str) -> list[dict]:
        if status_filter == "active":
            status_clause = "AND t.status <> 'closed'"
        elif status_filter == "closed":
            status_clause = "AND t.status = 'closed'"
        else:
            raise ValueError("Недопустимый фильтр статуса")

        rows = await self.pool.fetch(
            f"""
            SELECT
                t.*,
                {_user_unread_expr('$1')}::int AS unread_count,
                {_LAST_MESSAGE_COLUMNS}
            FROM support.tickets t
            {_LAST_MESSAGE_JOIN}
            WHERE t.user_id = $1
            {status_clause}
            ORDER BY t.last_message_at DESC
            """,
            user_id,
        )
        return [dict(row) for row in rows]

    async def list_admin_tickets(self, *, admin_id: int, ticket_filter: str) -> list[dict]:
        # $1 — всегда id смотрящего администратора: подсчёту непрочитанного он
        # нужен в любом фильтре, а не только в «моих». Раньше в 'new' и 'all'
        # параметров не было вовсе, и счётчик считался по позиции исполнителя.
        if ticket_filter == "new":
            where_clause = "WHERE t.status = 'new'"
        elif ticket_filter == "mine":
            where_clause = "WHERE t.assigned_to = $1 AND t.status <> 'closed'"
        elif ticket_filter == "all":
            where_clause = "WHERE TRUE"
        else:
            raise ValueError("Недопустимый фильтр")

        rows = await self.pool.fetch(
            f"""
            SELECT
                t.*,
                {_admin_unread_expr('$1')}::int AS unread_count,
                {_LAST_MESSAGE_COLUMNS},
                t.user_id AS author_id,
                {_author_name_expr('t.user_id')} AS author_name,
                {_author_kind_expr('t.user_id')} AS author_kind
            FROM support.tickets t
            {_LAST_MESSAGE_JOIN}
            {where_clause}
            ORDER BY t.last_message_at DESC
            """,
            admin_id,
        )
        return [dict(row) for row in rows]

    async def get_ticket_with_meta(self, ticket_id: int) -> dict | None:
        """Тикет с разрешёнными именем/ролью автора, именем исполнителя и заметкой.

        Используется в админ-карточке. assignee_name резолвится тем же
        выражением имени, что и автор (компания/специалист/логин/email).
        """
        row = await self.pool.fetchrow(
            f"""
            SELECT
                t.*,
                t.user_id AS author_id,
                {_author_name_expr('t.user_id')} AS author_name,
                {_author_kind_expr('t.user_id')} AS author_kind,
                CASE WHEN t.assigned_to IS NULL THEN NULL
                     ELSE {_author_name_expr('t.assigned_to')} END AS assignee_name
            FROM support.tickets t
            WHERE t.id = $1
            """,
            ticket_id,
        )
        return dict(row) if row else None

    async def list_admins(self) -> list[dict]:
        """Список администраторов для меню передачи тикета."""
        rows = await self.pool.fetch(
            f"""
            SELECT usr.id, {_author_name_expr('usr.id')} AS name
            FROM mydb.users usr
            WHERE usr.user_type = 'admin'
            ORDER BY name
            """,
        )
        return [dict(row) for row in rows]

    async def list_messages(self, *, ticket_id: int, since_id: int = 0) -> list[dict]:
        async with self.pool.acquire() as conn:
            message_rows = await conn.fetch(
                """
                SELECT id, ticket_id, author_id, author_role, body,
                       created_at, edited_at, deleted_at
                FROM support.messages
                WHERE ticket_id = $1 AND id > $2
                ORDER BY id
                """,
                ticket_id,
                since_id,
            )
            messages = [dict(row) for row in message_rows]
            if not messages:
                return messages

            media_by_message = await self._load_media(
                conn, [m["id"] for m in messages]
            )
            for message in messages:
                message["media"] = media_by_message.get(message["id"], [])
            return messages

    async def add_message(
        self,
        *,
        ticket_id: int,
        author_id: int,
        author_role: str,
        body: str,
        image_urls: list[str],
    ) -> dict:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                message = await conn.fetchrow(
                    """
                    INSERT INTO support.messages (ticket_id, author_id, author_role, body)
                    VALUES ($1, $2, $3, $4)
                    RETURNING id, ticket_id, author_id, author_role, body,
                              created_at, edited_at, deleted_at
                    """,
                    ticket_id,
                    author_id,
                    author_role,
                    body,
                )
                await self._insert_media(conn, message["id"], image_urls)

                # Обновляем активность тикета, при необходимости переоткрываем закрытый.
                await conn.execute(
                    """
                    UPDATE support.tickets
                       SET last_message_at = NOW(),
                           updated_at = NOW(),
                           status = CASE
                               WHEN status = 'closed'
                                   THEN CASE WHEN assigned_to IS NULL THEN 'new' ELSE 'in_progress' END
                               ELSE status
                           END,
                           closed_at = CASE WHEN status = 'closed' THEN NULL ELSE closed_at END,
                           closed_by = CASE WHEN status = 'closed' THEN NULL ELSE closed_by END
                     WHERE id = $1
                    """,
                    ticket_id,
                )

                media_by_message = await self._load_media(conn, [message["id"]])
                result = dict(message)
                result["media"] = media_by_message.get(message["id"], [])
                return result

    async def claim_ticket(self, *, ticket_id: int, admin_id: int) -> dict | None:
        """Атомарный захват тикета. Возвращает None, если он уже назначен."""
        row = await self.pool.fetchrow(
            """
            UPDATE support.tickets
               SET assigned_to = $2,
                   status = 'in_progress',
                   updated_at = NOW()
             WHERE id = $1
               AND assigned_to IS NULL
            RETURNING *
            """,
            ticket_id,
            admin_id,
        )
        return dict(row) if row else None

    async def assign_ticket(
        self, *, ticket_id: int, admin_id: int, acting_admin_id: int
    ) -> dict | None:
        """Передаёт тикет администратору `admin_id` от лица `acting_admin_id`.

        Позиции прочтения намеренно не трогаются: они лежат в ticket_reads по
        (тикет, читатель, роль) и уже персональные. У нового исполнителя строки
        обычно нет — значит тред непрочитан целиком, как и должно быть; а если
        он читал тикет наблюдателем, его честная позиция сохраняется. Раньше
        указатель был общий, и новый исполнитель наследовал позицию старого:
        переписка, которую он не открывал, приходила к нему уже «прочитанной».

        Смена `assigned_to` идёт условием `WHERE ... AND assigned_to = $3`:
        передать можно только тикет, который прямо сейчас на тебе. Иначе между
        проверкой в сервисе и этим UPDATE тикет успевал уйти другому.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    """
                    UPDATE support.tickets
                       SET assigned_to = $2,
                           status = CASE WHEN status = 'closed' THEN 'in_progress' ELSE status END,
                           closed_at = CASE WHEN status = 'closed' THEN NULL ELSE closed_at END,
                           closed_by = CASE WHEN status = 'closed' THEN NULL ELSE closed_by END,
                           updated_at = NOW(),
                           last_message_at = NOW()
                     WHERE id = $1
                       AND assigned_to = $3
                    RETURNING *
                    """,
                    ticket_id,
                    admin_id,
                    acting_admin_id,
                )
                if not row:
                    return None
                # Автор служебной записи — тот, кто передал. Раньше сюда шёл id
                # получателя, и «Тикет передан» приходило к нему как его же
                # собственное сообщение (is_mine = true).
                await conn.execute(
                    """
                    INSERT INTO support.messages (ticket_id, author_id, author_role, body)
                    VALUES ($1, $2, 'system', 'Тикет передан другому администратору')
                    """,
                    ticket_id,
                    acting_admin_id,
                )
                return dict(row)

    async def update_note(self, *, ticket_id: int, admin_id: int, note: str) -> bool:
        result = await self.pool.execute(
            """
            UPDATE support.tickets
               SET internal_note = $3,
                   internal_note_updated_by = $2,
                   internal_note_updated_at = NOW(),
                   updated_at = NOW()
             WHERE id = $1
            """,
            ticket_id,
            admin_id,
            note,
        )
        return result != "UPDATE 0"

    async def edit_message(
        self, *, message_id: int, editor_id: int, new_body: str
    ) -> dict | None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                current = await conn.fetchrow(
                    "SELECT id, body FROM support.messages WHERE id = $1 FOR UPDATE",
                    message_id,
                )
                if current is None:
                    return None
                await conn.execute(
                    """
                    INSERT INTO support.message_revisions (message_id, previous_body, editor_id)
                    VALUES ($1, $2, $3)
                    """,
                    message_id,
                    current["body"],
                    editor_id,
                )
                row = await conn.fetchrow(
                    """
                    UPDATE support.messages
                       SET body = $2, edited_at = NOW()
                     WHERE id = $1
                    RETURNING id, ticket_id, author_id, author_role, body,
                              created_at, edited_at, deleted_at
                    """,
                    message_id,
                    new_body,
                )
                return dict(row)

    async def soft_delete_message(self, *, message_id: int) -> bool:
        result = await self.pool.execute(
            """
            UPDATE support.messages
               SET deleted_at = NOW()
             WHERE id = $1 AND deleted_at IS NULL
            """,
            message_id,
        )
        return result != "UPDATE 0"

    async def list_revisions(self, message_id: int) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT previous_body, edited_at
            FROM support.message_revisions
            WHERE message_id = $1
            ORDER BY edited_at DESC
            """,
            message_id,
        )
        return [dict(row) for row in rows]

    async def mark_read(
        self, *, ticket_id: int, reader_id: int, reader_role: str, last_id: int
    ) -> int:
        """Двигает позицию прочтения читателя и возвращает итоговую.

        Один upsert на обе стороны. LEAST по MAX(id) не даёт «прочитать»
        сообщение, которого ещё нет: позицию присылает клиент, а на неё
        завязаны и счётчик, и галочки у собеседника. GREATEST не даёт позиции
        откатиться назад, если два запроса пришли не в том порядке.

        Возвращённое значение уходит в событие `ticket.read`: собеседник должен
        увидеть то, что записалось, а не то, что попросил клиент.
        """
        if reader_role not in ("user", "admin"):
            raise ValueError("Недопустимый читатель")
        value = await self.pool.fetchval(
            """
            INSERT INTO support.ticket_reads
                        (ticket_id, reader_id, reader_role, last_read_id)
            VALUES ($1, $2, $3, LEAST($4, (SELECT COALESCE(MAX(id), 0)
                                             FROM support.messages
                                            WHERE ticket_id = $1)))
            ON CONFLICT (ticket_id, reader_id, reader_role)
            DO UPDATE SET last_read_id = GREATEST(
                              support.ticket_reads.last_read_id,
                              EXCLUDED.last_read_id),
                          updated_at = NOW()
            RETURNING last_read_id
            """,
            ticket_id,
            reader_id,
            reader_role,
            last_id,
        )
        return int(value or 0)

    async def read_state(
        self, *, ticket_id: int, reader_id: int, reader_role: str
    ) -> dict:
        """Непрочитанное у смотрящего и позиция собеседника — для карточки.

        Отдельный запрос, а не поля в get_ticket: карточку читают четыре разных
        метода, и протаскивать id смотрящего через каждый значило бы менять
        сигнатуры там, где он не нужен — например в письме о новом тикете.
        """
        if reader_role == "user":
            unread_expr = _user_unread_expr("$2")
            peer_expr = _peer_read_expr(
                peer_id_column="t.assigned_to", peer_role="admin"
            )
        elif reader_role == "admin":
            unread_expr = _admin_unread_expr("$2")
            peer_expr = _peer_read_expr(peer_id_column="t.user_id", peer_role="user")
        else:
            raise ValueError("Недопустимый читатель")
        row = await self.pool.fetchrow(
            f"""
            SELECT {unread_expr}::int  AS unread_count,
                   {peer_expr}::bigint AS peer_last_read_id
            FROM support.tickets t
            WHERE t.id = $1
            """,
            ticket_id,
            reader_id,
        )
        if row is None:
            return {"unread_count": 0, "peer_last_read_id": None}
        return dict(row)

    async def is_admin(self, user_id: int) -> bool:
        """Существует ли такой пользователь и администратор ли он.

        Проверяется перед передачей тикета: без неё несуществующий id уезжал в
        внешний ключ и возвращался 500-й, а id обычного пользователя уводил
        тикет из очереди «новые» так, что он не попадал уже ни в чьи «мои».
        """
        return bool(
            await self.pool.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM mydb.users
                    WHERE id = $1 AND user_type = 'admin'
                )
                """,
                user_id,
            )
        )

    async def close_ticket(self, *, ticket_id: int, closed_by: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            UPDATE support.tickets
               SET status = 'closed',
                   closed_at = NOW(),
                   closed_by = $2,
                   updated_at = NOW()
             WHERE id = $1
               AND status <> 'closed'
            RETURNING *
            """,
            ticket_id,
            closed_by,
        )
        return dict(row) if row else None

    async def user_unread_total(self, user_id: int) -> int:
        """Суммарное число непрочитанных ответов поддержки по активным тикетам.

        Считает неудалённые сообщения администратора (author_role = 'admin')
        выше позиции прочтения автора. Служебные ('system') сообщения в счётчик
        не входят.

        Закрытые тикеты исключены: непрочитанный ответ в закрытом тикете держал
        бейдж, а вкладка «Активные», куда ведёт клик по бейджу, была пуста.
        """
        total = await self.pool.fetchval(
            f"""
            SELECT COALESCE(SUM({_user_unread_expr('$1')}), 0)::int
            FROM support.tickets t
            WHERE t.user_id = $1
              AND t.status <> 'closed'
            """,
            user_id,
        )
        return int(total or 0)

    async def admin_unread_total(self, admin_id: int) -> dict:
        """Непрочитанное для конкретного администратора.

        Одна формула на все относящиеся к нему тикеты: ещё не взятые ('new') и
        назначенные на него. В обоих случаях считаются сообщения пользователя
        выше ЕГО позиции прочтения, поэтому бейдж гасится тем, что он тикет
        открыл.

        Раньше первым слагаемым было `COUNT(*) WHERE status = 'new'` —
        глобальное число новых тикетов, одинаковое у всех администраторов и
        нечувствительное к прочтению: уменьшить бейдж, открыв новый тикет, было
        нельзя, пока тикет не взят. Закрытые исключены по той же причине, что и
        у пользователя.

        Отдаёт `count` для бейджа плюс разбивку, чтобы очередь могла показать
        «3 новых обращения» отдельно от непрочитанных ответов.
        """
        row = await self.pool.fetchrow(
            f"""
            SELECT
                COALESCE(SUM(unread), 0)::int AS unread_messages,
                COUNT(*) FILTER (
                    WHERE unread > 0 AND status = 'new'
                )::int AS new_tickets
            FROM (
                SELECT t.status,
                       {_admin_unread_expr('$1')}::int AS unread
                FROM support.tickets t
                WHERE t.status = 'new'
                   OR (t.assigned_to = $1 AND t.status <> 'closed')
            ) x
            """,
            admin_id,
        )
        unread = int(row["unread_messages"]) if row else 0
        new_tickets = int(row["new_tickets"]) if row else 0
        return {
            "count": unread,
            "new_tickets": new_tickets,
            "unread_messages": unread,
        }

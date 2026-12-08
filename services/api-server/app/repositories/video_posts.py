import asyncpg

from app.utils.logging import get_logger

logger = get_logger("repositories.video_posts")

_SELECT_FIELDS = """
    id, author_type, author_id, title, description, status,
    is_verified, is_active, source_url, duration_seconds, poster_url, hls_master_url,
    width, height, error_message, created_at, updated_at, progress_percent
"""


class VideoPostRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def create(
        self, *, author_type: str, author_id: int,
        title: str | None, description: str | None = None,
    ) -> dict:
        """Создать запись со status='pending_upload' и пустым source_url.

        source_url заполняется отдельным `set_source_url` сразу после — его
        значение зависит от собственного id записи (ключ в S3
        `video-posts/{id}/original.<ext>`), который появляется только после INSERT.
        """
        row = await self.pool.fetchrow(
            f"""
            INSERT INTO mydb.video_posts (author_type, author_id, title, description)
            VALUES ($1, $2, $3, $4)
            RETURNING {_SELECT_FIELDS}
            """,
            author_type, author_id, title, description,
        )
        return dict(row)

    async def set_source_url(self, video_post_id: int, source_url: str) -> dict | None:
        return await self.update_fields(video_post_id, {"source_url": source_url})

    async def mark_queued(self, video_post_id: int) -> dict | None:
        return await self.update_fields(video_post_id, {"status": "queued"})

    async def get_source_url(self, video_post_id: int) -> str | None:
        return await self.pool.fetchval(
            "SELECT source_url FROM mydb.video_posts WHERE id = $1 AND deleted_at IS NULL",
            video_post_id,
        )

    async def get_by_id_raw(self, video_post_id: int) -> dict | None:
        """Без фильтра по видимости — для владельца/админа/write-операций."""
        row = await self.pool.fetchrow(
            f"""
            SELECT {_SELECT_FIELDS}
            FROM mydb.video_posts
            WHERE id = $1 AND deleted_at IS NULL
            """,
            video_post_id,
        )
        return dict(row) if row else None

    async def get_public_by_id(self, video_post_id: int) -> dict | None:
        """Условие публичной видимости для выдачи плейлиста.

        Единственный её потребитель — get_playlist_url: карточку клиент читает
        из Typesense, а вот пускать ли анонима к манифесту, решается здесь, и
        фильтр обязан совпадать с video_post_is_public в typesense/visibility.
        """
        row = await self.pool.fetchrow(
            f"""
            SELECT {_SELECT_FIELDS}
            FROM mydb.video_posts
            WHERE id = $1 AND deleted_at IS NULL
              AND status = 'ready' AND is_verified = true AND is_active = true
            """,
            video_post_id,
        )
        return dict(row) if row else None

    # Выборки списком здесь намеренно нет: перечисление видео — как и товаров,
    # специалистов, проектов — живёт в Typesense, и автор видит свои ролики
    # по scoped-ключу с фильтром author_type/author_id. Иначе один и тот же
    # список собирался бы двумя разными путями и они бы разъезжались.

    async def update_fields(self, video_post_id: int, fields: dict) -> dict | None:
        if not fields:
            return await self.get_by_id_raw(video_post_id)
        set_parts = [f"{key} = ${i + 1}" for i, key in enumerate(fields)]
        params = list(fields.values())
        params.append(video_post_id)
        row = await self.pool.fetchrow(
            f"""
            UPDATE mydb.video_posts
            SET {', '.join(set_parts)}
            WHERE id = ${len(params)} AND deleted_at IS NULL
            RETURNING {_SELECT_FIELDS}
            """,
            *params,
        )
        return dict(row) if row else None

    async def set_verified(self, video_post_id: int, is_verified: bool) -> dict | None:
        return await self.update_fields(video_post_id, {"is_verified": is_verified})

    async def set_author(
        self, video_post_id: int, author_type: str, author_id: int
    ) -> dict | None:
        """Сменить владельца ролика. Оба поля одним UPDATE — по отдельности
        запись успела бы пожить с типом от одного автора и id от другого, а
        по этой паре резолвится и владение, и подпись в ленте."""
        return await self.update_fields(
            video_post_id, {"author_type": author_type, "author_id": author_id}
        )

    async def soft_delete(self, video_post_id: int) -> bool:
        result = await self.pool.execute(
            "UPDATE mydb.video_posts SET deleted_at = NOW() WHERE id = $1 AND deleted_at IS NULL",
            video_post_id,
        )
        return int(result.split()[-1]) > 0

    # --- Резолв автора ---
    # Своя пара запросов вместо переиспользования Company/Specialist-репозиториев:
    # тем нужен либо полный профиль, либо они кидают исключение вместо None, а тут
    # достаточно id и «нет такого» как штатного ответа.

    async def get_specialist_id_by_user_id(self, user_id: int) -> int | None:
        return await self.pool.fetchval(
            "SELECT id FROM mydb.specialists WHERE user_id = $1 AND deleted_at IS NULL",
            user_id,
        )

    async def specialist_exists(self, specialist_id: int) -> bool:
        """Есть ли такой живой специалист — проверка получателя при передаче."""
        return bool(await self.pool.fetchval(
            "SELECT 1 FROM mydb.specialists WHERE id = $1 AND deleted_at IS NULL",
            specialist_id,
        ))

    async def company_exists(self, company_id: int) -> bool:
        """Есть ли такая компания — проверка получателя при передаче.

        Без deleted_at: у компаний его нет (см. get_company_id_by_user_id).
        """
        return bool(await self.pool.fetchval(
            "SELECT 1 FROM mydb.companies WHERE id = $1", company_id,
        ))

    async def get_company_id_by_user_id(self, user_id: int) -> int | None:
        return await self.pool.fetchval(
            "SELECT id FROM mydb.companies WHERE user_id = $1", user_id,
        )

    # --- Хендофф с транскодер-воркером (см. app/routers/internal.py) ---
    # Задачу воркер получает из Redis Stream (app/video_enqueue.py), сюда же
    # отчитывается по HTTP: start -> complete|fail.

    async def mark_processing(self, video_post_id: int) -> dict | None:
        """Воркер сообщает, что взял задачу из стрима и приступил к транскоду.

        Без этого статус 'processing' из CHECK-констрейнта таблицы никогда бы
        не выставлялся — задача сразу перескакивала из queued в ready/failed.

        Ставит heartbeat_at = now() (начало аренды) и инкрементирует
        transcode_attempts — это единственная точка, где воркер реально берёт
        задачу в работу, поэтому попытка засчитывается именно здесь, а не при
        постановке в очередь (там ещё никто её не подхватил).

        WHERE status IN ('queued', 'processing') — защита от дубля задачи.
        Хендофф рассчитан на at-least-once, и одно видео может приехать
        воркеру дважды: реап реквеуит запись, провисевшую в 'queued' дольше
        VIDEO_POST_QUEUED_TIMEOUT_SECONDS (при живом исходном сообщении в
        стриме), а XAUTOCLAIM отдаёт сообщение, которое воркер не успел
        заакнуть после complete. Без условия второй start перевёл бы уже
        готовую запись обратно в 'processing' — и видео пропало бы из ленты
        (is_public требует status='ready') до конца повторного транскода.
        'processing' в списке разрешённых оставлен намеренно: это штатный
        повтор после инфраструктурного сбоя, там аренду надо продлить.
        """
        row = await self.pool.fetchrow(
            f"""
            UPDATE mydb.video_posts
            SET status = 'processing',
                heartbeat_at = now(),
                transcode_attempts = transcode_attempts + 1
            WHERE id = $1
              AND status IN ('queued', 'processing')
              AND deleted_at IS NULL
            RETURNING {_SELECT_FIELDS}
            """,
            video_post_id,
        )
        return dict(row) if row else None

    async def touch_heartbeat(
        self, video_post_id: int, progress_percent: int | None = None,
    ) -> dict | None:
        """Продлевает аренду воркера над задачей: heartbeat_at = now().

        progress_percent обновляется, только если передан — воркер может
        слать heartbeat чаще, чем успевает распарсить прогресс из stderr ffmpeg,
        и пустой heartbeat не должен затирать последнее известное значение.
        """
        if progress_percent is None:
            row = await self.pool.fetchrow(
                f"""
                UPDATE mydb.video_posts
                SET heartbeat_at = now()
                WHERE id = $1 AND deleted_at IS NULL
                RETURNING {_SELECT_FIELDS}
                """,
                video_post_id,
            )
        else:
            row = await self.pool.fetchrow(
                f"""
                UPDATE mydb.video_posts
                SET heartbeat_at = now(), progress_percent = $2
                WHERE id = $1 AND deleted_at IS NULL
                RETURNING {_SELECT_FIELDS}
                """,
                video_post_id, progress_percent,
            )
        return dict(row) if row else None

    async def mark_ready(
        self, video_post_id: int, *, duration_seconds: int,
        poster_url: str, hls_master_url: str,
        width: int | None = None, height: int | None = None,
    ) -> dict | None:
        """Результат транскода одним апдейтом.

        width/height опциональны, потому что воркер, не обновлённый до их
        отправки, не должен ломать выкат: запись станет ready без размеров,
        а клиент их и так обязан переживать пустыми (ролики до миграции 152).
        Пишутся только присланные — иначе повторный complete от старого воркера
        затёр бы уже сохранённые размеры на NULL.
        """
        fields = {
            "status": "ready",
            "duration_seconds": duration_seconds,
            "poster_url": poster_url,
            "hls_master_url": hls_master_url,
        }
        if width is not None and height is not None:
            fields["width"] = width
            fields["height"] = height
        return await self.update_fields(video_post_id, fields)

    async def mark_failed(self, video_post_id: int, error_message: str) -> dict | None:
        """Провал по отчёту самого воркера — без проверки статуса.

        Воркер здесь авторитетен: он знает, что job не удался, и вправе
        перевести запись в failed из любого состояния.
        """
        return await self.update_fields(video_post_id, {
            "status": "failed",
            "error_message": error_message,
        })

    async def fail_stale_transcode(
        self, video_post_id: int, from_status: str, error_message: str,
    ) -> dict | None:
        """Провал по решению реапа — только если статус не сменился.

        В отличие от mark_failed, реап авторитетным не является: он лишь
        предполагает смерть воркера по протухшему heartbeat. Воркер мог быть
        жив (пауза GC, моргнула сеть) и отчитаться complete ровно между
        выборкой и этим апдейтом — без WHERE status готовое видео получило бы
        'failed'. Симметрично requeue_transcode.
        """
        row = await self.pool.fetchrow(
            f"""
            UPDATE mydb.video_posts
            SET status = 'failed', error_message = $3
            WHERE id = $1 AND status = $2 AND deleted_at IS NULL
            RETURNING {_SELECT_FIELDS}
            """,
            video_post_id, from_status, error_message,
        )
        return dict(row) if row else None

    # --- Reaper брошенных загрузок (см. app/main.py, _video_post_pending_reaper_loop) ---

    async def list_stale_pending_uploads(self, ttl_seconds: int) -> list[dict]:
        """Записи, застрявшие в pending_upload дольше ttl_seconds, вместе с source_url.

        Отдаём именно source_url, потому что файл в S3 может существовать: клиент
        мог успеть залить его по подписанной ссылке и не дойти до confirm (потерял
        сеть, закрыл приложение). Удалять строку, не тронув объект, — оставлять
        в бакете мусор, на который больше ничто не ссылается.
        """
        rows = await self.pool.fetch(
            """
            SELECT id, source_url
            FROM mydb.video_posts
            WHERE status = 'pending_upload'
              AND created_at < now() - ($1 || ' seconds')::interval
            """,
            str(ttl_seconds),
        )
        return [dict(r) for r in rows]

    async def delete_pending_uploads(self, ids: list[int]) -> int:
        """Удалить перечисленные записи, если они всё ещё в pending_upload.

        Физическое удаление, а не soft-delete: подтверждения загрузки не было,
        документа в Typesense нет — сохранять нечего. Повторная проверка статуса
        закрывает гонку с confirm, который мог успеть пройти после выборки.
        """
        if not ids:
            return 0
        result = await self.pool.execute(
            """
            DELETE FROM mydb.video_posts
            WHERE id = ANY($1::bigint[])
              AND status = 'pending_upload'
            """,
            ids,
        )
        return int(result.split()[-1])

    # --- Сверка зависших транскодов (см. app/main.py, _video_post_transcode_reaper_loop) ---
    # Два независимых сценария в одном запросе: воркер умер посреди работы
    # (processing без свежего heartbeat) и job потерялся между confirm и
    # стримом (queued, до которого воркер вообще не добрался).

    async def list_stale_transcodes(
        self, heartbeat_timeout_seconds: int, queued_timeout_seconds: int,
    ) -> list[dict]:
        """Записи, которые реап должен переставить в очередь или провалить.

        (а) status='processing' с heartbeat_at старше таймаута — воркер не
        отчитывался дольше аренды, считаем его мёртвым. heartbeat_at IS NULL
        трактуется так же по updated_at — записи, начатые до миграции 151
        (или между mark_processing старой версии и первым heartbeat), не
        должны зависать навечно только потому что аренды у них не было.
        (б) status='queued' с updated_at старше своего таймаута — сообщение
        в Redis Stream потерялось (xadd не прошёл / Redis лёг), до 'processing'
        дело не дошло вовсе, heartbeat тут ни при чём.
        """
        rows = await self.pool.fetch(
            """
            SELECT id, source_url, status, transcode_attempts
            FROM mydb.video_posts
            WHERE deleted_at IS NULL
              AND (
                (status = 'processing' AND (
                    (heartbeat_at IS NOT NULL AND heartbeat_at < now() - ($1 || ' seconds')::interval)
                    OR (heartbeat_at IS NULL AND updated_at < now() - ($1 || ' seconds')::interval)
                ))
                OR
                (status = 'queued' AND updated_at < now() - ($2 || ' seconds')::interval)
              )
            """,
            str(heartbeat_timeout_seconds), str(queued_timeout_seconds),
        )
        return [dict(r) for r in rows]

    async def requeue_transcode(self, video_post_id: int, from_status: str) -> dict | None:
        """Вернуть запись в 'queued' для повторной постановки в стрим.

        WHERE status = $2 (тот статус, из которого её забрал реап) — не
        read-modify-write: между выборкой в list_stale_transcodes и этим
        UPDATE воркер мог успеть отчитаться complete/fail. Без проверки
        статуса реап затёр бы уже готовый результат обратно на 'queued'.
        Возвращает None и если строки нет, и если статус успел смениться —
        вызывающий в обоих случаях просто пропускает запись.
        """
        row = await self.pool.fetchrow(
            f"""
            UPDATE mydb.video_posts
            SET status = 'queued'
            WHERE id = $1 AND status = $2 AND deleted_at IS NULL
            RETURNING {_SELECT_FIELDS}
            """,
            video_post_id, from_status,
        )
        return dict(row) if row else None

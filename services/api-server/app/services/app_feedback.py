"""Приём и разбор обращений «сообщить о проблеме» из мобильного приложения.

Ручка приёма публичная (HMAC мобильного контура) и авторизация в ней
опциональна: жалоба «не могу войти» иначе не дошла бы до нас никогда. Всё,
что это меняет, — известен ли аккаунт и есть ли куда отвечать.
"""
import asyncio
import time

from fastapi import HTTPException, UploadFile

from app.clients.ntfy import notify
from app.clients.s3 import upload_image_stream
from app.models.app_feedback import (
    MAX_IMAGES,
    FeedbackCreate,
    FeedbackCreated,
    FeedbackItem,
    FeedbackListResponse,
    FeedbackStatus,
)
from app.repositories.app_feedback import AppFeedbackRepository
from app.repositories.oauth_identities import OAuthIdentityRepository
from app.services import mail
from app.utils.logging import get_logger

logger = get_logger("services.app_feedback")

# Держим ссылку на fire-and-forget таски — asyncio хранит только слабую,
# и без этого письмо может не уйти, потому что таск соберёт сборщик мусора.
_pending_notifications: set[asyncio.Task] = set()

# HEIC/HEIF в списке есть: айфон снимает в нём по умолчанию, а перекодировать
# на клиенте приложение не умеет. Декодирует его `pillow_heif`, подключённый в
# `utils/image_processing.py`, и оттуда снимок выходит обычным JPEG — под
# ".heic" в публичном бакете его не показал бы ни браузер, ни почтовый клиент.
ALLOWED_CONTENT_TYPES = frozenset({
    "image/jpeg", "image/png", "image/webp", "image/gif", "image/heic", "image/heif",
})
MAX_IMAGE_SIZE = 20 * 1024 * 1024  # 20 МБ на файл
BUCKET = "app-feedback"

MAX_PAGE_SIZE = 100


class AppFeedbackService:
    def __init__(self, repo: AppFeedbackRepository, oauth_repo: OAuthIdentityRepository):
        self.repo = repo
        self.oauth_repo = oauth_repo

    # --- Приём ---

    async def create_feedback(
        self,
        *,
        data: FeedbackCreate,
        files: list[UploadFile],
        session: dict | None,
        client_meta: dict,
    ) -> FeedbackCreated:
        account_id = session.get("oauth_account_id") if session else None
        email = await self._resolve_email(data.email, account_id)

        media = await self._upload_images(files)
        row = await self.repo.create(
            fields={
                "account_id": account_id,
                "email": email,
                "body": data.body,
                "platform": client_meta.get("platform"),
                "os_version": client_meta.get("os_version"),
                "app_version": client_meta.get("app_version"),
                "device_model": client_meta.get("device_model"),
                "device_id": client_meta.get("device_id"),
                "city_id": _int_or_none(client_meta.get("city_id")),
            },
            media=media,
        )

        logger.info(
            "app_feedback создано | id=%s account_id=%s email=%s platform=%s "
            "app_version=%s images=%d",
            row["id"], account_id, bool(email), client_meta.get("platform"),
            client_meta.get("app_version"), len(media),
        )
        self._alert(row["id"], data.body, email)
        self._notify_admins(row, media)
        return FeedbackCreated(id=row["id"], created_at=row["created_at"])

    @staticmethod
    def _notify_admins(feedback: dict, media: list[dict]) -> None:
        """Письмо команде поддержки — fire-and-forget, как о новом тикете.

        Не в запросе: SMTP отвечает секундами, а отправитель уже нажал
        «отправить». Ошибка только логируется — обращение принято и лежит в
        БД, и недоступный почтовый сервер не должен превращать успешный приём
        в ошибку у пользователя, которому и так есть на что жаловаться.

        Данные берём из только что вставленной строки, а не собираем заново:
        читать её обратно незачем, RETURNING вернул её целиком.
        """
        task = asyncio.create_task(AppFeedbackService._send_admin_email(feedback, media))
        _pending_notifications.add(task)
        task.add_done_callback(_pending_notifications.discard)

    @staticmethod
    async def _send_admin_email(feedback: dict, media: list[dict]) -> None:
        try:
            await mail.send_admin_app_feedback(feedback=feedback, media=media)
        except Exception as exc:
            logger.error(
                "Не удалось отправить письмо об обращении | id=%s error=%s",
                feedback.get("id"), exc,
            )

    async def _resolve_email(self, form_email: str | None, account_id: int | None) -> str | None:
        """Адрес для ответа: что человек вписал сам, иначе почта его аккаунта.

        Форма важнее аккаунта именно в этом порядке: если пользователь взял на
        себя труд вписать адрес, отвечать надо туда, а не на тот, о котором он
        мог забыть. `None` — законный исход: тогда ответить нечем, и это видно
        в списке сразу, а не выясняется на попытке ответить.
        """
        if form_email:
            return form_email
        if not account_id:
            return None
        account = await self.oauth_repo.get_by_id(account_id)
        return account["email"] if account else None

    async def _upload_images(self, files: list[UploadFile]) -> list[dict]:
        """Заливка фотографий с сохранением порядка, в котором их прислали.

        Параллельно, а не по очереди: двадцать файлов последовательно — это
        десятки секунд в запросе. Одновременность всё равно ограничена
        семафором в `clients/s3.py`, а `gather` сохраняет порядок результатов,
        то есть `sort_order` остаётся авторским.

        Упавшая заливка отменяет всё обращение (400/502 наружу). Уже залитые
        к этому моменту объекты остаются в S3 сиротами — их подбирает
        `scripts/cleanup_orphan_media.py`; хранить обращение с половиной
        скриншотов было бы хуже.
        """
        files = [f for f in files if f is not None and f.filename]
        if not files:
            return []
        if len(files) > MAX_IMAGES:
            raise HTTPException(
                status_code=400,
                detail=f"Можно приложить не больше {MAX_IMAGES} фотографий",
            )

        for file in files:
            content_type = file.content_type or "image/jpeg"
            if content_type not in ALLOWED_CONTENT_TYPES:
                raise HTTPException(
                    status_code=400,
                    detail=f"Недопустимый тип файла: {content_type}. "
                           "Разрешены: JPEG, PNG, WebP, GIF",
                )

        stamp = int(time.time())
        results = await asyncio.gather(*[
            upload_image_stream(
                file=file,
                filename=f"feedback_{stamp}_{index}."
                         f"{(file.filename or 'image.jpg').rsplit('.', 1)[-1].lower()}",
                bucket=BUCKET,
                content_type=file.content_type or "image/jpeg",
                max_size=MAX_IMAGE_SIZE,
                generate_thumbnail=True,
            )
            for index, file in enumerate(files)
        ])
        return [
            {
                "url": result["public_url"],
                "thumbnail_url": result["variants"].get("thumbnail"),
            }
            for result in results
        ]

    @staticmethod
    def _alert(feedback_id: int, body: str, email: str | None) -> None:
        """Пуш в ntfy: без него это таблица, в которую никто не заходит."""
        preview = body[:200] + ("…" if len(body) > 200 else "")
        notify(
            f"Обращение из приложения #{feedback_id}",
            f"{preview}\n\nОтвет: {email or 'почты нет'}",
            tags="speech_balloon",
        )

    # --- Разбор ---

    @staticmethod
    def _require_admin(current_user: dict) -> None:
        if current_user.get("user_type") != "admin":
            raise HTTPException(status_code=403, detail="Доступ только для администраторов")

    async def list_feedback(
        self,
        *,
        status: FeedbackStatus | None,
        limit: int,
        offset: int,
        current_user: dict,
    ) -> FeedbackListResponse:
        self._require_admin(current_user)
        limit = max(1, min(limit, MAX_PAGE_SIZE))
        offset = max(0, offset)
        items, total = await self.repo.list_feedback(
            status=status.value if status else None, limit=limit, offset=offset
        )
        return FeedbackListResponse(
            items=[FeedbackItem(**item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def update_status(
        self, feedback_id: int, *, status: FeedbackStatus, current_user: dict
    ) -> FeedbackItem:
        self._require_admin(current_user)
        # `require_admin` отдаёт сервисному токену синтетического пользователя с
        # id 0, а `resolved_by` ссылается на mydb.users — запись такого id
        # свалилась бы по внешнему ключу. Машина закрыла обращение: кто именно,
        # сказать нечего, и это честнее выдуманного нуля.
        admin_id = current_user.get("id") or None
        row = await self.repo.set_status(
            feedback_id, status=status.value, admin_id=admin_id
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Обращение не найдено")
        return FeedbackItem(**row)


def _int_or_none(value) -> int | None:
    """city_id приезжает заголовком, то есть строкой; форму проверил client_meta."""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None

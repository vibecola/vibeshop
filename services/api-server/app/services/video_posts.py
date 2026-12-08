"""Сервис видео-постов: резолвинг автора, presigned-upload init/confirm, модерация.

Три роли грузят видео (специалист/компания/админ), но каждая приходит со своим
`current_user["user_type"]`. Автор резолвится через собственные точечные запросы
репозитория (`get_specialist_id_by_user_id`/`get_company_id_by_user_id`), а не
переиспользует ProjectRepository/CompanyRepository — их методы либо кидают
исключение вместо None, либо тянут лишние данные, не нужные здесь.

Загрузка — двухшаговая (presigned upload, см. дизайн-документ раздел 4):
- init_upload: резолвит автора, создаёт pending_upload-запись, вычисляет
  staging-ключ video-posts/{id}/upload/original.<ext> по только что полученному
  id, сохраняет его как source_url, возвращает подписанный POST.
- confirm_upload: проверяет владение и что запись всё ещё pending_upload,
  делает head_object (через get_file_info) по сохранённому source_url; если
  объект есть — копирует его на финальный ключ video-posts/{id}/original.<ext>
  (см. _promote_staging: подпись после confirm ещё жива, и без переноса автор
  мог бы подменить исходник уже после модерации), переводит в status='queued' и
  кладёт задачу в Redis Stream (app/video_enqueue.py) для транскодер-воркера;
  если объекта нет — ValidationError (клиент не долил файл).
"""
from app.clients.s3 import (
    copy_file,
    delete_file,
    delete_prefix,
    generate_video_upload_post,
    get_file_info,
)
from app.config import settings
from app.exceptions import ForbiddenError, ValidationError, VideoPostNotFound
from app.models.activity import ActivityAction, ActivityEntity
from app.models.users import UserType
from app.models.video_posts import (
    ALLOWED_VIDEO_CONTENT_TYPES,
    VIDEO_CONTENT_TYPE_EXTENSIONS,
)
from app.repositories.video_posts import VideoPostRepository
from app.services.activity import record_user_activity
from app.typesense.sync import (
    delete_video_post as ts_delete_video_post,
)
from app.typesense.sync import fetch_and_upsert_video_post, schedule
from app.utils.activity_diff import build_changes
from app.utils.logging import get_logger
from app.video_enqueue import enqueue_transcode_job

logger = get_logger("services.video_posts")


def _owner_kwargs(video_post) -> dict:
    """Владелец ролика для журнала: пара (author_type, author_id) — это и есть
    владение, но в журнале компания и специалист лежат в разных колонках, а id у
    них из разных последовательностей. Без author_type ролик компании попал бы в
    историю специалиста с тем же номером. Админские ролики своего владельца не
    имеют — у них остаётся только актор."""
    author_type = video_post["author_type"]
    if author_type == "company":
        return {"company_id": video_post["author_id"]}
    if author_type == "specialist":
        return {"specialist_id": video_post["author_id"]}
    return {}


_MAX_VIDEO_SIZE = 1024 * 1024 * 1024  # 1 ГБ — длинные видео (несколько минут)


def _staging_key(video_post_id: int, ext: str) -> str:
    """Ключ, на который подписывается presigned POST (пишет туда клиент)."""
    return f"video-posts/{video_post_id}/upload/original{ext}"


def _final_key(video_post_id: int, ext: str) -> str:
    """Ключ подтверждённого исходника — на него ссылаются БД и воркер."""
    return f"video-posts/{video_post_id}/original{ext}"


def _video_prefix(video_post_id: int) -> str:
    """Всё, что относится к видео: исходник, HLS-лестница, постеры."""
    return f"video-posts/{video_post_id}/"


class VideoPostService:
    def __init__(self, repo: VideoPostRepository):
        self.repo = repo

    async def resolve_author(self, current_user: dict) -> tuple[str, int]:
        """Кто автор с точки зрения видео-постов: (author_type, author_id).

        Публичная обёртка для выдачи scoped-ключа поиска: список своих видео
        живёт в Typesense, и ключу нужен тот же фильтр по автору, что и записи
        в БД — считать его вторым способом значит однажды разойтись.
        """
        return await self._resolve_author(current_user)

    async def _resolve_author(self, current_user: dict) -> tuple[str, int]:
        user_type = current_user["user_type"]
        if user_type == UserType.ADMIN or user_type == "admin":
            return "admin", current_user["id"]
        if user_type == UserType.SPECIALIST or user_type == "specialist":
            specialist_id = await self.repo.get_specialist_id_by_user_id(current_user["id"])
            if specialist_id is None:
                raise ForbiddenError("Специалист не найден")
            return "specialist", specialist_id
        if user_type == UserType.COMPANY or user_type == "company":
            company_id = await self.repo.get_company_id_by_user_id(current_user["id"])
            if company_id is None:
                raise ForbiddenError("Компания не найдена")
            return "company", company_id
        raise ForbiddenError("Роль не поддерживает загрузку видео")

    def _schedule_sync(self, video_post_id: int) -> None:
        schedule(fetch_and_upsert_video_post(self.repo.pool, video_post_id))

    async def init_upload(
        self, current_user: dict, content_type: str,
        title: str | None, description: str | None,
    ) -> dict:
        """Создать pending_upload-запись и вернуть подписанный POST на её S3-ключ."""
        if content_type not in ALLOWED_VIDEO_CONTENT_TYPES:
            raise ValidationError(
                f"Недопустимый тип файла: {content_type}. Разрешены: MP4, MOV, MKV"
            )

        author_type, author_id = await self._resolve_author(current_user)
        video_post = await self.repo.create(
            author_type=author_type, author_id=author_id,
            title=title, description=description,
        )

        # Расширение — из уже провалидированного content_type, а НЕ из filename:
        # filename приходит от клиента и попадает прямо в ключ объекта в S3.
        ext = VIDEO_CONTENT_TYPE_EXTENSIONS[content_type]
        key = _staging_key(video_post["id"], ext)
        source_url = f"{settings.S3_PUBLIC_BASE}/{key}"
        await self.repo.set_source_url(video_post["id"], source_url)

        upload_post = await generate_video_upload_post(
            key=key, content_type=content_type, max_size=_MAX_VIDEO_SIZE,
        )
        logger.info(
            f"init_upload | author_type={author_type} author_id={author_id} "
            f"video_post_id={video_post['id']}"
        )
        return {
            "video_post_id": video_post["id"],
            "upload_url": upload_post["url"],
            "upload_fields": upload_post["fields"],
        }

    async def confirm_upload(self, current_user: dict, video_post_id: int) -> dict:
        """Проверить, что клиент долил файл в S3 и уложился в лимит, перевести в queued.

        Проверка size — defense in depth, а не дублирование ради дублирования:
        content-length-range в подписи (generate_video_upload_post) — основная
        защита, S3 должен отклонить объект больше лимита ещё до нашего кода
        (Yandex Object Storage поддерживает это условие официально). Но это не
        повод сервису слепо доверять чужому хранилищу: если S3 всё же пропустил
        объект больше лимита, confirm не должен молча поставить его в очередь
        на транскод.
        """
        video_post = await self._get_owned(current_user, video_post_id)
        if video_post["status"] != "pending_upload":
            raise ValidationError("Загрузка для этого видео уже подтверждена")

        staging_url = video_post["source_url"]
        info = await get_file_info(staging_url)
        if info is None:
            raise ValidationError("Файл ещё не загружен в хранилище — попробуйте позже")

        if info["size"] > _MAX_VIDEO_SIZE:
            await delete_file(staging_url)
            logger.warning(
                f"confirm_upload oversize | video_post_id={video_post_id} "
                f"size={info['size']} max={_MAX_VIDEO_SIZE}"
            )
            raise ValidationError(
                f"Размер файла превышает {_MAX_VIDEO_SIZE // (1024 * 1024)} МБ"
            )

        source_url = await self._promote_staging(video_post_id, staging_url)

        result = await self.repo.mark_queued(video_post_id)
        logger.info(f"confirm_upload | video_post_id={video_post_id} size={info['size']}")
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.CREATED,
            entity_type=ActivityEntity.VIDEO_POST,
            entity_id=video_post_id,
            metadata={"size": info["size"]},
            **_owner_kwargs(video_post),
        )
        await enqueue_transcode_job(video_post_id, source_url)
        self._schedule_sync(video_post_id)
        return result

    async def _promote_staging(self, video_post_id: int, staging_url: str) -> str:
        """Перенести подтверждённый файл из-под клиентской подписи и вернуть его URL.

        Presigned POST подписан на staging-ключ и живёт ещё ~15 минут после
        confirm — отозвать подпись нельзя, она stateless (S3 не хранит список
        выданных). Поэтому мы не пытаемся закрыть staging, а делаем его
        неинтересным: всё дальнейшее — БД, воркер, HLS — ссылается на копию,
        писать в которую клиент не может. Повторная заливка по старой ссылке
        перезапишет только staging, на который уже никто не смотрит.

        Идемпотентно: confirm мог упасть между copy и mark_queued, оставив запись
        в pending_upload с уже финальным source_url. Copy объекта в самого себя
        S3 отвергает, поэтому повтор пропускает перенос.
        """
        key = staging_url.rsplit(f"{settings.S3_PUBLIC_BASE}/", 1)[-1]
        if "/upload/" not in key:
            return staging_url

        ext = f".{key.rsplit('.', 1)[-1]}"
        final_url = await copy_file(staging_url, _final_key(video_post_id, ext))
        await self.repo.set_source_url(video_post_id, final_url)
        # Не критично: staging никем не адресуется, а следующий проход reaper'а
        # его не увидит — запись уже не pending_upload. Мусор в бакете, не дыра.
        if not await delete_file(staging_url):
            logger.warning(
                f"confirm_upload staging cleanup failed | video_post_id={video_post_id}"
            )
        return final_url

    async def _get_owned(self, current_user: dict, video_post_id: int) -> dict:
        video_post = await self.repo.get_by_id_raw(video_post_id)
        if video_post is None:
            raise VideoPostNotFound(f"Видео-пост с ID {video_post_id} не найден")
        author_type, author_id = await self._resolve_author(current_user)
        if video_post["author_type"] != author_type or video_post["author_id"] != author_id:
            raise ForbiddenError("Нет прав на это видео")
        return video_post

    async def update_my_video(
        self, current_user: dict, video_post_id: int, data,
    ) -> dict:
        owned = await self._get_owned(current_user, video_post_id)
        fields = {}
        if data.title is not None:
            fields["title"] = data.title
        if data.description is not None:
            fields["description"] = data.description
        if data.is_active is not None:
            fields["is_active"] = data.is_active
        if not fields:
            raise ValidationError("Нужно передать хотя бы одно поле для обновления")

        result = await self.repo.update_fields(video_post_id, fields)
        self._schedule_sync(video_post_id)
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.VIDEO_POST,
            entity_id=video_post_id,
            metadata=build_changes(
                fields, entity=ActivityEntity.VIDEO_POST, before=dict(owned)
            ),
            **_owner_kwargs(owned),
        )
        return result

    async def delete_my_video(self, current_user: dict, video_post_id: int) -> None:
        """Удалить видео вместе с файлами в S3.

        Soft-delete строки и удаление документа из Typesense убирают видео из
        нашей выдачи, но не из интернета: бакет public-read, и сохранённый
        hls_master_url продолжал бы играть у любого, кто им уже располагает.
        Поэтому весь префикс видео (исходник, HLS-лестница, постеры) сносится —
        это и есть «стало недоступным».

        Хранение удалённого под аудит обеспечивает не код, а **версионирование
        бакета**: DELETE ставит delete-marker, объект перестаёт отдаваться по
        своему обычному URL (404), но прежняя версия лежит, пока её не снимет
        правило NoncurrentVersionExpiration. Отдельной архивной копии поэтому
        не делаем — она дублировала бы то, что хранилище умеет само.

        Оговорка: восстановление из версий — ручная процедура и требует
        включённого версионирования (на дев-бакете оно выключено, там удаление
        окончательное). Строка в БД и документ Typesense в неё не входят:
        обратной операции для deleted_at в репозитории нет.

        Порядок: сначала БД, потом S3. Недоступное хранилище не должно
        отменять удаление, поэтому delete_prefix не бросает, а пишет в лог;
        цена — осиротевшие объекты, повторить DELETE уже не выйдет (запись
        не найдётся по deleted_at).
        """
        owned = await self._get_owned(current_user, video_post_id)
        await self._purge(video_post_id, actor="delete_my_video")
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.VIDEO_POST,
            entity_id=video_post_id,
            **_owner_kwargs(owned),
        )

    async def _purge(self, video_post_id: int, *, actor: str) -> None:
        """Собственно удаление: строка, документ, весь префикс в S3.

        Общая часть авторского и админского удаления — они отличаются только
        проверкой прав перед вызовом. Разводить два тела значило бы однажды
        починить снос файлов в одном и забыть про другое, оставив ролик
        играющим по прямой ссылке.
        """
        deleted = await self.repo.soft_delete(video_post_id)
        if not deleted:
            raise VideoPostNotFound(f"Видео-пост с ID {video_post_id} не найден")
        schedule(ts_delete_video_post(video_post_id))

        removed = await delete_prefix(_video_prefix(video_post_id))
        logger.info(f"{actor} | video_post_id={video_post_id} s3_objects={removed}")

    async def admin_delete(self, video_post_id: int) -> None:
        """Удалить любой ролик, включая чужой (только админ).

        Отдельная ручка, а не ослабление проверки в delete_my_video: у
        авторского удаления проверка владения — часть контракта, и «админ
        проходит везде» внутри неё превратило бы каждый вызов /me/* в вопрос
        «а точно ли это автор». Здесь же права проверены на входе в роутер.

        Это не то же самое, что снятие с публикации: verify возвращаемо и
        ничего не трогает в хранилище, а тут сносится префикс в S3, и вернуть
        ролик можно только вручную из версий бакета. Поэтому модерация
        по-прежнему делается verify, а удаление — для того, что в ленте быть
        не должно вовсе (чужой контент, запрещёнка, ошибочная загрузка).
        """
        existing = await self.repo.get_by_id_raw(video_post_id)
        if existing is None:
            raise VideoPostNotFound(f"Видео-пост с ID {video_post_id} не найден")
        await self._purge(video_post_id, actor="admin_delete")
        # Необратимо из API: вместе со строкой снесён префикс в S3, и вернуть
        # ролик можно только руками из версий бакета. В журнале это должно быть
        # видно как удаление, а не как снятие с публикации.
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.VIDEO_POST,
            entity_id=video_post_id,
            metadata={"s3_purged": True},
            **_owner_kwargs(existing),
        )

    async def admin_update(self, video_post_id: int, data) -> dict:
        """Поправить заголовок и описание чужого ролика (только админ).

        Модерация не сводится к «да/нет»: у ролика бывает опечатка в названии
        или описание, которое проще исправить, чем отклонить и ждать, пока
        автор перезальёт видео целиком (перезалить — значит заново прогнать
        транскод).

        is_active автора здесь недоступен намеренно, см. VideoPostAdminUpdate.
        """
        existing = await self.repo.get_by_id_raw(video_post_id)
        if existing is None:
            raise VideoPostNotFound(f"Видео-пост с ID {video_post_id} не найден")

        fields = {}
        if data.title is not None:
            fields["title"] = data.title
        if data.description is not None:
            fields["description"] = data.description
        if not fields:
            raise ValidationError("Нужно передать хотя бы одно поле для обновления")

        result = await self.repo.update_fields(video_post_id, fields)
        logger.info(f"admin_update | video_post_id={video_post_id} fields={list(fields)}")
        self._schedule_sync(video_post_id)
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.VIDEO_POST,
            entity_id=video_post_id,
            metadata=build_changes(
                fields, entity=ActivityEntity.VIDEO_POST, before=dict(existing)
            ),
            **_owner_kwargs(existing),
        )
        return result

    async def get_playlist_url(
        self, video_post_id: int, current_user: dict | None = None
    ) -> str:
        """Адрес master-плейлиста для редиректа. Единственный способ его узнать.

        Единственное чтение, оставшееся в API: карточку целиком клиент берёт
        из Typesense, а вот поля с этим адресом нет ни в документе, ни где-либо
        ещё — клиент получает его ОТ ручки, а не зашивает в
        себя, и в день появления преролла та же ручка начнёт отдавать
        сгенерированный манифест телом (307 → 200) — плеер разницы не заметит.

        Отдаётся именно редиректом, а не телом манифеста: тело означало бы
        поход в S3 на каждый просмотр (замер на живом бакете — ~200 мс против
        ~10 мс у редиректа, а при подтормаживании хранилища и секунды), причём
        ради сокрытия адреса, которое сегодня ничего не защищает — бакет
        public-read, а ключи детерминированы. Проксирование включается вместе с
        приватным бакетом и подписанными сегментами, см. NEC-499.

        Публично видео доступно только готовое, промодерированное и не скрытое
        автором. Автор и админ получают адрес и до модерации: админу видео надо
        отсмотреть, чтобы её пройти, а автору — проверить, что залилось; оба
        раньше брали адрес из индекса.

        hls_master_url проверяется, хотя у status='ready' он заполнен всегда
        (complete пишет их одним апдейтом): в схеме колонка nullable, и
        редирект на None — это 500 вместо честного 404.
        """
        video_post = await self.repo.get_public_by_id(video_post_id)
        if video_post is None and current_user is not None:
            video_post = await self._get_for_reviewer(current_user, video_post_id)
        if video_post is None or not video_post.get("hls_master_url"):
            raise VideoPostNotFound(f"Видео-пост с ID {video_post_id} не найден")
        return video_post["hls_master_url"]

    async def _get_for_reviewer(
        self, current_user: dict, video_post_id: int
    ) -> dict | None:
        """Запись, если смотрящий — админ или её автор. Иначе None.

        None, а не ForbiddenError: чужое непубличное видео для постороннего не
        существует, и 403 отличал бы «есть, но не для вас» от «нет», то есть
        превращал бы ручку в способ перебирать id.
        """
        video_post = await self.repo.get_by_id_raw(video_post_id)
        if video_post is None:
            return None
        if current_user.get("user_type") in (UserType.ADMIN, "admin"):
            return video_post
        try:
            author_type, author_id = await self._resolve_author(current_user)
        except ForbiddenError:
            return None
        if (video_post["author_type"], video_post["author_id"]) == (author_type, author_id):
            return video_post
        return None

    async def admin_transfer(
        self, video_post_id: int, author_type: str, author_id: int
    ) -> dict:
        """Передать админский ролик специалисту или компании — вместе с владением.

        Владение видео — это пара (author_type, author_id): по ней резолвится
        и scoped-ключ «мои видео», и подпись автора в документе Typesense.
        Поэтому передача — обычная смена этой пары: ролик пропадает из списка
        админа и появляется в кабинете получателя, который дальше правит,
        скрывает и удаляет его сам. Обе роли грузят видео сами, так что после
        передачи ролик ничем не отличается от загруженного ими.

        Существование получателя проверяется по его собственной таблице:
        id специалистов и компаний живут в разных последовательностях, и
        author_id без author_type адресовал бы сразу двух разных владельцев —
        по этой же причине тип обязателен в запросе.

        Передаются только админские видео. Ролик компании или специалиста
        админ не отбирает: это чужой контент со своим кабинетом, и «передача»
        была бы способом переписать авторство задним числом.

        Файлы в S3 не переезжают: ключи завязаны на id видео, а не на автора.

        Ресинк документа обязателен — в нём лежат author_type/author_id и
        денормализованные имя с аватаром автора, то есть после смены владельца
        ролик подписан прежним именем, пока документ не переписан.
        """
        video_post = await self.repo.get_by_id_raw(video_post_id)
        if video_post is None:
            raise VideoPostNotFound(f"Видео-пост с ID {video_post_id} не найден")
        if video_post["author_type"] != "admin":
            raise ValidationError(
                "Передавать можно только видео, загруженные администратором"
            )

        if author_type == "specialist":
            exists = await self.repo.specialist_exists(author_id)
            missing = f"Специалист с ID {author_id} не найден"
        elif author_type == "company":
            exists = await self.repo.company_exists(author_id)
            missing = f"Компания с ID {author_id} не найдена"
        else:
            raise ValidationError(f"Недопустимый тип получателя: {author_type}")
        if not exists:
            raise ValidationError(missing)

        result = await self.repo.set_author(video_post_id, author_type, author_id)
        if result is None:
            raise VideoPostNotFound(f"Видео-пост с ID {video_post_id} не найден")
        logger.info(
            f"admin_transfer | video_post_id={video_post_id} "
            f"author_type={author_type} author_id={author_id}"
        )
        self._schedule_sync(video_post_id)
        # Владелец в событии — получатель: дальше ролик живёт в его кабинете, и
        # история должна начинаться у него с этой строки.
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.TRANSFERRED,
            entity_type=ActivityEntity.VIDEO_POST,
            entity_id=video_post_id,
            metadata={"author_type": author_type, "author_id": author_id},
            **_owner_kwargs(result),
        )
        return result

    async def admin_verify(self, video_post_id: int, is_verified: bool) -> dict:
        existing = await self.repo.get_by_id_raw(video_post_id)
        if existing is None:
            raise VideoPostNotFound(f"Видео-пост с ID {video_post_id} не найден")
        result = await self.repo.set_verified(video_post_id, is_verified)
        logger.info(f"admin_verify | video_post_id={video_post_id} is_verified={is_verified}")
        self._schedule_sync(video_post_id)
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.VERIFIED if is_verified else ActivityAction.UNVERIFIED,
            entity_type=ActivityEntity.VIDEO_POST,
            entity_id=video_post_id,
            **_owner_kwargs(existing),
        )
        return result

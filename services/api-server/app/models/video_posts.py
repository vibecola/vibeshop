"""DTO ленты видео-постов.

Загрузка двухшаговая: init создаёт запись и отдаёт presigned POST, клиент льёт
файл прямо в S3, confirm подтверждает загрузку. Поэтому запись успевает пожить
в состоянии pending_upload — до того, как байты вообще оказались в хранилище.
"""
from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class VideoPostStatus(str, Enum):
    PENDING_UPLOAD = "pending_upload"
    QUEUED = "queued"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


# content_type -> расширение файла в S3-ключе. Расширение выводится ОТСЮДА, а не
# из присланного клиентом filename: filename попадал бы прямо в ключ объекта, и
# доверять там произвольной строке незачем. Заодно ключи предсказуемы для воркера.
VIDEO_CONTENT_TYPE_EXTENSIONS = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/x-matroska": ".mkv",
}
ALLOWED_VIDEO_CONTENT_TYPES = set(VIDEO_CONTENT_TYPE_EXTENSIONS)


class VideoPostInitRequest(BaseModel):
    content_type: str
    title: str | None = None
    description: str | None = None


class VideoPostInitResponse(BaseModel):
    video_post_id: int
    upload_url: str
    upload_fields: dict[str, str]


class VideoPostUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    is_active: bool | None = None


class VideoPostAdminUpdate(BaseModel):
    """Правка чужого ролика модератором — только текст карточки.

    is_active сюда намеренно не входит, хотя в VideoPostUpdate он есть: это
    переключатель автора («показывать ли мой ролик»), а у модератора для того
    же результата уже есть is_verified. Два флага с одинаковым видимым
    действием, но разной семантикой («снял модератор» против «скрыл автор»)
    — и админ, дёрнувший чужой is_active, стёр бы это различие: автор увидел
    бы у себя в кабинете выключенный тумблер, которого не выключал.
    """

    title: str | None = None
    description: str | None = None


class VideoPostVerifyRequest(BaseModel):
    is_verified: bool


class VideoPostTransferRequest(BaseModel):
    """Передача админского ролика автору: смена пары (author_type, author_id).

    Тип получателя обязателен и передаётся явно: id специалистов и компаний
    приходят из разных последовательностей, и одно число без типа адресовало бы
    двух разных получателей сразу. Роль `admin` в получателях отсутствует —
    ролик и так админский, передавать его самому себе нечего.
    """

    author_type: Literal["specialist", "company"]
    author_id: int = Field(ge=1)


class VideoPostCompleteRequest(BaseModel):
    duration_seconds: int
    poster_url: str
    hls_master_url: str
    # Размеры ВЫХОДНОГО рендишна (не исходника) — из них клиент резервирует
    # место под плитку до загрузки постера. Опциональны: воркер, не доехавший
    # до этой версии, продолжает слать complete без них, и видео обязано стать
    # ready — размеры не то, ради чего стоит валить транскод.
    width: int | None = Field(default=None, gt=0, le=32767)
    height: int | None = Field(default=None, gt=0, le=32767)


class VideoPostFailRequest(BaseModel):
    error_message: str


class VideoPostHeartbeatRequest(BaseModel):
    """Продление аренды: воркер ещё жив и (опционально) продвинулся в прогрессе.

    progress_percent не обязателен — воркер может слать heartbeat чаще, чем
    успевает распарсить прогресс из stderr ffmpeg.
    """
    progress_percent: int | None = Field(default=None, ge=0, le=100)


class VideoPostResponse(BaseModel):
    id: int
    author_type: str
    author_id: int
    title: str | None
    description: str | None
    status: VideoPostStatus
    is_verified: bool
    is_active: bool
    duration_seconds: int | None
    poster_url: str | None
    # Размеры рендишна. Здесь они для ручек автора (confirm/PATCH/verify) —
    # публичная карточка живёт в Typesense и берёт их из документа.
    width: int | None = None
    height: int | None = None
    # hls_master_url наружу не отдаётся — как и source_url. Манифест выдаёт
    # только GET /video-posts/{id}/playlist, и это единственная точка, куда
    # встанет преролл или подписанные сегменты: клиент, получивший прямой адрес
    # в бакете, играл бы мимо неё, а установленные сборки чинятся только
    # принудительным обновлением.
    error_message: str | None
    progress_percent: int | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

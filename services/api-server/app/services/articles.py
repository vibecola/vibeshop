"""Бизнес-логика статей специалистов (редактор Editor.js).

Фотографии статьи лежат в S3, а строки-ссылки — в mydb.article_images.
При удалении статьи фотографии удаляются физически (и строки, и объекты в
хранилище), поэтому «висящих» файлов после удаления не остаётся.
"""

import time
from datetime import UTC, datetime

from fastapi import UploadFile

from app.clients.s3 import upload_image_stream as mb_upload_stream
from app.exceptions import ForbiddenError, NotFoundError, SpecialistNotFound, ValidationError
from app.models.activity import ActivityAction, ActivityEntity
from app.models.articles import (
    ArticleAdminCreate,
    ArticleAdminUpdate,
    ArticleCreate,
    ArticleUpdate,
)
from app.repositories.articles import ArticleRepository
from app.services.activity import record_user_activity
from app.services.file_release import schedule_release
from app.typesense.sync import (
    delete_article as ts_delete_article,
)
from app.typesense.sync import (
    fetch_and_upsert_article,
    schedule,
)
from app.utils.activity_diff import build_changes
from app.utils.article_text import blocks_text
from app.utils.logging import get_logger
from app.utils.short_code import build_share_url

logger = get_logger("services.articles")

_ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}
_MAX_IMAGE_SIZE = 10 * 1024 * 1024  # 10 МБ
_IMAGE_BUCKET = "articles"
_MAX_IMAGES_PER_ARTICLE = 60
_MAX_ARTICLES_PER_SPECIALIST = 200
# Средняя скорость чтения, слов в минуту
_WORDS_PER_MINUTE = 160


class ArticleNotFound(NotFoundError):
    """Статья не найдена"""

    pass


# Разбор блоков вынесен в app/utils/article_text.py: тем же текстом меряется
# глубина дочитывания (app/services/article_reads.py), и считать его двумя
# разными правилами нельзя — числитель и знаменатель одной дроби.
_blocks_text = blocks_text


def _profile_refs(content: dict | None) -> list[dict]:
    """
    Все ссылки на участников платформы в блоках статьи.

    Это блок «Специалист или компания» (profileRef) и наследная привязка у
    фото (image.ref) — обе рисуются одной карточкой, обе должны показывать
    актуальный профиль. Возвращаются сами словари блоков: их правит на месте
    _hydrate_profile_refs.
    """
    refs: list[dict] = []
    for block in (content or {}).get("blocks") or []:
        data = block.get("data")
        if not isinstance(data, dict):
            continue
        if block.get("type") == "profileRef":
            refs.append(data)
        elif isinstance(data.get("ref"), dict):
            refs.append(data["ref"])
    return _linked(refs)


def _ref_kind(ref: dict) -> str:
    return "company" if ref.get("kind") == "company" else "specialist"


def _linked(refs: list[dict]) -> list[dict]:
    """Оставить только те карточки, где стоит числовой id объекта площадки."""
    return [ref for ref in refs if str(ref.get("id") or "").strip().isdigit()]


def _catalog_refs(content: dict | None) -> tuple[list[dict], list[dict], list[dict]]:
    """
    Карточки каталога в блоках: (товары, подборки товаров, проекты).

    Товары возвращаются одним списком — и одиночные, и позиции подборок:
    поля у них одинаковые, обновляются они одинаково. Сами подборки нужны
    отдельно, чтобы после обновления выкинуть из них исчезнувшие позиции.
    """
    products: list[dict] = []
    sets: list[dict] = []
    projects: list[dict] = []
    for block in (content or {}).get("blocks") or []:
        data = block.get("data")
        if not isinstance(data, dict):
            continue
        if block.get("type") == "product":
            products.append(data)
        elif block.get("type") == "productSet":
            items = data.get("items")
            if isinstance(items, list):
                sets.append(data)
                products.extend(item for item in items if isinstance(item, dict))
        elif block.get("type") == "projectRef":
            projects.append(data)
    return _linked(products), sets, _linked(projects)


# Тип проекта в подписи карточки. Названия те же, что в кабинете
# (admin-all-projects.js), незнакомый тип пишем как есть.
_PROJECT_TYPE_LABELS = {
    "design_project": "Дизайн-проект",
    "architectural_solution": "Архитектурное решение",
    "landscape_project": "Ландшафтный проект",
}


def _project_meta(brief: dict) -> str:
    """Подпись проекта: тип и число товаров, через « · » — как в редакторе."""
    parts = [_PROJECT_TYPE_LABELS.get(brief.get("type") or "", brief.get("type") or "")]
    count = int(brief.get("product_count") or 0)
    if count:
        parts.append(f"{count} товаров")
    return " · ".join(part for part in parts if part)


def _price(value) -> float | int | None:
    """Цена в блоке — число или null; целую показываем без дробной части."""
    if value is None:
        return None
    number = float(value)
    return int(number) if number.is_integer() else number


def _reading_minutes(title: str, content: dict | None) -> int:
    """Время чтения в минутах (минимум 1, если текст вообще есть)."""
    words = len(f"{title} {_blocks_text(content)}".split())
    if not words:
        return 0
    return max(1, round(words / _WORDS_PER_MINUTE))


class ArticleService:
    def __init__(self, repo: ArticleRepository):
        self.repo = repo

    # -------------------------------------------------------------------------
    # Внутренние помощники
    # -------------------------------------------------------------------------

    async def _hydrate_profile_refs(self, article: dict) -> dict:
        """
        Подставить в упоминания живые имя, роль и снимок профиля.

        Статья держит id участника, а не его карточку: сменил специалист
        аватар или специализацию — статьи показывают новое, ничего не
        переписывая. Профиль скрыт или удалён — снимаем ссылку, чтобы
        карточка не вела в никуда; последнее известное имя остаётся, и
        упоминание выглядит как ручное.

        Ошибка запроса не должна ронять чтение статьи — тогда останутся
        значения, сохранённые в блоке.
        """
        refs = _profile_refs(article.get("content"))
        if not refs:
            return article

        specialist_ids = sorted({int(r["id"]) for r in refs if _ref_kind(r) == "specialist"})
        company_ids = sorted({int(r["id"]) for r in refs if _ref_kind(r) == "company"})
        try:
            briefs = await self.repo.get_profile_briefs(specialist_ids, company_ids)
        except Exception as e:
            logger.warning(f"_hydrate_profile_refs | article_id={article.get('id')} err={e}")
            return article

        for ref in refs:
            brief = briefs.get((_ref_kind(ref), int(ref["id"])))
            if brief is None:
                ref.pop("id", None)
                ref.pop("kind", None)
                continue
            ref["name"] = brief["name"]
            # photoCustom / noteCustom — автор поставил в карточку свой кадр
            # (портрет со съёмки) или свою подпись («главный архитектор бюро»
            # из журнала вместо списка специализаций). Это принадлежит статье,
            # и профиль его не перебивает.
            if not ref.get("noteCustom"):
                ref["note"] = brief["note"]
            if not ref.get("photoCustom"):
                ref["photo"] = brief["photo"]
        return article

    async def _hydrate_catalog_refs(self, article: dict) -> dict:
        """
        Обновить карточки товаров и проектов по их id.

        Цена, название, магазин и снимок берутся из каталога на момент чтения,
        а не с момента вставки: подешевел товар — статья показывает новую цену.
        Товара или проекта больше нет в публичном доступе — карточка гаснет
        (позиция уходит из подборки), чтобы читатель не жал на ссылку в никуда.
        """
        products, sets, projects = _catalog_refs(article.get("content"))
        if not products and not projects:
            return article

        try:
            product_briefs = await self.repo.get_product_briefs(
                sorted({int(p["id"]) for p in products})
            )
            project_briefs = await self.repo.get_project_briefs(
                sorted({int(p["id"]) for p in projects})
            )
        except Exception as e:
            logger.warning(f"_hydrate_catalog_refs | article_id={article.get('id')} err={e}")
            return article

        for ref in products:
            brief = product_briefs.get(int(ref["id"]))
            if brief is None:
                ref["id"] = ""
                continue
            ref["name"] = brief["name"]
            ref["company_name"] = brief["company_name"]
            ref["price"] = _price(brief["price"])
            # Витрина без скидки компании (промокод БЛАГО, NEC-612): ключи скидки
            # из сохранённого блока не должны доезжать до клиента.
            for key in ("company_discount_percent", "price_before_company_discount", "company_discount_ends_at"):
                ref.pop(key, None)
            ref["photo"] = brief["photo"]

        for data in sets:
            data["items"] = [
                item
                for item in data["items"]
                if isinstance(item, dict) and str(item.get("id") or "").strip()
            ]

        for ref in projects:
            brief = project_briefs.get(int(ref["id"]))
            if brief is None:
                ref["id"] = ""
                continue
            ref["name"] = brief["name"]
            ref["meta"] = _project_meta(brief)
            ref["cover"] = brief["cover"]

        return article

    async def _hydrate_refs(self, article: dict) -> dict:
        """
        Оживить в статье все ссылки на объекты площадки.

        Блоки хранят id, а не карточку: имя, снимок и цену подставляет чтение,
        поэтому правки в профиле и каталоге видны в статьях сразу.
        """
        await self._hydrate_profile_refs(article)
        return await self._hydrate_catalog_refs(article)

    async def _resolve_specialist(self, user_id: int) -> dict:
        specialist = await self.repo.get_specialist_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста не найдена")
        return specialist

    async def _get_own_article(self, user_id: int, article_id: int) -> tuple[dict, dict]:
        """Вернуть (специалист, статья), проверив владение. Иначе — исключение."""
        specialist = await self._resolve_specialist(user_id)
        article = await self.repo.get_by_id(article_id)
        if article is None:
            raise ArticleNotFound(f"Статья с ID {article_id} не найдена")
        if article["specialist_id"] != specialist["id"]:
            raise ForbiddenError("Статья принадлежит другому специалисту")
        return specialist, article

    @staticmethod
    def _check_publishable(article: dict) -> None:
        """Требования к публикации: заголовок, обложка и непустое содержание."""
        missing: list[str] = []
        if not (article.get("title") or "").strip():
            missing.append("заголовок")
        if article.get("created_by_admin") and not (article.get("author_name") or "").strip():
            missing.append("имя автора")
        if not article.get("cover_image_id"):
            missing.append("обложку")
        content = article.get("content") or {}
        blocks = content.get("blocks") or []
        has_content = any(
            block.get("type") != "paragraph"
            or ((block.get("data") or {}).get("text") or "").strip()
            for block in blocks
        )
        if not has_content:
            missing.append("содержание статьи")
        if missing:
            raise ValidationError(
                "Чтобы опубликовать статью, заполните: " + ", ".join(missing) + "."
            )

    # -------------------------------------------------------------------------
    # Статьи специалиста
    # -------------------------------------------------------------------------

    def _schedule_typesense_sync(self, article_id: int) -> None:
        schedule(fetch_and_upsert_article(self.repo.pool, article_id))

    async def get_my_article(self, user_id: int, article_id: int) -> dict:
        _, article = await self._get_own_article(user_id, article_id)
        article["share_url"] = build_share_url("article", article_id)
        return await self._hydrate_refs(article)

    async def create_my_article(self, user_id: int, data: ArticleCreate) -> dict:
        specialist = await self._resolve_specialist(user_id)

        total = await self.repo.count_by_specialist(specialist["id"])
        if total >= _MAX_ARTICLES_PER_SPECIALIST:
            raise ValidationError(f"Достигнут лимит в {_MAX_ARTICLES_PER_SPECIALIST} статей")

        content = data.content or {"blocks": []}
        if data.is_published:
            self._check_publishable(
                {
                    "title": data.title,
                    "cover_image_id": data.cover_image_id,
                    "content": content,
                }
            )

        article = await self.repo.create(
            specialist_id=specialist["id"],
            data={
                "title": data.title,
                "excerpt": data.excerpt,
                "content": content,
                "is_published": data.is_published,
                "reading_minutes": _reading_minutes(data.title, content),
            },
        )
        logger.info(
            f"create_my_article | specialist_id={specialist['id']} article_id={article['id']}"
        )
        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.CREATED,
            entity_type=ActivityEntity.ARTICLE,
            entity_id=article["id"],
            specialist_id=specialist["id"],
        )
        self._schedule_typesense_sync(article["id"])
        article["share_url"] = build_share_url("article", article["id"])
        return article

    async def update_my_article(self, user_id: int, article_id: int, data: ArticleUpdate) -> dict:
        _, article = await self._get_own_article(user_id, article_id)

        provided = data.model_fields_set
        fields: dict = {}

        if "title" in provided:
            fields["title"] = data.title or ""
        if "excerpt" in provided:
            fields["excerpt"] = data.excerpt or ""
        if "content" in provided:
            fields["content"] = data.content or {"blocks": []}
        if "cover_image_id" in provided:
            if data.cover_image_id is not None:
                image = await self.repo.get_image(data.cover_image_id)
                if image is None or image["article_id"] != article_id:
                    raise ValidationError(
                        f"Изображение с ID {data.cover_image_id} не принадлежит статье"
                    )
            fields["cover_image_id"] = data.cover_image_id

        if "title" in fields or "content" in fields:
            fields["reading_minutes"] = _reading_minutes(
                fields.get("title", article["title"]),
                fields.get("content", article["content"]),
            )

        if "is_published" in provided and data.is_published != article["is_published"]:
            if data.is_published:
                merged = {**article, **fields}
                self._check_publishable(merged)
                fields["is_published"] = True
                fields["published_at"] = article["published_at"] or datetime.now(UTC)
            else:
                fields["is_published"] = False
                fields["published_at"] = None

        updated = await self.repo.update(article_id, fields, mark_manual=True)
        if updated is None:
            raise ArticleNotFound(f"Статья с ID {article_id} не найдена")
        logger.info(f"update_my_article | article_id={article_id} fields={list(fields)}")
        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.ARTICLE,
            entity_id=article_id,
            specialist_id=article.get("specialist_id"),
            metadata=build_changes(fields, entity=ActivityEntity.ARTICLE, before=article),
        )
        self._schedule_typesense_sync(article_id)
        updated["share_url"] = build_share_url("article", article_id)
        return await self._hydrate_refs(updated)

    def _release_images(self, images: list[dict]) -> None:
        """Отдать файлы удалённых фото на освобождение (services/file_release.py)."""
        urls = [url for image in images for url in (image.get("image_url"), image.get("thumbnail_url"))]
        schedule_release(self.repo.pool, *urls)

    async def delete_my_article(self, user_id: int, article_id: int) -> None:
        """
        Мягко удалить статью и её фотографии.

        Строки фото удаляются сразу, файлы уходят из бакета, если они больше
        ничьи: ключи адресуются содержимым, и то же фото может стоять в другой
        статье (см. services/file_release.py).
        """
        _, article = await self._get_own_article(user_id, article_id)

        images = await self.repo.list_images(article_id)
        deleted = await self.repo.soft_delete(article_id)
        if not deleted:
            raise ArticleNotFound(f"Статья с ID {article_id} не найдена")

        await self.repo.delete_images_of_article(article_id)
        self._release_images(images)

        logger.info(f"delete_my_article | article_id={article_id} images_removed={len(images)}")
        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.ARTICLE,
            entity_id=article_id,
            specialist_id=article.get("specialist_id"),
        )
        schedule(ts_delete_article(article_id))

    # -------------------------------------------------------------------------
    # Администрирование статей
    # -------------------------------------------------------------------------

    async def get_admin_article(self, article_id: int) -> dict:
        article = await self.repo.get_by_id(article_id)
        if article is None:
            raise ArticleNotFound(f"Статья с ID {article_id} не найдена")
        article["share_url"] = build_share_url("article", article_id)
        return await self._hydrate_refs(article)

    async def create_admin_article(self, actor_user_id: int, data: ArticleAdminCreate) -> dict:
        content = data.content or {"blocks": []}
        author_name = data.author_name.strip()
        if not author_name:
            raise ValidationError("Укажите имя автора статьи")
        if data.is_published:
            self._check_publishable(
                {
                    "title": data.title,
                    "author_name": author_name,
                    "created_by_admin": True,
                    "cover_image_id": data.cover_image_id,
                    "content": content,
                }
            )

        article = await self.repo.create(
            specialist_id=data.specialist_id,
            data={
                "author_name": author_name,
                "created_by_admin": True,
                "title": data.title,
                "excerpt": data.excerpt,
                "content": content,
                "is_published": data.is_published,
                "reading_minutes": _reading_minutes(data.title, content),
            },
        )
        await record_user_activity(
            self.repo.pool,
            actor_user_id=actor_user_id,
            action=ActivityAction.CREATED,
            entity_type=ActivityEntity.ARTICLE,
            entity_id=article["id"],
            specialist_id=data.specialist_id,
        )
        self._schedule_typesense_sync(article["id"])
        article["share_url"] = build_share_url("article", article["id"])
        return article

    async def update_admin_article(
        self, actor_user_id: int, article_id: int, data: ArticleAdminUpdate
    ) -> dict:
        article = await self.get_admin_article(article_id)
        provided = data.model_fields_set
        fields: dict = {}

        if "title" in provided:
            fields["title"] = data.title or ""
        if "excerpt" in provided:
            fields["excerpt"] = data.excerpt or ""
        if "content" in provided:
            fields["content"] = data.content or {"blocks": []}
        if "author_name" in provided:
            author_name = (data.author_name or "").strip()
            if not author_name:
                raise ValidationError("Укажите имя автора статьи")
            fields["author_name"] = author_name
        if "specialist_id" in provided:
            fields["specialist_id"] = data.specialist_id
        if "cover_image_id" in provided:
            if data.cover_image_id is not None:
                image = await self.repo.get_image(data.cover_image_id)
                if image is None or image["article_id"] != article_id:
                    raise ValidationError(
                        f"Изображение с ID {data.cover_image_id} не принадлежит статье"
                    )
            fields["cover_image_id"] = data.cover_image_id

        if "title" in fields or "content" in fields:
            fields["reading_minutes"] = _reading_minutes(
                fields.get("title", article["title"]),
                fields.get("content", article["content"]),
            )

        if "is_published" in provided and data.is_published != article["is_published"]:
            if data.is_published:
                self._check_publishable({**article, **fields})
                fields["is_published"] = True
                fields["published_at"] = article["published_at"] or datetime.now(UTC)
            else:
                fields["is_published"] = False
                fields["published_at"] = None

        updated = await self.repo.update(article_id, fields)
        if updated is None:
            raise ArticleNotFound(f"Статья с ID {article_id} не найдена")
        await record_user_activity(
            self.repo.pool,
            actor_user_id=actor_user_id,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.ARTICLE,
            entity_id=article_id,
            specialist_id=article.get("specialist_id"),
            metadata=build_changes(fields, entity=ActivityEntity.ARTICLE, before=article),
        )
        self._schedule_typesense_sync(article_id)
        updated["share_url"] = build_share_url("article", article_id)
        return await self._hydrate_refs(updated)

    async def transfer_admin_article(
        self, actor_user_id: int, article_id: int, specialist_id: int
    ) -> dict:
        """Передать админскую статью специалисту — целиком, вместе с владением.

        Статья перестаёт быть админской (created_by_admin=false): она уходит из
        админского списка (он фильтруется по этому флагу) и появляется в
        кабинете специалиста, который дальше правит и публикует её сам, как
        свою. Обратной ручки нет — вернуть статью в редакцию можно только
        руками в БД, поэтому передача подтверждается в интерфейсе.

        author_name снимается: он существует ровно для админских статей, у
        которых нет специалиста-автора. Оставленный, он подписывал бы статью
        чужим именем поверх профиля нового владельца.

        Лимит статей получателя проверяется здесь же — иначе передачей можно
        было бы обойти ограничение, которое действует при создании.

        Оговорка про видимость: публичность админской статьи держится на её
        author_name, а обычной — на профиле специалиста (article_is_public).
        Поэтому опубликованная статья, переданная непроверенному или скрытому
        специалисту, уходит из публичного поиска до тех пор, пока его профиль
        не пройдёт модерацию. Передачу это не отменяет — админка предупреждает
        об этом в момент выбора получателя.
        """
        article = await self.get_admin_article(article_id)
        if not article.get("created_by_admin"):
            raise ValidationError("Передавать можно только статьи, созданные администратором")

        specialist = await self.repo.get_specialist_by_id(specialist_id)
        if specialist is None:
            raise ValidationError(f"Специалист с ID {specialist_id} не найден")

        total = await self.repo.count_by_specialist(specialist_id)
        if total >= _MAX_ARTICLES_PER_SPECIALIST:
            raise ValidationError(
                f"У специалиста уже {total} статей — достигнут лимит "
                f"в {_MAX_ARTICLES_PER_SPECIALIST}"
            )

        updated = await self.repo.update(
            article_id,
            {
                "specialist_id": specialist_id,
                "created_by_admin": False,
                "author_name": None,
            },
        )
        if updated is None:
            raise ArticleNotFound(f"Статья с ID {article_id} не найдена")

        logger.info(
            f"transfer_admin_article | article_id={article_id} specialist_id={specialist_id}"
        )
        await record_user_activity(
            self.repo.pool,
            actor_user_id=actor_user_id,
            action=ActivityAction.TRANSFERRED,
            entity_type=ActivityEntity.ARTICLE,
            entity_id=article_id,
            specialist_id=specialist_id,
            metadata={"specialist_id": specialist_id},
        )
        self._schedule_typesense_sync(article_id)
        updated["share_url"] = build_share_url("article", article_id)
        return await self._hydrate_refs(updated)

    async def delete_admin_article(self, actor_user_id: int, article_id: int) -> None:
        article = await self.get_admin_article(article_id)
        images = await self.repo.list_images(article_id)
        if not await self.repo.soft_delete(article_id):
            raise ArticleNotFound(f"Статья с ID {article_id} не найдена")
        await self.repo.delete_images_of_article(article_id)
        self._release_images(images)
        await record_user_activity(
            self.repo.pool,
            actor_user_id=actor_user_id,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.ARTICLE,
            entity_id=article_id,
            specialist_id=article.get("specialist_id"),
        )
        schedule(ts_delete_article(article_id))

    async def upload_admin_image(self, article_id: int, file: UploadFile) -> dict:
        await self.get_admin_article(article_id)
        content_type = file.content_type or "image/jpeg"
        if content_type not in _ALLOWED_CONTENT_TYPES:
            raise ValidationError(
                f"Недопустимый тип файла: {content_type}. Разрешены: JPEG, PNG, WebP"
            )
        existing = await self.repo.list_images(article_id)
        if len(existing) >= _MAX_IMAGES_PER_ARTICLE:
            raise ValidationError(
                f"Нельзя загрузить более {_MAX_IMAGES_PER_ARTICLE} фотографий в одну статью"
            )
        ext = (file.filename or "image.jpg").rsplit(".", 1)[-1].lower()
        filename = f"article_{article_id}_{int(time.time() * 1000)}.{ext}"
        mb_result = await mb_upload_stream(
            file=file,
            filename=filename,
            bucket=_IMAGE_BUCKET,
            content_type=content_type,
            max_size=_MAX_IMAGE_SIZE,
            generate_thumbnail=True,
        )
        image_url = mb_result["public_url"]
        thumbnail_url = mb_result["variants"].get("thumbnail", image_url)
        # Не записалось — файл на освобождение, а не под удаление: загрузка
        # могла попасть в объект, который уже стоит в другой статье.
        try:
            return await self.repo.add_image(article_id, image_url, thumbnail_url)
        except Exception:
            schedule_release(self.repo.pool, image_url, thumbnail_url)
            raise

    async def delete_admin_image(self, article_id: int, image_id: int) -> None:
        await self.get_admin_article(article_id)
        image = await self.repo.get_image(image_id)
        if image is None or image["article_id"] != article_id:
            raise ValidationError(f"Изображение с ID {image_id} не найдено в статье {article_id}")
        await self.repo.delete_image(image_id)
        self._release_images([image])

    # -------------------------------------------------------------------------
    # Фотографии
    # -------------------------------------------------------------------------

    async def upload_image(self, user_id: int, article_id: int, file: UploadFile) -> dict:
        """Загрузить фото статьи в S3 и зарегистрировать его за статьёй."""
        _, article = await self._get_own_article(user_id, article_id)

        content_type = file.content_type or "image/jpeg"
        if content_type not in _ALLOWED_CONTENT_TYPES:
            raise ValidationError(
                f"Недопустимый тип файла: {content_type}. Разрешены: JPEG, PNG, WebP"
            )

        existing = await self.repo.list_images(article_id)
        if len(existing) >= _MAX_IMAGES_PER_ARTICLE:
            raise ValidationError(
                f"Нельзя загрузить более {_MAX_IMAGES_PER_ARTICLE} фотографий в одну статью"
            )

        ext = (file.filename or "image.jpg").rsplit(".", 1)[-1].lower()
        filename = f"article_{article_id}_{int(time.time() * 1000)}.{ext}"

        mb_result = await mb_upload_stream(
            file=file,
            filename=filename,
            bucket=_IMAGE_BUCKET,
            content_type=content_type,
            max_size=_MAX_IMAGE_SIZE,
            generate_thumbnail=True,
        )

        image_url = mb_result["public_url"]
        thumbnail_url = mb_result["variants"].get("thumbnail", image_url)
        try:
            image = await self.repo.add_image(article_id, image_url, thumbnail_url)
        except Exception:
            schedule_release(self.repo.pool, image_url, thumbnail_url)
            raise
        await self.repo.mark_manual_edit(article_id)

        logger.info(f"upload_image | article_id={article_id} image_id={image['id']}")
        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.IMAGE_ADDED,
            entity_type=ActivityEntity.ARTICLE,
            entity_id=article_id,
            metadata={"image_id": image["id"]},
        )
        return image

    async def delete_image(self, user_id: int, article_id: int, image_id: int) -> None:
        """Удалить фото статьи. Файл уходит из бакета, если он больше ничей."""
        await self._get_own_article(user_id, article_id)

        image = await self.repo.get_image(image_id)
        if image is None or image["article_id"] != article_id:
            raise ValidationError(f"Изображение с ID {image_id} не найдено в статье {article_id}")

        await self.repo.delete_image(image_id)
        self._release_images([image])
        await self.repo.mark_manual_edit(article_id)
        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.IMAGE_REMOVED,
            entity_type=ActivityEntity.ARTICLE,
            entity_id=article_id,
            metadata={"image_id": image_id},
        )
        logger.info(f"delete_image | article_id={article_id} image_id={image_id}")

    # -------------------------------------------------------------------------
    # Публичное чтение
    # -------------------------------------------------------------------------

    async def get_published_article(self, article_id: int) -> dict:
        article = await self.repo.get_published(article_id)
        if article is None:
            raise ArticleNotFound(f"Статья с ID {article_id} не найдена")
        if article.get("created_by_admin"):
            article["specialist_name"] = article.get("author_name")
        await self.repo.increment_views(article_id)
        article["views_count"] += 1
        article["share_url"] = build_share_url("article", article_id)
        return await self._hydrate_refs(article)

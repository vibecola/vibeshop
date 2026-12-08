"""
Единая точка входа для вычисления поля is_public в документах Typesense.

is_public — финальный булев флаг видимости для публичного поиска.
Scoped Key содержит встроенный filter_by: is_public:true.

Логика по коллекциям:
- products:    is_published AND comp_is_published AND is_verified (компания) AND есть категория AND category_is_verified
- specialists: is_active AND is_published AND is_verified (специалист верифицирован)
- projects:    is_active AND is_published AND specialist_is_verified AND specialist_is_published
- articles:    is_published AND specialist_is_verified AND specialist_is_published
- catalog:     is_verified (неверифицированные категории скрыты; комнаты считаются всегда верифицированными)
- companies:   is_published AND is_verified
- video_posts: status == 'ready' AND is_verified AND is_active
"""


def product_is_public(row: dict) -> bool:
    """Товар виден, если он опубликован, профиль компании открыт, компания
    верифицирована, у него есть категория и она верифицирована.

    Категория проверяется явно: товар несопоставленной папки лежит в индексе
    (его видит компания), и держать его вне витрины на том, что
    `category_is_verified` у NULL — ложь, было бы случайностью.
    """
    return (
        bool(row["is_published"])
        and bool(row.get("comp_is_published", True))
        and bool(row.get("is_verified", False))
        and row.get("category_id") is not None
        and bool(row.get("category_is_verified", True))
    )


def specialist_is_public(row: dict) -> bool:
    """Специалист виден если активен, опубликован и верифицирован."""
    return (
        bool(row["is_active"])
        and bool(row.get("is_published", True))
        and bool(row.get("is_verified", False))
    )


def project_is_public(row: dict) -> bool:
    """Проверить публичность проекта специалиста или платформенного интерьера."""
    if not bool(row["is_active"]) or not bool(row.get("is_published", False)):
        return False
    if bool(row.get("created_by_admin", False)):
        return True
    return bool(row.get("specialist_is_verified", False)) and bool(
        row.get("specialist_is_published", True)
    )

def article_is_public(row: dict) -> bool:
    """Опубликованная админская статья публична и без профиля специалиста."""
    if not bool(row.get("is_published", False)):
        return False
    if bool(row.get("created_by_admin", False)):
        return bool((row.get("author_name") or "").strip())
    return bool(row.get("specialist_is_verified", False)) and bool(
        row.get("specialist_is_published", True)
    )


def catalog_is_public(row: dict) -> bool:
    """Категория видима в публичном поиске если верифицирована.
    Комнаты (без is_verified) считаются всегда публичными."""
    return bool(row.get("is_verified", True))


def company_is_public(row: dict) -> bool:
    """Компания видна в публичном поиске если опубликована и верифицирована."""
    return bool(row.get("is_published", False)) and bool(row.get("is_verified", False))


def video_post_is_public(row: dict) -> bool:
    """Видео-пост виден если готов, промодерирован и не снят с публикации.

    Единственная коллекция, где в видимость входит статус обработки — без
    готового HLS (status != 'ready') показывать нечего, даже если пост уже
    прошёл модерацию.
    """
    return (
        row.get("status") == "ready"
        and bool(row.get("is_verified", False))
        and bool(row.get("is_active", False))
    )

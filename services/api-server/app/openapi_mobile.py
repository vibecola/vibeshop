"""Урезанная OpenAPI-спека для разработчика мобильного приложения.

Полная спека приложения непригодна для передачи наружу сразу по трём причинам:
`build_v1()` смонтирован дважды (`/api/v1` и `/api`), поэтому половина из ~950
операций — дубли одного и того же роутера; в ней лежит весь админский контур; и
под тем же `/api/v1` живёт веб-кабинет — те же роутеры обслуживают оба контура,
потому что версия прибита только ради установленных сборок мобилки.

Поэтому отбор здесь — белый список операций (`_MOBILE_SUBTREES` +
`_MOBILE_OPERATIONS`), а не вычитание `admin`/`internal`. Вычитание пропускало
и кабинет (тикеты поддержки, импорт прайсов, cookie-сессии сайта), и модерацию
на публично выглядящих путях: `POST /companies/{id}/verify`,
`PUT /companies/priority`, `DELETE /users/{id}/hard` — «/admin» в них нет.
Схемы подрезаются транзитивно до реально достижимых.

Ручка (`MOBILE_OPENAPI_PATH`) намеренно работает при любом `ENV`, в отличие от
штатных `docs_url`/`openapi_url`, выключенных в проде: смысл в том и есть —
получить спеку с боевого стенда. Защита у неё ровно та же, что у соседнего
Swagger, и она снаружи приложения: `location /ghyenfgfk/` в nginx закрыт
allow-list'ом (LAN/VPN + пара адресов). Поэтому путь обязан лежать внутри этого
префикса — вне его та же ручка отдала бы карту API в интернет.
"""

import json
import re

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.config import settings

# Внутри /ghyenfgfk/ — префикса, закрытого allow-list'ом nginx. Менять путь можно
# только вместе с локацией в services/nginx/default.conf.
MOBILE_OPENAPI_PATH = "/ghyenfgfk/openapi-mobile.json"

# Приложение ходит только в зафиксированную версию: установленная сборка навсегда
# остаётся на своём префиксе. Фильтр по нему заодно снимает дубли — `/api/**` это
# тот же build_v1(), смонтированный вторично.
_KEEP_PREFIX = "/api/v1"

# Второй рубеж поверх белого списка: поддеревья ниже мобильные целиком, но внутри
# /mobile/ живёт ещё и админская настройка фотогенерации.
_DROP_SEGMENTS = ("/admin", "/internal")

# Поддеревья, мобильные по построению: отдельный контур, в который веб-кабинет не
# ходит вовсе. Новая ручка внутри них появляется в спеке сама — это правильно,
# другого потребителя у них нет.
_MOBILE_SUBTREES = (
    "/mobile/",     # сессия приложения, обратная связь, фотогенерация
    "/customer/",   # аккаунт покупателя: профиль, заказы, баланс
    "/analytics/",  # приём событий (HMAC-подпись мобильного контура)
)

# Изъятия из поддеревьев. Загрузка картинок стилей лежит в мобильном роутере
# (стили — его домен), но это админская операция, и права она проверяет
# `security.check_admin()` в теле функции, а не зависимостью, — снаружи такую
# ручку не отличить от пользовательской. Сторож в
# `tests/test_openapi_mobile.py` ловит появление новых по зависимостям и по
# вызову check_admin, чтобы список не пришлось помнить наизусть.
_SUBTREE_EXCEPTIONS = frozenset({
    "/mobile/photo-generation/styles/{style_id}/image",
    "/mobile/photo-generation/facade-styles/{style_id}/image",
    "/mobile/photo-generation/building-types/{building_type_id}/image",
})

# Всё остальное — поимённо. Белый список, а не чёрный, потому что build_v1()
# смонтирован дважды и обслуживает оба контура сразу: под /api/v1 лежит весь
# веб-кабинет (тикеты, импорт прайсов, cookie-сессии сайта) и модерация на
# публично выглядящих путях (POST /companies/{id}/verify, PUT /companies/priority,
# DELETE /users/{id}/hard) — ни «/admin», ни «/internal» в них нет, и чёрный
# список их не ловит. Цена белого: новая мобильная ручка не появится здесь сама.
# Так и задумано — «подрядчик не нашёл ручку» он скажет сразу, а утёкшую карту
# кабинета не заметит никто.
#
# Фильтруем операции, а не пути: GET /rooms/ читает приложение, POST /rooms/ —
# админка, а путь у них один.
_MOBILE_OPERATIONS: dict[str, frozenset[str]] = {
    # Версия приложения и юридические документы
    "/app/version": frozenset({"GET"}),
    "/legal/{document}": frozenset({"GET"}),
    # Справочники
    "/cities/": frozenset({"GET"}),
    "/cities/resolve": frozenset({"POST"}),
    "/categories": frozenset({"GET"}),
    "/categories/{category_id}": frozenset({"GET"}),
    "/categories/{category_id}/filters": frozenset({"GET"}),
    "/rooms/": frozenset({"GET"}),
    "/rooms/{room_id}": frozenset({"GET"}),
    "/rooms/{room_id}/categories": frozenset({"GET"}),
    "/specializations/": frozenset({"GET"}),
    "/project-attribute-types/": frozenset({"GET"}),
    # Карточки объектов. Читаются по id или share-коду ({*_ref}); соседние пути
    # с {*_id} — это редактирование из кабинета, и их здесь нет.
    "/products/{product_ref}": frozenset({"GET"}),
    "/product-groups/{product_id}": frozenset({"GET"}),
    "/product-groups/{product_id}/variation-attributes": frozenset({"GET"}),
    # Лента товаров с серверным ранжированием (docs/mobile-products-feed-api.md)
    "/products/feed": frozenset({"GET"}),
    # Общий поиск экрана приложения, товары с мозаикой компаний — его ветка
    # (docs/mobile-search-api.md, docs/mobile-products-search-api.md)
    "/search": frozenset({"POST"}),
    # Лента проектов с серверным ранжированием (docs/mobile-projects-feed-api.md)
    "/projects/feed": frozenset({"GET"}),
    "/projects/{project_ref}": frozenset({"GET"}),
    "/articles/{article_ref}": frozenset({"GET"}),
    "/companies": frozenset({"GET"}),
    "/companies/{company_ref}": frozenset({"GET"}),
    "/companies/{company_id}/branches/nearby": frozenset({"GET"}),
    # Услуги компании: подписи и экран одной услуги по ссылке
    # (docs/mobile-company-services-api.md); кабинетные /companies/*/services — не сюда
    "/company-services/meta": frozenset({"GET"}),
    "/company-services/{service_ref}": frozenset({"GET"}),
    "/specialists/": frozenset({"GET"}),
    "/specialists/{specialist_ref}": frozenset({"GET"}),
    # Плеер: единственный вход к манифесту (307 на hls_master_url)
    "/video-posts/{video_post_ref}/playlist": frozenset({"GET"}),
    # Остальной поиск идёт в Typesense напрямую, у нас — ключ, время для подписи и логи
    "/search/key": frozenset({"GET"}),
    "/search/time": frozenset({"GET"}),
    "/search/attr-labels": frozenset({"GET"}),
    "/search/log": frozenset({"POST"}),
    # Поиск по фото
    "/visual/search": frozenset({"POST"}),
}

_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})


def is_mobile_operation(path: str, method: str) -> bool:
    """Входит ли операция в контур мобильного приложения."""
    if not path.startswith(_KEEP_PREFIX + "/"):
        return False
    rest = path[len(_KEEP_PREFIX):]
    if any(segment in rest for segment in _DROP_SEGMENTS):
        return False
    if rest.startswith(_MOBILE_SUBTREES):
        return rest not in _SUBTREE_EXCEPTIONS
    return method.upper() in _MOBILE_OPERATIONS.get(rest, frozenset())


def _filter_paths(spec_paths: dict) -> dict:
    """Оставляет только мобильные операции; путь без операций выбрасывается."""
    kept: dict = {}
    for path, item in spec_paths.items():
        operations = {
            method: operation
            for method, operation in item.items()
            if method.lower() in _METHODS and is_mobile_operation(path, method)
        }
        if not operations:
            continue
        shared = {k: v for k, v in item.items() if k.lower() not in _METHODS}
        kept[path] = {**shared, **operations}
    return kept


_REF_RE = re.compile(r"#/components/schemas/([^\"/]+)")

# Спека собирается из статичных объектов роутеров и за время жизни процесса не
# меняется, а обход схем не бесплатен — считаем один раз.
_cache: dict | None = None


def _reachable_schemas(spec: dict, paths: dict) -> dict:
    """Транзитивно собирает схемы, достижимые из оставленных путей.

    Без этого в выдаче осталась бы вся модельная база приложения, включая
    админские DTO, — пути мы отфильтровали, а `components` нет.
    """
    schemas = spec.get("components", {}).get("schemas", {})
    used: set[str] = set()
    frontier = set(_REF_RE.findall(json.dumps(paths, ensure_ascii=False)))
    while frontier:
        name = frontier.pop()
        if name in used or name not in schemas:
            continue
        used.add(name)
        frontier |= set(
            _REF_RE.findall(json.dumps(schemas[name], ensure_ascii=False))
        )
    return {name: schemas[name] for name in sorted(used)}


def build_mobile_openapi(app: FastAPI) -> dict:
    """Возвращает спеку мобильного контура. Результат кэшируется на процесс."""
    global _cache
    if _cache is not None:
        return _cache

    spec = app.openapi()
    paths = _filter_paths(spec["paths"])

    _cache = {
        **spec,
        "info": {
            **spec.get("info", {}),
            "title": "Благоустрой — мобильное API",
            "description": (
                "Контур, в который ходит мобильное приложение: /api/v1/**. "
                "Админские и service-to-service ручки в эту спеку не входят."
            ),
        },
        # Базовый адрес прод-стенда, чтобы сгенерированный клиент был рабочим
        # без ручной правки.
        "servers": [{"url": settings.SITE_URL}],
        "paths": paths,
        "components": {
            **spec.get("components", {}),
            "schemas": _reachable_schemas(spec, paths),
        },
    }
    return _cache


def register_mobile_openapi(app: FastAPI) -> None:
    """Вешает ручку со спекой. Вызывается из main.py после всех include_router."""

    @app.get(MOBILE_OPENAPI_PATH, include_in_schema=False)
    async def mobile_openapi() -> JSONResponse:
        return JSONResponse(
            build_mobile_openapi(app),
            headers={
                "Cache-Control": "public, max-age=300",
                "X-Robots-Tag": "noindex",
            },
        )

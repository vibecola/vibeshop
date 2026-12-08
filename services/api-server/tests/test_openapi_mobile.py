"""Урезанная OpenAPI-спека для разработчика мобильного приложения.

Ручка отдаёт карту API наружу (за allow-list'ом nginx), поэтому фильтр здесь —
не удобство, а граница: молча просочившаяся админская ручка обнаружится не в
код-ревью, а у подрядчика в контексте. Отсюда проверки ниже.
"""

import inspect
import json

from fastapi.testclient import TestClient

from app.main import app
from app.openapi_mobile import (
    _MOBILE_OPERATIONS,
    _MOBILE_SUBTREES,
    _SUBTREE_EXCEPTIONS,
    MOBILE_OPENAPI_PATH,
    build_mobile_openapi,
    is_mobile_operation,
)
from tests.route_list import RouteInfo, flat_routes

_HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}

# Зависимости, по которым видно чужой контур: cookie-сессия сайта (роли mydb:
# специалист, компания, админ) и явная проверка админа. Приложение работает на
# аккаунтах customer.oauth_accounts и до них не дотягивается в принципе.
_WEB_ONLY_DEPENDENCIES = {
    "get_current_user",
    "require_admin",
    "require_admin_or_service",
}


def _spec() -> dict:
    return build_mobile_openapi(app)


def _mobile_routes() -> list[tuple[RouteInfo, str]]:
    """Маршруты приложения, попавшие в спеку, парами (маршрут, метод)."""
    result = []
    for route in flat_routes(app.routes):
        for method in sorted(route.methods & _HTTP_METHODS):
            if is_mobile_operation(route.path, method):
                result.append((route, method))
    return result


def _dependency_names(dependant, acc: set[str]) -> set[str]:
    for sub in dependant.dependencies:
        if sub.call is not None:
            acc.add(getattr(sub.call, "__name__", ""))
        _dependency_names(sub, acc)
    return acc


def test_only_versioned_paths_remain():
    """Дублей нет: build_v1 смонтирован и под /api/v1, и под /api — оставляем
    первое. Мобильное приложение ходит только в версионированный префикс."""
    spec = _spec()
    assert spec["paths"], "спека не должна быть пустой"
    for path in spec["paths"]:
        assert path.startswith("/api/v1/"), path


def test_no_admin_or_internal_paths():
    spec = _spec()
    for path in spec["paths"]:
        assert "/admin" not in path, path
        assert "/internal" not in path, path


def test_no_web_cabinet_paths():
    """Кабинет сайта живёт под тем же /api/v1 — build_v1() обслуживает оба
    контура. Приложению он недоступен (у него аккаунты customer.oauth_accounts,
    а не роли mydb), а подрядчику незачем: тикеты поддержки, импорт прайсов,
    регистрация компаний, дашборды кабинета."""
    web_only = (
        "/api/v1/support/",
        "/api/v1/import/",
        "/api/v1/upload/",
        "/api/v1/auth",       # cookie-сессия сайта; у приложения свой /mobile/auth
        "/api/v1/users/",
        "/api/v1/company/orders",
        "/api/v1/favorites/",
        "/api/v1/attributes/",
        "/api/v1/onboarding/",
    )
    for path in _spec()["paths"]:
        for marker in web_only:
            assert not path.startswith(marker), f"{path} — контур веб-кабинета"
        # Дашборды кабинета — /companies/{id}/analytics/**, /specialists/{id}/analytics/**;
        # приём событий (/api/v1/analytics/**) — наоборот, мобильный контур.
        if not path.startswith("/api/v1/analytics/"):
            assert "/analytics" not in path, f"{path} — дашборд кабинета"


def test_no_operation_requires_a_web_session_or_admin():
    """Главный сторож, и он не требует помнить списки: мобильная операция не
    может зависеть от cookie-сессии сайта или require_admin. Именно так в спеку
    просачивались и кабинет, и модерация на публично выглядящих путях
    (POST /companies/{id}/verify, DELETE /users/{id}/hard) — «/admin» в пути
    нет, и вычитание по сегментам их не ловило."""
    for route, method in _mobile_routes():
        names = _dependency_names(route.dependant, set())
        leaked = names & _WEB_ONLY_DEPENDENCIES
        assert not leaked, f"{method} {route.path} требует {sorted(leaked)}"


def test_no_operation_checks_admin_inside_its_body():
    """Второй сторож к первому: часть ручек проверяет админа не зависимостью, а
    вызовом security.check_admin() в теле — снаружи их не отличить. Три такие
    лежат внутри мобильного /mobile/photo-generation/ и вынесены в
    _SUBTREE_EXCEPTIONS; четвёртая должна ронять тест, а не уезжать подрядчику."""
    for route, method in _mobile_routes():
        try:
            source = inspect.getsource(route.endpoint)
        except (OSError, TypeError):  # pragma: no cover — у ручки всегда есть исходник
            continue
        assert "check_admin" not in source, f"{method} {route.path} проверяет админа в теле"


def test_allowlist_has_no_stale_entries():
    """Белый список ржавеет молча: переименовали путь — ручка тихо исчезла из
    спеки, и узнает об этом подрядчик, а не автор правки."""
    real = {
        (route.path, method)
        for route in flat_routes(app.routes)
        for method in route.methods & _HTTP_METHODS
    }
    for path, methods in _MOBILE_OPERATIONS.items():
        for method in methods:
            assert ("/api/v1" + path, method) in real, f"{method} {path} — такого маршрута нет"
    for path in _SUBTREE_EXCEPTIONS:
        assert any(route_path == "/api/v1" + path for route_path, _ in real), path
    for subtree in _MOBILE_SUBTREES:
        assert any(
            route_path.startswith("/api/v1" + subtree) for route_path, _ in real
        ), subtree


def test_operation_level_filtering():
    """Фильтр работает по операциям, а не по путям: у GET /rooms/ (читает
    приложение) и POST /rooms/ (заводит админ) путь один и тот же."""
    methods = _spec()["paths"]["/api/v1/rooms/"]
    assert set(methods) & {"get", "post"} == {"get"}


def test_known_mobile_endpoints_survive_the_filter():
    """Сторож в обратную сторону: фильтр не должен выкосить нужное."""
    paths = _spec()["paths"]
    assert "/api/v1/mobile/photo-generation/requests" in paths
    assert "/api/v1/mobile/auth/email" in paths
    assert "/api/v1/mobile/feedback" in paths
    assert "/api/v1/customer/orders/checkout" in paths
    assert "/api/v1/analytics/track" in paths
    assert "/api/v1/products/{product_ref}" in paths
    assert "/api/v1/projects/feed" in paths
    assert "/api/v1/products/feed" in paths
    assert "/api/v1/video-posts/{video_post_ref}/playlist" in paths
    assert "/api/v1/visual/search" in paths


def test_every_ref_resolves_in_pruned_schemas():
    """Схемы подрезаются транзитивно; висячая $ref сломала бы генератор клиента
    у подрядчика, а не у нас."""
    spec = _spec()
    kept = set(spec["components"]["schemas"])
    blob = json.dumps(spec)
    referenced = set(
        part.split('"')[0]
        for part in blob.split("#/components/schemas/")[1:]
    )
    assert referenced <= kept, referenced - kept


def test_pruning_actually_drops_admin_only_schemas():
    """Если бы подрезки не было, в спеке лежал бы весь набор моделей приложения."""
    spec = _spec()
    assert len(spec["components"]["schemas"]) < len(app.openapi()["components"]["schemas"])


def test_servers_point_at_public_site():
    assert _spec()["servers"][0]["url"] == "https://erablaga.ru"


def test_endpoint_serves_the_same_spec():
    with TestClient(app) as client:
        response = client.get(MOBILE_OPENAPI_PATH)
    assert response.status_code == 200
    assert response.headers["x-robots-tag"] == "noindex"
    assert response.json()["paths"].keys() == _spec()["paths"].keys()


def test_endpoint_is_hidden_from_its_own_spec():
    assert MOBILE_OPENAPI_PATH not in _spec()["paths"]
    assert MOBILE_OPENAPI_PATH not in app.openapi()["paths"]


def test_path_lives_under_the_nginx_allow_listed_prefix():
    """Защита у ручки одна — allow-list nginx на /ghyenfgfk/. Путь вне этого
    префикса вывалил бы полную карту API в интернет."""
    assert MOBILE_OPENAPI_PATH.startswith("/ghyenfgfk/")

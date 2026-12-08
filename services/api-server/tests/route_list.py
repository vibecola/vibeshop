"""Плоский список маршрутов для тестов.

FastAPI хранит `include_router` вложенным: в `app.routes` лежит сам роутер, и у
него нет ни `path`, ни `methods`. Обход `app.routes` при этом не падает, а тихо
не находит ничего, и сторож вроде «в этом разделе только GET» проходит на пустом
множестве. Поэтому пустой список здесь считается ошибкой.
"""
from dataclasses import dataclass
from typing import Any

from fastapi.routing import APIRoute, iter_route_contexts


@dataclass(frozen=True)
class RouteInfo:
    path: str
    methods: frozenset[str]
    endpoint: Any
    dependant: Any


def flat_routes(routes) -> list[RouteInfo]:
    """HTTP-маршруты с полными путями: `flat_routes(app.routes)`."""
    result = [
        RouteInfo(
            path=context.path,
            methods=frozenset(context.methods or ()),
            endpoint=context.endpoint,
            dependant=context.route.dependant,
        )
        for context in iter_route_contexts(routes)
        if isinstance(context.route, APIRoute)
    ]
    assert result, "маршрутов не нашлось: обход перестал видеть include_router"
    return result

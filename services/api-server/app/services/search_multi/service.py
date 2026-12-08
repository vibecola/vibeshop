"""Общий поиск экрана приложения: одна ручка вместо multi_search в Typesense.

Дизайн: docs/plans/2026-09-18-search-endpoint-design.md.

Ветки исполняются параллельно, каждая своим путём: товары — мозаикой
(ProductSearchService), компании — склейкой имени и ассортимента
(CompanySearch), специалисты и проекты пересылаются в Typesense как есть.
Ответ — `{"results": [...]}` в порядке веток, в форме Typesense.
"""
from __future__ import annotations

import asyncio
from typing import Any, Protocol

from app.models.product_search import ProductSearchRequest, ProductSearchResponse
from app.models.search_multi import CompaniesBranch, MultiSearchRequest, PassthroughBranch, ProductsBranch
from app.services.search_multi.companies import CompanySearch, MultiSearch
from app.services.search_multi.typesense import scoped_multi_search
from app.utils.logging import get_logger

logger = get_logger("services.search_multi")

# Та же форма, какой Typesense помечает неудавшийся поиск внутри multi_search:
# приложение по ней показывает вкладку недоступной, не роняя остальные.
_UNAVAILABLE = {"code": 503, "error": "Поиск временно недоступен"}

# У специалистов та же болезнь, что была у компаний: «стул» находил 17 человек
# по словам «студия» и «стиль». Проекты не трогаем — там совпадения настоящие
# (стемминг), и опечатки их не портят.
_NO_TYPOS = {"specialists"}

# Работы мастеров живут в их портфолио, а в поиск идут работы экспертов.
# Документ без поля (до реиндекса) под `!=` проходит.
_NOT_MASTER = "specialist_role:!=master"


class ProductSearch(Protocol):
    async def search(self, req: ProductSearchRequest) -> ProductSearchResponse: ...


class MultiSearchService:
    def __init__(self, *, product_search: ProductSearch, multi_search: MultiSearch = scoped_multi_search) -> None:
        self._products = product_search
        self._multi_search = multi_search
        self._companies = CompanySearch(multi_search)

    async def search(self, req: MultiSearchRequest) -> dict[str, Any]:
        # Отдельными вызовами, не одним multi_search: его поиски Typesense
        # выполняет по очереди.
        results = await asyncio.gather(*(self._guarded(branch) for branch in req.searches))
        return {"results": list(results)}

    async def _guarded(self, branch: ProductsBranch | CompaniesBranch | PassthroughBranch) -> dict[str, Any]:
        try:
            if isinstance(branch, ProductsBranch):
                request = ProductSearchRequest(**branch.model_dump(exclude={"collection"}))
                response = await self._products.search(request)
                # Уточнений нет — поля нет: ответ остаётся прежней формы Typesense.
                return response.model_dump(exclude={"refinements"} if response.refinements is None else None)
            if isinstance(branch, CompaniesBranch):
                return await self._companies.search(branch)
            return await self._passthrough(branch)
        except Exception as e:
            logger.error(f"Общий поиск: ветка {branch.collection} не удалась: {e!r}")
            return dict(_UNAVAILABLE)

    async def _passthrough(self, branch: PassthroughBranch) -> dict[str, Any]:
        search = branch.model_dump(exclude_none=True)
        if branch.collection in _NO_TYPOS:
            search["num_typos"] = 0
        if branch.collection == "projects":
            client = search.get("filter_by")
            search["filter_by"] = f"({client}) && {_NOT_MASTER}" if client else _NOT_MASTER
        (result,) = await self._multi_search([search])
        if "error" in result:
            # Фильтр и параметры собрало приложение, но пресет и схема — наши:
            # ошибка здесь чаще наша, поэтому громко в лог.
            logger.error(f"Общий поиск: Typesense ответил ошибкой на {branch.collection}: {result}")
            return dict(_UNAVAILABLE)
        return result

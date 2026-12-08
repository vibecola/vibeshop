"""Дерево категорий вместе со спецификацией характеристик — экран админки.

Одна ручка на весь экран: узлов в дереве больше двухсот, и запрос на узел
означал бы двести с лишним походов в базу ради одной страницы.

Унаследованное здесь не разворачивается. Экран получает плоский список узлов с
их собственными наборами и поднимается по `parent_id` сам: дерево у него и так
на руках, а копия предков внутри каждого потомка была бы второй правдой о том,
что откуда пришло.

Авторизация — общая `require_admin` из `admin_auth`, как у соседних админских
ручек: она пускает и админскую сессию, и `X-Service-Token`.
"""

from fastapi import APIRouter

from app.models.catalog_attributes import CatalogAttributesTree
from app.routers.categories import CategoryServiceDep
from app.utils.admin_auth import AdminUserDep

router = APIRouter(prefix="/admin/catalog-attributes", tags=["Admin Catalog Attributes"])


@router.get("/tree", response_model=CatalogAttributesTree)
async def get_catalog_attributes_tree(
    service: CategoryServiceDep,
    current_user: AdminUserDep,
):
    """Дерево категорий: товары в узле, объявленный набор, заполненность."""
    return await service.get_spec_tree()

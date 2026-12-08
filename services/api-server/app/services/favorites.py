
from fastapi import HTTPException

from app.models import UserType
from app.models.favorites import FavoriteListResponse, FavoriteProductItem
from app.repositories.favorites import FavoritesRepository
from app.repositories.specialists import SpecialistRepository


class FavoritesService:
    def __init__(
        self,
        favorites_repo: FavoritesRepository,
        specialist_repo: SpecialistRepository,
    ):
        self.favorites_repo = favorites_repo
        self.specialist_repo = specialist_repo

    async def _get_specialist_id(self, current_user: dict) -> int:
        """
        Получить specialist_id текущего пользователя.
        Только специалисты могут работать с избранным.
        """
        if current_user["user_type"] != UserType.SPECIALIST:
            raise HTTPException(status_code=403, detail="Только специалисты могут использовать избранное")
        specialist = await self.specialist_repo.get_by_user_id(current_user["id"])
        if not specialist:
            raise HTTPException(status_code=404, detail="Профиль специалиста не найден")
        return specialist["id"]

    async def is_favorited(self, product_id: int, current_user: dict) -> dict:
        specialist_id = await self._get_specialist_id(current_user)
        favorited = await self.favorites_repo.is_favorited(specialist_id, product_id)
        return {"is_favorite": favorited}

    async def add_to_favorites(self, product_id: int, current_user: dict) -> dict:
        specialist_id = await self._get_specialist_id(current_user)

        product_exists = await self.favorites_repo.product_exists(product_id)
        if not product_exists:
            raise HTTPException(status_code=404, detail="Товар не найден")

        added = await self.favorites_repo.add(specialist_id, product_id)
        if added:
            return {"detail": "Товар добавлен в избранное"}
        return {"detail": "Товар уже в избранном"}

    async def remove_from_favorites(self, product_id: int, current_user: dict) -> None:
        specialist_id = await self._get_specialist_id(current_user)
        removed = await self.favorites_repo.remove(specialist_id, product_id)
        if not removed:
            raise HTTPException(status_code=404, detail="Товар не найден в избранном")

    async def list_favorites(
        self,
        current_user: dict,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
    ) -> FavoriteListResponse:
        specialist_id = await self._get_specialist_id(current_user)
        offset = (page - 1) * page_size
        items, total = await self.favorites_repo.list_favorites(
            specialist_id=specialist_id,
            limit=page_size,
            offset=offset,
            search=search,
        )
        pages = (total + page_size - 1) // page_size
        return FavoriteListResponse(
            items=[FavoriteProductItem(**item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
            pages=pages,
        )

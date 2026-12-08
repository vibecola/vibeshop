import asyncpg

from app.exceptions import AlreadyExistsError, NotFoundError, ValidationError
from app.models.residential_complexes import ResidentialComplexCreate, ResidentialComplexUpdate
from app.repositories.residential_complexes import ResidentialComplexRepository
from app.utils.logging import get_logger

logger = get_logger("services.residential_complexes")


def _clean_name(name: str) -> str:
    """Название без «ЖК» в начале и лишних пробелов: «ЖК  Левобережье» → «Левобережье»."""
    name = " ".join(name.split())
    for prefix in ("ЖК ", "жк ", "Жк "):
        if name.startswith(prefix):
            name = name[len(prefix):].strip(" «»\"")
    return name.strip(" «»\"")


class ResidentialComplexService:
    def __init__(self, repo: ResidentialComplexRepository):
        self.repo = repo

    async def list_by_city(self, city_id: int, include_inactive: bool = False) -> list[dict]:
        return await self.repo.list_by_city(city_id, include_inactive)

    async def create(self, data: ResidentialComplexCreate) -> dict:
        name = _clean_name(data.name)
        if not name:
            raise ValidationError("Укажите название жилого комплекса")
        if not await self.repo.city_exists(data.city_id):
            raise ValidationError(f"Город с ID {data.city_id} не найден")
        try:
            created = await self.repo.create(data.city_id, name)
        except asyncpg.UniqueViolationError:
            raise AlreadyExistsError(f"ЖК «{name}» в этом городе уже есть")
        logger.info(f"create | id={created['id']} city_id={data.city_id} name={name}")
        return created

    async def update(self, rc_id: int, data: ResidentialComplexUpdate) -> dict:
        fields = {k: v for k, v in data.model_dump(exclude_unset=True).items() if v is not None}
        if "name" in fields:
            fields["name"] = _clean_name(fields["name"])
            if not fields["name"]:
                raise ValidationError("Укажите название жилого комплекса")
        if not fields:
            raise ValidationError("Нужно передать хотя бы одно поле для обновления")
        if "city_id" in fields and not await self.repo.city_exists(fields["city_id"]):
            raise ValidationError(f"Город с ID {fields['city_id']} не найден")
        if "city_id" in fields:
            current = await self.repo.get(rc_id)
            if current is None:
                raise NotFoundError(f"Жилой комплекс с ID {rc_id} не найден")
            # Город ЖК и город объекта у проектов совпадают; перенос ЖК в другой
            # город молча разошёлся бы с ними.
            if current["city_id"] != fields["city_id"] and await self.repo.count_projects(rc_id):
                raise ValidationError(
                    "У этого ЖК уже есть проекты — город сменить нельзя. Заведите новый ЖК"
                )
        try:
            updated = await self.repo.update(rc_id, fields)
        except asyncpg.UniqueViolationError:
            raise AlreadyExistsError("ЖК с таким названием в этом городе уже есть")
        except asyncpg.ForeignKeyViolationError:
            raise ValidationError("Город не найден")
        if updated is None:
            raise NotFoundError(f"Жилой комплекс с ID {rc_id} не найден")
        logger.info(f"update | id={rc_id} fields={list(fields)}")
        return updated

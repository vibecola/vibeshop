"""Словарь работ мастеров — админская половина.

Мастер пишет работу своими словами, и она сразу видна на его профиле и
находится поиском. Здесь решают, что с такой строкой делать дальше, и решают
один раз на формулировку, а не на мастера:

* принять — строка становится работой словаря и появляется в подсказках;
* свести — это уже есть в словаре под другим названием: прайсы переезжают на
  ту работу, а формулировка остаётся её алиасом, так что следующий мастер,
  написавший то же самое, попадёт в словарь сразу;
* удалить — это не работа.

Алиасы — и память решений, и поиск: по ним мастера находит клиент («протекает
кран»), и по ним же резолвится свой текст в прайсе.
"""
import app.typesense.sync as ts_sync
from app.exceptions import AlreadyExistsError, NotFoundError, ValidationError
from app.models.activity import ActivityAction, ActivityEntity
from app.models.master_works import (
    UNIT_TITLES,
    AdminMasterWorkCreate,
    AdminMasterWorkUpdate,
)
from app.repositories.master_works import MasterWorksAdminRepository
from app.services.activity import record_user_activity
from app.services.master_works import unit_options
from app.utils.logging import get_logger

logger = get_logger("services.master_works_admin")


def _view(row: dict) -> dict:
    return {**row, "unit_label": UNIT_TITLES.get(row["unit"], "")}


def _key(text: str) -> str:
    """Приближение `mydb.attr_value_key` — только чтобы не дописать алиас дважды.

    Уникальность и резолв считает база; здесь решается одно: совпадает ли
    название сводимой строки с тем, что у целевой работы уже есть.
    """
    return " ".join(text.lower().replace("ё", "е").split())


class MasterWorksAdminService:
    def __init__(self, repo: MasterWorksAdminRepository):
        self.repo = repo

    async def list_all(self) -> dict:
        return {
            "works": [_view(row) for row in await self.repo.list_works()],
            "specializations": await self.repo.list_master_specializations(),
            "units": unit_options(),
        }

    async def _existing(self, work_id: int) -> dict:
        work = await self.repo.get_work(work_id)
        if work is None:
            raise NotFoundError("Работа не найдена")
        return work

    async def _ensure_free(
        self, specialization_id: int, names: list[str], except_id: int = 0
    ) -> None:
        taken = await self.repo.key_taken(specialization_id, names, except_id)
        if taken is not None:
            raise AlreadyExistsError(
                f"Такое название или алиас уже занят работой «{taken['name']}». "
                "Если это одна и та же работа — сведите их."
            )

    def _resync(self, specialist_ids: list[int]) -> None:
        """Работы и алиасы лежат в документах мастеров — по ним их находят."""
        if specialist_ids:
            ts_sync.schedule(
                ts_sync.fetch_and_upsert_specialists(self.repo.pool, specialist_ids),
                name="resync_specialists:master_works",
            )

    async def _log_price_lists(self, specialist_ids: list[int], reason: str, work: str) -> None:
        """Прайс мастера изменился не его рукой — это должно быть в его истории."""
        for specialist_id in dict.fromkeys(specialist_ids):
            await record_user_activity(
                self.repo.pool,
                action=ActivityAction.UPDATED,
                entity_type=ActivityEntity.SPECIALIST,
                entity_id=specialist_id,
                specialist_id=specialist_id,
                metadata={"fields": ["works"], "reason": reason, "work": work},
            )

    async def create(self, data: AdminMasterWorkCreate) -> dict:
        if not await self.repo.is_master_specialization(data.specialization_id):
            raise ValidationError("Работы добавляются только к специализациям мастеров")
        await self._ensure_free(data.specialization_id, [data.name, *data.aliases])
        work_id = await self.repo.create_work(data.model_dump())
        logger.info(f"master_work created | id={work_id} name={data.name!r}")
        return _view(await self._existing(work_id))

    async def update(self, work_id: int, data: AdminMasterWorkUpdate) -> dict:
        work = await self._existing(work_id)
        fields = data.model_dump(exclude_unset=True)
        # `null` у обязательных колонок — не «стереть», а «не трогать».
        for column in ("specialization_id", "name", "unit", "aliases", "sort_order", "is_canonical"):
            if fields.get(column) is None:
                fields.pop(column, None)
        if "unit" in fields:
            fields["unit"] = str(fields["unit"])
        if not fields:
            return _view(work)

        specialization_id = fields.get("specialization_id", work["specialization_id"])
        if specialization_id != work["specialization_id"] and not await self.repo.is_master_specialization(
            specialization_id
        ):
            raise ValidationError("Работы добавляются только к специализациям мастеров")

        name = fields.get("name", work["name"])
        aliases = fields.get("aliases", list(work["aliases"]))
        # Алиас, равный собственному названию, ничего не добавляет.
        aliases = [alias for alias in aliases if _key(alias) != _key(name)]
        if "aliases" in fields or "name" in fields:
            fields["aliases"] = aliases
        if {"name", "aliases", "specialization_id"} & fields.keys():
            await self._ensure_free(specialization_id, [name, *aliases], except_id=work_id)

        await self.repo.update_work(work_id, fields)
        logger.info(f"master_work updated | id={work_id} fields={sorted(fields)}")
        # Название, алиасы и принятие в словарь меняют документ мастера
        # (works_text, work_ids); единица и типичная цена — нет.
        if {"name", "aliases", "is_canonical", "specialization_id"} & fields.keys():
            self._resync(await self.repo.specialist_ids(work_id))
        return _view(await self._existing(work_id))

    async def delete(self, work_id: int) -> dict:
        work = await self._existing(work_id)
        affected = await self.repo.delete_work(work_id)
        logger.info(f"master_work deleted | id={work_id} name={work['name']!r} masters={len(affected)}")
        self._resync(affected)
        await self._log_price_lists(affected, "dictionary_work_deleted", work["name"])
        return {"ok": True, "affected_masters": len(affected)}

    async def merge(self, work_id: int, into_id: int) -> dict:
        if work_id == into_id:
            raise ValidationError("Нельзя свести работу к самой себе")
        source = await self._existing(work_id)
        target = await self._existing(into_id)
        if not target["is_canonical"]:
            raise ValidationError("Сводить можно только к работе словаря")
        if source["specialization_id"] != target["specialization_id"]:
            # Работы мастера показываются по его специализациям: строка,
            # переехавшая в чужую, молча пропала бы с его профиля.
            raise ValidationError("Работы из разных специализаций. Сначала перенесите формулировку")

        # Название источника и его алиасы становятся алиасами цели — так
        # решение запоминается: то же написание в следующий раз попадёт в канон.
        known = {_key(target["name"]), *(_key(alias) for alias in target["aliases"])}
        aliases = list(target["aliases"])
        for text in (source["name"], *source["aliases"]):
            if _key(text) not in known:
                known.add(_key(text))
                aliases.append(text)

        affected = await self.repo.merge_work(work_id, into_id, aliases)
        logger.info(
            f"master_work merged | {work_id} {source['name']!r} -> {into_id} {target['name']!r} "
            f"masters={len(affected)}"
        )
        self._resync(affected)
        await self._log_price_lists(affected, "dictionary_work_merged", target["name"])
        return {"ok": True, "affected_masters": len(affected)}

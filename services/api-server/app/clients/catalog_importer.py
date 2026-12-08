"""Просьбы к импортёру каталога, которые он не может вывести сам.

Импортёр живёт в своей схеме (`catalog_import`) и в `mydb` не ходит, поэтому о
том, что аккаунт компании удалён, узнать ему неоткуда. Его планировщик между
тем продолжал бы ходить к поставщику: импорт воскрешает товары, с которых
удаление только что сняло публикацию, и заново заливает в бакет фото, которые
оно стёрло. Фиды при этом не удаляются — у компании месяц на восстановление, и
вернуться она должна к тому же набору, с теми же галочками.

Поэтому фиды **останавливаются отметкой** (`feed_sources.account_deleted_at`,
миграция импортёра 034), а галочка `enabled` не трогается: снятие отметки
возвращает каждому фиду его собственное состояние, и помнить, что было
включено, не нужно.

Обе просьбы — best-effort и не бросают: удаление и восстановление аккаунта уже
состоялись в нашей базе, и недоступный импортёр не повод их отменять. На случай,
когда остановка не дошла, есть вторая линия — импортные ручки `/internal` сами
отказывают компании с удалённым аккаунтом (`routers/internal.py`).

Через месяц, когда восстановления уже не будет, очистка аккаунта **сносит**
фиды вместе с сопоставлением папок (`purge_company_feeds`): в строке фида лежит
адрес выгрузки поставщика, иногда с ключом доступа прямо в ссылке. Перед этим
она повторяет остановку — на случай импортёра прошлой сборки, который удалять
ещё не умеет.
"""

import httpx

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("clients.catalog_importer")

_TIMEOUT_S = 10.0


# Просьба → (метод, хвост адреса после `/import/companies/{id}/feeds`).
_ACTIONS = {
    "suspend": ("POST", "/suspend"),
    "resume": ("POST", "/resume"),
    "purge": ("DELETE", ""),
}


async def _ask(company_id: int, action: str) -> int | None:
    """Число затронутых фидов, либо None, если импортёр не ответил."""
    method, tail = _ACTIONS[action]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
            resp = await client.request(
                method,
                f"{settings.SYNCDB_URL}/import/companies/{company_id}/feeds{tail}",
                headers={"X-Admin-Token": settings.ADMIN_TOKEN},
            )
            resp.raise_for_status()
            return int(resp.json().get("feeds", 0))
    except Exception as exc:
        logger.warning(
            "Импортёр не выполнил %s для фидов компании %s: %s", action, company_id, exc
        )
        return None


async def suspend_company_feeds(company_id: int) -> int | None:
    """Остановить фиды компании: её аккаунт удалён."""
    feeds = await _ask(company_id, "suspend")
    if feeds:
        logger.info("Фиды компании %s остановлены: %s", company_id, feeds)
    return feeds


async def resume_company_feeds(company_id: int) -> int | None:
    """Вернуть фиды компании в работу: аккаунт восстановлен."""
    feeds = await _ask(company_id, "resume")
    if feeds:
        logger.info("Фиды компании %s возвращены в работу: %s", company_id, feeds)
    return feeds


async def purge_company_feeds(company_id: int) -> int | None:
    """Снести фиды компании и её сопоставление папок: месяц на восстановление
    истёк. История задач импорта в импортёре остаётся."""
    feeds = await _ask(company_id, "purge")
    if feeds:
        logger.info("Фиды компании %s удалены: %s", company_id, feeds)
    return feeds

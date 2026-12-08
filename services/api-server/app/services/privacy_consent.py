"""Обязательное согласие с политикой конфиденциальности сайта в кабинете.

Кабинет компании и специалиста после входа закрыт окном, пока человек не
отметит согласие с текущей редакцией политики (erablaga.ru/privacy). Новая
редакция — новая дата в `SITE_PRIVACY_POLICY_VERSION`, и окно спрашивает снова.
Админа не спрашивает: он работает от имени оператора, а не как пользователь.

Дата редакции здесь и в тексте политики на сайте
(`frontend-next/src/content/legal/privacy.ts`) меняются вместе.
"""

from app.exceptions import ValidationError
from app.repositories.privacy_consents import PrivacyConsentRepository
from app.utils.inet import inet_or_none
from app.utils.logging import get_logger

logger = get_logger("services.privacy_consent")

SITE_PRIVACY_POLICY_VERSION = "2026-11-26"

# Роли, у которых есть кабинет на сайте и чьи данные публикуются.
_CABINET_ROLES = frozenset({"company", "specialist"})


class PrivacyConsentService:
    def __init__(self, repo: PrivacyConsentRepository):
        self.repo = repo

    async def required(self, user: dict) -> bool:
        """Нужно ли показать окно согласия этому пользователю."""
        if str(user.get("user_type")) not in _CABINET_ROLES:
            return False
        # Ответ идёт в /users/me, который гейт кабинета зовёт на каждой
        # странице: сбой чтения не должен класть все кабинеты разом. Окно
        # спросит на следующей странице, когда база ответит.
        try:
            accepted = await self.repo.accepted_version(user["id"])
        except Exception:
            logger.exception(f"required | user_id={user.get('id')} read failed")
            return False
        return accepted != SITE_PRIVACY_POLICY_VERSION

    async def accept(
        self, user: dict, version: str, ip: str | None = None, user_agent: str | None = None
    ) -> None:
        """Принять редакцию, которую человек видел. Другая редакция — отказ:
        значит, на экране был старый текст."""
        if version != SITE_PRIVACY_POLICY_VERSION:
            raise ValidationError(
                "Политика конфиденциальности обновилась. Обновите страницу и прочитайте её ещё раз"
            )
        await self.repo.accept(
            user["id"],
            version,
            inet_or_none(ip),
            (user_agent or None) and user_agent[:500],
        )
        logger.info(f"accept | user_id={user['id']} version={version}")

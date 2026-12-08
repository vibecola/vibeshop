"""Пилот комплектации: кому раздел открыт, пока он не вышел для всех.

Списки в настройках (`PROCUREMENT_PILOT_COMPANY_IDS`,
`PROCUREMENT_PILOT_SPECIALIST_USERNAMES`). Пустой список открывает свою сторону
всем. Компанию вне списка закрывают не только ручки: условие входит в формулу
видимости, поэтому она не попадает в рассылку и в «увидят N компаний». Заявки дизайнеров
вне списка компаниям тоже не видны.
"""

from __future__ import annotations

from app.config import settings
from app.models.users import UserType


def company_allowed(company_id: int | None) -> bool:
    ids = settings.PROCUREMENT_PILOT_COMPANY_IDS
    return not ids or (company_id is not None and int(company_id) in ids)


def specialist_allowed(username: str | None) -> bool:
    names = {n.strip().lower() for n in settings.PROCUREMENT_PILOT_SPECIALIST_USERNAMES}
    return not names or (username is not None and username.strip().lower() in names)


def user_allowed(user: dict) -> bool:
    """Флаг для меню кабинета. Остальные условия (проверка, роль мастера) сверяют сами ручки."""
    if user.get("user_type") == UserType.COMPANY:
        return company_allowed(user.get("company_id"))
    if user.get("user_type") == UserType.SPECIALIST:
        return specialist_allowed(user.get("username"))
    return False


def company_sql_filter(expr: str) -> str:
    """Условие на id компании для SQL. Числа из настроек, не из запроса: подстановка безопасна."""
    ids = settings.PROCUREMENT_PILOT_COMPANY_IDS
    if not ids:
        return "TRUE"
    return f"{expr} IN ({', '.join(str(int(i)) for i in ids)})"


def company_ready_sql(alias: str) -> str:
    """Компания допущена к разделу: опубликована и проверена, а участник пилота и без этого.

    Тестовые компании пилота (Эстетика) не проходят модерацию, но должны видеть заявки и отвечать.
    """
    base = f"{alias}.is_published AND {alias}.is_verified"
    ids = settings.PROCUREMENT_PILOT_COMPANY_IDS
    if not ids:
        return base
    return f"({base} OR {company_sql_filter(f'{alias}.id')})"


def specialist_sql_filter(username_expr: str) -> str:
    """Условие на логин дизайнера для SQL; строки из настроек экранируются как литералы."""
    names = sorted({n.strip().lower() for n in settings.PROCUREMENT_PILOT_SPECIALIST_USERNAMES})
    if not names:
        return "TRUE"
    literals = ", ".join("'" + n.replace("'", "''") + "'" for n in names)
    return f"lower({username_expr}) IN ({literals})"

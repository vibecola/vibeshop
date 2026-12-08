"""Занятость мастера: из того, что он поставил, — в то, что видит клиент.

Мастер хранит СТАТУС (`available` / `busy` / `not_accepting`), дату и время
последнего подтверждения. Клиенту и выдаче нужно СОСТОЯНИЕ: «свободен» живёт
`AVAILABILITY_CONFIRM_DAYS` с подтверждения, а прошедшая `busy_until` не делает
мастера свободным сама — объекты затягиваются, и метка «Свободен» без его слова
была бы обещанием, которое дали мы.

Формула одна и чистая. Её зовут и индексатор (`specialist_to_doc`), и ответ API
(`SpecialistService`): две копии разошлись бы, и мастер был бы «свободен» в
списке и «не подтверждён» на своей странице.

Сутки режутся по Москве — как у заказов и аналитики.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.config import settings

MOSCOW = ZoneInfo("Europe/Moscow")

STATUS_AVAILABLE = "available"
STATUS_BUSY = "busy"
STATUS_NOT_ACCEPTING = "not_accepting"

STATE_AVAILABLE = "available"
STATE_BUSY_SOON = "busy_soon"
STATE_UNCONFIRMED = "unconfirmed"
STATE_BUSY = "busy"
STATE_NOT_ACCEPTING = "not_accepting"

# Порядок в выдаче: меньше — выше. «Не подтверждён» стоит над «занят надолго»:
# первый, возможно, свободен, второй точно нет.
RANKS = {
    STATE_AVAILABLE: 0,
    STATE_BUSY_SOON: 1,
    STATE_UNCONFIRMED: 2,
    STATE_BUSY: 3,
    STATE_NOT_ACCEPTING: 4,
}

# Дальше года «занят до» — не план, а опечатка в годе.
BUSY_UNTIL_MAX_DAYS = 365


@dataclass(frozen=True)
class Availability:
    state: str
    rank: int
    status: str
    busy_until: date | None
    confirmed_at: datetime | None
    # До какого дня включительно действует подтверждение. Есть только у
    # подтверждённого «свободен» — в остальных состояниях подтверждать нечего.
    confirm_by: date | None


def moscow_today(now: datetime | None = None) -> date:
    return (now or datetime.now(MOSCOW)).astimezone(MOSCOW).date()


def effective_availability(
    status: str | None,
    busy_until: date | None,
    confirmed_at: datetime | None,
    *,
    today: date | None = None,
) -> Availability:
    """Состояние занятости на `today` (по умолчанию — сегодня по Москве).

    Неизвестный или пустой статус читается как `available` без подтверждения:
    строка, записанная до миграции, не должна ронять индексацию.
    """
    today = today or moscow_today()
    status = status if status in (STATUS_AVAILABLE, STATUS_BUSY, STATUS_NOT_ACCEPTING) else STATUS_AVAILABLE

    def result(state: str, confirm_by: date | None = None) -> Availability:
        return Availability(
            state=state,
            rank=RANKS[state],
            status=status,
            busy_until=busy_until if status == STATUS_BUSY else None,
            confirmed_at=confirmed_at,
            confirm_by=confirm_by,
        )

    if status == STATUS_NOT_ACCEPTING:
        return result(STATE_NOT_ACCEPTING)

    if status == STATUS_BUSY:
        # В сам день busy_until мастер ещё занят: «занят до 12-го» двенадцатого
        # числа — правда. Наутро тринадцатого спрашиваем, свободен ли он.
        if busy_until is None or busy_until < today:
            return result(STATE_UNCONFIRMED)
        if (busy_until - today).days <= settings.AVAILABILITY_SOON_DAYS:
            return result(STATE_BUSY_SOON)
        return result(STATE_BUSY)

    if confirmed_at is None:
        return result(STATE_UNCONFIRMED)
    confirm_by = confirmed_at.astimezone(MOSCOW).date() + timedelta(days=settings.AVAILABILITY_CONFIRM_DAYS)
    if today > confirm_by:
        return result(STATE_UNCONFIRMED)
    return result(STATE_AVAILABLE, confirm_by)

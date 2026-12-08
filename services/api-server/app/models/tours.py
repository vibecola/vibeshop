"""Подсказки об обновлениях сайта («обучалки»): что аккаунт уже видел.

Сами подсказки здесь не описаны и не будут: их реестр живёт во frontend-next
(`src/lib/tours.ts`) и меняется с каждым выкатом сайта. Сервер хранит только
отметку «этот аккаунт эту подсказку видел» и чем показ закончился.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

# Тот же шаблон, что в CHECK миграции 203 и в реестре сайта: короткое имя из
# строчных латинских букв, цифр и дефисов. Проверяется в модели, а не только
# базой, чтобы чужая строка отвечала 422, а не 500 от нарушенного ограничения.
TOUR_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{1,63}$"


class TourOutcome(StrEnum):
    """Чем закончился показ: дошли до конца или закрыли раньше."""

    COMPLETED = "completed"
    SKIPPED = "skipped"


class TourSeenRequest(BaseModel):
    outcome: TourOutcome
    # На каком шаге закончили, с нуля. Потолок защищает колонку smallint от
    # мусора: подсказки длиннее десятка шагов не бывает.
    step: int = Field(default=0, ge=0, le=100)


class TourSeenResponse(BaseModel):
    tour_id: str
    outcome: TourOutcome
    step: int
    seen_at: datetime


class ToursResponse(BaseModel):
    seen: list[TourSeenResponse]
    # Когда аккаунт создан: подсказка «кнопка переехала» адресована тем, кто
    # помнит, где она стояла. Аккаунт, созданный после выхода обновления, видит
    # новое расположение как норму, и решает это сайт по дате выхода подсказки.
    account_created_at: datetime | None = None

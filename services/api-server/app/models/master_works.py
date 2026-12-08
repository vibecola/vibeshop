"""Работы мастера: словарь, единицы и прайс.

Единица измерения — закрытый список с подписями здесь, а не в React: вторая
раскладка «за точку / за м²» в кабинете разошлась бы с первой на первой же
новой единице, и клиент в приложении читал бы третью.
"""
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

# Больше — уже не прайс, а каталог: строки перестают читаться и клиентом, и
# мастером. Словарь на профессию — 10–40 работ, специализаций не больше трёх.
MAX_WORKS = 80
WORK_NAME_MAX = 200
PRICING_NOTE_MAX = 300
# Потолок цены — защита от лишнего нуля, а не правило рынка.
PRICE_MAX = 10_000_000


class WorkUnit(StrEnum):
    POINT = "point"
    PIECE = "piece"
    METER = "meter"
    SQM = "sqm"
    HOUR = "hour"
    VISIT = "visit"
    OBJECT = "object"


UNIT_TITLES: dict[str, str] = {
    WorkUnit.POINT: "за точку",
    WorkUnit.PIECE: "за штуку",
    WorkUnit.METER: "за метр",
    WorkUnit.SQM: "за м²",
    WorkUnit.HOUR: "за час",
    WorkUnit.VISIT: "за выезд",
    WorkUnit.OBJECT: "за объект",
}


class WorkUnitOption(BaseModel):
    value: WorkUnit
    label: str


class MasterWorkItem(BaseModel):
    """Строка прайса: работа и цена-ориентир мастера."""
    work_id: int
    name: str
    unit: WorkUnit
    unit_label: str
    price_from: int | None = None
    price_to: int | None = None
    # false — формулировка самого мастера, словарём ещё не принята.
    is_canonical: bool = True
    # Подсказка «обычно столько» — только в кабинете, клиенту не отдаётся.
    typical_price_from: int | None = None
    typical_price_to: int | None = None


class MasterWorkGroup(BaseModel):
    """Работы одной специализации мастера, в порядке его прайса."""
    specialization_id: int
    specialization_name: str
    items: list[MasterWorkItem] = Field(default_factory=list)


class MasterWorksResponse(BaseModel):
    groups: list[MasterWorkGroup] = Field(default_factory=list)
    units: list[WorkUnitOption] = Field(default_factory=list)


class MasterWorkSuggestion(BaseModel):
    work_id: int
    name: str
    unit: WorkUnit
    unit_label: str
    typical_price_from: int | None = None
    typical_price_to: int | None = None


class MasterWorkInput(BaseModel):
    """Строка прайса в запросе: ссылка на работу словаря или свой текст."""
    specialization_id: int = Field(..., ge=1)
    work_id: int | None = Field(None, ge=1)
    name: str | None = Field(None, min_length=2, max_length=WORK_NAME_MAX)
    # Только для своего текста: у работы словаря единица своя, и мастер её не
    # меняет — иначе у одной работы появятся «за точку» и «за розетку».
    unit: WorkUnit | None = None
    price_from: int | None = Field(None, ge=0, le=PRICE_MAX)
    price_to: int | None = Field(None, ge=0, le=PRICE_MAX)

    @model_validator(mode="after")
    def _one_of_and_prices(self) -> "MasterWorkInput":
        if self.name is not None:
            self.name = " ".join(self.name.split())
        if (self.work_id is None) == (not self.name):
            raise ValueError("Нужна либо работа из списка, либо своё название")
        if self.price_to is not None:
            if self.price_from is None:
                raise ValueError("Укажите цену «от»: одна цена «до» клиенту ничего не говорит")
            if self.price_to < self.price_from:
                raise ValueError("Цена «до» меньше цены «от»")
        return self


class MasterWorksReplace(BaseModel):
    """Прайс целиком: что прислано, то и остаётся, в этом порядке."""
    items: list[MasterWorkInput] = Field(default_factory=list, max_length=MAX_WORKS)


# --- Админка словаря ----------------------------------------------------------

ALIAS_MAX = 200
MAX_ALIASES = 40


def _clean_aliases(aliases: list[str]) -> list[str]:
    """Алиасы без пустых строк, лишних пробелов и повторов (регистр и ё/е — один алиас)."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for alias in aliases:
        text = " ".join(str(alias).split())
        key = text.lower().replace("ё", "е")
        if not text or key in seen:
            continue
        if len(text) > ALIAS_MAX:
            raise ValueError(f"Алиас длиннее {ALIAS_MAX} символов")
        seen.add(key)
        cleaned.append(text)
    if len(cleaned) > MAX_ALIASES:
        raise ValueError(f"Не больше {MAX_ALIASES} алиасов у одной работы")
    return cleaned


def _check_typical(price_from: int | None, price_to: int | None) -> None:
    if price_to is not None and price_from is None:
        raise ValueError("Укажите типичную цену «от»")
    if price_from is not None and price_to is not None and price_to < price_from:
        raise ValueError("Типичная цена «до» меньше «от»")


class AdminMasterWork(BaseModel):
    """Работа словаря, как её видит админ: канон или сырая строка мастера."""
    id: int
    specialization_id: int
    name: str
    unit: WorkUnit
    unit_label: str
    aliases: list[str] = Field(default_factory=list)
    is_canonical: bool
    typical_price_from: int | None = None
    typical_price_to: int | None = None
    sort_order: int = 0
    # Сколько мастеров держат эту работу в прайсе: цена решения об удалении.
    masters_count: int = 0
    # Кто написал сырую строку — чтобы было у кого спросить, что имелось в виду.
    suggested_by_name: str | None = None


class AdminMasterWorkSpecialization(BaseModel):
    id: int
    name: str


class AdminMasterWorksResponse(BaseModel):
    """Весь словарь одним ответом: в нём сотни строк, и экран фильтрует сам."""
    works: list[AdminMasterWork] = Field(default_factory=list)
    specializations: list[AdminMasterWorkSpecialization] = Field(default_factory=list)
    units: list[WorkUnitOption] = Field(default_factory=list)


class AdminMasterWorkCreate(BaseModel):
    specialization_id: int = Field(..., ge=1)
    name: str = Field(..., min_length=2, max_length=WORK_NAME_MAX)
    unit: WorkUnit
    aliases: list[str] = Field(default_factory=list)
    typical_price_from: int | None = Field(None, ge=0, le=PRICE_MAX)
    typical_price_to: int | None = Field(None, ge=0, le=PRICE_MAX)
    sort_order: int = Field(0, ge=0, le=100_000)

    @model_validator(mode="after")
    def _normalize(self) -> "AdminMasterWorkCreate":
        self.name = " ".join(self.name.split())
        if len(self.name) < 2:
            raise ValueError("Введите название работы")
        self.aliases = _clean_aliases(self.aliases)
        _check_typical(self.typical_price_from, self.typical_price_to)
        return self


class AdminMasterWorkUpdate(BaseModel):
    """Правка работы. Поле не прислано — не трогаем; типичная цена `null` стирает её.

    `is_canonical: true` принимает сырую строку мастера в словарь. Обратно
    канон в сырые не переводится: строка, которую уже видели в подсказках
    другие мастера, перестала быть чьей-то формулировкой.
    """
    specialization_id: int | None = Field(None, ge=1)
    name: str | None = Field(None, min_length=2, max_length=WORK_NAME_MAX)
    unit: WorkUnit | None = None
    aliases: list[str] | None = None
    typical_price_from: int | None = Field(None, ge=0, le=PRICE_MAX)
    typical_price_to: int | None = Field(None, ge=0, le=PRICE_MAX)
    sort_order: int | None = Field(None, ge=0, le=100_000)
    is_canonical: bool | None = None

    @model_validator(mode="after")
    def _normalize(self) -> "AdminMasterWorkUpdate":
        if self.name is not None:
            self.name = " ".join(self.name.split())
            if len(self.name) < 2:
                raise ValueError("Введите название работы")
        if self.aliases is not None:
            self.aliases = _clean_aliases(self.aliases)
        if self.is_canonical is False:
            raise ValueError("Работу словаря нельзя вернуть в формулировки мастеров")
        if {"typical_price_from", "typical_price_to"} & self.model_fields_set:
            _check_typical(self.typical_price_from, self.typical_price_to)
        return self


class AdminMasterWorkMerge(BaseModel):
    """Свести формулировку к работе словаря: прайсы переезжают, название становится алиасом."""
    into_id: int = Field(..., ge=1)


class AdminMasterWorkChange(BaseModel):
    """Итог удаления или сведения: чьи прайсы это задело."""
    ok: bool = True
    affected_masters: int = 0

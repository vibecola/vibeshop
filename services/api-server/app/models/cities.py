
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CityBase(BaseModel):
    name: str = Field(..., title="Название города", max_length=100)
    region: str | None = Field(
        None, title="Регион", max_length=120,
        description="Регион с типом («Кировская обл») — различает тёзок",
    )
    fias_id: UUID | None = Field(
        None, title="FIAS/ГАР id",
        description="UUID города из ФИАС/ГАР (DaData city_fias_id) — устойчивый ключ",
    )
    lat: float | None = Field(
        None, ge=-90, le=90, title="Широта центра",
        description="Широта центра города; задаётся в паре с lon",
    )
    lon: float | None = Field(
        None, ge=-180, le=180, title="Долгота центра",
        description="Долгота центра города; задаётся в паре с lat",
    )
    sort_weight: int = Field(
        0, ge=0, title="Вес сортировки",
        description="Вес для сортировки пикера (ORDER BY sort_weight DESC, name)",
    )

    @model_validator(mode="after")
    def _latlon_pair(self):
        if (self.lat is None) != (self.lon is None):
            raise ValueError("Координаты центра задаются парой: и lat, и lon")
        return self


class CityCreate(CityBase):
    pass


class CityUpdate(CityBase):
    pass


class CityResponse(CityBase):
    id: int

    model_config = ConfigDict(from_attributes=True)


class CitiesListResponse(BaseModel):
    current_city: CityResponse | None = None
    cities: list[CityResponse]

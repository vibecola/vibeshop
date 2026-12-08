"""Координаты точки продаж: у адреса без координат в DaData их вводят руками.

Раньше пара приходила только из подсказки и была заведомо в своих границах;
теперь её набирает человек, и NaN или широта 200 не должны дойти до PostGIS.
"""

import math

import pytest
from pydantic import ValidationError

from app.models.companies import AddressUpdate


def test_point_inside_bounds_is_accepted():
    addr = AddressUpdate(value="Ростовская обл, 2-й км, д 28", lat=47.290363, lon=39.527542)
    assert (addr.lat, addr.lon) == (47.290363, 39.527542)


@pytest.mark.parametrize(
    ("lat", "lon"),
    [(90.1, 0), (-90.1, 0), (0, 180.1), (0, -180.1), (math.nan, 0), (0, math.inf)],
)
def test_point_outside_bounds_is_rejected(lat, lon):
    with pytest.raises(ValidationError):
        AddressUpdate(value="x", lat=lat, lon=lon)

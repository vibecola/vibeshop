"""Закрытые списки деталей события (contact_method, share_channel, …).

Смысл проверок тот же, что у `test_analytics_sources.py`: значение уезжает в
первичный ключ вечной таблицы `breakdown_daily`, поэтому произвольная строка
туда попасть не должна — но и событие из-за незнакомого значения теряться не
должно тоже.
"""
from app.models import analytics_details as details


def test_known_value_passes_through():
    assert details.normalize("contact_method", "phone") == ("phone", None)


def test_case_and_spaces_are_normalized():
    """«Phone» и «phone » — один способ связи."""
    assert details.normalize("contact_method", " PHONE ") == ("phone", None)


def test_unknown_value_becomes_other_and_keeps_raw():
    """Новая сборка заводит канал раньше, чем о нём узнаёт бэкенд: терять из-за
    этого целый клик по контактам хуже, чем на время потерять его разрез."""
    canonical, raw = details.normalize("share_channel", "signal")
    assert canonical == details.UNKNOWN
    assert raw == "signal"


def test_raw_value_is_clipped():
    """Поле клиента не должно быть способом писать в JSONB что угодно."""
    _, raw = details.normalize("contact_method", "x" * 500)
    assert len(raw) == 64


def test_non_string_is_treated_as_unknown_not_as_absent():
    """Поле прислали, просто не то: разница видна в сырье по `_raw`."""
    canonical, raw = details.normalize("contact_method", 42)
    assert canonical == details.UNKNOWN
    assert raw == "42"


def test_absent_and_empty_give_nothing():
    assert details.normalize("contact_method", None) == (None, None)
    assert details.normalize("contact_method", "   ") == (None, None)


def test_concrete_messengers_are_kept_apart():
    """«Написали в телеграм» и «написали в вотсап» — разные каналы с разной
    конверсией; свалив их в `messenger`, мы выбросили бы ровно ту деталь, ради
    которой поле собирается."""
    for value in ("telegram", "whatsapp", "vk", "max"):
        assert details.normalize("share_channel", value) == (value, None)


def test_apply_normalizes_only_known_fields():
    """`attributes` остаётся местом для специфики любого действия: в ключ
    агрегата уезжают только перечисленные поля, остальные проходят насквозь."""
    out = details.apply({
        "contact_method": "PHONE",
        "share_channel": "signal",
        "related_entity_id": 12,
        "position": 3,
    })
    assert out["contact_method"] == "phone"
    assert out["share_channel"] == details.UNKNOWN
    assert out["share_channel_raw"] == "signal"
    assert out["related_entity_id"] == 12
    assert out["position"] == 3


def test_apply_does_not_mutate_the_input():
    """Словарь приходит из тела запроса, и править его на месте значило бы
    менять то, что вызывающий может использовать дальше."""
    source = {"contact_method": "PHONE"}
    details.apply(source)
    assert source == {"contact_method": "PHONE"}

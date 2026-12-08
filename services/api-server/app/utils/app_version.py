"""Сравнение версий мобильного приложения (semver).

Используется эндпоинтом проверки версии (`GET /app/version`): по platform и
версии клиента бэк выбирает статус — блок / предупреждение / инфо / всё ок.
"""
from app.models.app_version import AppVersionStatus


def parse_version(raw: str | None) -> tuple[int, ...] | None:
    """Разобрать semver-строку («1.4.0», «2.10.3») в кортеж чисел для сравнения.

    Отбрасывает суффиксы сборки/предрелиза («1.4.0-rc1», «1.4.0+build7»).
    Возвращает None, если строку нельзя интерпретировать как версию.
    """
    if not raw:
        return None
    core = raw.strip().split("+", 1)[0].split("-", 1)[0]
    parts = core.split(".")
    if not parts or not all(p.isdigit() for p in parts):
        return None
    return tuple(int(p) for p in parts)


def is_below(client: str | None, minimum: str | None) -> bool:
    """True, если версия клиента строго ниже minimum.

    «Мягко»: если минимум не задан или любую из версий не удалось распарсить —
    возвращает False (не форсим обновление). Лучше не заблокировать сомнительный
    кейс, чем отрезать живого пользователя из-за неожиданного формата версии.
    """
    c = parse_version(client)
    m = parse_version(minimum)
    if c is None or m is None:
        return False
    return c < m


def resolve_status(
    version: str | None,
    block_below: str | None,
    warn_below: str | None,
    latest: str | None,
) -> AppVersionStatus:
    """Статус версии клиента по серверным порогам (от самого строгого к мягкому).

    Пустой/непарсимый порог свой уровень не срабатывает (см. is_below), поэтому
    незаданные пороги просто пропускаются. При пустых порогах → up_to_date.
    """
    if is_below(version, block_below):
        return AppVersionStatus.update_required
    if is_below(version, warn_below):
        return AppVersionStatus.deprecated_soon
    if is_below(version, latest):
        return AppVersionStatus.update_available
    return AppVersionStatus.up_to_date

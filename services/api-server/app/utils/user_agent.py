"""Подпись устройства по User-Agent и Client Hints — для списка устройств,
получающих уведомления о заказах (NEC-456).

Разбор при чтении, а не при записи: в базе лежат сырые значения, и исправление
здесь сразу чинит подписи у старых строк.

Что из User-Agent не достать. Chrome на Android урезает его до «Android 10; K»
— модель и настоящую версию системы браузер отдаёт только через Client Hints,
их присылает сам клиент. Windows 10 и 11 обе пишут «Windows NT 10.0», и
различает их тоже только platformVersion. Safari подсказок не даёт вовсе,
поэтому Mac остаётся просто Mac, а iPad узнаётся по сенсорному экрану.
"""

import re
from dataclasses import dataclass
from typing import Literal

Platform = Literal["ios", "android", "windows", "macos", "linux", "other"]

HOME_SCREEN = "С экрана «Домой»"
UNKNOWN_DEVICE = "Неизвестное устройство"

# Порядок важен: у всех браузеров на Chromium в UA есть «Chrome/», а «Safari/»
# есть почти у всех вообще. Проверяем от самых узких признаков к широким.
_BROWSERS: tuple[tuple[str, str], ...] = (
    ("YaBrowser/", "Яндекс Браузер"),
    ("SamsungBrowser/", "Samsung Internet"),
    ("OPR/", "Opera"),
    ("Edg", "Edge"),  # Edg/ на компьютере, EdgA/ на Android
    ("Firefox/", "Firefox"),
    ("Chrome/", "Chrome"),
    ("Safari/", "Safari"),
)

_IOS = re.compile(r"\((iPhone|iPad|iPod)[^)]*?OS (\d+)_(\d+)")
_ANDROID = re.compile(r"Android (\d+)[\d.]*(?:; ([^;)]+))?")
# Слова, которые стоят на месте модели, но моделью не являются. «K» — заглушка
# урезанного UA Chrome, «Mobile» — Firefox.
_NOT_A_MODEL = {"K", "Mobile", "Tablet"}


@dataclass(frozen=True)
class DeviceInfo:
    platform: Platform
    device: str
    browser: str | None


def describe_device(
    user_agent: str | None,
    *,
    device_model: str | None = None,
    platform_version: str | None = None,
    is_touch: bool = False,
) -> DeviceInfo:
    ua = user_agent or ""
    browser = _browser(ua)

    ios = _IOS.search(ua)
    if ios:
        kind, major, minor = ios.groups()
        # На iOS уведомления бывают только у сайта с экрана «Домой», и движок
        # там всегда Safari — называть браузер незачем.
        return DeviceInfo("ios", f"{kind} · iOS {major}.{minor}", HOME_SCREEN)

    if "Android" in ua:
        return DeviceInfo("android", _android_label(ua, device_model, platform_version), browser)

    if "Macintosh" in ua:
        if is_touch:
            return DeviceInfo("ios", "iPad", HOME_SCREEN)
        return DeviceInfo("macos", "Mac", browser)

    if "Windows" in ua:
        return DeviceInfo("windows", _windows_label(platform_version), browser)

    if "CrOS" in ua:
        return DeviceInfo("linux", "Chromebook", browser)

    if "Linux" in ua:
        return DeviceInfo("linux", "Linux", browser)

    return DeviceInfo("other", UNKNOWN_DEVICE, browser)


def _browser(ua: str) -> str | None:
    for marker, name in _BROWSERS:
        if marker in ua:
            return name
    return None


def _major(version: str | None) -> int | None:
    if not version:
        return None
    head = version.strip().split(".", 1)[0]
    return int(head) if head.isdigit() else None


def _android_label(ua: str, device_model: str | None, platform_version: str | None) -> str:
    match = _ANDROID.search(ua)
    ua_version = match.group(1) if match else None
    ua_model = (match.group(2) or "").split(" Build/", 1)[0].strip() if match else ""
    # «Android 10; K» — урезанный UA: и модель, и версия в нём выдуманы.
    reduced = ua_model == "K"

    model = (device_model or "").strip() or (ua_model if ua_model and ua_model not in _NOT_A_MODEL else None)
    major = _major(platform_version)
    version = str(major) if major is not None else (None if reduced else ua_version)

    if model and version:
        return f"{model} · Android {version}"
    if model:
        return f"{model} · Android"
    if version:
        return f"Android {version}"
    return "Android"


def _windows_label(platform_version: str | None) -> str:
    # Client Hints: 13 и выше — Windows 11, от 1 до 10 — Windows 10, 0 —
    # Windows 7/8/8.1. Без подсказки десятку от одиннадцатой не отличить.
    major = _major(platform_version)
    if major is None or major == 0:
        return "Windows"
    return "Windows 11" if major >= 13 else "Windows 10"

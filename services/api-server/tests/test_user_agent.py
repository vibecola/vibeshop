"""Подпись устройства в списке получателей уведомлений (NEC-456)."""

import pytest

from app.utils.user_agent import HOME_SCREEN, UNKNOWN_DEVICE, DeviceInfo, describe_device

IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)
IPAD_OLD = (
    "Mozilla/5.0 (iPad; CPU OS 16_4 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/16.4 Mobile/15E148 Safari/604.1"
)
MAC_SAFARI = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Safari/605.1.15"
)
ANDROID_CHROME_REDUCED = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Mobile Safari/537.36"
)
ANDROID_YANDEX = (
    "Mozilla/5.0 (Linux; Android 13; SM-A525F) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 YaBrowser/24.4.3.101.00 SA/3 Mobile Safari/537.36"
)
ANDROID_FIREFOX = "Mozilla/5.0 (Android 14; Mobile; rv:128.0) Gecko/128.0 Firefox/128.0"
ANDROID_SAMSUNG = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) "
    "SamsungBrowser/25.0 Chrome/121.0.0.0 Mobile Safari/537.36"
)
WINDOWS_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)
WINDOWS_EDGE = WINDOWS_CHROME + " Edg/128.0.0.0"
WINDOWS_YANDEX = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 YaBrowser/24.4.0.0 Safari/537.36"
)
WINDOWS_OPERA = WINDOWS_CHROME + " OPR/113.0.0.0"
WINDOWS_FIREFOX = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:130.0) Gecko/20100101 Firefox/130.0"
LINUX_FIREFOX = "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0"
CHROMEBOOK = (
    "Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)


@pytest.mark.parametrize(
    "ua, hints, expected",
    [
        (IPHONE, {}, DeviceInfo("ios", "iPhone · iOS 17.5", HOME_SCREEN)),
        (IPAD_OLD, {}, DeviceInfo("ios", "iPad · iOS 16.4", HOME_SCREEN)),
        (MAC_SAFARI, {"is_touch": True}, DeviceInfo("ios", "iPad", HOME_SCREEN)),
        (MAC_SAFARI, {}, DeviceInfo("macos", "Mac", "Safari")),
        (
            ANDROID_CHROME_REDUCED,
            {"device_model": "SM-S918B", "platform_version": "14.0.0"},
            DeviceInfo("android", "SM-S918B · Android 14", "Chrome"),
        ),
        # Урезанный UA: «Android 10; K» — выдумка браузера, её не показываем.
        (ANDROID_CHROME_REDUCED, {}, DeviceInfo("android", "Android", "Chrome")),
        (ANDROID_YANDEX, {}, DeviceInfo("android", "SM-A525F · Android 13", "Яндекс Браузер")),
        (ANDROID_FIREFOX, {}, DeviceInfo("android", "Android 14", "Firefox")),
        (ANDROID_SAMSUNG, {}, DeviceInfo("android", "Android", "Samsung Internet")),
        (WINDOWS_CHROME, {"platform_version": "15.0.0"}, DeviceInfo("windows", "Windows 11", "Chrome")),
        (WINDOWS_EDGE, {"platform_version": "10.0.0"}, DeviceInfo("windows", "Windows 10", "Edge")),
        (WINDOWS_YANDEX, {}, DeviceInfo("windows", "Windows", "Яндекс Браузер")),
        (WINDOWS_OPERA, {}, DeviceInfo("windows", "Windows", "Opera")),
        (WINDOWS_FIREFOX, {}, DeviceInfo("windows", "Windows", "Firefox")),
        # platformVersion 0 — Windows 7/8.1: не выдаём её за десятку.
        (WINDOWS_CHROME, {"platform_version": "0.0.0"}, DeviceInfo("windows", "Windows", "Chrome")),
        (LINUX_FIREFOX, {}, DeviceInfo("linux", "Linux", "Firefox")),
        (CHROMEBOOK, {}, DeviceInfo("linux", "Chromebook", "Chrome")),
        ("", {}, DeviceInfo("other", UNKNOWN_DEVICE, None)),
        (None, {}, DeviceInfo("other", UNKNOWN_DEVICE, None)),
        ("curl/8.4.0", {}, DeviceInfo("other", UNKNOWN_DEVICE, None)),
    ],
)
def test_describe_device(ua, hints, expected):
    assert describe_device(ua, **hints) == expected

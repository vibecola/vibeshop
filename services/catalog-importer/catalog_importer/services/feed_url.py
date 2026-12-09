"""Определение парсера по URL фида.

Компания вводит на сайте только ссылку — какой парсер за ней стоит, решаем
здесь. Домен Tilda узнаётся однозначно, поэтому «принюхиваться» к телу ответа
(скачивать и угадывать формат) не нужно: детект работает до первого запроса.
"""

from __future__ import annotations

import posixpath
from urllib.parse import parse_qs, parse_qsl, urlencode, urlparse, urlsplit, urlunsplit

from catalog_importer.importers.apphome_commerceml import APPHOME_COMMERCE_ML_SLUG
from catalog_importer.importers.sonandsova import SONANDSOVA_SLUG
from catalog_importer.services import transistor_auth
from catalog_importer.services.google_drive import (
    GoogleDriveRejected,
    parse_google_drive_folder_url,
)

DEFAULT_FEED_SLUG = "yml"
TILDA_SLUG = "tilda"

# Слаги, работающие по API Tilda. Покомпанийный форк отличается только разбором
# ответа, а всё, что вокруг — качалка (принудительный `getcurrentpart` и обход
# срезов), нормализация ссылки и проверка обязательных параметров — у него
# ровно то же самое.
#
# Проверять надо именно вхождение в семейство, а не равенство `TILDA_SLUG`:
# незнакомый слаг тихо проваливается в generic-ветки, и это не ошибка, а три
# разных отложенных сбоя — фид качается без `getcurrentpart` (`parts: null`,
# все товары без категории), ссылка не канонизируется (возвращаются дубли),
# ссылка не валидируется (битый URL примется и упадёт часом позже.)
# Покомпанийный форк → базовый слаг, вместо которого он работает.
#
# Ссылка такого магазина от любой другой неотличима: `store.tildaapi.com` у всех
# один. Различает их КОМПАНИЯ, поэтому по URL форк не определяется никогда, а
# подставляется вместо базового слага для той компании, которой он выдан через
# `company_importer_access` (см. `_resolve_feed_slug` в intake).
#
# AppHome сюда не входит намеренно: он не форк, у него собственный домен, по
# которому и опознаётся, а доступ лишь закрывает его от чужих.
PERSONAL_FORKS: dict[str, str] = {SONANDSOVA_SLUG: TILDA_SLUG}


def forks_of(base_slug: str) -> frozenset[str]:
    """Покомпанийные форки указанного базового парсера."""
    return frozenset(fork for fork, base in PERSONAL_FORKS.items() if base == base_slug)


TILDA_FAMILY_SLUGS = frozenset({TILDA_SLUG}) | forks_of(TILDA_SLUG)

_TILDA_HOSTS = ("tildaapi.com",)

# Слаг выгрузки Transistor: хост тот же, на котором живёт её авторизация.
TRANSISTOR_SLUG = "transistor"
_TILDA_PATH_MARKER = "/api/getproductslist"


class FeedUrlError(ValueError):
    """URL непригоден для автосинка (нет обязательных параметров и т.п.)."""


def detect_importer_slug(url: str) -> str:
    """Возвращает slug парсера для ссылки фида.

    Tilda — по хосту store.tildaapi.com (или пути /api/getproductslist),
    Transistor — по хосту assets.transistor.ru, всё остальное считаем
    YML-фидом: это исторический дефолт, и «неизвестный XML» разумнее отдать
    YML-парсеру с внятной ошибкой разбора, чем отклонять ссылку на этапе
    создания.

    Хост — единственный дешёвый способ узнать выгрузку Transistor. По
    содержимому она опознаётся не хуже (`feed_sniff`), но за это приходится
    платить скачиванием, а весит она 112 МБ.
    """
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower()

    if host in {"drive.google.com", "docs.google.com"}:
        return APPHOME_COMMERCE_ML_SLUG
    if host == transistor_auth.AUTH_HOST:
        return TRANSISTOR_SLUG
    if any(host == h or host.endswith(f".{h}") for h in _TILDA_HOSTS):
        return TILDA_SLUG
    if _TILDA_PATH_MARKER in path:
        return TILDA_SLUG
    return DEFAULT_FEED_SLUG


def validate_feed_url(url: str, slug: str) -> None:
    """Проверяет, что по ссылке вообще можно синхронизироваться.

    Для Tilda обязателен storepartuid: без него API отвечает `Wrong
    storepartuid`, и компания узнала бы об этом только из статуса failed через
    час. recid тоже требуется API, проверяем оба.
    """
    if slug == APPHOME_COMMERCE_ML_SLUG:
        try:
            parse_google_drive_folder_url(url)
        except GoogleDriveRejected as exc:
            raise FeedUrlError(str(exc)) from exc
        return
    if slug not in TILDA_FAMILY_SLUGS:
        return

    query = parse_qs(urlparse(url).query)
    missing = [key for key in ("storepartuid", "recid") if not (query.get(key) or [""])[0].strip()]
    if missing:
        raise FeedUrlError(
            "ссылка Tilda должна содержать " + " и ".join(missing) + " — "
            "скопируйте адрес запроса getproductslist целиком"
        )


# Параметры Tilda, которые НЕ идентифицируют раздел:
#   c            — кэш-бастер, в ссылке из devtools это таймстамп: скопировали
#                  дважды, получили две «разные» ссылки на один раздел;
#   slice/size   — пагинация, tilda_fetcher проставляет её сам;
#   getcurrentpart — фетчер форсит его сам (без него parts приходит null);
#   getparts     — на выдачу не влияет вообще (проверено на живом API);
#   getoptions   — возвращает справочник опций магазина, парсер его не читает.
# Список — чёрный, а не белый: неизвестные параметры оставляем, вдруг у другого
# магазина они что-то значат.
_TILDA_VOLATILE_PARAMS = frozenset(
    {"c", "slice", "size", "getcurrentpart", "getparts", "getoptions"}
)


def normalize_feed_url(url: str, slug: str) -> str:
    """Канонический вид ссылки — чтобы UNIQUE (company_id, url) ловил дубли.

    Общее для всех фидов — только безопасное: пробелы по краям, фрагмент,
    регистр схемы и ХОСТА.

    Разбор и пересборку query делаем ТОЛЬКО для Tilda. Для произвольного фида
    поставщика это опасно: `parse_qsl`→`urlencode` перекодирует подпись
    (`sig=aB+cD/eF==` → `sig=aB+cD%2FeF%3D%3D`), а сортировка меняет порядок —
    провайдеры, сверяющие сырую query, начнут отвечать 403, и фид молча уйдёт в
    failed. У Tilda параметры простые и порядок проверен на живом API.

    Регистр приводим у хоста, а не у всего netloc: в нём может быть userinfo, и
    `Acme:PaSsW0rd@` в нижнем регистре — это сломанный basic-auth.

    Path не трогаем: без завершающего слэша `/api/getproductslist` отвечает 301
    (проверено), то есть «причёсывание» пути превратило бы ссылку в редирект.
    """
    parts = urlsplit(url.strip())

    if slug == APPHOME_COMMERCE_ML_SLUG:
        folder_id, resource_key = parse_google_drive_folder_url(url)
        query = urlencode({"resourcekey": resource_key}) if resource_key else ""
        return urlunsplit(
            ("https", "drive.google.com", f"/drive/folders/{folder_id}", query, "")
        )
    if slug in TILDA_FAMILY_SLUGS:
        pairs = [
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key.lower() not in _TILDA_VOLATILE_PARAMS
        ]
        query = urlencode(sorted(pairs), doseq=False)
    else:
        query = parts.query

    return urlunsplit((parts.scheme.lower(), _normalize_netloc(parts), parts.path, query, ""))


def _normalize_netloc(parts) -> str:
    """Нижний регистр только для хоста; userinfo и порт остаются как есть."""
    host = (parts.hostname or "").lower()
    if not host:
        return parts.netloc

    if ":" in host and not host.startswith("["):  # IPv6
        host = f"[{host}]"
    if parts.port is not None:
        host = f"{host}:{parts.port}"

    userinfo = parts.netloc.rpartition("@")[0]
    return f"{userinfo}@{host}" if userinfo else host


def companion_url(url: str, filename: str) -> str:
    """Ссылка на соседний файл выгрузки: то же место, другое имя.

    Формат, приезжающий несколькими файлами (`ImportParser.companion_files`),
    называет только имена — где лежит папка, знает ссылка источника, и компания
    вводит её одну. Query и фрагмент отбрасываются: они принадлежат основному
    файлу, и тащить их на справочник нет оснований.

    Имя приходит из реестра парсеров, то есть из нашего кода, но подниматься по
    дереву им нельзя ни при каких обстоятельствах — иначе ссылка источника
    становится способом попросить у чужого сервера произвольный путь.
    """
    if not filename or filename != posixpath.basename(filename):
        raise ValueError(f"имя соседнего файла не может содержать путь: {filename!r}")

    parts = urlsplit(url)
    directory = parts.path.rsplit("/", 1)[0]
    return urlunsplit((parts.scheme, parts.netloc, f"{directory}/{filename}", "", ""))

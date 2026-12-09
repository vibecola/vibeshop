"""Вход в дилерский кабинет Transistor (Arlight) и хранение сессии.

Выгрузка и все файлы к ней закрыты авторизацией: аноним получает 403. Логин —
обычная форма на корне `assets.transistor.ru` (скрытое `action=POST`,
`loginUser`, `loginPass`), успех виден по куке `authToken`, которую сервер
анонимному и отвергнутому гасит датой в прошлом.

Модуль намеренно не знает ни про фиды, ни про картинки: сессия нужна двум
разным процессам — планировщику (скачивание выгрузки) и image-воркеру
(скачивание фотографий), — и оба берут её отсюда.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time

import httpx

from catalog_importer.services import http_connect

log = logging.getLogger("catalog_importer.transistor_auth")

LOGIN_URL = "https://assets.transistor.ru/"

# Хост, файлы которого закрыты этой сессией. Привязка к ХОСТУ, а не к парсеру,
# потому что куки нужны там, где парсера нет: проба качает файл до того, как
# узнала формат, а image-воркер тянет фотографии, ничего не зная об импорте.
# Сравнение точное: `assets.transistor.ru.evil.example` — чужой домен, и наши
# дилерские куки ему не отдаются.
AUTH_HOST = "assets.transistor.ru"

# Кука, по которой видно, что мы вошли. Ответ формы всегда 200 и всегда HTML,
# так что по коду и телу отказ от успеха не отличить.
SESSION_COOKIE = "authToken"

# Значение, которым сервер гасит куку при отказе. Обычно httpx выбрасывает её
# сам (дата истечения в прошлом), но полагаться на это одно нельзя.
_DELETED = "deleted"

_LOGIN_TIMEOUT_S = 30.0

# Сессия живёт в Redis, а не в памяти процесса: скачивание выгрузки идёт в
# планировщике, скачивание фотографий — в image-воркере, и это разные
# контейнеры. Пятнадцать тысяч товаров дают десятки тысяч запросов за
# картинками; каждый со своим входом означал бы десятки тысяч логинов.
SESSION_KEY = "transistor:session"

# Замок на вход. Без него на первом же протухании сессии в форму постучатся
# все воркеры разом — а это ровно тот случай, когда чужой сервер начинает
# отвечать капчей или банить адрес.
LOCK_KEY = "transistor:session:login"

# Сколько храним сессию. Сколько она живёт на самом деле, поставщик не
# сообщает, поэтому короткий срок плюс перелогин по 403 — а не наоборот.
SESSION_TTL_S = 1800
_LOCK_TTL_S = 60

# Ожидание чужого входа: держать задачу дольше незачем, а войти самому в
# крайнем случае лучше, чем уронить импорт.
_WAIT_TOTAL_S = 10.0
_WAIT_POLL_S = 0.2


class TransistorAuthError(Exception):
    """Базовая ошибка входа."""


class TransistorAuthFailed(TransistorAuthError):
    """Войти нельзя: нет учётных данных или их не приняли. Повтор не поможет."""


class TransistorAuthRetriable(TransistorAuthError):
    """Временная беда на их стороне (сеть, таймаут, 5xx) — повторим позже."""


async def login(
    client: httpx.AsyncClient,
    *,
    login: str,
    password: str,
    timeout_s: float = _LOGIN_TIMEOUT_S,
) -> dict[str, str]:
    """Войти и вернуть куки сессии.

    Возвращает словарь, а не оставляет куки в клиенте: сессия кладётся в Redis
    и оттуда достаётся другим процессом, у которого свой httpx-клиент.
    """
    if not login.strip() or not password.strip():
        raise TransistorAuthFailed(
            "не настроены учётные данные Transistor "
            "(secrets/transistor_login.txt, secrets/transistor_password.txt)"
        )

    try:
        response = await client.post(
            LOGIN_URL,
            data={"action": "POST", "loginUser": login, "loginPass": password},
            timeout=http_connect.request_timeout(timeout_s),
            # По редиректу НЕ идём. Успешный вход отвечает 302 на «/» и уже
            # ставит куки — а статус целевой страницы к входу отношения не
            # имеет: проверено на живом кабинете, она отвечала 403, и удачный
            # вход выглядел как неверный пароль.
            follow_redirects=False,
        )
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise TransistorAuthRetriable(f"вход в Transistor не удался: {exc}") from exc

    if 500 <= response.status_code <= 599:
        raise TransistorAuthRetriable(
            f"форма входа Transistor вернула {response.status_code}"
        )
    if not 200 <= response.status_code <= 399:
        raise TransistorAuthFailed(
            f"форма входа Transistor вернула {response.status_code}"
        )

    cookies = {name: value for name, value in client.cookies.items()}
    token = cookies.get(SESSION_COOKIE, "")
    if not token or token == _DELETED:
        # Пароль или логин не приняли: страница отвечает той же формой и 200,
        # а куку сессии гасит. Единственный различимый признак — вот он.
        raise TransistorAuthFailed(
            "Transistor не принял логин или пароль (кука сессии не выдана)"
        )
    return cookies


def cookie_header(cookies: dict[str, str]) -> str | None:
    """Куки в заголовок `Cookie`.

    Заголовком, а не через cookie jar: качалка фида подменяет хост в URL на
    IP (SSRF-гард с пиннингом), и jar по домену такие куки не прикрепит.
    """
    if not cookies:
        return None
    return "; ".join(f"{name}={value}" for name, value in cookies.items())


# Имя `login` внутри `get_cookies` занято аргументом (это адрес учётной
# записи), поэтому саму функцию зовём через псевдоним.
_login = login


async def get_cookies(
    redis,
    client: httpx.AsyncClient,
    *,
    login: str,
    password: str,
    refresh: bool = False,
    wait_s: float = _WAIT_TOTAL_S,
) -> dict[str, str]:
    """Куки сессии: из Redis, а если их нет — войти и положить туда.

    `refresh=True` — сессию отвергли (403), нужна новая. Тогда сохранённая
    игнорируется, но вход всё равно один на всех: если кто-то уже входит,
    ждём его результат вместо второго стука в форму.
    """
    if not refresh:
        cached = await _read_session(redis)
        if cached:
            return cached

    if await redis.set(LOCK_KEY, "1", nx=True, ex=_LOCK_TTL_S):
        try:
            cookies = await _login(client, login=login, password=password)
            await redis.set(SESSION_KEY, json.dumps(cookies), ex=SESSION_TTL_S)
            log.info("вход в Transistor выполнен, сессия сохранена")
            return cookies
        finally:
            await redis.delete(LOCK_KEY)

    stored = await _wait_for_session(redis, wait_s)
    if stored:
        return stored

    # Ждали и не дождались: замок мог протухнуть вместе с процессом, который
    # его взял. Лишний вход дешевле остановленного импорта.
    log.warning("чужой вход в Transistor не завершился за %.1f с — входим сами", wait_s)
    cookies = await _login(client, login=login, password=password)
    await redis.set(SESSION_KEY, json.dumps(cookies), ex=SESSION_TTL_S)
    return cookies


async def _read_session(redis) -> dict[str, str] | None:
    raw = await redis.get(SESSION_KEY)
    if not raw:
        return None
    try:
        cookies = json.loads(raw)
    except (TypeError, ValueError):
        # Мусор в ключе не должен останавливать импорт: войдём заново.
        return None
    if not isinstance(cookies, dict) or not cookies.get(SESSION_COOKIE):
        return None
    return {str(name): str(value) for name, value in cookies.items()}


async def _wait_for_session(redis, wait_s: float) -> dict[str, str] | None:
    """Дождаться, пока входящий отпустит замок, и забрать его сессию."""
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if not await redis.exists(LOCK_KEY):
            break
        await asyncio.sleep(_WAIT_POLL_S)
    return await _read_session(redis)


def needs_session(url: str) -> bool:
    """Нужна ли этому адресу наша дилерская сессия."""
    try:
        host = httpx.URL(url).host
    except (httpx.InvalidURL, ValueError, TypeError):
        return False
    return bool(host) and host.lower() == AUTH_HOST


async def cookie_for_url(
    redis,
    url: str,
    *,
    login: str,
    password: str,
    refresh: bool = False,
    client: httpx.AsyncClient | None = None,
) -> str | None:
    """Заголовок `Cookie` для этого адреса или None, если он чужой.

    Единственная точка, через которую куки попадают в качалки. Решение
    принимается по хосту, поэтому ненастроенный логин Transistor остаётся бедой
    одного поставщика: проба чужой ссылки его даже не спросит.
    """
    if not needs_session(url):
        return None

    # Клиент заводим только когда он понадобился: на чужой ссылке сюда даже не
    # доходит, а вход случается раз в полчаса.
    owns_client = client is None
    http = client or http_connect.new_client(follow_redirects=True)
    try:
        cookies = await get_cookies(
            redis, http, login=login, password=password, refresh=refresh
        )
    finally:
        if owns_client:
            await http.aclose()
    return cookie_header(cookies)

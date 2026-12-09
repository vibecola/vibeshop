"""Вход в дилерский кабинет Transistor.

Форма на `assets.transistor.ru` — обычный POST на сам корень: скрытое поле
`action=POST`, `loginUser`, `loginPass`. Признак успеха — кука `authToken`:
анонимному и отвергнутому сервер её гасит (`authToken=deleted` с датой в
прошлом), поэтому её наличие и есть ответ «вошли».
"""

import httpx
import pytest
import pytest_asyncio

from catalog_importer.services import transistor_auth


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _accept(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        headers=[
            ("set-cookie", "PHPSESSID=abc123; path=/; HttpOnly"),
            ("set-cookie", "authToken=tok-42; path=/; HttpOnly"),
        ],
        text="<html>ok</html>",
    )


@pytest.mark.asyncio
async def test_login_sends_the_fields_the_form_declares():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content.decode()
        return _accept(request)

    async with _client(handler) as client:
        await transistor_auth.login(client, login="dealer@example.com", password="s3cret")

    assert seen["url"] == transistor_auth.LOGIN_URL
    assert "action=POST" in seen["body"]
    assert "loginUser=dealer%40example.com" in seen["body"]
    assert "loginPass=s3cret" in seen["body"]


@pytest.mark.asyncio
async def test_login_returns_every_cookie_the_server_set():
    async with _client(_accept) as client:
        cookies = await transistor_auth.login(
            client, login="dealer@example.com", password="s3cret"
        )

    assert cookies["authToken"] == "tok-42"
    assert cookies["PHPSESSID"] == "abc123"


@pytest.mark.asyncio
async def test_rejected_login_is_a_permanent_error():
    """Отказ виден не по коду ответа, а по погашенной куке: страница отдаёт 200."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers=[
                ("set-cookie", "PHPSESSID=abc123; path=/"),
                (
                    "set-cookie",
                    "authToken=deleted; expires=Thu, 01 Jan 1970 00:00:01 GMT; Max-Age=0; path=/",
                ),
            ],
            text="<html>форма снова</html>",
        )

    async with _client(handler) as client:
        with pytest.raises(transistor_auth.TransistorAuthFailed):
            await transistor_auth.login(
                client, login="dealer@example.com", password="wrong"
            )


@pytest.mark.asyncio
async def test_missing_credentials_never_reach_the_network():
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("до сети доходить не должно")

    async with _client(handler) as client:
        with pytest.raises(transistor_auth.TransistorAuthFailed, match="не настроены"):
            await transistor_auth.login(client, login="", password="s3cret")


@pytest.mark.asyncio
async def test_server_error_is_retriable_not_a_wrong_password():
    """5xx — это их беда, а не наш пароль: повтор на следующем тике."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="bad gateway")

    async with _client(handler) as client:
        with pytest.raises(transistor_auth.TransistorAuthRetriable):
            await transistor_auth.login(
                client, login="dealer@example.com", password="s3cret"
            )


@pytest.mark.asyncio
async def test_network_failure_is_retriable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    async with _client(handler) as client:
        with pytest.raises(transistor_auth.TransistorAuthRetriable):
            await transistor_auth.login(
                client, login="dealer@example.com", password="s3cret"
            )


def test_cookie_header_is_built_from_the_stored_pairs():
    header = transistor_auth.cookie_header({"authToken": "tok-42", "PHPSESSID": "abc"})

    assert header == "authToken=tok-42; PHPSESSID=abc"


def test_cookie_header_of_nothing_is_nothing():
    assert transistor_auth.cookie_header({}) is None



@pytest.mark.asyncio
async def test_login_succeeds_on_the_redirect_that_sets_the_cookie():
    """Успешный вход отвечает 302 и ставит куки — идти по редиректу не нужно.

    Проверено на живом кабинете: POST возвращает 302 на «/» с
    `PHPSESSID/authToken/authKey/email`. Если пойти по нему, результатом входа
    станет статус ЦЕЛЕВОЙ страницы, а она отвечает и 403 — и совершенно
    удачный вход выглядел бы как неверный пароль.
    """
    hops = []

    def handler(request: httpx.Request) -> httpx.Response:
        hops.append(str(request.url))
        if request.method == "POST":
            return httpx.Response(
                302,
                headers=[
                    ("location", "/"),
                    ("set-cookie", "PHPSESSID=abc123; path=/"),
                    ("set-cookie", "authToken=tok-42; path=/"),
                ],
            )
        return httpx.Response(403, text="<html>forbidden</html>")

    async with _client(handler) as client:
        cookies = await transistor_auth.login(
            client, login="dealer@example.com", password="s3cret"
        )

    assert cookies["authToken"] == "tok-42"
    assert len(hops) == 1, "по редиректу ходить незачем — куки уже выданы"


# ── Сессия в Redis: одна на два процесса ──────────────────────────────────
#
# Скачивание выгрузки живёт в планировщике, скачивание фотографий — в
# image-воркере. Логиниться каждому своим — это два аккаунта на один кабинет и
# гонка перелогинов на каждом 403.


class _CountingLogin:
    """Клиент, который считает входы и всегда отдаёт новую куку."""

    def __init__(self):
        self.calls = 0

    def client(self) -> httpx.AsyncClient:
        def handler(request: httpx.Request) -> httpx.Response:
            self.calls += 1
            return httpx.Response(
                200,
                headers=[("set-cookie", f"authToken=tok-{self.calls}; path=/")],
                text="ok",
            )

        return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest_asyncio.fixture
async def clean_session(redis_client):
    await redis_client.delete(transistor_auth.SESSION_KEY, transistor_auth.LOCK_KEY)
    yield redis_client
    await redis_client.delete(transistor_auth.SESSION_KEY, transistor_auth.LOCK_KEY)


@pytest.mark.asyncio
async def test_first_call_logs_in_and_stores_the_session(clean_session):
    counter = _CountingLogin()

    async with counter.client() as client:
        cookies = await transistor_auth.get_cookies(
            clean_session, client, login="dealer@example.com", password="s3cret"
        )

    assert cookies["authToken"] == "tok-1"
    assert counter.calls == 1
    assert await clean_session.ttl(transistor_auth.SESSION_KEY) > 0


@pytest.mark.asyncio
async def test_second_process_reuses_the_stored_session(clean_session):
    counter = _CountingLogin()

    async with counter.client() as first:
        await transistor_auth.get_cookies(
            clean_session, first, login="dealer@example.com", password="s3cret"
        )
    async with counter.client() as second:
        cookies = await transistor_auth.get_cookies(
            clean_session, second, login="dealer@example.com", password="s3cret"
        )

    assert cookies["authToken"] == "tok-1"
    assert counter.calls == 1


@pytest.mark.asyncio
async def test_refresh_forces_a_new_login(clean_session):
    """Перелогин по 403: сессия протухла, а в Redis лежит прежняя."""
    counter = _CountingLogin()

    async with counter.client() as client:
        await transistor_auth.get_cookies(
            clean_session, client, login="dealer@example.com", password="s3cret"
        )
        cookies = await transistor_auth.get_cookies(
            clean_session,
            client,
            login="dealer@example.com",
            password="s3cret",
            refresh=True,
        )

    assert cookies["authToken"] == "tok-2"
    assert counter.calls == 2


@pytest.mark.asyncio
async def test_a_refresh_already_in_flight_is_not_repeated(clean_session):
    """Замок держит второй вход: иначе десяток воркеров постучится в форму разом.

    Ждущий не логинится сам — он забирает сессию, которую положил победитель.
    """
    counter = _CountingLogin()
    await clean_session.set(transistor_auth.LOCK_KEY, "1", ex=30)
    await clean_session.set(
        transistor_auth.SESSION_KEY, '{"authToken": "tok-from-winner"}', ex=300
    )

    async with counter.client() as client:
        cookies = await transistor_auth.get_cookies(
            clean_session,
            client,
            login="dealer@example.com",
            password="s3cret",
            refresh=True,
            wait_s=0.1,
        )

    assert cookies["authToken"] == "tok-from-winner"
    assert counter.calls == 0


# ── Кому вообще нужна сессия ──────────────────────────────────────────────
#
# Авторизация привязана к ХОСТУ, а не к парсеру: куки нужны и пробе (формат
# ещё неизвестен), и image-воркеру (парсера там нет вовсе).


@pytest.mark.parametrize(
    "url",
    [
        "https://assets.transistor.ru/catalog/v3/sites/products.xml",
        "https://assets.transistor.ru/files/v3/sites/file.file?id=ABC",
        "http://ASSETS.TRANSISTOR.RU/catalog/v3/sites/groups.xml",
    ],
)
def test_their_host_needs_a_session(url):
    assert transistor_auth.needs_session(url) is True


@pytest.mark.parametrize(
    "url",
    [
        "https://transistor.ru/catalog/v3/sites/products.xml",
        "https://assets.transistor.ru.evil.example/products.xml",
        "https://supplier.test/export.yml",
        "not a url at all",
    ],
)
def test_everyone_else_gets_no_cookies(url):
    """Чужому хосту наши дилерские куки не отдаются ни при каких условиях."""
    assert transistor_auth.needs_session(url) is False


@pytest.mark.asyncio
async def test_cookie_for_url_logs_in_and_returns_a_header(clean_session):
    counter = _CountingLogin()

    async with counter.client() as client:
        header = await transistor_auth.cookie_for_url(
            clean_session,
            "https://assets.transistor.ru/catalog/v3/sites/products.xml",
            login="dealer@example.com",
            password="s3cret",
            client=client,
        )

    assert header == "authToken=tok-1"


@pytest.mark.asyncio
async def test_cookie_for_a_foreign_url_never_touches_the_network(clean_session):
    def handler(request):  # pragma: no cover
        raise AssertionError("чужой хост, входить незачем")

    async with _client(handler) as client:
        header = await transistor_auth.cookie_for_url(
            clean_session,
            "https://supplier.test/export.yml",
            login="dealer@example.com",
            password="s3cret",
            client=client,
        )

    assert header is None


@pytest.mark.asyncio
async def test_missing_credentials_do_not_break_other_feeds(clean_session):
    """Не настроенный логин — беда только этого поставщика.

    Проба чужой ссылки не должна падать из-за того, что у нас нет пароля от
    Transistor, поэтому решение принимается по хосту, а не глобально.
    """
    def handler(request):  # pragma: no cover
        raise AssertionError("до сети доходить не должно")

    async with _client(handler) as client:
        with pytest.raises(transistor_auth.TransistorAuthFailed):
            await transistor_auth.cookie_for_url(
                clean_session,
                "https://assets.transistor.ru/catalog/v3/sites/products.xml",
                login="",
                password="",
                client=client,
            )

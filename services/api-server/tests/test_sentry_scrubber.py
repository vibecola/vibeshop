"""Машинные токены не уезжают в GlitchTip вместе с трассировкой.

Событие 228 (20.09.2026, `/api/import/uploads/active`) приехало с боевым
`X-Admin-Token` в открытом виде. Утёк он не из заголовков запроса — те
чистятся, — а из локальной переменной кадра: httpx складывает заголовки в
словарь `headers` и держит его в кадре `_client.get`. Штатный `EventScrubber`
туда не добирается по двум причинам сразу, и обе закреплены тестами ниже:

* `recursive=False` по умолчанию — чистится только верхний уровень `vars`,
  внутрь вложенного словаря скраббер не заходит;
* `x-admin-token` нет в `DEFAULT_DENYLIST` — сравнение идёт по целому имени
  ключа, и подстрока `token` внутри него не срабатывает.

Поэтому одной правки мало, и тест на «умолчания не спасают» здесь не для
красоты: он сторожит причину, по которой в `build_event_scrubber` стоят оба
аргумента.
"""
import pytest

# Скраббер живёт в sentry-sdk, а tests/conftest.py умеет подменять его заглушкой,
# если пакета нет. Заглушка несёт только init, и тогда проверять тут нечего.
pytest.importorskip("sentry_sdk.scrubber")

from sentry_sdk.scrubber import EventScrubber  # noqa: E402

from app.utils.sentry_scrubber import build_event_scrubber  # noqa: E402

# Формой и именами повторяет кадр из события 228; значение — выдуманное.
TOKEN = "gm2dK2VSUKA63jU3igQ0m2XBu9kbYHsDsDR0uToLbQX9qsc1dipR36Akb6CvHoAO"


def _event(header_name: str = "X-Admin-Token") -> dict:
    return {
        "exception": {
            "values": [
                {
                    "type": "ConnectError",
                    "stacktrace": {
                        "frames": [
                            {
                                "function": "get",
                                "vars": {
                                    "url": "'http://catalog-importer:8005/import/uploads/active'",
                                    "headers": {header_name: f"'{TOKEN}'"},
                                    "params": {"limit": "100", "company_id": "78"},
                                },
                            }
                        ]
                    },
                }
            ]
        }
    }


def _frame_vars(event: dict) -> dict:
    return event["exception"]["values"][0]["stacktrace"]["frames"][0]["vars"]


def test_default_scrubber_leaks_the_token():
    """Улика: почему правка вообще понадобилась."""
    event = _event()

    EventScrubber().scrub_event(event)

    assert TOKEN in str(_frame_vars(event)["headers"])


def test_recursive_alone_is_not_enough():
    """Одного захода вглубь мало: имени заголовка нет в списке по умолчанию."""
    event = _event()

    EventScrubber(recursive=True).scrub_event(event)

    assert TOKEN in str(_frame_vars(event)["headers"])


@pytest.mark.parametrize(
    "header_name",
    ["X-Admin-Token", "x-admin-token", "X-Service-Token", "X-Test-Token"],
)
def test_machine_tokens_are_filtered(header_name):
    event = _event(header_name)

    build_event_scrubber().scrub_event(event)

    # Сверяем не только слот, но и всё событие целиком: токен не должен
    # остаться ни в одном соседнем кадре.
    assert _frame_vars(event)["headers"][header_name].value == "[Filtered]"
    assert TOKEN not in str(event)


def test_ordinary_values_survive():
    """Рекурсия не должна вычистить то, ради чего событие и читают."""
    event = _event()

    build_event_scrubber().scrub_event(event)

    variables = _frame_vars(event)
    assert variables["params"] == {"limit": "100", "company_id": "78"}
    assert "catalog-importer:8005" in variables["url"]


def _asgi_event(header_name: bytes = b"x-admin-token") -> dict:
    """Форма из события API-24: ASGI-заголовки парами, уже сериализованные.

    К моменту работы скраббера `vars` кадра прошли через serialize, поэтому
    байтовые строки лежат своими repr, а кортежи стали списками.
    """
    headers = [
        [repr(b"host"), repr(b"api-server:8000")],
        [repr(b"content-type"), repr(b"application/json")],
        [repr(header_name), repr(TOKEN.encode())],
        [repr(b"cookie"), repr(b"access_token=secret-session")],
    ]
    return {
        "exception": {
            "values": [
                {
                    "type": "UniqueViolationError",
                    "stacktrace": {
                        "frames": [
                            {
                                "function": "dispatch",
                                "vars": {
                                    "scope": {"type": "'http'", "headers": headers},
                                    "request": {"method": "'POST'", "headers": [list(p) for p in headers]},
                                },
                            }
                        ]
                    },
                }
            ]
        }
    }


def test_default_scrubber_leaks_asgi_header_pairs():
    """Улика: пары заголовков по именам ключей не чистятся даже рекурсивно."""
    event = _asgi_event()

    EventScrubber(recursive=True, denylist=["x-admin-token"]).scrub_event(event)

    assert TOKEN in str(event)


@pytest.mark.parametrize(
    "header_name", [b"x-admin-token", b"x-service-token", b"x-test-token"]
)
def test_asgi_header_pairs_are_filtered(header_name):
    event = _asgi_event(header_name)

    build_event_scrubber().scrub_event(event)

    assert TOKEN not in str(event)
    assert "secret-session" not in str(event)
    variables = _frame_vars(event)
    for slot in ("scope", "request"):
        pairs = {name: value for name, value in variables[slot]["headers"]}
        assert pairs[repr(header_name)].value == "[Filtered]"
        # Остальные заголовки нужны для разбора ошибки и остаются как есть.
        assert pairs[repr(b"host")] == repr(b"api-server:8000")
        assert pairs[repr(b"content-type")] == repr(b"application/json")


def test_ordinary_two_item_lists_survive():
    """Пара, первый элемент которой не заголовок из списка, не трогается."""
    event = _event()
    _frame_vars(event)["skus"] = ["'ABC-1'", "'ABC-2'"]

    build_event_scrubber().scrub_event(event)

    assert _frame_vars(event)["skus"] == ["'ABC-1'", "'ABC-2'"]

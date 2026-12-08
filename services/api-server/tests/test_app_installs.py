"""Приём постбэка AppMetrica об установке приложения и чтение собранного.

Юнит-тесты ручки приёма: проверка токена, отсев неразрешившихся макросов и
состав полей, уезжающих в Redis Stream. Без сети и без Redis — xadd подменён.

Плюс подстановка названий и логотипов в отчёт (`_attach_companies`): join
живёт в api-server, потому что сервис аналитики о `mydb` не знает, и ломаться
он не имеет права — отчёт без подписей лучше отсутствующего отчёта.
"""

import pytest
from fastapi import HTTPException

from app.config import settings
from app.routers import app_installs

TOKEN = "appmetrica-test-token"


class FakeRedis:
    """Ловит XADD (имя стрима, поля, maxlen) и держит кэш `ref` → `company_id`."""

    def __init__(self):
        self.calls = []
        self.store: dict[str, str] = {}

    async def xadd(self, name, fields, maxlen=None, approximate=True):
        self.calls.append((name, fields, maxlen))
        return "1-0"

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(settings, "APPMETRICA_TOKEN", TOKEN)
    return TOKEN


async def call(redis, **kwargs):
    """`ref` не задан по умолчанию — тесты ниже не трогают резолвинг компании
    (это отдельный путь через `CompanyRepository`/Redis-кэш), только сборку
    полей стрима из остальных параметров."""
    params = {
        "token": TOKEN,
        "ref": "",
        "company_name": "",
        "device_id": "",
        "install_ts": "",
        "os": "",
        "click_id": "",
        "model": "",
        "match_type": "",
    }
    params.update(kwargs)
    return await app_installs.appmetrica_callback(redis=redis, pool=None, **params)


@pytest.mark.asyncio
async def test_publishes_install_to_stream(token):
    redis = FakeRedis()

    result = await call(
        redis,
        company_name="ООО Ромашка",
        device_id="9876543210987654321",
        install_ts="1750000000",
        os="android",
        click_id="abc-123",
        click_ts="1749999900",
        transaction_id="tx-1",
        model="Pixel 8",
        match_type="referrer",
    )

    assert result == {"status": "ok"}
    stream, fields, maxlen = redis.calls[0]
    assert stream == "analytics:app_install"
    assert maxlen == app_installs._STREAM_MAXLEN
    assert fields["company_name"] == "ООО Ромашка"
    assert fields["device_id"] == "9876543210987654321"
    assert fields["click_id"] == "abc-123"
    assert fields["install_ts"] == "1750000000"
    assert fields["os"] == "android"
    assert fields["model"] == "Pixel 8"
    assert fields["match_type"] == "referrer"
    # Ключ дедупликации ретраев (миграция 024 сервиса аналитики). click_id им
    # быть перестал: на Android его нет никогда — Install Referrer не создаёт
    # объекта клика, и по пустому ключу ретраи не схлопывались.
    assert fields["transaction_id"] == "tx-1"
    assert fields["click_ts"] == "1749999900"
    # Время получения ставит сервер — по нему видно задержку доставки постбэка.
    assert fields["received_ts"].isdigit()


@pytest.mark.asyncio
async def test_referrer_install_carries_a_dedup_key(token):
    """Android: клика нет, ключ дедупликации всё равно есть.

    Атрибуция через Google Play Install Referrer не создаёт объекта клика, и
    {click_id} приезжает пустым — так постбэк приходит на самом деле (проверено
    на проде 21.08.2026). До миграции 024 такая строка уезжала в стрим без
    единого ключа, и каждый ретрай AppMetrica писал новую установку.
    """
    redis = FakeRedis()

    await call(
        redis,
        company_name="estetika_prostranstva",
        device_id="1569940886972948181",
        install_ts="1787315398",
        os="android",
        click_id="",
        click_ts="",
        transaction_id="tx-referrer",
        match_type="referrer",
    )

    _, fields, _ = redis.calls[0]
    assert fields["transaction_id"] == "tx-referrer"
    # Пустые click_id и click_ts не едут вовсе: «клика не было» и «клик в эпоху
    # Unix» — разные вещи, и вторая была бы нулевым окном атрибуции на экране.
    assert "click_id" not in fields
    assert "click_ts" not in fields


@pytest.mark.asyncio
async def test_wrong_token_is_rejected(token):
    redis = FakeRedis()

    with pytest.raises(HTTPException) as exc:
        await call(redis, token="не тот", device_id="d1")

    assert exc.value.status_code == 403
    assert redis.calls == []


@pytest.mark.asyncio
async def test_unset_token_closes_the_endpoint(monkeypatch):
    """Пустой секрет закрывает ручку, а не открывает её всем подряд."""
    monkeypatch.setattr(settings, "APPMETRICA_TOKEN", "")
    redis = FakeRedis()

    with pytest.raises(HTTPException) as exc:
        await app_installs.appmetrica_callback(
            redis=redis, pool=None, token="", ref="", company_name="",
            device_id="d1", install_ts="", os="", click_id="", model="",
            match_type="",
        )

    assert exc.value.status_code == 403
    assert redis.calls == []


@pytest.mark.asyncio
async def test_missing_device_id_is_ignored_with_200(token):
    """Ретраить такое бессмысленно: шаблон ссылки от повтора не починится."""
    redis = FakeRedis()

    result = await call(redis, ref="d7ae7fd8970c")

    assert result == {"status": "ignored"}
    assert redis.calls == []


@pytest.mark.asyncio
async def test_unresolved_macros_are_dropped(token):
    """«{company_name}» — не название компании, а неразрешившийся макрос."""
    redis = FakeRedis()

    await call(
        redis,
        ref="{ref}",
        company_name="{company_name}",
        device_id="d1",
        click_id="{click_id}",
        click_ts="{click_timestamp}",
        transaction_id="{transaction_id}",
        install_ts="{install_timestamp}",
        match_type="{match_type}",
    )

    _, fields, _ = redis.calls[0]
    assert set(fields) == {"device_id", "received_ts"}


@pytest.mark.asyncio
async def test_unknown_ref_keeps_the_install(token, monkeypatch):
    """Факт установки дороже её источника: неизвестный `ref` — строка без company_id."""
    redis = FakeRedis()
    monkeypatch.setattr(
        app_installs.CompanyRepository, "get_by_ref_token",
        lambda self, ref: _async_none(),
    )

    await call(redis, ref="неизвестный-токен", device_id="d1")

    _, fields, _ = redis.calls[0]
    assert "company_id" not in fields
    assert fields["device_id"] == "d1"


async def _async_none():
    return None


@pytest.mark.asyncio
async def test_long_values_are_clipped(token):
    """Потолки длины — защита в глубину: строки едут в вечную таблицу."""
    redis = FakeRedis()

    await call(
        redis,
        device_id="x" * (app_installs._MAX_DEVICE_ID + 50),
        model="y" * (app_installs._MAX_MODEL + 50),
    )

    _, fields, _ = redis.calls[-1]
    assert len(fields["device_id"]) == app_installs._MAX_DEVICE_ID
    assert len(fields["model"]) == app_installs._MAX_MODEL


# ─────────────────────────────────────────────────────────────
# Подписи компаний в отчёте
# ─────────────────────────────────────────────────────────────


class FakeCompanyRepo:
    """Отдаёт заготовленные записи; считает, сколько раз её спросили."""

    def __init__(self, rows, error=None):
        self.rows = rows
        self.error = error
        self.calls = []

    async def get_brief_by_ids(self, company_ids):
        self.calls.append(list(company_ids))
        if self.error:
            raise self.error
        return [r for r in self.rows if r["id"] in set(company_ids)]


def company(id_, name):
    return {
        "id": id_,
        "name": name,
        "logo": f"https://cdn/{id_}.png",
        "logo_thumbnail": f"https://cdn/{id_}-thumb.png",
    }


@pytest.mark.asyncio
async def test_attaches_name_and_logo_keeping_the_slug():
    """Slug из ссылки остаётся на месте: он след того, по какой ссылке пришли."""
    report = {
        "by_company": [{"company_id": 22, "company_name": "bobus", "installs": 5, "devices": 5}],
        "rows": [{"company_id": 22, "company_name": "bobus", "device_id": "d1"}],
    }
    repo = FakeCompanyRepo([company(22, "ООО «Бобус»")])

    await app_installs._attach_companies(report, repo)

    row = report["by_company"][0]
    assert row["company_name"] == "bobus"
    assert row["company"]["name"] == "ООО «Бобус»"
    assert row["company"]["logo_thumbnail"] == "https://cdn/22-thumb.png"
    assert report["rows"][0]["company"]["name"] == "ООО «Бобус»"


@pytest.mark.asyncio
async def test_asks_the_database_once_for_all_rows():
    """Одна и та же компания в тысяче строк — один запрос, а не тысяча."""
    report = {
        "by_company": [
            {"company_id": 22, "company_name": "a"},
            {"company_id": 7, "company_name": "b"},
        ],
        "rows": [{"company_id": 22, "company_name": "a"} for _ in range(50)],
    }
    repo = FakeCompanyRepo([company(22, "Двадцать два"), company(7, "Семь")])

    await app_installs._attach_companies(report, repo)

    assert repo.calls == [[7, 22]]


@pytest.mark.asyncio
async def test_unknown_company_stays_null():
    """Компанию удалили — подписи нет, но установка в отчёте остаётся."""
    report = {"by_company": [{"company_id": 999, "company_name": "gone", "installs": 3}], "rows": []}
    repo = FakeCompanyRepo([])

    await app_installs._attach_companies(report, repo)

    assert report["by_company"][0]["company"] is None
    assert report["by_company"][0]["installs"] == 3


@pytest.mark.asyncio
async def test_bucket_without_company_is_not_looked_up():
    """company_id = null — не компания, спрашивать про неё нечего."""
    report = {"by_company": [{"company_id": None, "company_name": "", "installs": 4}], "rows": []}
    repo = FakeCompanyRepo([])

    await app_installs._attach_companies(report, repo)

    assert repo.calls == []
    assert "company" not in report["by_company"][0]


@pytest.mark.asyncio
async def test_database_failure_leaves_the_numbers_intact():
    """Сбой БД отчёт не роняет: числа установок важнее подписей."""
    report = {"by_company": [{"company_id": 22, "company_name": "bobus", "installs": 9}], "rows": []}
    repo = FakeCompanyRepo([], error=RuntimeError("БД недоступна"))

    await app_installs._attach_companies(report, repo)

    assert report["by_company"][0]["installs"] == 9
    assert "company" not in report["by_company"][0]
# ─────────────────────────────────────────────────────────────
# Переходы по партнёрской ссылке (/r/{ref} → POST /api/am-click)
# ─────────────────────────────────────────────────────────────


def _fake_ref_lookup(monkeypatch, record):
    monkeypatch.setattr(
        app_installs.CompanyRepository, "get_by_ref_token",
        lambda self, ref: _async_value(record),
    )


async def _async_value(value):
    return value


@pytest.mark.asyncio
async def test_click_publishes_to_stream_and_returns_name(monkeypatch):
    """Переход уезжает в свой стрим, а вызывающий получает НАСТОЯЩЕЕ название.

    Slug строит frontend-next: транслит — компромисс ради читаемости ссылки, а
    не формат хранения, и второй его реализацией здесь мы завели бы два
    расходящихся написания одного имени.
    """
    redis = FakeRedis()
    _fake_ref_lookup(monkeypatch, {"id": 42, "name": "ООО «Ромашка»"})

    result = await app_installs.app_click(
        app_installs.AppClickIn(
            ref="a1b2c3d4e5f6",
            click_uid="uid-1",
            platform="android",
            user_agent="Mozilla/5.0 (Linux; Android 14)",
            clicked_ts=1755000000000,
        ),
        redis=redis,
        pool=None,
    )

    assert result == {"company_id": 42, "company_name": "ООО «Ромашка»"}
    stream, fields, _ = redis.calls[0]
    assert stream == app_installs._CLICK_STREAM
    assert fields["company_id"] == "42"
    assert fields["company_name"] == "ООО «Ромашка»"
    assert fields["platform"] == "android"
    assert fields["user_agent"] == "Mozilla/5.0 (Linux; Android 14)"
    assert fields["click_uid"] == "uid-1"
    assert fields["clicked_ts"] == "1755000000000"


@pytest.mark.asyncio
async def test_click_with_unknown_ref_is_still_recorded(monkeypatch):
    """Неизвестный токен — переход без компании, а не отказ: переход состоялся."""
    redis = FakeRedis()
    _fake_ref_lookup(monkeypatch, None)

    result = await app_installs.app_click(
        app_installs.AppClickIn(ref="000000000000", platform="ios"),
        redis=redis,
        pool=None,
    )

    assert result == {"company_id": None, "company_name": ""}
    _, fields, _ = redis.calls[0]
    assert "company_id" not in fields
    assert fields["platform"] == "ios"


@pytest.mark.asyncio
async def test_click_clips_user_agent(monkeypatch):
    """UA режется по своему потолку — он едет в таблицу без срока хранения."""
    redis = FakeRedis()
    _fake_ref_lookup(monkeypatch, {"id": 7, "name": "Бобус"})

    await app_installs.app_click(
        app_installs.AppClickIn(
            ref="a1b2c3d4e5f6",
            user_agent="u" * (app_installs._MAX_USER_AGENT + 100),
        ),
        redis=redis,
        pool=None,
    )

    _, fields, _ = redis.calls[0]
    assert len(fields["user_agent"]) == app_installs._MAX_USER_AGENT


@pytest.mark.asyncio
async def test_click_reuses_cached_ref(monkeypatch):
    """Кэш держит id и название одной строкой: два ключа — два похода в Redis."""
    redis = FakeRedis()
    redis.store[f"{app_installs._REF_CACHE_PREFIX}a1b2c3d4e5f6"] = "42:ООО «Ромашка»"
    _fake_ref_lookup(monkeypatch, None)  # БД спрашивать не должны вовсе

    result = await app_installs.app_click(
        app_installs.AppClickIn(ref="a1b2c3d4e5f6"), redis=redis, pool=None
    )

    assert result == {"company_id": 42, "company_name": "ООО «Ромашка»"}
    _, fields, _ = redis.calls[0]
    assert fields["company_id"] == "42"

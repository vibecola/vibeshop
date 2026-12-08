import os
import sys
import types
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Set environment variables BEFORE importing any app application code
os.environ['JWT_SECRET_KEY'] = 'test_jwt_secret_key_for_testing_only_32chars'
os.environ['ADMIN_TOKEN'] = 'test_admin_token_for_testing'
# Ensure we verify against these values
os.environ['DB_PASSWORD'] = 'test_db_password'
# Disable Sentry in tests — prevents background worker from blocking on network I/O
os.environ['SENTRY_DSN'] = ''
# Disable ntfy in tests — иначе тесты на срабатывание лимитов картинок реально
# стучатся в ntfy.sh и шлют мусор в боевой топик.
os.environ['NTFY_ENABLED'] = 'False'

# Отключаем fallback на secrets/ в корне монорепо. Без этого набор читал секреты
# разработчика: локально зелёный, на раннере — 11 падений (прод-валидаторы S3 и
# Typesense, пустой api_key клиента, 401 на X-Service-Token), потому что каталога
# там нет. Теперь источник значений один и тот же в обоих местах — env ниже.
os.environ['BUILDSHOP_SECRETS_DIR'] = os.path.join(os.path.dirname(__file__), '_no_secrets_dir')

# Значения, которые раньше приезжали из secrets/. Тесты, которым нужно ОТСУТСТВИЕ
# ключа, удаляют переменную сами (monkeypatch.delenv), так что дефолты им не мешают.
os.environ['SERVICE_TOKEN'] = 'test_service_token'
os.environ['TYPESENSE_API_KEY'] = 'test_typesense_api_key'
os.environ['TYPESENSE_SEARCH_KEY'] = 'test_typesense_search_key'
os.environ['S3_ACCESS_KEY'] = 'test_s3_access_key'
# Пилот комплектации снят: тесты раздела ходят под любыми компаниями и дизайнерами,
# сам пилот проверяет tests/test_procurement_pilot.py.
os.environ['PROCUREMENT_PILOT_COMPANY_IDS'] = '[]'
os.environ['PROCUREMENT_PILOT_SPECIALIST_USERNAMES'] = '[]'
os.environ['S3_SECRET_KEY'] = 'test_s3_secret_key'
# NEC-465: прод-валидатор требует секрет длиннее 32 символов, поэтому тестам,
# которые собирают Settings с ENV=prod, нужно непустое значение. Длина здесь
# осмысленная, а не «лишь бы прошло»: короткое значение сделало бы тест
# зависимым от текущего порога.
os.environ['MOBILE_HMAC_SECRET'] = 'test_mobile_hmac_secret_0123456789abcdef'

# Add project root to path if needed (though pytest usually handles this)
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    import typesense  # noqa: F401
except ModuleNotFoundError:
    fake_typesense = types.ModuleType("typesense")
    fake_exceptions = types.ModuleType("typesense.exceptions")

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs

    class ObjectAlreadyExists(Exception):
        pass

    class ObjectNotFound(Exception):
        pass

    fake_typesense.Client = _FakeClient
    fake_exceptions.ObjectAlreadyExists = ObjectAlreadyExists
    fake_exceptions.ObjectNotFound = ObjectNotFound
    fake_typesense.exceptions = fake_exceptions
    sys.modules["typesense"] = fake_typesense
    sys.modules["typesense.exceptions"] = fake_exceptions

try:
    import argon2  # noqa: F401
except ModuleNotFoundError:
    fake_argon2 = types.ModuleType("argon2")
    fake_argon2_exceptions = types.ModuleType("argon2.exceptions")

    class PasswordHasher:
        def __init__(self, *args, **kwargs):
            pass

        def hash(self, password: str) -> str:
            return f"hashed:{password}"

        def verify(self, hashed_password: str, plain_password: str) -> bool:
            return hashed_password == f"hashed:{plain_password}"

    class InvalidHashError(Exception):
        pass

    class VerifyMismatchError(Exception):
        pass

    fake_argon2.PasswordHasher = PasswordHasher
    fake_argon2_exceptions.InvalidHashError = InvalidHashError
    fake_argon2_exceptions.VerifyMismatchError = VerifyMismatchError
    sys.modules["argon2"] = fake_argon2
    sys.modules["argon2.exceptions"] = fake_argon2_exceptions

try:
    import sentry_sdk  # noqa: F401
except ModuleNotFoundError:
    fake_sentry_sdk = types.ModuleType("sentry_sdk")
    fake_sentry_sdk.init = lambda *args, **kwargs: None
    sys.modules["sentry_sdk"] = fake_sentry_sdk

try:
    import slowapi  # noqa: F401
except ModuleNotFoundError:
    fake_slowapi = types.ModuleType("slowapi")
    fake_slowapi_errors = types.ModuleType("slowapi.errors")
    fake_slowapi_util = types.ModuleType("slowapi.util")

    class RateLimitExceeded(Exception):
        def __init__(self, detail="rate limit exceeded"):
            self.detail = detail

    class Limiter:
        def __init__(self, *args, **kwargs):
            pass

        def limit(self, *args, **kwargs):
            def decorator(func):
                return func
            return decorator

    def get_remote_address(request):
        return "127.0.0.1"

    fake_slowapi.Limiter = Limiter
    fake_slowapi_errors.RateLimitExceeded = RateLimitExceeded
    fake_slowapi_util.get_remote_address = get_remote_address
    sys.modules["slowapi"] = fake_slowapi
    sys.modules["slowapi.errors"] = fake_slowapi_errors
    sys.modules["slowapi.util"] = fake_slowapi_util

# Patch setup_search_key at the source module level so all importers see the mock.
# This must happen before any test file imports app.main, so we put it here in conftest.
# Note: app.main uses `from app.typesense.setup_collections import setup_search_key`
# which creates a local binding in app.main. We patch the source so that if the module
# hasn't been imported yet, the patched version is used. For already-imported modules,
# we also patch app.main directly once it's available.
_setup_patcher = patch("app.typesense.setup_collections.setup_search_key", lambda: None)
_setup_patcher.start()

# Patch asyncio.to_thread so that lifespan's `await asyncio.to_thread(setup_search_key)`
# doesn't spin up a real thread. Real threads cause event-loop ThreadPoolExecutor
# shutdown to block during TestClient teardown, hanging the entire test suite.
async def _noop_to_thread(func, *args, **kwargs):
    return func(*args, **kwargs)

_to_thread_patcher = patch("asyncio.to_thread", _noop_to_thread)
_to_thread_patcher.start()


@pytest.fixture(autouse=True)
def _stub_app_lifespan():
    """Не запускать боевой startup в тестах.

    Сорок файлов поднимают приложение как `with TestClient(app)`, и до этой
    фикстуры на КАЖДЫЙ такой тест отрабатывал lifespan из app/main.py: коннект
    к БД и Redis, setup_search_key в Typesense (живой HTTP), инициализация
    S3/gRPC/аналитики и восемь фоновых циклов. Ни одного из этих сервисов в CI
    и на машине разработчика нет, а соединение к ним не отбивается мгновенно, а
    висит до сетевого таймаута — отсюда 10 секунд на тест против 0.05 у файла
    на голых моках и ~15 минут на весь набор. Фоновые задачи вдобавок иногда
    переживали teardown и подвешивали прогон целиком.

    Подменяем сам lifespan, а не каждого клиента по отдельности: точка одна,
    и новый фоновой цикл в main.py не потребует правки тестов. app.state
    заполняем моками — роутеры, которые лезут в state напрямую (а не через
    зависимости), до этого получали живой, но никуда не подключённый клиент.

    Если тест сам подменил фабрику (`patch("app.main.create_redis_pool", ...)`),
    берём ЕЁ результат, а не свой мок: часть тестов кладёт в state нужный им
    объект именно так и проверяет цепочку целиком — например, test_ntfy_alerts
    намеренно не переопределяет get_current_user, чтобы актор попал в контекст
    через настоящую авторизацию поверх Redis-мока.
    """
    import app.main as app_main
    from app.database import connect_db as real_connect_db
    from app.main import app
    from app.redis import create_redis_pool as real_create_redis_pool

    pool = MagicMock()
    conn = AsyncMock()
    acquire = MagicMock()
    acquire.__aenter__ = AsyncMock(return_value=conn)
    acquire.__aexit__ = AsyncMock(return_value=None)
    pool.acquire.return_value = acquire
    pool.close = AsyncMock()

    @asynccontextmanager
    async def _stub(_app):
        if app_main.connect_db is not real_connect_db:
            _app.state.pool = await app_main.connect_db()
        else:
            _app.state.pool = pool

        if app_main.create_redis_pool is not real_create_redis_pool:
            _app.state.redis = await app_main.create_redis_pool()
        else:
            _app.state.redis = AsyncMock()
        yield

    saved = app.router.lifespan_context
    app.router.lifespan_context = _stub
    try:
        yield
    finally:
        app.router.lifespan_context = saved


@pytest.fixture(autouse=True)
def _isolate_dependency_overrides():
    """Возвращать app.dependency_overrides в исходное состояние после теста.

    FastAPI-приложение — глобальный синглтон, общий для всех тестовых модулей,
    поэтому переопределения зависимостей текут между файлами. Часть тестов
    (test_orders_routes, test_support_routes, test_visual_search_threshold и др.)
    ставит overrides и не убирает их за собой — из-за этого набор давал разный
    результат в зависимости от порядка: поодиночке файл проходил, в полном
    прогоне падал на чужом моке.

    Фикстура снимает проблему централизованно, не требуя правок в каждом тесте.
    """
    from app.main import app

    saved = dict(app.dependency_overrides)
    try:
        yield
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved)


@pytest.fixture
def bucket():
    """S3-клиент, на котором видно любое удаление из бакета.

    Подменяется сам клиент, а не `delete_file` в модуле сервиса: сервис может
    импортировать удаление под любым именем, а до бакета оно дойдёт только
    через `delete_object`/`delete_objects`. Без подмены клиент в тестах не
    создан, `delete_file` глотает эту ошибку — и удаление прошло бы незамеченным.
    """
    client = MagicMock()
    client.delete_object = AsyncMock()
    client.delete_objects = AsyncMock()
    with patch("app.clients.s3._get_client", return_value=client):
        yield client


@pytest.fixture(autouse=True)
def released():
    """Адреса, отданные на освобождение (`services/file_release.schedule_release`).

    Настоящая задача ждёт две минуты и идёт в базу и в бакет — в тестах сервисов
    она не нужна и повисла бы незавершённой. Подменяется запуск задачи, а не
    сама `schedule_release`: сервисы импортируют её по имени, и подмена в одном
    модуле не закрыла бы остальные. Список — по записи на вызов.
    """
    calls: list[list[str]] = []
    with patch("app.services.file_release._spawn", side_effect=lambda pool, urls, delay: calls.append(urls)):
        yield calls


@pytest.fixture(autouse=True)
def importer_feeds():
    """Просьбы к импортёру остановить, вернуть или снести фиды компании.

    Настоящий вызов — HTTP в соседний сервис с десятисекундным таймаутом; в
    тестах его нет, и каждый тест удаления аккаунта ждал бы отказа сети.
    Список — `(company_id, "suspend" | "resume" | "purge")` по вызову.
    """
    calls: list[tuple[int, str]] = []

    async def fake(company_id, action):
        calls.append((company_id, action))
        return 0

    with patch("app.clients.catalog_importer._ask", side_effect=fake):
        yield calls


@pytest.fixture(autouse=True)
def import_company_state():
    """Состояние компании для импортных ручек `/internal`: по умолчанию жива.

    Тесты этих ручек подменяют пул целиком и про проверку аккаунта не знают;
    тест, которому нужна удалённая компания, ставит `.return_value = "deleted"`.
    """
    with patch("app.routers.internal.import_company_state", AsyncMock(return_value="live")) as state:
        yield state


@pytest.fixture(autouse=True)
def filter_layer_off():
    """Слой фильтров (NEC-634) в тестах выключен и не ходит в базу.

    Переключатель читается при каждой записи характеристик и индексации; без
    этого любой тест с заглушкой вместо пула падал бы на его чтении. Тест,
    которому нужен включённый слой, патчит `layer_enabled` в своём модуле.
    """
    import time as _time

    from app.repositories import filter_layer_settings

    filter_layer_settings._cache = (_time.monotonic() + 10**9, False)
    yield
    filter_layer_settings.reset_cache()

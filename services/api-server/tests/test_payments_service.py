from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest
from fastapi import HTTPException

from app.clients.payment_gateway import GatewayRegisterResult
from app.models.payments import PaymentSettingsUpdateRequest, TopupCreate
from app.services.payments import PaymentsService


def _settings(**overrides):
    row = {
        "topup_min_kopecks": 1000, "topup_enabled": True,
        "updated_by": None, "updated_at": None,
    }
    return {**row, **overrides}


def _repo(**overrides):
    """Мок репозитория с настройками по умолчанию (минимум 10 ₽, пополнение включено).

    begin_register_attempt по умолчанию отдаёт первую попытку: так ведёт себя
    свежесозданный платёж, и почти каждому тесту нужен именно этот случай.
    """
    repo = MagicMock()
    repo.get_settings = AsyncMock(return_value=_settings())
    repo.begin_register_attempt = AsyncMock(return_value=1)
    for name, value in overrides.items():
        setattr(repo, name, value)
    return repo


def _service(repo, client, provider="provider_a"):
    return PaymentsService(
        repo=repo, clients={provider: client}, default_provider=provider
    )


@pytest.mark.asyncio
async def test_create_topup_rejects_below_min():
    """Минимум берётся из БД, а не из конфига."""
    repo = _repo()
    repo.get_settings = AsyncMock(return_value=_settings(topup_min_kopecks=10000))
    service = _service(repo, MagicMock())

    with pytest.raises(HTTPException) as exc:
        await service.create_topup(
            TopupCreate(amount=5000, idempotency_key="abcdef12345"),
            {"oauth_account_id": 42},
        )
    assert exc.value.status_code == 400
    assert "100 ₽" in exc.value.detail


@pytest.mark.asyncio
async def test_create_topup_min_falls_back_to_config_without_settings_row(monkeypatch):
    """Миграция 134 не применена — порог берём из конфига, а не пропускаем проверку."""
    from app.config import settings
    monkeypatch.setattr(settings, "PAYMENT_TOPUP_MIN_KOPECKS", 10000)
    repo = _repo()
    repo.get_settings = AsyncMock(return_value=None)
    service = _service(repo, MagicMock())

    with pytest.raises(HTTPException) as exc:
        await service.create_topup(
            TopupCreate(amount=5000, idempotency_key="abcdef12345"),
            {"oauth_account_id": 42},
        )
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_create_topup_registers_and_returns_url():
    repo = _repo()
    repo.create_payment = AsyncMock(return_value={
        "id": 1, "status": "pending", "payment_url": None,
        "provider_payment_id": None, "provider": "provider_a",
    })
    repo.set_provider_data = AsyncMock()
    client = MagicMock()
    client.register_order = AsyncMock(return_value=GatewayRegisterResult(
        provider_payment_id="order-1", payment_url="https://gateway-a/pay/1",
    ))
    service = _service(repo, client)

    resp = await service.create_topup(
        TopupCreate(amount=50000, idempotency_key="abcdef12345"),
        {"oauth_account_id": 42},
    )

    assert resp.payment_id == 1
    assert resp.payment_url == "https://gateway-a/pay/1"
    client.register_order.assert_awaited_once()
    repo.set_provider_data.assert_awaited_once()


@pytest.mark.asyncio
async def test_create_topup_idempotent_returns_existing_without_calling_gateway():
    repo = _repo()
    repo.create_payment = AsyncMock(return_value={
        "id": 1, "status": "pending", "payment_url": "https://gateway-a/pay/1",
        "provider_payment_id": "order-1", "provider": "provider_a",
    })
    client = MagicMock()
    client.register_order = AsyncMock()
    service = _service(repo, client)

    resp = await service.create_topup(
        TopupCreate(amount=50000, idempotency_key="abcdef12345"),
        {"oauth_account_id": 42},
    )

    assert resp.payment_url == "https://gateway-a/pay/1"
    client.register_order.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_topup_uses_default_provider():
    """Новый платёж уходит в провайдера из PAYMENT_DEFAULT_PROVIDER,
    и этот же provider записывается в БД."""
    repo = _repo()
    repo.create_payment = AsyncMock(return_value={
        "id": 7, "status": "pending", "payment_url": None,
        "provider_payment_id": None, "provider": "provider_b",
    })
    repo.set_provider_data = AsyncMock()
    client_b = MagicMock()
    client_b.register_order = AsyncMock(return_value=GatewayRegisterResult(
        provider_payment_id="777", payment_url="https://gateway-b/pay/777",
    ))
    service = _service(repo, client_b, provider="provider_b")

    resp = await service.create_topup(
        TopupCreate(amount=50000, idempotency_key="abcdef12345"),
        {"oauth_account_id": 42},
    )

    assert resp.payment_url == "https://gateway-b/pay/777"
    assert repo.create_payment.await_args.kwargs["provider"] == "provider_b"


@pytest.mark.asyncio
async def test_create_topup_continues_in_original_provider_on_retry():
    """Повтор до регистрации в банке продолжается в провайдере из строки
    платежа, даже если дефолт уже переключили."""
    repo = _repo()
    repo.create_payment = AsyncMock(return_value={
        "id": 9, "status": "pending", "payment_url": None,
        "provider_payment_id": None, "provider": "provider_a",
    })
    repo.set_provider_data = AsyncMock()
    alfa = MagicMock()
    alfa.register_order = AsyncMock(return_value=GatewayRegisterResult(
        provider_payment_id="order-9", payment_url="https://gateway-a/pay/9",
    ))
    client_b = MagicMock()
    client_b.register_order = AsyncMock()
    service = PaymentsService(
        repo=repo,
        clients={"provider_a": alfa, "provider_b": client_b},
        default_provider="provider_b",
    )

    resp = await service.create_topup(
        TopupCreate(amount=50000, idempotency_key="abcdef12345"),
        {"oauth_account_id": 42},
    )

    assert resp.payment_url == "https://gateway-a/pay/9"
    alfa.register_order.assert_awaited_once()
    client_b.register_order.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_topup_unknown_provider_returns_503():
    repo = _repo()
    repo.create_payment = AsyncMock()
    service = PaymentsService(repo=repo, clients={}, default_provider="provider_b")

    with pytest.raises(HTTPException) as exc:
        await service.create_topup(
            TopupCreate(amount=50000, idempotency_key="abcdef12345"),
            {"oauth_account_id": 42},
        )

    assert exc.value.status_code == 503
    # Платёж не должен появиться в БД, если его некому обработать.
    repo.create_payment.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_topup_maps_unique_violation_to_409():
    repo = _repo()
    repo.create_payment = AsyncMock(side_effect=asyncpg.UniqueViolationError("dup"))
    client = MagicMock()
    service = _service(repo, client)

    with pytest.raises(HTTPException) as exc:
        await service.create_topup(
            TopupCreate(amount=50000, idempotency_key="abcdef12345"),
            {"oauth_account_id": 42},
        )

    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_create_topup_disabled_returns_503_without_touching_gateway():
    repo = _repo()
    repo.get_settings = AsyncMock(return_value=_settings(topup_enabled=False))
    repo.create_payment = AsyncMock()
    client = MagicMock()
    client.register_order = AsyncMock()
    service = _service(repo, client)

    with pytest.raises(HTTPException) as exc:
        await service.create_topup(
            TopupCreate(amount=50000, idempotency_key="abcdef12345"),
            {"oauth_account_id": 42},
        )

    assert exc.value.status_code == 503
    assert exc.value.detail == "Пополнение баланса временно недоступно"
    # Выключенный рубильник не должен ни писать платёж в БД, ни звать банк.
    repo.create_payment.assert_not_awaited()
    client.register_order.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_topup_enabled_by_default_without_settings_row():
    """Ненакатанная миграция 135 не должна выключать пополнение."""
    repo = _repo()
    repo.get_settings = AsyncMock(return_value=None)
    repo.create_payment = AsyncMock(return_value={
        "id": 1, "status": "pending", "payment_url": None,
        "provider_payment_id": None, "provider": "provider_a",
    })
    repo.set_provider_data = AsyncMock()
    client = MagicMock()
    client.register_order = AsyncMock(return_value=GatewayRegisterResult(
        provider_payment_id="order-1", payment_url="https://gateway-a/pay/1",
    ))

    resp = await _service(repo, client).create_topup(
        TopupCreate(amount=50000, idempotency_key="abcdef12345"),
        {"oauth_account_id": 42},
    )

    assert resp.payment_url == "https://gateway-a/pay/1"


@pytest.mark.asyncio
async def test_update_settings_toggle_alone_leaves_min_untouched():
    """PUT только с рубильником не должен трогать минимальную сумму."""
    repo = _repo()
    repo.update_settings = AsyncMock(return_value=_settings(topup_enabled=False))
    service = _service(repo, MagicMock())

    resp = await service.update_settings(
        PaymentSettingsUpdateRequest(topup_enabled=False), admin_id=7
    )

    assert resp.topup_enabled is False
    assert repo.update_settings.await_args.kwargs == {
        "topup_min_kopecks": None, "topup_enabled": False, "updated_by": 7,
    }


@pytest.mark.asyncio
async def test_update_settings_persists_min_and_admin_id():
    repo = _repo()
    repo.update_settings = AsyncMock(return_value=_settings(
        topup_min_kopecks=50000, updated_by=3,
    ))
    service = _service(repo, MagicMock())

    resp = await service.update_settings(
        PaymentSettingsUpdateRequest(topup_min_kopecks=50000), admin_id=3
    )

    assert resp.topup_min_kopecks == 50000
    assert repo.update_settings.await_args.kwargs == {
        "topup_min_kopecks": 50000, "topup_enabled": None, "updated_by": 3,
    }


@pytest.mark.asyncio
async def test_update_settings_rejects_min_above_max(monkeypatch):
    """Минимум выше максимума сделал бы пополнение невозможным при любой сумме."""
    from app.config import settings
    monkeypatch.setattr(settings, "PAYMENT_TOPUP_MAX_KOPECKS", 100000)
    repo = _repo()
    repo.update_settings = AsyncMock()
    service = _service(repo, MagicMock())

    with pytest.raises(HTTPException) as exc:
        await service.update_settings(
            PaymentSettingsUpdateRequest(topup_min_kopecks=200000), admin_id=3
        )

    assert exc.value.status_code == 400
    repo.update_settings.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_settings_falls_back_to_config_without_row(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "PAYMENT_TOPUP_MIN_KOPECKS", 2500)
    repo = _repo()
    repo.get_settings = AsyncMock(return_value=None)

    resp = await _service(repo, MagicMock()).get_settings()

    assert resp.topup_min_kopecks == 2500


def test_order_number_is_env_scoped_outside_production(monkeypatch):
    """dev и prod выдают одни и те же payments.id — номера заказов не должны совпадать."""
    from app.config import settings
    from app.services.payments import _order_number

    monkeypatch.setattr(settings, "ENV", "dev")
    assert _order_number(8) == "topup-dev-8"

    # Прод сохраняет исторический формат: по нему сверяются уже проведённые платежи.
    monkeypatch.setattr(settings, "ENV", "production")
    assert _order_number(8) == "topup-8"


# --- NEC-437: перерегистрация после потерянного ответа Init -------------------


def test_order_number_carries_attempt_suffix(monkeypatch):
    """Вторая попытка обязана уйти под другим OrderId: тот же банк отклонит."""
    from app.config import settings
    from app.services.payments import _order_number

    monkeypatch.setattr(settings, "ENV", "production")
    # Первая попытка сохраняет исторический формат — по нему идёт сверка
    # с уже проведёнными платежами.
    assert _order_number(10, 1) == "topup-10"
    assert _order_number(10, 2) == "topup-10-2"
    monkeypatch.setattr(settings, "ENV", "dev")
    assert _order_number(10, 3) == "topup-dev-10-3"


def test_order_numbers_lists_every_sent_number(monkeypatch):
    """Сверка ищет платёж по всем отправленным номерам, а не только по последнему."""
    from app.config import settings
    from app.services.payments import order_numbers

    monkeypatch.setattr(settings, "ENV", "production")
    assert order_numbers(10, 3) == ["topup-10", "topup-10-2", "topup-10-3"]
    # Платёж, который до банка не доехал, всё равно показывает номер: именно
    # его отправили бы, и в кабинете эквайринга ищут по нему.
    assert order_numbers(10, 0) == ["topup-10"]
    assert order_numbers(10, None) == ["topup-10"]


@pytest.mark.asyncio
async def test_retry_after_lost_init_registers_under_new_order_number(monkeypatch):
    """Ответ на Init потерялся: строка та же, а номер заказа обязан быть новым."""
    from app.config import settings
    monkeypatch.setattr(settings, "ENV", "production")

    repo = _repo()
    # Повтор с тем же ключом: create_payment вернул существующую строку,
    # provider_payment_id так и остался пустым.
    repo.create_payment = AsyncMock(return_value={
        "id": 10, "status": "pending", "payment_url": None,
        "provider_payment_id": None, "provider": "provider_b",
    })
    repo.begin_register_attempt = AsyncMock(return_value=2)
    repo.set_provider_data = AsyncMock()
    client = MagicMock()
    client.register_order = AsyncMock(return_value=GatewayRegisterResult(
        provider_payment_id="777", payment_url="https://gateway-b/pay/777",
    ))

    resp = await _service(repo, client, provider="provider_b").create_topup(
        TopupCreate(amount=50000, idempotency_key="abcdef12345"),
        {"oauth_account_id": 42},
    )

    assert resp.payment_url == "https://gateway-b/pay/777"
    assert client.register_order.await_args.kwargs["order_number"] == "topup-10-2"


@pytest.mark.asyncio
async def test_attempt_is_claimed_before_calling_bank():
    """Номер попытки расходуется отправкой, а не успешным ответом.

    Иначе таймаут Init вернул бы тот же OrderId на повторе — то есть ровно
    исходную ошибку.
    """
    repo = _repo()
    repo.create_payment = AsyncMock(return_value={
        "id": 10, "status": "pending", "payment_url": None,
        "provider_payment_id": None, "provider": "provider_b",
    })
    repo.set_provider_data = AsyncMock()
    client = MagicMock()
    client.register_order = AsyncMock(
        side_effect=HTTPException(status_code=504, detail="Платёжный шлюз не ответил вовремя")
    )

    with pytest.raises(HTTPException) as exc:
        await _service(repo, client, provider="provider_b").create_topup(
            TopupCreate(amount=50000, idempotency_key="abcdef12345"),
            {"oauth_account_id": 42},
        )

    assert exc.value.status_code == 504
    repo.begin_register_attempt.assert_awaited_once()
    repo.set_provider_data.assert_not_awaited()


@pytest.mark.asyncio
async def test_exhausted_register_attempts_return_503():
    """Каждая попытка заводит в банке настоящий заказ — их число ограничено."""
    repo = _repo()
    repo.create_payment = AsyncMock(return_value={
        "id": 10, "status": "pending", "payment_url": None,
        "provider_payment_id": None, "provider": "provider_b",
    })
    repo.begin_register_attempt = AsyncMock(return_value=None)
    # Строка так и не зарегистрирована — значит упёрлись в лимит.
    repo.get_payment = AsyncMock(return_value={
        "id": 10, "status": "pending", "payment_url": None,
        "provider_payment_id": None, "provider": "provider_b", "register_attempt": 5,
    })
    client = MagicMock()
    client.register_order = AsyncMock()

    with pytest.raises(HTTPException) as exc:
        await _service(repo, client, provider="provider_b").create_topup(
            TopupCreate(amount=50000, idempotency_key="abcdef12345"),
            {"oauth_account_id": 42},
        )

    assert exc.value.status_code == 503
    client.register_order.assert_not_awaited()


@pytest.mark.asyncio
async def test_lost_race_returns_url_of_the_winner_without_second_order():
    """Параллельный повтор успел зарегистрировать платёж — второй заказ не заводим."""
    repo = _repo()
    repo.create_payment = AsyncMock(return_value={
        "id": 10, "status": "pending", "payment_url": None,
        "provider_payment_id": None, "provider": "provider_b",
    })
    repo.begin_register_attempt = AsyncMock(return_value=None)
    repo.get_payment = AsyncMock(return_value={
        "id": 10, "status": "pending", "payment_url": "https://gateway-b/pay/777",
        "provider_payment_id": "777", "provider": "provider_b", "register_attempt": 1,
    })
    client = MagicMock()
    client.register_order = AsyncMock()

    resp = await _service(repo, client, provider="provider_b").create_topup(
        TopupCreate(amount=50000, idempotency_key="abcdef12345"),
        {"oauth_account_id": 42},
    )

    assert resp.payment_url == "https://gateway-b/pay/777"
    assert resp.payment_id == 10
    client.register_order.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_registration_is_recorded_on_the_payment_row(monkeypatch):
    """Заказ мог создаться у банка — след обязан остаться в строке платежа.

    Иначе «отправили и потеряли ответ» неотличимо от «клиент передумал»:
    ошибки нет, опросов нет, и вручную такой платёж не найти.
    """
    from app.config import settings
    monkeypatch.setattr(settings, "ENV", "production")

    repo = _repo()
    repo.create_payment = AsyncMock(return_value={
        "id": 10, "status": "pending", "payment_url": None,
        "provider_payment_id": None, "provider": "provider_b",
    })
    repo.begin_register_attempt = AsyncMock(return_value=2)
    repo.mark_register_error = AsyncMock()
    client = MagicMock()
    client.register_order = AsyncMock(
        side_effect=HTTPException(status_code=504, detail="Платёжный шлюз не ответил вовремя")
    )

    with pytest.raises(HTTPException):
        await _service(repo, client, provider="provider_b").create_topup(
            TopupCreate(amount=50000, idempotency_key="abcdef12345"),
            {"oauth_account_id": 42},
        )

    repo.mark_register_error.assert_awaited_once()
    assert "не ответил вовремя" in repo.mark_register_error.await_args.args[1]


@pytest.mark.asyncio
async def test_failed_registration_is_logged_with_the_order_number(monkeypatch, caplog):
    """Номер, по которому заказ ищут в кабинете банка, обязан быть в логе."""
    import logging

    from app.config import settings
    monkeypatch.setattr(settings, "ENV", "production")
    # Логгер приложения намеренно не пробрасывает записи наверх (utils/logging),
    # а caplog слушает корень — на время теста связь возвращаем.
    monkeypatch.setattr(logging.getLogger("app"), "propagate", True)

    repo = _repo()
    repo.create_payment = AsyncMock(return_value={
        "id": 10, "status": "pending", "payment_url": None,
        "provider_payment_id": None, "provider": "provider_b",
    })
    repo.begin_register_attempt = AsyncMock(return_value=2)
    repo.mark_register_error = AsyncMock()
    client = MagicMock()
    client.register_order = AsyncMock(side_effect=HTTPException(status_code=502, detail="Ошибка"))

    with caplog.at_level(logging.ERROR), pytest.raises(HTTPException):
        await _service(repo, client, provider="provider_b").create_topup(
            TopupCreate(amount=50000, idempotency_key="abcdef12345"),
            {"oauth_account_id": 42},
        )

    assert "topup-10-2" in caplog.text


@pytest.mark.asyncio
async def test_register_error_write_failure_does_not_replace_gateway_error():
    """Падение на записи следа подменило бы понятный 502 пятисоткой."""
    repo = _repo()
    repo.create_payment = AsyncMock(return_value={
        "id": 10, "status": "pending", "payment_url": None,
        "provider_payment_id": None, "provider": "provider_b",
    })
    repo.mark_register_error = AsyncMock(side_effect=RuntimeError("БД недоступна"))
    client = MagicMock()
    client.register_order = AsyncMock(
        side_effect=HTTPException(status_code=502, detail="Ошибка платёжного шлюза")
    )

    with pytest.raises(HTTPException) as exc:
        await _service(repo, client, provider="provider_b").create_topup(
            TopupCreate(amount=50000, idempotency_key="abcdef12345"),
            {"oauth_account_id": 42},
        )

    assert exc.value.status_code == 502

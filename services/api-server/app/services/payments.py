from collections.abc import Mapping

import asyncpg
from fastapi import HTTPException

from app.clients.ntfy import notify
from app.clients.payment_gateway import PaymentClient
from app.config import settings
from app.models.activity import ActivityAction, ActivityEntity
from app.models.payments import (
    PaymentSettingsResponse,
    PaymentSettingsUpdateRequest,
    PaymentStatus,
    TopupCreate,
    TopupListItem,
    TopupListResponse,
    TopupResponse,
)
from app.repositories.payments import PaymentsRepository
from app.services.activity import record_user_activity
from app.utils.activity_diff import build_changes
from app.utils.logging import get_logger

logger = get_logger("services.payments")


def _order_number(payment_id: int, attempt: int = 1) -> str:
    """Номер заказа для эквайринга.

    Строится из payments.id, а последовательность у каждой БД своя: dev и prod
    независимо выдают topup-1, topup-2, ... Пока окружения разведены по разным
    терминалам, это безобидно — пространство OrderId у эквайринга своё на
    терминал. Но стоит кому-то направить dev на боевой терминал (а ключи
    лежат рядом, в secrets/), и в кабинете появятся два разных платежа с
    одинаковым номером — при разборе инцидента их не различить.

    Поэтому во всём, кроме продакшена, к номеру добавляется имя окружения.
    Прод сохраняет прежний формат topup-<id>, чтобы не ломать сверку с уже
    проведёнными платежами.

    attempt — номер попытки регистрации (payments.register_attempt, NEC-437).
    Первая попытка сохраняет исторический topup-<id>, вторая и последующие
    получают суффикс: topup-10-2. Одна строка платежа может отправить банку
    несколько OrderId, и без суффикса повтор после потерянного ответа Init
    банк отклонял как дубль — платёж застревал навсегда.

    На опрос статусов не влияет: поллер ходит по provider_payment_id
    (PaymentId Т-Банка / orderId Альфы), а не по этому номеру.
    """
    base = (
        f"topup-{payment_id}" if settings.is_prod
        else f"topup-{settings.ENV.lower()}-{payment_id}"
    )
    return base if attempt <= 1 else f"{base}-{attempt}"


def order_numbers(payment_id: int, register_attempt: int | None) -> list[str]:
    """Все OrderId, под которыми платёж мог уйти в банк, от первого к последнему.

    Сверка с кабинетом эквайринга идёт по нашему номеру, а у одной строки их
    может быть несколько — искать только по последнему значит не найти платёж,
    оплаченный по предыдущему.

    Ноль попыток (строка создана, но до банка не доехала) всё равно даёт один
    номер: именно его отправили бы, и в кабинете его ищут первым.
    """
    return [_order_number(payment_id, a) for a in range(1, max(register_attempt or 1, 1) + 1)]


class PaymentsService:
    def __init__(
        self,
        repo: PaymentsRepository,
        clients: Mapping[str, PaymentClient],
        default_provider: str | None = None,
    ):
        self.repo = repo
        self.clients = clients
        self.default_provider = default_provider or settings.PAYMENT_DEFAULT_PROVIDER

    def _client_for(self, provider: str) -> PaymentClient:
        client = self.clients.get(provider)
        if client is None:
            # Провайдер отключён в конфиге или в БД лежит платёж банка,
            # клиент которого не поднят. Наружу — 503, внутрь — явный лог.
            logger.error(f"Нет клиента для провайдера {provider!r}")
            raise HTTPException(status_code=503, detail="Платёжный шлюз не настроен")
        return client

    async def get_settings(self) -> PaymentSettingsResponse:
        """Настройки пополнения: БД (миграции 134/135) с откатом на конфиг.

        Если строки нет — миграция ещё не применена — берём
        PAYMENT_TOPUP_MIN_KOPECKS и считаем пополнение включённым: рубильник
        должен выключать пополнение явным действием админа, а не отсутствием
        строки в таблице.
        """
        row = await self.repo.get_settings()
        if row is None:
            return PaymentSettingsResponse(
                topup_min_kopecks=settings.PAYMENT_TOPUP_MIN_KOPECKS,
                topup_enabled=True,
            )
        return PaymentSettingsResponse(**row)

    async def update_settings(
        self, body: PaymentSettingsUpdateRequest, admin_id: int | None
    ) -> PaymentSettingsResponse:
        if (
            body.topup_min_kopecks is not None
            and body.topup_min_kopecks > settings.PAYMENT_TOPUP_MAX_KOPECKS
        ):
            # Иначе минимум окажется выше максимума и пополнение станет
            # невозможным при любой сумме.
            raise HTTPException(
                status_code=400,
                detail=f"Минимум не может превышать максимальную сумму "
                       f"пополнения — {settings.PAYMENT_TOPUP_MAX_KOPECKS // 100} ₽",
            )
        before = await self.get_settings()
        row = await self.repo.update_settings(
            topup_min_kopecks=body.topup_min_kopecks,
            topup_enabled=body.topup_enabled,
            updated_by=admin_id,
        )
        # Рубильник пополнений — ровно то, про что потом спрашивают «кто и
        # когда». Старое и новое значение тут значимо каждое: у настройки нет
        # содержимого, которому можно утечь.
        await record_user_activity(
            self.repo.pool,
            actor_user_id=admin_id,
            action=ActivityAction.SETTINGS_CHANGED,
            entity_type=ActivityEntity.SETTINGS,
            metadata=build_changes(
                body.model_dump(exclude_unset=True),
                entity=ActivityEntity.SETTINGS,
                before=before.model_dump(),
                extra={"scope": "payments"},
            ),
        )
        return PaymentSettingsResponse(**row)

    async def create_topup(
        self, body: TopupCreate, current_customer: dict
    ) -> TopupResponse:
        current = await self.get_settings()
        if not current.topup_enabled:
            # 503, а не 403: отказ временный и не зависит от прав клиента.
            raise HTTPException(
                status_code=503,
                detail="Пополнение баланса временно недоступно",
            )
        if body.amount < current.topup_min_kopecks:
            raise HTTPException(
                status_code=400,
                detail=f"Минимальная сумма пополнения — "
                       f"{current.topup_min_kopecks // 100} ₽",
            )
        if body.amount > settings.PAYMENT_TOPUP_MAX_KOPECKS:
            raise HTTPException(
                status_code=400,
                detail=f"Максимальная сумма пополнения — "
                       f"{settings.PAYMENT_TOPUP_MAX_KOPECKS // 100} ₽",
            )

        account_id = current_customer["oauth_account_id"]
        provider = self.default_provider
        # Клиент ищем до вставки: если провайдер не настроен, платёж
        # не должен оседать в БД в состоянии, которое некому обработать.
        client = self._client_for(provider)

        try:
            payment = await self.repo.create_payment(
                account_id=account_id,
                amount=body.amount,
                idempotency_key=body.idempotency_key,
                provider=provider,
            )
        except asyncpg.UniqueViolationError:
            # Страховка на случай, если в БД осталась глобальная уникальность
            # idempotency_key (дрейф схемы, миграция 132): ключ занят другим
            # аккаунтом. Клиент шлёт UUID, поэтому в норме недостижимо.
            logger.warning(
                f"Конфликт idempotency_key при пополнении, account_id={account_id}"
            )
            raise HTTPException(
                status_code=409, detail="Повторите пополнение с новым ключом"
            )

        # Идемпотентный повтор: платёж уже зарегистрирован в банке — не дёргаем шлюз.
        if payment.get("provider_payment_id"):
            return TopupResponse(
                payment_id=payment["id"],
                payment_url=payment.get("payment_url"),
                status=PaymentStatus(payment["status"]),
            )

        # Повтор до регистрации в банке мог быть создан другим провайдером —
        # продолжаем в том, что записан в строке платежа.
        if payment.get("provider") and payment["provider"] != provider:
            client = self._client_for(payment["provider"])

        # Номер попытки занимаем до вызова банка: если ответ на Init потеряется,
        # повтор должен уйти под другим OrderId (NEC-437).
        attempt = await self.repo.begin_register_attempt(
            payment["id"], max_attempts=settings.PAYMENT_MAX_REGISTER_ATTEMPTS
        )
        if attempt is None:
            return await self._resolve_failed_attempt(payment["id"])

        order_number = _order_number(payment["id"], attempt)
        try:
            result = await client.register_order(
                order_number=order_number,
                amount=body.amount,
                description="Пополнение баланса",
                client_id=str(account_id),
            )
        except Exception as e:
            # Заказ мог создаться у банка — ответ до нас просто не доехал.
            # Поэтому номер, под которым его искать в кабинете эквайринга,
            # обязан остаться и в логе, и в самой строке платежа: иначе
            # «отправили и потеряли» неотличимо от «клиент передумал».
            await self._record_register_failure(
                payment_id=payment["id"],
                order_number=order_number,
                provider=payment.get("provider") or provider,
                account_id=account_id,
                amount=body.amount,
                error=e,
            )
            raise

        await self.repo.set_provider_data(
            payment_id=payment["id"],
            provider_payment_id=result.provider_payment_id,
            payment_url=result.payment_url,
        )
        return TopupResponse(
            payment_id=payment["id"],
            payment_url=result.payment_url,
            status=PaymentStatus.PENDING,
        )

    async def _record_register_failure(
        self,
        *,
        payment_id: int,
        order_number: str,
        provider: str,
        account_id: int,
        amount: int,
        error: Exception,
    ) -> None:
        """Сохранить след неудачной регистрации: лог, строка платежа, пуш.

        Ответ клиенту от этого не меняется — ошибку пробрасывает вызывающий.
        Здесь только то, по чему инцидент потом разбирают руками: номер заказа
        (по нему платёж ищут в кабинете банка), провайдер и аккаунт.

        Ошибки самой записи глотаем: платёж уже не удался, и падение на
        логировании подменило бы понятный 502/504 пятисоткой.
        """
        detail = getattr(error, "detail", None) or str(error)
        logger.error(
            f"❗ Платёж {payment_id}: регистрация заказа {order_number} "
            f"в {provider!r} не удалась ({detail}). Заказ мог создаться у банка "
            f"— проверить в кабинете по номеру {order_number}"
        )
        try:
            await self.repo.mark_register_error(payment_id, str(detail)[:500])
        except Exception as e:  # noqa: BLE001 — см. докстроку
            logger.warning(f"Не удалось записать ошибку регистрации платежа {payment_id}: {e}")
        notify(
            "Пополнение: банк не ответил на регистрацию",
            f"Платёж {payment_id} · заказ {order_number} · {provider}\n"
            f"Аккаунт {account_id} · {amount / 100:.2f} ₽\n"
            f"{detail}\n"
            f"Заказ мог создаться у банка — проверить в кабинете по номеру заказа.",
            tags="rotating_light",
            priority="high",
        )

    async def _resolve_failed_attempt(self, payment_id: int) -> TopupResponse:
        """Разбор случая, когда попытку регистрации занять не удалось.

        Причин две, и по одному None их не различить, поэтому перечитываем
        строку свежим запросом:

        * платёж уже зарегистрирован — параллельный повтор с тем же ключом
          успел раньше; отвечаем его ссылкой, как обычным идемпотентным
          повтором, а второй заказ в банке не создаём;
        * исчерпан лимит попыток — каждая попытка заводит в банке настоящий
          заказ, поэтому бесконечно перерегистрировать одну строку нельзя.
          Отвечаем 503: отказ временный и к правам клиента отношения не имеет,
          а новое пополнение с новым ключом создаст чистую строку.
        """
        fresh = await self.repo.get_payment(payment_id)
        if fresh and fresh.get("provider_payment_id"):
            return TopupResponse(
                payment_id=payment_id,
                payment_url=fresh.get("payment_url"),
                status=PaymentStatus(fresh["status"]),
            )
        logger.error(
            f"Платёж {payment_id}: исчерпан лимит попыток регистрации "
            f"({settings.PAYMENT_MAX_REGISTER_ATTEMPTS}), нужен ручной разбор"
        )
        raise HTTPException(
            status_code=503,
            detail="Не удалось зарегистрировать платёж. Создайте новое пополнение",
        )

    async def list_topups(
        self, current_customer: dict, status: str | None, page: int, page_size: int
    ) -> TopupListResponse:
        offset = (page - 1) * page_size
        rows, total = await self.repo.list_payments(
            account_id=current_customer["oauth_account_id"],
            status=status,
            limit=page_size,
            offset=offset,
        )
        return TopupListResponse(
            items=[TopupListItem(**r) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

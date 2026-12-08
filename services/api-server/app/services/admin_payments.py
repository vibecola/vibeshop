"""Логика админского раздела «Платежи».

Три задачи: доступ по пин-коду, лента операций с карточкой, набор проверок
«Проблемы». Всё, кроме опроса банка, — только чтение: раздел нужен, чтобы
разобрать спорную ситуацию, а не чинить её вручную.
"""
import ast
import json
from collections.abc import Mapping
from datetime import datetime

from fastapi import HTTPException
from fastapi import status as http_status

from app.clients.payment_gateway import PaymentClient
from app.config import settings
from app.models.admin_payments import (
    AdminAccountInfo,
    AdminGenerationJob,
    AdminLinkedTransaction,
    AdminManualAdjustment,
    AdminOperationDetail,
    AdminOperationItem,
    AdminOperationsResponse,
    BalanceSyncResponse,
    OperationKind,
    PollOutcome,
    PollResponse,
    ProblemCheck,
    ProblemGroup,
    ProblemRow,
    ProblemsResponse,
)
from app.redis import SafeRedis
from app.repositories.admin_payments import (
    _ADMIN_ADJUSTMENT_PREFIX,
    PROBLEM_ROWS_LIMIT,
    AdminPaymentsRepository,
)
from app.repositories.payments import PaymentsRepository
from app.services.payments import order_numbers
from app.utils import security
from app.utils.logging import get_logger
from app.utils.payments_admin_auth import (
    attempts_key,
    issue_token,
    revoke_token,
)

logger = get_logger("services.admin_payments")

# Пороги проверок. Вынесены сюда, а не в конфиг: это эвристики разбора, их
# крутят по месту (порог «зависших» админ меняет прямо в UI), а не деплоем.
_OPEN_TX_MINUTES = 15
# Сколько ждать ответа банка на регистрацию, прежде чем считать её потерянной.
# Init укладывается в секунды (таймаут клиента — 10 с), так что пять минут это
# заведомо «ответа не будет», а не «запрос ещё в полёте».
_UNANSWERED_REGISTER_MINUTES = 5
_DUPLICATE_WINDOW_SECONDS = 60
# Причина отказа — одна строка в карточке; полный текст отдаётся отдельно.
_ERROR_REASON_LIMIT = 300
# meta.operation ручной правки баланса (photo_generation.admin_set_balance).
_ADMIN_ADJUSTMENT_OPERATION = "admin_balance_set"


def _rub(kopecks: int | None) -> str:
    """Копейки → «1 234 ₽» для текста проверок.

    Проверки отдают готовые фразы: собирать их на фронте из полудюжины
    числовых полей на каждую из двенадцати проверок — больше кода, чем пользы.
    """
    value = (kopecks or 0) / 100
    text = f"{value:,.2f}".replace(",", " ").replace(".", ",")
    if text.endswith(",00"):
        text = text[:-3]
    return f"{text} ₽"


def _signed_rub(kopecks: int | None) -> str:
    sign = "+" if (kopecks or 0) >= 0 else "−"
    return f"{sign} {_rub(abs(kopecks or 0))}"


def _provider_error_reason(raw: str | None) -> str | None:
    """Вытаскивает человеческую причину из error_message джобы.

    Клиент GPTunnel формирует ошибку f-строкой — `f"...code={code}: {data}"`, —
    поэтому в БД лежит не JSON, а repr питоновского словаря, внутрь которого
    попадает весь промпт (несколько экранов текста). Читать такое в админке
    невозможно, а нужное там — ключ `message`.

    Разбираем literal_eval'ом (repr сделан самим Python, так что он его и
    прочитает), при неудаче пробуем JSON, а если не вышло и это — отдаём
    начало строки до словаря: там остаётся осмысленный префикс вида
    «GPTunnel /media/result code=1».
    """
    if not raw:
        return None

    text = raw.strip()
    start = text.find("{")
    if start == -1:
        return text[:_ERROR_REASON_LIMIT]

    prefix = text[:start].strip().rstrip(":").strip()
    blob = text[start:]

    payload = None
    for parse in (ast.literal_eval, json.loads):
        try:
            candidate = parse(blob)
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            continue
        if isinstance(candidate, dict):
            payload = candidate
            break

    if payload is None:
        return (prefix or text)[:_ERROR_REASON_LIMIT]

    # message — то, что провайдер пишет для человека; error/detail — запасные
    # имена того же по смыслу поля у соседних сервисов.
    for key in ("message", "error", "detail", "description"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            reason = value.strip()
            return (f"{prefix} — {reason}" if prefix else reason)[:_ERROR_REASON_LIMIT]

    status = payload.get("status")
    if isinstance(status, str) and status.strip():
        return (f"{prefix} — статус {status.strip()}" if prefix else status.strip())[
            :_ERROR_REASON_LIMIT
        ]

    return (prefix or text)[:_ERROR_REASON_LIMIT]


def _as_dict(value) -> dict:
    """jsonb-колонка как словарь.

    Пул приложения регистрирует кодек jsonb (database.init_db) и отдаёт dict,
    но сервис могут собрать и с «голым» пулом — в тестах или разовом скрипте.
    Тогда meta приходит строкой, и без разбора карточка молча теряла бы автора
    правки баланса.
    """
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _account_label(row: Mapping) -> str:
    """Кого показывать в строке проверки.

    ФИО есть у входов через сторонние сервисы, email — у локальной регистрации.
    Ни того, ни другого не бывает у анонимизированных аккаунтов.
    """
    name = row.get("full_name") or row.get("email")
    account_id = row.get("account_id")
    if not name:
        return f"Аккаунт ACC-{account_id}" if account_id else "Аккаунт удалён"
    return f"{name} · ACC-{account_id}"


class AdminPaymentsService:
    def __init__(
        self,
        repo: AdminPaymentsRepository,
        payments_repo: PaymentsRepository,
        clients: Mapping[str, PaymentClient] | None = None,
    ):
        self.repo = repo
        self.payments_repo = payments_repo
        self.clients = clients or {}

    # ------------------------------------------------------------ пин-доступ

    async def unlock(self, redis: SafeRedis, code: str, admin: dict) -> tuple[str, int]:
        admin_id = admin.get("id")

        if not settings.PAYMENTS_ADMIN_PIN_HASH:
            # Раздел закрыт, пока хеш не положили в секреты. Открывать доступ
            # к деньгам «раз пин не настроен» нельзя — это ровно наоборот.
            logger.error(
                "Попытка входа в раздел платежей без PAYMENTS_ADMIN_PIN_HASH | admin_id=%s",
                admin_id,
            )
            raise HTTPException(
                status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Пин-код раздела не настроен на сервере",
            )

        key = attempts_key(admin_id)
        attempts = int(await redis.get(key) or 0)
        if attempts >= settings.PAYMENTS_ADMIN_MAX_ATTEMPTS:
            ttl = await redis.ttl(key)
            minutes = max(1, (ttl if ttl > 0 else settings.PAYMENTS_ADMIN_LOCKOUT_SECONDS) // 60)
            raise HTTPException(
                status_code=http_status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Слишком много неверных попыток. Повторите через {minutes} мин",
            )

        if not await security.verify_password_async(code, settings.PAYMENTS_ADMIN_PIN_HASH):
            # Счётчик живёт весь период блокировки: сбрасывать его по TTL
            # каждой отдельной попытки означало бы не ограничивать перебор.
            left = await redis.incr(key)
            if left == 1:
                await redis.expire(key, settings.PAYMENTS_ADMIN_LOCKOUT_SECONDS)
            logger.warning(
                "Неверный пин раздела платежей | admin_id=%s попытка=%s", admin_id, left
            )
            raise HTTPException(
                status_code=http_status.HTTP_403_FORBIDDEN, detail="Неверный пин-код"
            )

        await redis.delete(key)
        token, ttl = await issue_token(redis, admin_id)
        logger.info("Открыт раздел платежей | admin_id=%s ttl=%sс", admin_id, ttl)
        return token, ttl

    async def lock(self, redis: SafeRedis, token: str | None) -> None:
        await revoke_token(redis, token)

    # ----------------------------------------------------------------- лента

    def _account(self, row: Mapping) -> AdminAccountInfo | None:
        if row.get("acc_id") is None:
            return None
        return AdminAccountInfo(
            id=row["acc_id"],
            email=row.get("acc_email"),
            full_name=row.get("acc_full_name"),
            provider=row.get("acc_provider"),
            balance=row.get("acc_balance") or 0,
            reserved_balance=row.get("acc_reserved") or 0,
            deleted=row.get("acc_deleted_at") is not None,
        )

    def _item_fields(self, row: Mapping) -> dict:
        # Номер заказа считаем тем же кодом, что и при регистрации в банке,
        # а не собираем строку здесь: иначе на dev админка показывала бы
        # topup-7, а в кабинете эквайринга лежал бы topup-dev-7.
        is_payment = row["kind"] == OperationKind.PAYMENT.value
        # Номеров может быть несколько: повтор после потерянного ответа Init
        # уходит под следующим (NEC-437). Показываем все — оплачен мог быть
        # любой, а искать платёж в кабинете банка будут по каждому из них.
        numbers = order_numbers(row["id"], row.get("register_attempt")) if is_payment else []
        return {
            "kind": row["kind"],
            "id": row["id"],
            "order_number": numbers[-1] if numbers else None,
            "order_numbers": numbers,
            "register_attempt": row.get("register_attempt") if is_payment else None,
            "direction": row["direction"],
            "amount": row["amount"],
            "status": row["status"],
            "raw_status": row["raw_status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "provider": row.get("provider"),
            "provider_payment_id": row.get("provider_payment_id"),
            "error_message": row.get("error_message"),
            "transaction_id": row.get("transaction_id"),
            "description": row.get("description"),
            "account": self._account(row),
        }

    async def list_operations(
        self,
        *,
        search: str | None,
        status: str | None,
        direction: str | None,
        kind: str | None,
        op_id: int | None,
        account_id: int | None,
        errors_only: bool,
        date_from: datetime | None,
        date_to: datetime | None,
        page: int,
        page_size: int,
    ) -> AdminOperationsResponse:
        rows, total = await self.repo.list_operations(
            search=search.strip() if search else None,
            status=status,
            direction=direction,
            kind=kind,
            op_id=op_id,
            account_id=account_id,
            errors_only=errors_only,
            date_from=date_from,
            date_to=date_to,
            limit=page_size,
            offset=(page - 1) * page_size,
        )
        return AdminOperationsResponse(
            items=[AdminOperationItem(**self._item_fields(r)) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_operation(self, *, kind: str, op_id: int) -> AdminOperationDetail:
        row = await self.repo.get_operation(kind=kind, op_id=op_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Операция не найдена")

        linked = None
        if row.get("transaction_id"):
            tx = await self.repo.get_transaction(row["transaction_id"])
            if tx:
                linked = AdminLinkedTransaction(**tx)

        ledger_total = 0
        if row.get("account_id"):
            ledger_total = await self.repo.get_ledger_total(row["account_id"])

        # Списание — это резерв под генерацию, и объяснение возврата лежит
        # только там: сама транзакция знает лишь «reversed».
        generation = None
        if kind == OperationKind.TRANSACTION.value and row["direction"] == "debit":
            job = await self.repo.get_generation_job(op_id)
            if job:
                generation = AdminGenerationJob(
                    **job,
                    error_reason=_provider_error_reason(job.get("error_message")),
                )

        # Ручная правка баланса: у неё нет и не должно быть платежа, поэтому
        # показываем автора и причину — иначе строка выглядит как начисление
        # неизвестного происхождения.
        manual = None
        meta = _as_dict(row.get("meta"))
        if meta.get("operation") == _ADMIN_ADJUSTMENT_OPERATION:
            manual = AdminManualAdjustment(
                admin_user_id=meta.get("admin_user_id"),
                reason=meta.get("reason"),
                previous_balance=meta.get("previous_balance"),
                target_balance=meta.get("target_balance"),
            )
        elif str(row.get("idempotency_key") or "").startswith(_ADMIN_ADJUSTMENT_PREFIX):
            # Ранние правки писались без meta — по ключу их всё равно видно.
            manual = AdminManualAdjustment()

        return AdminOperationDetail(
            **self._item_fields(row),
            purpose=row.get("purpose"),
            idempotency_key=row.get("idempotency_key"),
            last_polled_at=row.get("last_polled_at"),
            transaction=linked,
            generation=generation,
            manual_adjustment=manual,
            ledger_total=ledger_total,
        )

    # -------------------------------------------------------------- проблемы

    async def problems(self, *, hung_threshold_hours: int) -> ProblemsResponse:
        max_topup = settings.PAYMENT_TOPUP_MAX_KOPECKS

        balance_rows, balance_total = await self.repo.check_balance_mismatch()
        negative_rows, negative_total = await self.repo.check_negative_balance()
        reserve_rows, reserve_total = await self.repo.check_stuck_reserve()
        hung_rows, hung_total = await self.repo.check_hung_payments(hung_threshold_hours)
        unanswered_rows, unanswered_total = await self.repo.check_unanswered_registrations(
            _UNANSWERED_REGISTER_MINUTES
        )
        paid_rows, paid_total = await self.repo.check_paid_without_transaction()
        open_rows, open_total = await self.repo.check_open_transactions(_OPEN_TX_MINUTES)
        desync_rows, desync_total = await self.repo.check_desync()
        dupe_rows, dupe_total = await self.repo.check_duplicate_topups(
            _DUPLICATE_WINDOW_SECONDS
        )
        nowhere_rows, nowhere_total = await self.repo.check_credit_without_payment()
        big_rows, big_total = await self.repo.check_oversized_topups(max_topup)
        orphan_rows, orphan_total = await self.repo.check_orphan_payments()

        groups = [
            ProblemGroup(
                key="ledger",
                title="Баланс и леджер",
                count=balance_total + negative_total + reserve_total,
                checks=[
                    self._check(
                        "balance_mismatch",
                        "Расхождение баланса",
                        "balance ≠ Σ(проведённых транзакций). Баланс выше книги — "
                        "начислили лишнее, ниже — клиент недополучил.",
                        balance_total,
                        [
                            ProblemRow(
                                account_id=r["account_id"],
                                title=_account_label(r),
                                subtitle=(
                                    f"книга {_rub(r['ledger'])} · "
                                    f"баланс {_rub(r['balance'])} · "
                                    + ("начислено лишнее" if r["delta"] > 0
                                       else "клиент недополучил")
                                ),
                                metric=_signed_rub(r["delta"]),
                                tone="warning" if r["delta"] > 0 else "danger",
                            )
                            for r in balance_rows
                        ],
                    ),
                    self._check(
                        "negative_balance",
                        "Отрицательный баланс / резерв > баланса",
                        "Баланс ушёл в минус либо reserved_balance больше balance — "
                        "почти всегда гонка при резерве под генерацию.",
                        negative_total,
                        [
                            ProblemRow(
                                account_id=r["account_id"],
                                title=_account_label(r),
                                subtitle=(
                                    f"баланс {_rub(r['balance'])} · "
                                    f"резерв {_rub(r['reserved_balance'])}"
                                ),
                                metric=(
                                    _rub(r["balance"]) if r["balance"] < 0
                                    else "резерв > баланса"
                                ),
                            )
                            for r in negative_rows
                        ],
                    ),
                    self._check(
                        "stuck_reserve",
                        "Зависший резерв",
                        "reserved_balance > 0, а активной генерации нет — "
                        "деньги заморожены зря.",
                        reserve_total,
                        [
                            ProblemRow(
                                account_id=r["account_id"],
                                title=_account_label(r),
                                subtitle="резерв висит, активных генераций нет",
                                metric=_rub(r["reserved_balance"]),
                                tone="warning",
                            )
                            for r in reserve_rows
                        ],
                    ),
                ],
            ),
            ProblemGroup(
                key="stuck",
                title="Застрявшие платежи",
                count=(
                    hung_total + unanswered_total + paid_total
                    + open_total + desync_total
                ),
                checks=[
                    self._check(
                        "unanswered_registrations",
                        "Заказ отправлен, ответа нет",
                        "Init ушёл в банк, а ответ не вернулся: заказ там мог "
                        "создаться, но его номера у нас нет. Поллеру такую строку "
                        "не взять — ищите заказ в кабинете банка по номерам ниже.",
                        unanswered_total,
                        [
                            ProblemRow(
                                kind=OperationKind.PAYMENT,
                                id=r["id"],
                                account_id=r["account_id"],
                                title=_account_label(r),
                                subtitle=(
                                    f"отправлен {r['register_attempt']} раз · "
                                    f"искать в банке: "
                                    f"{', '.join(order_numbers(r['id'], r['register_attempt']))}"
                                    + (
                                        f" · {r['error_message']}"
                                        if r.get("error_message") else ""
                                    )
                                ),
                                metric=_rub(r["amount"]),
                            )
                            for r in unanswered_rows
                        ],
                    ),
                    self._check(
                        "hung_payments",
                        "Платёж перестали опрашивать",
                        f"status = pending дольше {hung_threshold_hours} ч. "
                        "Смотрим, когда его опрашивали последний раз.",
                        hung_total,
                        [
                            ProblemRow(
                                kind=OperationKind.PAYMENT,
                                id=r["id"],
                                account_id=r["account_id"],
                                title=_account_label(r),
                                subtitle=(
                                    f"висит с {r['created_at']:%d.%m %H:%M} · "
                                    + (
                                        f"последний опрос {r['last_polled_at']:%d.%m %H:%M}"
                                        if r.get("last_polled_at")
                                        else "ни разу не опрошен"
                                    )
                                ),
                                metric=_rub(r["amount"]),
                                tone="warning",
                            )
                            for r in hung_rows
                        ],
                    ),
                    self._check(
                        "paid_no_transaction",
                        "Оплачен, но начисления нет",
                        "status = succeeded, а transaction_id пуст: клиент заплатил, "
                        "баланс не вырос. Худший случай.",
                        paid_total,
                        [
                            ProblemRow(
                                kind=OperationKind.PAYMENT,
                                id=r["id"],
                                account_id=r["account_id"],
                                title=_account_label(r),
                                subtitle="оплачен, но транзакции пополнения нет",
                                metric=_rub(r["amount"]),
                            )
                            for r in paid_rows
                        ],
                    ),
                    self._check(
                        "open_transactions",
                        "Незакрытая транзакция",
                        f"transactions.status = pending дольше {_OPEN_TX_MINUTES} мин — "
                        "транзакция так и не закрылась.",
                        open_total,
                        [
                            ProblemRow(
                                kind=OperationKind.TRANSACTION,
                                id=r["id"],
                                account_id=r["account_id"],
                                title=_account_label(r),
                                subtitle=(
                                    f"{r.get('description') or 'без описания'} · "
                                    f"с {r['created_at']:%d.%m %H:%M}"
                                ),
                                metric=_rub(abs(r["amount"])),
                                tone="warning",
                            )
                            for r in open_rows
                        ],
                    ),
                    self._check(
                        "desync",
                        "Рассинхрон эквайринга и книги",
                        "Платёж succeeded, а связанная транзакция отменена или "
                        "сумма не сходится.",
                        desync_total,
                        [
                            ProblemRow(
                                kind=OperationKind.PAYMENT,
                                id=r["id"],
                                account_id=r["account_id"],
                                title=_account_label(r),
                                subtitle=(
                                    f"транзакция #{r['tx_id']} · статус {r['tx_status']}"
                                ),
                                metric=(
                                    f"{_rub(r['tx_amount'])} / {_rub(r['amount'])}"
                                    if r["tx_amount"] != r["amount"]
                                    else r["tx_status"]
                                ),
                            )
                            for r in desync_rows
                        ],
                    ),
                ],
            ),
            ProblemGroup(
                key="fraud",
                title="Аномалии и фрод",
                count=dupe_total + nowhere_total + big_total + orphan_total,
                checks=[
                    self._check(
                        "duplicate_topups",
                        "Дубли пополнений",
                        f"Несколько succeeded на один аккаунт в пределах "
                        f"{_DUPLICATE_WINDOW_SECONDS} с — повтор idempotency_key "
                        "или двойное списание с карты.",
                        dupe_total,
                        [
                            ProblemRow(
                                kind=OperationKind.PAYMENT,
                                id=r["id"],
                                account_id=r["account_id"],
                                title=_account_label(r),
                                subtitle=f"succeeded {r['created_at']:%d.%m %H:%M:%S}",
                                metric=_signed_rub(r["amount"]),
                                tone="warning",
                            )
                            for r in dupe_rows
                        ],
                    ),
                    self._check(
                        "credit_without_payment",
                        "Начисление из ниоткуда",
                        "credit-транзакция без платежа в payments — ручная правка "
                        "или баг.",
                        nowhere_total,
                        [
                            ProblemRow(
                                kind=OperationKind.TRANSACTION,
                                id=r["id"],
                                account_id=r["account_id"],
                                title=_account_label(r),
                                subtitle=r.get("description") or "без описания",
                                metric=_signed_rub(r["amount"]),
                                tone="warning",
                            )
                            for r in nowhere_rows
                        ],
                    ),
                    self._check(
                        "oversized_topup",
                        "Аномально крупная сумма",
                        f"Пополнение выше максимума ({_rub(max_topup)}) — значит "
                        "проверка суммы обойдена.",
                        big_total,
                        [
                            ProblemRow(
                                kind=OperationKind.PAYMENT,
                                id=r["id"],
                                account_id=r["account_id"],
                                title=_account_label(r),
                                subtitle=f"лимит {_rub(max_topup)}",
                                metric=_signed_rub(r["amount"]),
                            )
                            for r in big_rows
                        ],
                    ),
                    self._check(
                        "orphan_payments",
                        "Осиротевшие платежи",
                        "Платёж есть, а аккаунт удалён или анонимизирован.",
                        orphan_total,
                        [
                            ProblemRow(
                                kind=OperationKind.PAYMENT,
                                id=r["id"],
                                account_id=r["account_id"],
                                title=_account_label(r),
                                subtitle="аккаунта уже нет — осиротевшая запись",
                                metric=_signed_rub(r["amount"]),
                            )
                            for r in orphan_rows
                        ],
                    ),
                ],
            ),
        ]

        # Номер заказа проставляем одним проходом: строк с kind=payment шесть
        # проверок из двенадцати, и повторять это в каждой — лишний шум.
        # Номер зависит от числа попыток регистрации (NEC-437), которого сами
        # проверки не выбирают, — добираем его одним запросом на все строки.
        payment_rows = [
            row
            for group in groups
            for check in group.checks
            for row in check.rows
            if row.kind == OperationKind.PAYMENT and row.id is not None
        ]
        attempts = await self.repo.get_register_attempts(
            sorted({row.id for row in payment_rows})
        )
        for row in payment_rows:
            row.order_number = order_numbers(row.id, attempts.get(row.id))[-1]

        return ProblemsResponse(
            groups=groups,
            total=sum(g.count for g in groups),
            hung_threshold_hours=hung_threshold_hours,
        )

    @staticmethod
    def _check(
        key: str, title: str, description: str, total: int, rows: list[ProblemRow]
    ) -> ProblemCheck:
        return ProblemCheck(
            key=key,
            title=title,
            description=description,
            count=total,
            rows=rows,
            more=max(0, total - len(rows)) if total > PROBLEM_ROWS_LIMIT else 0,
        )

    # --------------------------------------------------- синхронизация книги

    async def sync_balance(self, account_id: int, admin_id: int | None) -> BalanceSyncResponse:
        """Приводит balance аккаунта к сумме проведённых транзакций.

        Единственное действие раздела, которое меняет деньги клиента, поэтому
        оно узкое: только balance := книга, никаких произвольных сумм. Если
        расхождение возникло из-за пропущенного начисления, чинить надо не
        здесь, а тем, что начисление проведёт.
        """
        result = await self.repo.sync_balance_with_ledger(account_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Аккаунт не найден")

        if result.get("blocked_by_reserve"):
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Книга ({_rub(result['ledger_total'])}) ниже зарезервированной "
                    f"суммы ({_rub(result['reserved_balance'])}) — сначала разберитесь "
                    f"с резервом"
                ),
            )

        if result["changed"]:
            # Корректирующей транзакции нет по замыслу, поэтому единственный
            # след правки — этот лог. Пишем громко.
            logger.warning(
                "Баланс синхронизирован с книгой | account_id=%s %s -> %s коп. "
                "admin_id=%s",
                account_id, result["previous_balance"], result["new_balance"], admin_id,
            )

        return BalanceSyncResponse(
            account_id=account_id,
            previous_balance=result["previous_balance"],
            new_balance=result["new_balance"],
            ledger_total=result["ledger_total"],
            changed=result["changed"],
        )

    # ---------------------------------------------------------- опрос банка

    async def poll_payment(self, payment_id: int, admin_id: int | None) -> PollResponse:
        """Спрашивает у банка статус платежа и применяет ответ обычными правилами.

        Ничего не «чинит» руками: те же ветки, что у фонового поллера, — просто
        запущенные по кнопке и с человекочитаемым исходом. Поэтому кнопка
        безопасна: она не может зачислить баланс, который банк не подтвердил.
        """
        payment = await self.repo.get_payment_for_poll(payment_id)
        if payment is None:
            raise HTTPException(status_code=404, detail="Платёж не найден")

        current_status = payment["status"]
        if current_status != "pending":
            return PollResponse(outcome=PollOutcome.ALREADY_DONE, status=current_status)

        if not payment.get("provider_payment_id"):
            # PaymentId у нас нет — спрашивать банк не о чем в обоих случаях,
            # но случаи разные, и путать их дорого.
            attempts = payment.get("register_attempt") or 0
            if attempts:
                # Init отправляли, ответа не было: заказ у банка мог создаться,
                # и найти его можно только по нашему номеру (NEC-437).
                numbers = order_numbers(payment_id, attempts)
                logger.warning(
                    "Ручной опрос платежа %s: ответа на регистрацию не было, "
                    "попыток %s, номера заказа %s",
                    payment_id, attempts, ", ".join(numbers),
                )
                return PollResponse(
                    outcome=PollOutcome.NO_BANK_RESPONSE,
                    status="pending",
                    error=payment.get("error_message"),
                    order_numbers=numbers,
                )
            # Платёж не доехал до банка: заказ там не создавался.
            return PollResponse(
                outcome=PollOutcome.NOTHING_TO_ASK,
                status="pending",
                order_numbers=order_numbers(payment_id, attempts),
            )

        provider = (
            payment.get("provider")
            or settings.PAYMENT_LEGACY_PROVIDER
            or next(iter(self.clients), "")
        )
        client = self.clients.get(provider)
        if client is None:
            raise HTTPException(
                status_code=503,
                detail=f"Клиент эквайринга {provider!r} не настроен",
            )

        logger.info(
            "Ручной опрос банка | payment_id=%s provider=%s admin_id=%s",
            payment_id, provider, admin_id,
        )

        try:
            bank = await client.get_order_status(payment["provider_payment_id"])
        except Exception as e:
            logger.warning("Ошибка ручного опроса платежа %s: %s", payment_id, e)
            return PollResponse(
                outcome=PollOutcome.GATEWAY_ERROR, status="pending", error=str(e)
            )

        if bank.is_not_found:
            await self.payments_repo.mark_gateway_error(payment_id, bank.error)
            return PollResponse(
                outcome=PollOutcome.NOT_FOUND, status="pending", error=bank.error
            )

        if bank.is_gateway_error:
            await self.payments_repo.mark_gateway_error(payment_id, bank.error)
            return PollResponse(
                outcome=PollOutcome.GATEWAY_ERROR, status="pending", error=bank.error
            )

        if bank.is_paid:
            paid = getattr(bank, "paid_amount", None)
            if paid is not None and paid != payment["amount"]:
                # Деньги у банка есть, но сумма другая: зачислять свою нельзя,
                # закрывать платёж — тоже. Только ручной разбор.
                await self.payments_repo.touch_polled_at(payment_id)
                logger.error(
                    "❗ Платёж %s: банк провёл %s коп., в БД %s коп.",
                    payment_id, paid, payment["amount"],
                )
                return PollResponse(
                    outcome=PollOutcome.AMOUNT_MISMATCH,
                    status="pending",
                    paid_amount=paid,
                )
            await self.payments_repo.confirm_topup(payment_id=payment_id)
            return PollResponse(
                outcome=PollOutcome.CREDITED, status="succeeded", paid_amount=paid
            )

        if bank.is_expired:
            await self.payments_repo.mark_expired(payment_id)
            return PollResponse(outcome=PollOutcome.EXPIRED, status="expired")

        if bank.is_declined:
            await self.payments_repo.mark_failed(payment_id, bank.error)
            return PollResponse(
                outcome=PollOutcome.DECLINED, status="failed", error=bank.error
            )

        await self.payments_repo.touch_polled_at(payment_id)
        return PollResponse(outcome=PollOutcome.STILL_PENDING, status="pending")

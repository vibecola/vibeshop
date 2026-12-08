"""Схемы админского раздела «Платежи».

Все суммы — в копейках, как в БД. Форматирование в рубли остаётся фронту:
делить на 100 на сервере значит терять точность на ровном месте.
"""
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class OperationKind(StrEnum):
    """Откуда взята строка ленты.

    PAYMENT — payments.payments (пополнение через эквайринг, есть банк и опрос).
    TRANSACTION — customer.transactions (внутреннее движение по балансу:
    списания за генерацию/приоритет и редкие ручные начисления). Транзакции,
    порождённые платежом, в ленту не попадают — иначе одно пополнение
    показывалось бы двумя строками.
    """

    PAYMENT = "payment"
    TRANSACTION = "transaction"


class OperationStatus(StrEnum):
    """Единый словарь статусов для обеих таблиц.

    В payments статусы уже такие; статусы транзакций приводятся к ним
    (completed → succeeded, reversed → failed), чтобы один фильтр в UI работал
    для всей ленты. Исходное значение остаётся в ``raw_status``.
    """

    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    EXPIRED = "expired"


# --- Доступ к разделу ---------------------------------------------------------

class PaymentsUnlockRequest(BaseModel):
    # Только цифры: пин вводится с цифровой клавиатуры, любые другие символы —
    # заведомо промах, и тратить на них проверку argon2 незачем.
    code: str = Field(..., min_length=4, max_length=16, pattern=r"^\d+$")


class PaymentsUnlockResponse(BaseModel):
    token: str
    expires_in: int


class PaymentsSessionResponse(BaseModel):
    unlocked: bool
    expires_in: int = 0
    # Сколько цифр ждёт форма — чтобы длину пина можно было поменять в конфиге,
    # не трогая фронт.
    code_length: int = 6


# --- Аккаунт ------------------------------------------------------------------

class AdminAccountInfo(BaseModel):
    """Кто платил: то, что нужно для разбора обращения.

    ``full_name`` заполнен у входов через сторонние сервисы (VK, Яндекс) —
    там ФИО приходит от провайдера; у локальной регистрации его обычно нет,
    зато есть email. Поэтому наружу отдаются оба поля, а UI показывает то,
    что не пустое.
    """

    id: int
    email: str | None = None
    full_name: str | None = None
    provider: str | None = None
    balance: int = 0
    reserved_balance: int = 0
    deleted: bool = False


# --- Лента операций -----------------------------------------------------------

class AdminOperationItem(BaseModel):
    kind: OperationKind
    id: int
    direction: Literal["credit", "debit"]
    # Всегда положительная: знак несёт direction, иначе списания приходят
    # то с минусом (transactions), то без (payments).
    amount: int
    status: OperationStatus
    raw_status: str
    created_at: datetime
    updated_at: datetime
    provider: str | None = None
    provider_payment_id: str | None = None
    # OrderId, под которым платёж заведён у эквайринга (topup-7, вне прода —
    # topup-dev-7). В БД его нет: он выводится из id и номера попытки тем же
    # кодом, что и при регистрации заказа, — по нему платёж и ищут в кабинете
    # банка. У транзакций пусто: они внутренние, банк о них не знает.
    order_number: str | None = None
    # Все номера, под которыми платёж мог уйти в банк, от первого к последнему
    # (NEC-437): повтор после потерянного ответа Init уходит под topup-7-2, и
    # оплаченным может оказаться любой из них. order_number — последний из
    # списка, он же единственный, пока попытка была одна.
    order_numbers: list[str] = []
    # Сколько раз платёж отправляли на регистрацию. Больше единицы — ответ на
    # Init терялся, и в кабинете банка у платежа несколько заказов.
    register_attempt: int | None = None
    error_message: str | None = None
    transaction_id: int | None = None
    description: str | None = None
    account: AdminAccountInfo | None = None


class AdminOperationsResponse(BaseModel):
    items: list[AdminOperationItem]
    total: int
    page: int
    page_size: int


class AdminLinkedTransaction(BaseModel):
    id: int
    amount: int
    type: str
    status: str
    description: str | None = None
    created_at: datetime


class AdminGenerationJob(BaseModel):
    """Генерация фото, под которую снимали резерв.

    Нужна, чтобы объяснить возврат списания: транзакция сама по себе говорит
    только «reversed», а причина — в ответе провайдера.
    """

    id: int
    status: str
    mode: str | None = None
    generation_type: str | None = None
    provider: str | None = None
    provider_status: str | None = None
    provider_request_id: str | None = None
    cost_amount: int | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    # Короткая выжимка из error_message: провайдер отдаёт ошибку внутри
    # repr'а всего ответа, вместе с промптом на несколько экранов.
    error_reason: str | None = None
    # Исходная строка целиком — на случай, если выжимка потеряла контекст.
    error_message: str | None = None


class AdminManualAdjustment(BaseModel):
    """Ручная правка баланса из админки.

    Такая транзакция намеренно живёт без платежа, поэтому в карточке важно
    показать, кто её сделал и зачем: иначе она неотличима от начисления,
    появившегося непонятно откуда.
    """

    admin_user_id: int | None = None
    reason: str | None = None
    previous_balance: int | None = None
    target_balance: int | None = None


class AdminOperationDetail(AdminOperationItem):
    purpose: str | None = None
    idempotency_key: str | None = None
    last_polled_at: datetime | None = None
    transaction: AdminLinkedTransaction | None = None
    generation: AdminGenerationJob | None = None
    manual_adjustment: AdminManualAdjustment | None = None
    # Сумма проведённых транзакций аккаунта. Расходится с account.balance —
    # значит баланс и книга разъехались, и это видно прямо в карточке.
    ledger_total: int = 0


# --- Проблемы -----------------------------------------------------------------

class ProblemRow(BaseModel):
    # kind/id заполнены, если строку можно открыть карточкой. У проверок,
    # которые считают по аккаунту (расхождение баланса, перебор карт),
    # открывать нечего — там только текст.
    kind: OperationKind | None = None
    id: int | None = None
    # Тот же номер заказа в банке, что и в ленте, — чтобы строку проверки
    # можно было сверить с кабинетом эквайринга не открывая карточку.
    order_number: str | None = None
    account_id: int | None = None
    title: str
    subtitle: str = ""
    metric: str = ""
    tone: Literal["danger", "warning"] = "danger"


class ProblemCheck(BaseModel):
    key: str
    title: str
    description: str
    count: int
    rows: list[ProblemRow] = []
    # Сколько строк не поместилось в rows: проверка может найти тысячи, а
    # карточке нужны первые несколько.
    more: int = 0


class ProblemGroup(BaseModel):
    key: str
    title: str
    checks: list[ProblemCheck]
    count: int


class ProblemsResponse(BaseModel):
    groups: list[ProblemGroup]
    total: int
    hung_threshold_hours: int


# --- Опрос банка --------------------------------------------------------------

class BalanceSyncResponse(BaseModel):
    """Итог синхронизации баланса с книгой.

    ``changed = false`` — расхождения уже не было (например, его успел
    закрыть кто-то другой): это не ошибка, а нормальный исход.
    """

    account_id: int
    previous_balance: int
    new_balance: int
    ledger_total: int
    changed: bool


class PollOutcome(StrEnum):
    CREDITED = "credited"                # банк подтвердил оплату, баланс зачислен
    ALREADY_DONE = "already_done"        # статус финальный, опрашивать нечего
    STILL_PENDING = "still_pending"      # банк отвечает: ещё не оплачено
    DECLINED = "declined"                # банк отклонил, платёж закрыт
    EXPIRED = "expired"                  # срок формы вышел
    NOT_FOUND = "not_found"              # банк не знает такого заказа
    GATEWAY_ERROR = "gateway_error"      # шлюз не ответил
    AMOUNT_MISMATCH = "amount_mismatch"  # банк провёл другую сумму
    NOTHING_TO_ASK = "nothing_to_ask"    # платёж вообще не отправляли в банк
    # Init отправляли, ответа не было: PaymentId у нас нет, но заказ у банка
    # мог создаться. Отдельный исход, а не nothing_to_ask, — это ровно тот
    # случай, который разбирают руками по номеру заказа (NEC-437).
    NO_BANK_RESPONSE = "no_bank_response"


class PollResponse(BaseModel):
    outcome: PollOutcome
    status: OperationStatus
    error: str | None = None
    paid_amount: int | None = None
    # Номера, под которыми заказ мог уйти в банк. Заполняются, когда опрашивать
    # нечего: это единственное, по чему платёж ищут в кабинете эквайринга.
    order_numbers: list[str] = []

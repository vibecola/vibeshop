"""Рассылка комплектации (NEC-618): письма и web-push по матрице уведомлений аккаунта.

Три события: новая заявка в категории компании,
предложение компании (дизайнеру; первое или дополненное), выбранное предложение (компании).
Каждая ячейка матрицы (канал × событие) решает сама: письмо и пуш идут независимо, сбой
одного не мешает второму. Ни один метод не бросает — заявка и предложение уже сохранены, рассылка вторична.

В пуш и письма не попадают телефоны и название проекта: пуш виден на экране блокировки,
ящик компании вне нашего контроля.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from functools import partial
from typing import TYPE_CHECKING

import asyncpg

from app.models.notification_settings import NotificationEvent
from app.repositories.notification_settings import NotificationSettingsRepository
from app.repositories.procurement import ProcurementRepository
from app.repositories.push_subscriptions import PushSubscriptionRepository
from app.services import mail
from app.services.push_subscriptions import PushSubscriptionService
from app.utils.logging import get_logger
from app.utils.procurement_pilot import company_allowed, specialist_allowed

if TYPE_CHECKING:
    from app.realtime.procurement_events import ProcurementEvents
    from app.redis import SafeRedis

logger = get_logger("services.procurement_notifications")

# Снять предложение и отправить заново можно сколько угодно раз, а письмо и пуш о нём
# дизайнеру нужны один: ключ по паре заявка × компания, id предложения при этом новый.
NEW_OFFER_DEDUP_SECONDS = 3600
# «Выбрать → снять выбор → выбрать» — это дизайнер передумывает, а не новость для компании:
# снятие молчит, и второй пуш «Вас выбрали» за день выглядел бы как спам. Ключ та же пара.
WON_DEDUP_SECONDS = 86400
# Пауза перед письмом и пушем «Вас выбрали». Выбор, снятый в эту минуту (промахнулся,
# передумал), не уходит компании вовсе: при отправке `require_accepted` перечитывает статус.
# Сигнал сокету уходит сразу — экран компании и так узнает, а снятие его же и уберёт.
# Перезапуск процесса в эту минуту теряет письмо и пуш, но не сигнал и не сам выбор.
WON_GRACE_SECONDS = 60


def _error_text(exc: BaseException) -> str:
    """Причина сбоя письма для email_error: класс и текст, обрезанные — это не лог, а подсказка."""
    text = str(exc).strip()
    return (f"{type(exc).__name__}: {text}" if text else type(exc).__name__)[:500]


def new_request_payload(row: dict) -> dict:
    budget = row.get("budget_kopecks")
    budget_text = f"Бюджет {mail.money(budget / 100)}" if budget else ""
    details = " · ".join(part for part in (row["text"], budget_text) if part)
    return {
        "title": "Новая заявка на товары",
        "body": details,
        "url": f"/procurement/{row['id']}?from=push",
        "tag": f"procurement-request-{row['id']}",
    }


def new_requests_payload(rows: list[dict]) -> dict:
    """Один пуш компании по нескольким заявкам из одной пачки/проекта."""
    if len(rows) == 1:
        return new_request_payload(rows[0])
    previews = [" ".join(r["text"].split()) for r in rows[:3] if r.get("text")]
    extra = len(rows) - len(previews)
    if extra > 0:
        previews.append(f"и ещё {extra}")
    return {
        "title": f"{mail.ru_new_requests_phrase(len(rows))} на товары",
        "body": " · ".join(previews),
        "url": "/procurement?from=push",
        # Префикс `procurement-request-` сохраняет тишину при открытом кабинете (sw.js).
        "tag": f"procurement-request-batch-{rows[0]['project_id']}-{rows[0]['id']}",
    }


def new_offer_payload(row: dict, *, extended: bool = False) -> dict:
    action = "дополнила предложение" if extended else "прислала товары и цены"
    # `?offer=` — экран проекта докрутит до предложения и подсветит его.
    offer = f"?offer={row['offer_id']}" if row.get("offer_id") else ""
    return {
        "title": f"{'Предложение дополнено' if extended else 'Новое предложение'}: {row['project_title']}",
        "body": f"«{row['company_name']}» {action}",
        "url": f"/expert/procurement/{row['project_id']}{offer}",
        "tag": f"procurement-offer-{row['request_id']}",
    }


def won_payload(row: dict) -> dict:
    return {
        "title": "Дизайнер выбрал ваше предложение",
        "body": "Позвоните, чтобы договориться о поставке",
        "url": f"/procurement/{row['request_id']}?from=push",
        "tag": f"procurement-won-{row['request_id']}",
    }


class ProcurementNotifier:
    def __init__(
        self,
        pool: asyncpg.Pool,
        repo: ProcurementRepository,
        settings_repo: NotificationSettingsRepository,
        push: PushSubscriptionService,
        events: ProcurementEvents | None = None,
        redis: SafeRedis | None = None,
    ):
        self.pool = pool
        self.events = events
        self.redis = redis
        self.repo = repo
        self.settings_repo = settings_repo
        self.push = push

    async def _safe(self, what: str, call: Callable[[], Awaitable[object]]) -> object:
        """Выполнить `call()`, не бросая; при сбое False.

        Принимает функцию, а не корутину: то, что не дошло до этой точки, не создаётся и не может
        остаться неожиданной.
        """
        try:
            return await call()
        except Exception:
            logger.exception("Комплектация: сбой рассылки (%s)", what)
            return False

    async def _deliver(
        self,
        user_id: int,
        payload: dict,
        send_push: bool,
        send_email: Callable[[], Awaitable[None]] | None,
        what: str,
    ) -> bool:
        """Пуш и письмо одному получателю независимо друг от друга. True — дошло хоть что-то."""

        async def push() -> bool:
            return bool(await self.push.notify_user(user_id, payload))

        async def email() -> bool:
            await send_email()
            return True

        jobs = []
        if send_push:
            jobs.append(self._safe(f"{what} push user={user_id}", push))
        if send_email is not None:
            jobs.append(self._safe(f"{what} email user={user_id}", email))
        return any(await asyncio.gather(*jobs)) if jobs else False

    async def notify_new_request(self, request_id: int, *, signal_designer: bool = True) -> int:
        """Возвращает число получателей: только те компании, которым заявка ещё не уходила.

        `signal_designer=False` — рассылку запустило действие самого дизайнера: его экран уже
        получил свежий проект в ответе на PATCH/POST, и сигнал заставил бы его перечитать
        проект ещё раз (по GET на каждую открытую заявку). Нейросеть, поставившая категорию
        в фоне, сигналит дизайнеру: кроме сигнала, его экран об этом не узнает.
        """
        try:
            # Категория поставлена (в том числе повторно) — экраны перечитывают заявку при любом
            # исходе. Рассылка ниже при этом идёт один раз.
            await self.request_changed(request_id, "category_set", to="all" if signal_designer else "audience")
            # Сначала чтение, потом захват: сбой базы здесь не тратит захват, и catch_up повторит
            # рассылку. Возвращать захват после чтения нельзя: тот же сбой не дал бы и вернуть.
            row = await self.repo.get_request_notification(request_id)
            if row is None:
                return 0
            recipients = await self.repo.list_new_request_recipients(request_id)
            jobs = await self._jobs(row, recipients)
            claimed = set(await self.repo.claim_recipients(request_id, [job[0] for job in jobs], row["updated_at"]))
            jobs = [job for job in jobs if job[0] in claimed]
            if not jobs:
                return 0
            # Сокет не зависит от матрицы: экран компании обновится и без письма.
            if self.events is not None:
                try:
                    self.events.request_new(request_id, [job[1] for job in jobs])
                except Exception:
                    logger.exception("Комплектация: сигнал о новой заявке %s не ушёл", request_id)
            results: dict[int, tuple[str, str | None, str | None]] = {}

            def tracked(company_id: int, send: Callable[[], Awaitable[str | None]]) -> Callable[[], Awaitable[None]]:
                async def call() -> None:
                    try:
                        message_id = await send()
                    except Exception as exc:
                        results[company_id] = ("failed", _error_text(exc), None)
                        raise  # _safe запишет в лог, как и раньше
                    results[company_id] = ("sent", None, message_id)

                return call

            await asyncio.gather(
                *(
                    self._deliver(user_id, payload, on, tracked(company_id, send) if send else None, "new_request")
                    for company_id, user_id, on, send, _, payload in jobs
                )
            )
            # Итог письма по каждой компании: «разослали» и «письмо ушло» — разные числа.
            outcome = [
                (company_id, *results.get(company_id, ("failed", "отправка не завершилась", None)))
                if send is not None
                else (company_id, skipped, None, None)
                for company_id, _, _, send, skipped, _ in jobs
            ]
            await self._safe(
                f"new_request email results request={request_id}",
                lambda: self.repo.record_email_results(request_id, outcome),
            )
            return len(jobs)
        except Exception:
            logger.exception("Комплектация: рассылка заявки %s упала", request_id)
            return 0

    async def notify_new_requests(self, request_ids: list[int], *, signal_designer: bool = True) -> int:
        """Пакетная рассылка по нескольким заявкам: каждой компании — максимум 1 письмо и 1 пуш."""
        unique_ids = list(dict.fromkeys(request_ids))
        if not unique_ids:
            return 0
        if len(unique_ids) == 1:
            return await self.notify_new_request(unique_ids[0], signal_designer=signal_designer)
        try:
            by_company: dict[int, dict] = {}
            claimed_by_request: dict[int, list[int]] = {}
            for request_id in unique_ids:
                await self.request_changed(request_id, "category_set", to="all" if signal_designer else "audience")
                row = await self.repo.get_request_notification(request_id)
                if row is None:
                    continue
                recipients = await self.repo.list_new_request_recipients(request_id)
                claimed = set(
                    await self.repo.claim_recipients(
                        request_id, [r["company_id"] for r in recipients], row["updated_at"]
                    )
                )
                claimed_recipients = [r for r in recipients if r["company_id"] in claimed]
                if not claimed_recipients:
                    continue
                if self.events is not None:
                    try:
                        self.events.request_new(request_id, [r["owner_user_id"] for r in claimed_recipients])
                    except Exception:
                        logger.exception("Комплектация: сигнал о новой заявке %s не ушёл", request_id)
                claimed_by_request[request_id] = [r["company_id"] for r in claimed_recipients]
                for r in claimed_recipients:
                    entry = by_company.setdefault(r["company_id"], {"recipient": r, "rows": []})
                    entry["rows"].append(row)

            if not by_company:
                return 0

            jobs = await self._batch_jobs(by_company)
            results: dict[int, tuple[str, str | None, str | None]] = {}

            def tracked(company_id: int, send: Callable[[], Awaitable[str | None]]) -> Callable[[], Awaitable[None]]:
                async def call() -> None:
                    try:
                        message_id = await send()
                    except Exception as exc:
                        results[company_id] = ("failed", _error_text(exc), None)
                        raise
                    results[company_id] = ("sent", None, message_id)

                return call

            await asyncio.gather(
                *(
                    self._deliver(user_id, payload, on, tracked(company_id, send) if send else None, "new_request")
                    for company_id, user_id, on, send, _, payload in jobs
                )
            )

            job_by_company = {job[0]: job for job in jobs}
            for request_id, company_ids in claimed_by_request.items():
                outcome = []
                for company_id in company_ids:
                    _, _, _, send, skipped, _ = job_by_company[company_id]
                    if send is not None:
                        result = results.get(company_id, ("failed", "отправка не завершилась", None))
                        outcome.append((company_id, *result))
                    else:
                        outcome.append((company_id, skipped, None, None))
                await self._safe(
                    f"new_request email results request={request_id}",
                    lambda rid=request_id, out=outcome: self.repo.record_email_results(rid, out),
                )
            return sum(len(cids) for cids in claimed_by_request.values())
        except Exception:
            logger.exception("Комплектация: рассылка заявок %s упала", unique_ids)
            return 0

    async def _batch_jobs(self, by_company: dict[int, dict]) -> list[tuple]:
        owners = list({entry["recipient"]["owner_user_id"] for entry in by_company.values()})
        channels = await self.settings_repo.enabled_channels(owners, NotificationEvent.PROCUREMENT_NEW_REQUEST.value)

        def single_email(address: str, row: dict) -> Callable[[], Awaitable[str | None]]:
            return lambda: mail.send_procurement_new_request(
                to=address,
                request_text=row["text"],
                budget_kopecks=row.get("budget_kopecks"),
                deadline=row.get("deadline"),
                city_name=row.get("city_name"),
                request_id=row["id"],
            )

        def batch_email(address: str, rows: list[dict]) -> Callable[[], Awaitable[str | None]]:
            return lambda: mail.send_procurement_new_requests(to=address, requests=rows)

        jobs = []
        for company_id, entry in by_company.items():
            r = entry["recipient"]
            rows = entry["rows"]
            push_on, email_on = channels.get(r["owner_user_id"], (False, False))
            address = (r.get("email") or "").strip()
            if not email_on:
                skipped = "disabled"
            elif not address:
                skipped = "no_address"
            elif not company_allowed(company_id):
                skipped = "not_allowed"
            else:
                skipped = None
            if skipped is None:
                send = single_email(address, rows[0]) if len(rows) == 1 else batch_email(address, rows)
            else:
                send = None
            payload = new_request_payload(rows[0]) if len(rows) == 1 else new_requests_payload(rows)
            jobs.append((company_id, r["owner_user_id"], push_on, send, skipped, payload))
        return jobs

    async def _jobs(self, row: dict, recipients: list[dict]) -> list[tuple]:
        owners = [r["owner_user_id"] for r in recipients]
        channels = await self.settings_repo.enabled_channels(owners, NotificationEvent.PROCUREMENT_NEW_REQUEST.value)

        def email_for(address: str) -> Callable[[], Awaitable[str | None]]:
            return lambda: mail.send_procurement_new_request(
                to=address,
                request_text=row["text"],
                budget_kopecks=row.get("budget_kopecks"),
                deadline=row.get("deadline"),
                city_name=row.get("city_name"),
                request_id=row["id"],
            )

        jobs = []
        for r in recipients:
            # Нет ячейки в ответе — значит нет и согласия.
            push_on, email_on = channels.get(r["owner_user_id"], (False, False))
            address = (r.get("email") or "").strip()
            # Пилот: письма только участникам. Видимость их уже отсекает, проверка здесь на случай,
            # если формула и список разойдутся.
            if not email_on:
                skipped = "disabled"
            elif not address:
                skipped = "no_address"
            elif not company_allowed(r["company_id"]):
                skipped = "not_allowed"
            else:
                skipped = None
            send = email_for(address) if skipped is None else None
            payload = new_request_payload(row)
            jobs.append((r["company_id"], r["owner_user_id"], push_on, send, skipped, payload))
        return jobs

    async def _one(
        self,
        offer_id: int,
        event: NotificationEvent,
        user_key: str,
        email_key: str,
        payload_fn,
        mailer,
        before: Callable[[dict], Awaitable[None]] | None = None,
        dedupe: tuple[str, int] | None = None,
        email_allowed: Callable[[dict], bool] = lambda row: True,
        require_accepted: bool = False,
    ):
        """`dedupe` — `(префикс ключа, срок)`: одно письмо и пуш на пару заявка × компания за срок."""
        claimed = delivered = False
        try:
            row = await self.repo.get_offer_notification(offer_id)
            if row is None or (require_accepted and not row.get("company_can_view_selected")):
                return
            if before is not None:
                await self._safe(f"{event.value} socket", lambda: before(row))
            if row.get(user_key) is None:
                return
            user_id = row[user_key]
            push_on = await self.settings_repo.is_enabled(user_id, event.value, "push")
            email_on = await self.settings_repo.is_enabled(user_id, event.value, "email")
            if dedupe is not None and (push_on or email_on):
                if not await self._claim_slot(self._slot_key(dedupe[0], row), dedupe[1]):
                    return
                claimed = True
            send_email = None
            if email_on and (row.get(email_key) or "").strip() and email_allowed(row):
                send_email = partial(mailer, row)
            delivered = await self._deliver(user_id, payload_fn(row), push_on, send_email, event.value)
        except Exception:
            logger.exception("Комплектация: рассылка по предложению %s упала (%s)", offer_id, event.value)
        finally:
            if claimed and not delivered:
                # Не дошло ни по одному каналу: следующая отправка не должна молчать весь срок.
                key = self._slot_key(dedupe[0], row)
                await self._safe(f"{event.value} slot", lambda: self._release_slot(key))

    @staticmethod
    def _slot_key(prefix: str, row: dict) -> str:
        return f"procurement:{prefix}:{row['request_id']}:{row['company_id']}"

    async def _release_slot(self, key: str) -> None:
        if self.redis is not None:
            await self.redis.delete(key)

    async def _claim_slot(self, key: str, ttl: int) -> bool:
        """Первое письмо по паре заявка × компания за срок. Без Redis шлём: лишнее лучше потерянного."""
        if self.redis is None:
            return True
        try:
            return await self.redis.set_nx(key, "1", ex=ttl)
        except Exception:
            logger.exception("Комплектация: сбой защиты от повторных писем (%s)", key)
            return True

    async def notify_new_offer(self, offer_id: int, *, reason: str = "offer_sent") -> None:
        """`offer_sent` — первый ответ, `offer_updated` — ответ поверх отказа, `offer_extended` —
        компания дополнила предложение товарами."""
        extended = reason == "offer_extended"

        async def signal(row: dict) -> None:
            if self.events is not None and row.get("specialist_user_id") is not None:
                socket_reason = "offer_updated" if extended else reason
                self.events.request_changed(
                    row["request_id"], socket_reason, [row["specialist_user_id"]], offer_id=row.get("offer_id")
                )

        await self._one(
            offer_id,
            NotificationEvent.PROCUREMENT_NEW_OFFER,
            "specialist_user_id",
            "specialist_email",
            partial(new_offer_payload, extended=extended),
            lambda row: mail.send_procurement_new_offer(
                to=row["specialist_email"].strip(),
                project_title=row["project_title"],
                company_name=row["company_name"],
                project_id=row["project_id"],
                extended=extended,
            ),
            signal,
            # Снятое и отправленное заново и серия дополнений — одно письмо в час;
            # возврат отклонённого (offer_updated) уведомляет всегда.
            dedupe=("new_offer", NEW_OFFER_DEDUP_SECONDS) if reason in ("offer_sent", "offer_extended") else None,
            email_allowed=lambda row: specialist_allowed(row.get("specialist_username")),
        )

    async def notify_won(self, offer_id: int, *, grace: float = 0) -> None:
        """Компании: «Вас выбрали». `grace` — секунды между сигналом сокету и письмом с пушем."""

        async def signal(row: dict) -> None:
            # Своя причина, а не `offer_status_changed`: плашка компании отличает выбор от отказа.
            self.signal_users(row["request_id"], "offer_accepted", [row["company_owner_user_id"]])
            await self.request_changed(row["request_id"], "offer_status_changed", to="designer")

        before: Callable[[dict], Awaitable[None]] | None = signal
        if grace > 0:
            row = await self._safe("won socket", lambda: self.repo.get_offer_notification(offer_id))
            if row:
                await self._safe("won socket", lambda: signal(row))
            before = None
            await asyncio.sleep(grace)

        await self._one(
            offer_id,
            NotificationEvent.PROCUREMENT_WON,
            "company_owner_user_id",
            "company_email",
            won_payload,
            lambda row: mail.send_procurement_won(
                to=row["company_email"].strip(),
                designer_name=row.get("specialist_name"),
                request_id=row["request_id"],
                request_text=row["request_text"],
                company_id=row["company_id"],
                budget_kopecks=row.get("budget_kopecks"),
                deadline=row.get("deadline"),
                city_name=row.get("city_name"),
            ),
            before,
            dedupe=("won", WON_DEDUP_SECONDS),
            email_allowed=lambda row: company_allowed(row.get("company_id")),
            require_accepted=True,
        )

    async def notify_category_failed(self, request_id: int) -> None:
        """Нейросеть не справилась: открытый экран дизайнера перестаёт ждать категорию."""
        await self.request_changed(request_id, "category_failed", to="designer")

    async def request_changed(self, request_id: int, reason: str, *, to: str = "all") -> None:
        """Сигнал сокету. Не бросает.

        `to`: `designer`; `companies` — ответившие компании (для сигналов о предложениях: остальным
        нельзя знать, что кто-то ответил); `audience` — ответившие и получившие рассылку (для сигналов
        о самой заявке: закрытие, отмена и правка меняют их ленту и число «новых» в меню);
        `all` — дизайнер и `audience`.
        """
        if self.events is None:
            return
        try:
            watchers = await self.repo.list_request_watchers(request_id)
            designer = watchers.get("specialist_user_id")
            users: list[int] = []
            if to in ("all", "designer") and designer is not None:
                users.append(designer)
            if to in ("all", "companies", "audience"):
                users.extend(watchers.get("company_user_ids") or [])
            if to in ("all", "audience"):
                users.extend(watchers.get("notified_user_ids") or [])
            self.events.request_changed(request_id, reason, users)
        except Exception:
            logger.exception("Комплектация: сигнал сокету по заявке %s упал (%s)", request_id, reason)

    def signal_users(self, request_id: int, reason: str, user_ids: list[int]) -> None:
        """Сигнал сокету конкретным людям: компании о её же предложении — другим её вкладкам и меню."""
        if self.events is not None:
            self.events.request_changed(request_id, reason, user_ids)


def build_notifier(
    pool: asyncpg.Pool, events: ProcurementEvents | None = None, redis: SafeRedis | None = None
) -> ProcurementNotifier:
    return ProcurementNotifier(
        pool,
        ProcurementRepository(pool),
        NotificationSettingsRepository(pool),
        PushSubscriptionService(PushSubscriptionRepository(pool)),
        events,
        redis,
    )

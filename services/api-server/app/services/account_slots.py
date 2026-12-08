"""Несколько входов в одном браузере: запомненные аккаунты сайта (NEC-584).

Активный вход по-прежнему один — пара `access_token` + `refresh_token`, и всё
остальное (гейты кабинета, лок обновления, сокет поддержки) о переключателе не
знает. Остальные входы лежат рядом, в куке `account_slots`: это refresh-токены
отложенных сессий через точку, новые впереди.

Почему кука, а не localStorage. Refresh-токен — это вход целиком, на тридцать
дней. В хранилище страницы его прочитает любой скрипт, попавший на сайт, а
HttpOnly-куку не прочитает никто, кроме api-server. Путь тот же, что у
refresh-куки, `/api/auth`: никуда, кроме этих ручек, браузер её не носит.

Отложенный токен не ротируется, пока лежит: предъявляют его только при
переключении, и тогда это обычная ротация той же цепочки (`SessionService.
refresh`). Вход, пролежавший дольше срока refresh, в списке остаётся с
пометкой «войти снова»: так страница входа подставит логин, а человек не станет
вспоминать, под каким именем заходил.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime

import asyncpg
from fastapi import HTTPException, status

from app.repositories.sessions import SessionRepository
from app.services.sessions import SessionService
from app.utils import security
from app.utils.logging import get_logger

logger = get_logger("services.account_slots")

SLOTS_COOKIE = "account_slots"

# Сколько входов браузер помнит сверх активного. Больше пяти аккаунтов на одном
# устройстве держит разве что админ, и ему длинный список только мешает; а кука
# растёт на 87 байт за каждый вход. Фронт прячет «Добавить аккаунт» по тому же
# числу плюс текущий (`MAX_ACCOUNTS` в frontend-next/src/lib/accounts.ts):
# меняя здесь, поменять и там.
MAX_SLOTS = 5

# `secrets.token_urlsafe(64)` — 86 знаков из этого алфавита. Всё иное в куке —
# не наш токен, и хешировать его ради запроса в базу незачем.
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{40,200}$")


def parse_slots(raw: str | None) -> list[str]:
    """Токены из куки: без мусора, без повторов, не больше `MAX_SLOTS`."""
    if not raw:
        return []
    tokens: list[str] = []
    for part in raw.split("."):
        if _TOKEN_RE.match(part) and part not in tokens:
            tokens.append(part)
    return tokens[:MAX_SLOTS]


def serialize_slots(tokens: list[str]) -> str:
    return ".".join(tokens[:MAX_SLOTS])


@dataclass
class AccountCard:
    user_id: int
    username: str | None
    # Что подставить в форму входа, когда вход истёк: логин необязателен с
    # миграции 105, а форма принимает и почту.
    login: str | None
    user_type: str
    name: str
    avatar: str | None
    current: bool
    expired: bool


@dataclass
class _Slot:
    token: str
    row: asyncpg.Record


def _is_dead(row: asyncpg.Record) -> bool:
    """Предъявить этот токен бессмысленно: сервер ответит отказом.

    Удалённый аккаунт мёртвым здесь не считается: пока идут тридцать дней на
    возврат, в него входят, чтобы восстановить, — ровно как с формы входа.
    """
    if row["is_revoked"]:
        return True
    expires_at = row["expires_at"]
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    return expires_at < datetime.now(UTC)


def _purged(row: asyncpg.Record) -> bool:
    """Срок возврата удалённого аккаунта истёк: показывать его незачем."""
    return SessionService._grace_expired(row["deleted_at"])


def _display_name(row: asyncpg.Record) -> str:
    if row["user_type"] == "company" and row["company_name"]:
        return row["company_name"]
    if row["user_type"] == "specialist" and row["specialist_name"]:
        return row["specialist_name"]
    # У админа ни компании, ни анкеты: его называет логин, а роль подпишет
    # страница. «Администратор» вместо имени сливал бы две админские учётки.
    # Без логина (и компания, ещё не заполнившая профиль) — почта.
    return _login(row) or f"Аккаунт {row['user_id']}"


def _login(row: asyncpg.Record) -> str | None:
    return row["username"] or row["email"]


def _avatar(row: asyncpg.Record) -> str | None:
    if row["user_type"] == "company":
        return row["company_logo"]
    if row["user_type"] == "specialist":
        return row["specialist_avatar"]
    return None


def _card(row: asyncpg.Record, *, current: bool) -> AccountCard:
    return AccountCard(
        user_id=row["user_id"],
        username=row["username"],
        login=_login(row),
        user_type=row["user_type"],
        name=_display_name(row),
        avatar=_avatar(row),
        current=current,
        expired=False if current else _is_dead(row),
    )


@dataclass
class _Resolved:
    """Что лежит в браузере, разобранное по строкам базы."""

    active: asyncpg.Record | None
    slots: list[_Slot]
    # Токены, которые из куки выпали: их строки надо отозвать, а куку
    # переписать. Отзыв — не уборка: выпавший вход иначе оставался бы живой
    # парой, которую никто и никогда уже не предъявит.
    dropped: list[asyncpg.Record]
    changed: bool


class AccountSlotService:
    def __init__(self, session_repo: SessionRepository, session_service: SessionService) -> None:
        self.session_repo = session_repo
        self.session_service = session_service

    async def _resolve(self, active_refresh: str | None, slots_raw: str | None) -> _Resolved:
        tokens = parse_slots(slots_raw)
        hashes = [security.hash_token(t) for t in tokens]
        active_hash = security.hash_token(active_refresh) if active_refresh else None
        rows = await self.session_repo.get_account_cards(
            hashes + ([active_hash] if active_hash else [])
        )
        by_hash = {row["refresh_token_hash"]: row for row in rows}

        active = by_hash.get(active_hash) if active_hash else None
        if active is not None and (_is_dead(active) or _purged(active)):
            active = None

        seen: set[int] = {active["user_id"]} if active is not None else set()
        slots: list[_Slot] = []
        dropped: list[asyncpg.Record] = []
        changed = serialize_slots(tokens) != (slots_raw or "")
        for token, token_hash in zip(tokens, hashes, strict=True):
            row = by_hash.get(token_hash)
            if row is None:
                # Строку унесла уборка или удаление аккаунта: показывать нечего.
                changed = True
                continue
            if row["user_id"] in seen or _purged(row):
                # Тот же человек дважды: вошёл заново, не переключаясь. Новее
                # тот вход, что стоит раньше, — активный или первый в куке.
                dropped.append(row)
                changed = True
                continue
            seen.add(row["user_id"])
            slots.append(_Slot(token=token, row=row))
        return _Resolved(active=active, slots=slots, dropped=dropped, changed=changed)

    async def _revoke_rows(self, rows: list[asyncpg.Record]) -> None:
        for row in rows:
            if not row["is_revoked"]:
                await self.session_repo.revoke(row["id"])

    async def list_accounts(
        self, active_refresh: str | None, slots_raw: str | None
    ) -> tuple[list[AccountCard], str | None]:
        """Аккаунты браузера: активный первым, дальше отложенные.

        Второе значение — новое содержимое куки, если его надо переписать, и
        `None`, если кука верна как есть.
        """
        resolved = await self._resolve(active_refresh, slots_raw)
        await self._revoke_rows(resolved.dropped)
        cards = [_card(resolved.active, current=True)] if resolved.active is not None else []
        cards += [_card(slot.row, current=False) for slot in resolved.slots]
        new_raw = serialize_slots([s.token for s in resolved.slots]) if resolved.changed else None
        return cards, new_raw

    async def park_active(
        self,
        active_access: str | None,
        active_refresh: str | None,
        slots_raw: str | None,
    ) -> str:
        """Отложить текущий вход перед входом в другой аккаунт. Возвращает куку.

        Живой вход встаёт первым в куку, его access гасится. Мёртвый не
        откладывается: вернуться в него всё равно можно только паролем.
        """
        resolved = await self._resolve(active_refresh, slots_raw)
        await self._revoke_rows(resolved.dropped)
        tokens = [s.token for s in resolved.slots]
        if resolved.active is not None and active_refresh:
            await self.session_service.drop_access(active_access, active_refresh)
            tokens = [active_refresh, *tokens]
            if len(tokens) > MAX_SLOTS:
                # Самый давний вход уходит из памяти браузера — и из базы:
                # предъявить его больше некому.
                overflow = [s.row for s in resolved.slots[MAX_SLOTS - 1:]]
                await self._revoke_rows(overflow)
        return serialize_slots(tokens)

    async def switch(
        self,
        user_id: int,
        active_access: str | None,
        active_refresh: str | None,
        slots_raw: str | None,
        ip: str | None,
        user_agent: str | None,
        pool: asyncpg.Pool,
    ) -> tuple[str, str, str]:
        """Сделать активным отложенный вход. Возвращает (access, refresh, кука).

        Сначала ротация выбранного, и только потом откладывание текущего: не
        вышло переключиться — человек остаётся там, где был, а не между двумя
        аккаунтами без единого.

        Отказ — 409, а не 401, и это не вольность. 401 на POST — ровно то, за
        что CrowdSec банит IP (`http-generic-401-bf`), а открытая в офисе
        страница входа с тремя просроченными аккаунтами набрала бы пять таких
        ответов за минуту. К тому же текущая сессия жива, и `apiFetch`, увидев
        401, пошёл бы её обновлять.
        """
        resolved = await self._resolve(active_refresh, slots_raw)
        await self._revoke_rows(resolved.dropped)
        target = next((s for s in resolved.slots if s.row["user_id"] == user_id), None)
        if target is None:
            if resolved.active is not None and resolved.active["user_id"] == user_id:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Вы уже в этом аккаунте")
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Этого аккаунта нет среди сохранённых на устройстве",
            )

        try:
            new_access, new_refresh = await self.session_service.refresh(
                target.token, ip, user_agent, pool
            )
        except HTTPException as exc:
            if exc.status_code != status.HTTP_401_UNAUTHORIZED:
                raise
            logger.info(f"Account switch refused | user_id={user_id}, reason={exc.detail}")
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Вход в этот аккаунт истёк. Введите пароль ещё раз",
            ) from exc

        others = [s.token for s in resolved.slots if s is not target]
        if resolved.active is not None and active_refresh:
            await self.session_service.drop_access(active_access, active_refresh)
            others = [active_refresh, *others]
        logger.info(f"Account switched | user_id={user_id}, ip={ip}")
        return new_access, new_refresh, serialize_slots(others)

    async def forget(
        self, user_id: int, active_refresh: str | None, slots_raw: str | None
    ) -> str:
        """Убрать отложенный вход с устройства. Возвращает куку.

        Это выход из того аккаунта, а не только строка списка: сессия
        отзывается, и токен, даже скопированный из куки, больше не работает.
        """
        resolved = await self._resolve(active_refresh, slots_raw)
        target = [s.row for s in resolved.slots if s.row["user_id"] == user_id]
        await self._revoke_rows(resolved.dropped + target)
        return serialize_slots([s.token for s in resolved.slots if s.row["user_id"] != user_id])

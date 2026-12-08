import asyncio
import json
import time
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg
from fastapi import HTTPException, status

from app.config import settings
from app.exceptions import UserNotFound
from app.repositories.sessions import SessionRepository
from app.repositories.users import UserRepository
from app.utils import security
from app.utils.logging import get_logger

logger = get_logger("services.sessions")


class SessionService:
    def __init__(self, session_repo: SessionRepository, redis) -> None:
        self.session_repo = session_repo
        self.redis = redis

    async def create_session_pair(
        self,
        user: dict,
        ip: str | None,
        user_agent: str | None,
        family_id=None,
    ) -> tuple[str, str]:
        """Создаёт opaque access_token (→ Redis) и refresh_token (→ БД).

        `family_id` — цепочка ротаций, к которой принадлежит новая пара. Вход
        цепочки не передаёт и начинает свою: она и есть граница отзыва при
        краже, так что общая цепочка на два входа означала бы, что один отзыв
        снимает оба. Ротация, наоборот, обязана передать цепочку родителя —
        иначе от каждого устройства оставался бы неотзываемый хвост.
        """
        family_id = family_id or uuid.uuid4()
        access_token = security.generate_session_token()
        data: dict = {
            "id": user["id"],
            "username": user["username"],
            "user_type": user["user_type"],
        }
        if user.get("company_id") is not None:
            data["company_id"] = user["company_id"]
        if user.get("email") is not None:
            data["email"] = user["email"]
        deleted_at = user.get("deleted_at")
        if deleted_at is not None:
            data["deleted_at"] = deleted_at.isoformat() if hasattr(deleted_at, "isoformat") else deleted_at
        session_data = json.dumps(data)
        ttl = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        refresh_token = security.generate_refresh_token()
        refresh_hash = security.hash_token(refresh_token)
        expires_at = datetime.now(UTC) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

        # Обратный индекс живых access-токенов цепочки: score — момент истечения,
        # так что запись нового заодно выметает истёкшие. Иначе индекс копил бы по
        # имени на каждую ротацию refresh (сам access-ключ уходит по TTL, имя в
        # индексе — нет), и за месяц ротаций раз в час это сотни мёртвых записей.
        # TTL индекса — по access-токену: когда истёк последний, отзывать нечего.
        now = time.time()
        index_key = security.session_family_key(family_id)
        await asyncio.gather(
            self.redis.set(security.session_key(access_token), session_data, ex=ttl),
            self.redis.zadd_pruned(
                index_key, access_token, score=now + ttl, prune_below=now, ex=ttl
            ),
            self.session_repo.create(
                user_id=user["id"],
                token_hash=refresh_hash,
                ip=ip,
                user_agent=user_agent,
                expires_at=expires_at,
                family_id=family_id,
            ),
        )

        logger.info(f"Session created | user_id={user['id']}, ip={ip}")
        return access_token, refresh_token

    async def refresh(
        self,
        refresh_token_raw: str,
        ip: str | None,
        user_agent: str | None,
        pool: asyncpg.Pool,
    ) -> tuple[str, str]:
        """Ротация: проверяет refresh_token в БД, отзывает старый, создаёт новую пару."""
        token_hash = security.hash_token(refresh_token_raw)
        session = await self.session_repo.get_by_token_hash(token_hash)

        if session is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Недействительный refresh-токен",
            )

        if session["is_revoked"]:
            # Гонка, а не кража: токен отозвала ротация, и с тех пор прошли
            # секунды. Так выглядят две вкладки, упёршиеся в истёкший access
            # одновременно, и потерянный ответ на предыдущий refresh — в обоих
            # случаях у браузера на руках честная кука, просто устаревшая на
            # один шаг. Каскад здесь разлогинивал человека на всех устройствах
            # за то, что у него открыто две вкладки.
            #
            # Отвечаем новой парой, а не парой преемника: сырого токена
            # преемника у нас нет, в БД лежит только его хеш. Лишняя строка
            # сессии при этом никому не мешает — куку браузер держит одну,
            # осиротевшую уберёт cleanup_expired.
            if self._is_recent_rotation(session["rotated_at"]):
                logger.info(
                    f"Refresh race tolerated | user_id={session['user_id']}, ip={ip}"
                )
                user_record = await UserRepository(pool).get_by_id(session["user_id"])
                if self._grace_expired(user_record.get("deleted_at")):
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Аккаунт удалён",
                    )
                return await self.create_session_pair(
                    dict(user_record), ip, user_agent, family_id=session["family_id"]
                )

            logger.warning(
                f"Refresh token reuse | user_id={session['user_id']}, "
                f"family={session['family_id']}, ip={ip}"
            )
            await asyncio.gather(
                self.session_repo.revoke_family(session["family_id"]),
                self._revoke_family_redis_sessions(session["family_id"]),
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Обнаружено повторное использование токена. Сессия отозвана.",
            )

        expires_at = session["expires_at"]
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at < datetime.now(UTC):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh-токен истёк",
            )

        try:
            user_record = await UserRepository(pool).get_by_id(session["user_id"])
        except UserNotFound:
            # Аккаунт удалён физически: строки сессий унесло каскадом, но эта
            # кука может доехать раньше, чем браузер об этом узнает.
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Аккаунт удалён",
            )

        # Грейс истёк — аккаунта больше нет, даже если фоновая зачистка до него
        # ещё не дошла. Без этой проверки открытая вкладка продлевала бы себе
        # сессию бесконечно и после истечения срока восстановления.
        if self._grace_expired(user_record.get("deleted_at")):
            await asyncio.gather(
                self.session_repo.revoke_family(session["family_id"]),
                self._revoke_family_redis_sessions(session["family_id"]),
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Аккаунт удалён",
            )

        await self.session_repo.mark_rotated(session["id"])
        new_access, new_refresh = await self.create_session_pair(
            dict(user_record), ip, user_agent, family_id=session["family_id"]
        )

        logger.info(f"Tokens rotated | user_id={session['user_id']}, ip={ip}")
        return new_access, new_refresh

    @staticmethod
    def _grace_expired(deleted_at) -> bool:
        """Истёк ли срок восстановления мягко удалённого аккаунта."""
        if deleted_at is None:
            return False
        if deleted_at.tzinfo is None:
            deleted_at = deleted_at.replace(tzinfo=UTC)
        grace = timedelta(days=settings.ACCOUNT_DELETE_GRACE_DAYS)
        return datetime.now(UTC) - deleted_at > grace

    @staticmethod
    def _is_recent_rotation(rotated_at) -> bool:
        """Отозван ли токен ротацией, и достаточно ли она свежая.

        NULL означает «отозван не ротацией»: logout или каскад. Окно на такие
        отзывы не распространяется — иначе выход из системы переставал бы
        что-либо значить в течение минуты после него.
        """
        if rotated_at is None:
            return False
        if rotated_at.tzinfo is None:
            rotated_at = rotated_at.replace(tzinfo=UTC)
        age = (datetime.now(UTC) - rotated_at).total_seconds()
        return 0 <= age <= settings.REFRESH_REUSE_GRACE_SECONDS

    async def _revoke_family_redis_sessions(self, family_id) -> None:
        """Удаляет из Redis access-токены одной цепочки по обратному индексу.

        Без этого отозванная в БД цепочка ещё до часа отвечала бы живыми
        страницами: access-токен непрозрачен и о своей сессии в БД не знает.
        Соседние устройства человека сюда не попадают — у каждого своя цепочка.
        """
        index_key = security.session_family_key(family_id)
        tokens = await self.redis.zmembers(index_key)
        if tokens:
            await self.redis.delete(*(security.session_key(t) for t in tokens))
        await self.redis.delete(index_key)
        # Число отозванных — часть картины инцидента: сколько вкладок держало
        # живую сессию на момент кражи. Восстановить это потом уже неоткуда.
        logger.warning(
            f"Access tokens revoked | family={family_id}, count={len(tokens)}"
        )

    async def update_session_field(
        self,
        access_token_raw: str,
        field: str,
        value,
    ) -> None:
        """Обновляет поле в Redis-сессии (например, добавляет deleted_at)."""
        key = security.session_key(access_token_raw)
        raw = await self.redis.get(key)
        if not raw:
            return
        data = json.loads(raw)
        if value is None:
            data.pop(field, None)
        else:
            data[field] = value
        ttl = await self.redis.ttl(key)
        if ttl > 0:
            await self.redis.set(key, json.dumps(data), ex=ttl)

    async def revoke_session(
        self,
        access_token_raw: str | None,
        refresh_token_raw: str | None,
    ) -> None:
        """Logout: удаляет access из Redis, отзывает refresh в БД.

        Сессию ищем до удаления ключа: её строка называет цепочку, из индекса
        которой нужно вынуть access-токен. Без refresh-куки цепочка неизвестна,
        и имя остаётся в индексе до истечения — сам ключ сессии всё равно
        удалён, а мёртвое имя выметет score при следующей записи.
        """
        session = await self.drop_access(access_token_raw, refresh_token_raw)
        if session and not session["is_revoked"]:
            await self.session_repo.revoke(session["id"])

    async def drop_access(
        self,
        access_token_raw: str | None,
        refresh_token_raw: str | None,
    ) -> asyncpg.Record | None:
        """Погасить access-токен, не трогая refresh. Возвращает строку сессии.

        Половина выхода, нужная сама по себе переключателю аккаунтов: вход,
        который браузер откладывает в сторону, обязан остаться живым — к нему
        вернутся одним нажатием, — а его access больше никто не предъявит.
        Оставленный в Redis, он жил бы до часа без владельца.
        """
        session = None
        if refresh_token_raw:
            token_hash = security.hash_token(refresh_token_raw)
            session = await self.session_repo.get_by_token_hash(token_hash)

        if access_token_raw:
            await self.redis.delete(security.session_key(access_token_raw))
            if session is not None:
                await self.redis.zrem(
                    security.session_family_key(session["family_id"]), access_token_raw
                )
        return session

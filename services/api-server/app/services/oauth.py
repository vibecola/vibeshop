"""
OAuth service for customer application sessions.

The client talks only to this API. Provider tokens stay in Postgres,
our short-lived access session stays in Redis, and refresh sessions stay in DB.

An account is (provider, provider_user_id) — one per person across devices.
Platform and provider tokens belong to the refresh session: VK issues tokens
per platform app, so two devices can't share one pair (migration 171).
"""
from __future__ import annotations

import asyncio
import json
import secrets
from datetime import UTC, datetime, timedelta

import asyncpg
from fastapi import HTTPException, status

from app.clients import notifications
from app.clients.vk_oauth import VKIDClient, VKOAuthError
from app.clients.yandex_oauth import YandexIDClient, YandexOAuthError, YandexUserInfo
from app.config import settings
from app.repositories.oauth_identities import OAuthIdentityRepository
from app.repositories.oauth_sessions import OAuthSessionRepository
from app.services import mail
from app.services.notification_revocations import deliver_immediately, supports_device_id
from app.utils import security
from app.utils.code_throttle import bump_attempts, claim_send_slot
from app.utils.logging import get_logger
from app.utils.short_code import account_qr_code

logger = get_logger("services.oauth")

MOBILE_SESSION_PREFIX = "session:mobile:"
PROVIDER_REFRESH_LEEWAY = timedelta(minutes=5)
MAGIC_REQ_PREFIX = "magic_auth:req:"
MAGIC_COOLDOWN_PREFIX = "magic_auth:cooldown:"
MAGIC_ATTEMPTS_PREFIX = "magic_auth:attempts:"
PROVIDER_TOKEN_FIELDS = ("access_token", "refresh_token", "id_token", "token_expires_at")


class OAuthService:
    def __init__(
        self,
        *,
        vk_client_ios: VKIDClient,
        vk_client_android: VKIDClient,
        yandex_client: YandexIDClient | None = None,
        oauth_repo: OAuthIdentityRepository,
        oauth_session_repo: OAuthSessionRepository,
        redis,
    ) -> None:
        self._vk_clients = {"ios": vk_client_ios, "android": vk_client_android}
        self._yandex_client = yandex_client
        self.oauth_repo = oauth_repo
        self.oauth_session_repo = oauth_session_repo
        self.redis = redis

    @staticmethod
    def _mobile_session_key(access_token: str) -> str:
        return f"{MOBILE_SESSION_PREFIX}{access_token}"

    @staticmethod
    def _account_access_index_key(oauth_account_id: int) -> str:
        return f"{MOBILE_SESSION_PREFIX}account:{oauth_account_id}"

    @staticmethod
    def _is_provider_auth_error(error: VKOAuthError | YandexOAuthError) -> bool:
        return error.status_code in {400, 401} or error.error in {
            "invalid_token",
            "invalid_grant",
            "unauthorized_client",
            "invalid_client",
        }

    @staticmethod
    def _provider_unavailable_detail(provider: str) -> str:
        if provider == "vk":
            return "VK временно недоступен"
        return f"{provider.upper()} temporarily unavailable"

    async def _delete_access_sessions_for_account(self, oauth_account_id: int) -> None:
        index_key = self._account_access_index_key(oauth_account_id)
        access_tokens = await self.redis.smembers(index_key)
        if access_tokens:
            access_keys = [self._mobile_session_key(token) for token in access_tokens]
            await self.redis.delete(*access_keys, index_key)
            return
        await self.redis.delete(index_key)

    async def _delete_redis_sessions_by_hashes(self, oauth_account_id: int, hashes: list[str]) -> None:
        index_key = self._account_access_index_key(oauth_account_id)
        members = await self.redis.smembers(index_key)
        if not members:
            return
        hash_set = set(hashes)
        member_list = list(members)
        values = await self.redis.mget(*[self._mobile_session_key(t) for t in member_list])
        to_delete_keys = []
        stale_members = []
        for token, raw in zip(member_list, values):
            if not raw:
                stale_members.append(token)
                continue
            data = json.loads(raw)
            if data.get("refresh_token_hash") in hash_set:
                to_delete_keys.append(self._mobile_session_key(token))
                stale_members.append(token)
        if to_delete_keys:
            await self.redis.delete(*to_delete_keys)
        if stale_members:
            await self.redis.srem(index_key, *stale_members)

    async def _create_mobile_session_pair(
        self,
        *,
        oauth_account_id: int,
        provider: str,
        provider_user_id: str,
        device_id: str,
        platform: str,
        ip: str | None,
        user_agent: str | None,
        provider_tokens: dict | None = None,
        notification_login_generation: int | None = None,
    ) -> tuple[str, str]:
        access_token = security.generate_session_token()
        refresh_token = security.generate_refresh_token()
        refresh_token_hash = security.hash_token(refresh_token)
        expires_at = datetime.now(UTC) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

        access_payload = json.dumps({
            "oauth_account_id": oauth_account_id,
            "provider": provider,
            "provider_user_id": provider_user_id,
            "device_id": device_id,
            "platform": platform,
            "refresh_token_hash": refresh_token_hash,
        })

        await self.oauth_session_repo.create(
            oauth_account_id=oauth_account_id,
            refresh_token_hash=refresh_token_hash,
            device_id=device_id,
            platform=platform,
            ip=ip,
            user_agent=user_agent,
            expires_at=expires_at,
            notification_login_generation=notification_login_generation,
            **(provider_tokens or {}),
        )
        await self.redis.pipeline([
            (
                "set",
                self._mobile_session_key(access_token),
                access_payload,
                {"ex": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60},
            ),
            (
                "sadd",
                self._account_access_index_key(oauth_account_id),
                access_token,
            ),
        ])
        return access_token, refresh_token

    @staticmethod
    def _session_tokens(session, account) -> dict:
        """Токены провайдера, которыми пользуется сессия.

        Сессии, заведённые до миграции 171 (`tokens_on_account`), читают их из
        аккаунта — там они лежали, и обновлял их старый код. Остальные хранят
        свои: пара выдана приложением платформы этой сессии."""
        if session is None:
            return dict.fromkeys(PROVIDER_TOKEN_FIELDS)
        source = account if session.get("tokens_on_account") else session
        return {field: source.get(field) for field in PROVIDER_TOKEN_FIELDS}

    async def _refresh_provider_tokens_if_needed(self, *, session, account) -> dict:
        """Токены провайдера для новой пары сессии: текущие или обновлённые."""
        provider = account["provider"]
        if provider == "local":
            # У локальных аккаунтов нет токенов провайдера — обновлять нечего.
            return {}

        tokens = self._session_tokens(session, account)
        on_account = bool(session.get("tokens_on_account"))
        if not tokens["refresh_token"]:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Сессия провайдера больше недействительна. Войдите заново.",
            )

        expires_at = tokens["token_expires_at"]
        if expires_at is not None:
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=UTC)
            if expires_at > datetime.now(UTC) + PROVIDER_REFRESH_LEEWAY:
                return tokens

        if provider not in {"vk", "yandex"}:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail=f"Refresh для провайдера {provider} пока не реализован.",
            )

        try:
            if provider == "vk":
                fresh = await self._vk_clients[session["platform"]].refresh_tokens(
                    refresh_token=tokens["refresh_token"],
                    device_id=session["device_id"],
                )
            else:
                client = self._yandex_client
                if client is None:
                    raise YandexOAuthError(503, "client_not_configured", "Yandex client is not configured")
                fresh = await client.refresh_tokens(refresh_token=tokens["refresh_token"])
        except (VKOAuthError, YandexOAuthError) as e:
            logger.warning(f"Provider refresh failed: {e.error}")
            if self._is_provider_auth_error(e):
                if on_account:
                    await self.oauth_repo.clear_tokens(account["id"])
                else:
                    await self.oauth_session_repo.clear_tokens(session["id"])
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Сессия провайдера истекла. Войдите заново.",
                )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=self._provider_unavailable_detail(provider),
            )

        refreshed = {
            "access_token": fresh.access_token,
            "refresh_token": fresh.refresh_token or tokens["refresh_token"],
            "id_token": getattr(fresh, "id_token", None) or tokens["id_token"],
            "token_expires_at": datetime.now(UTC) + timedelta(seconds=fresh.expires_in),
        }
        if on_account:
            # Прежний refresh-токен VK больше не действует, а другие сессии этого
            # аккаунта, заведённые до миграции 171, всё ещё читают пару из аккаунта.
            await self.oauth_repo.update_tokens(account["id"], **refreshed)
        return refreshed

    async def login_vk(
        self,
        *,
        code: str,
        code_verifier: str,
        device_id: str,
        redirect_uri: str,
        state: str | None,
        platform: str,
        ip: str | None,
        user_agent: str | None,
    ) -> dict:
        effective_state = state or secrets.token_urlsafe(32)

        try:
            tokens = await self._vk_clients[platform].exchange_code(
                code=code,
                code_verifier=code_verifier,
                device_id=device_id,
                redirect_uri=redirect_uri,
                state=effective_state,
            )
            profile = await self._vk_clients[platform].get_user_info(access_token=tokens.access_token)
        except VKOAuthError as e:
            logger.warning(
                "VK exchange_code failed: error=%s description=%s platform=%s device_id=%s",
                e.error, e.description, platform, device_id,
            )
            if self._is_provider_auth_error(e):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"Не удалось авторизоваться через VK: {e.description or e.error}",
                )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="VK временно недоступен",
            )

        if tokens.state and tokens.state != effective_state:
            logger.warning("VK auth failed: state mismatch")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Не удалось подтвердить OAuth-сессию VK.",
            )

        provider_user_id = str(profile.user_id)
        existing = await self.oauth_repo.get_by_provider("vk", provider_user_id)
        is_new = existing is None
        was_deleted = bool(existing and existing.get("deleted_at") and not existing.get("anonymized_at"))

        if existing:
            old_hashes = await self.oauth_session_repo.revoke_for_device(existing["id"], device_id)
            if old_hashes:
                await self._delete_redis_sessions_by_hashes(existing["id"], old_hashes)

        account = await self.oauth_repo.upsert(provider="vk", provider_user_id=provider_user_id)

        if was_deleted:
            # Повторный вход в рамках грейс-периода воскрешает аккаунт.
            await self.oauth_repo.restore(account["id"])
            logger.info(f"Mobile account restored on login | oauth_account_id={account['id']} provider=vk")

        access_token, refresh_token = await self._create_mobile_session_pair(
            oauth_account_id=account["id"],
            provider="vk",
            provider_user_id=provider_user_id,
            device_id=device_id,
            platform=platform,
            ip=ip,
            user_agent=user_agent,
            provider_tokens={
                "access_token": tokens.access_token,
                "refresh_token": tokens.refresh_token,
                "id_token": tokens.id_token or None,
                "token_expires_at": datetime.now(UTC) + timedelta(seconds=tokens.expires_in),
            },
        )

        logger.info(f"OAuth login | provider=vk provider_user_id={provider_user_id} is_new={is_new} ip={ip}")
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "is_new": is_new,
            "user": {
                "provider": "vk",
                "provider_user_id": provider_user_id,
                "first_name": profile.first_name,
                "last_name": profile.last_name,
                "avatar": profile.avatar,
                "email": profile.email,
                "phone": profile.phone,
                "qr_code": self._qr_code(account["id"]),
            },
        }

    @staticmethod
    def _map_yandex_user(provider_user_id: str, profile: YandexUserInfo) -> dict:
        phone = ""
        if profile.default_phone:
            phone = str(profile.default_phone.get("number") or "")
        avatar = ""
        if profile.default_avatar_id and profile.is_avatar_empty is not True:
            avatar = f"https://avatars.yandex.net/get-yapic/{profile.default_avatar_id}/islands-200"
        return {
            "provider": "yandex",
            "provider_user_id": provider_user_id,
            "first_name": profile.first_name,
            "last_name": profile.last_name,
            "avatar": avatar,
            "email": profile.default_email,
            "phone": phone,
        }

    async def login_yandex(
        self,
        *,
        code: str,
        code_verifier: str,
        device_id: str,
        redirect_uri: str,
        state: str | None,
        platform: str,
        ip: str | None,
        user_agent: str | None,
    ) -> dict:
        client = self._yandex_client
        if client is None:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=self._provider_unavailable_detail("yandex"),
            )

        try:
            tokens = await client.exchange_code(
                code=code,
                code_verifier=code_verifier,
                device_id=device_id,
            )
            profile = await client.get_user_info(access_token=tokens.access_token)
        except YandexOAuthError as e:
            logger.warning(
                "Yandex exchange_code failed: error=%s description=%s platform=%s device_id=%s",
                e.error, e.description, platform, device_id,
            )
            if self._is_provider_auth_error(e):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"Could not authorize via Yandex: {e.description or e.error}",
                )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=self._provider_unavailable_detail("yandex"),
            )

        provider_user_id = str(profile.id)
        existing = await self.oauth_repo.get_by_provider("yandex", provider_user_id)
        is_new = existing is None
        was_deleted = bool(existing and existing.get("deleted_at") and not existing.get("anonymized_at"))

        if existing:
            old_hashes = await self.oauth_session_repo.revoke_for_device(existing["id"], device_id)
            if old_hashes:
                await self._delete_redis_sessions_by_hashes(existing["id"], old_hashes)

        account = await self.oauth_repo.upsert(provider="yandex", provider_user_id=provider_user_id)

        if was_deleted:
            # Повторный вход в рамках грейс-периода воскрешает аккаунт.
            await self.oauth_repo.restore(account["id"])
            logger.info(f"Mobile account restored on login | oauth_account_id={account['id']} provider=yandex")

        access_token, refresh_token = await self._create_mobile_session_pair(
            oauth_account_id=account["id"],
            provider="yandex",
            provider_user_id=provider_user_id,
            device_id=device_id,
            platform=platform,
            ip=ip,
            user_agent=user_agent,
            provider_tokens={
                "access_token": tokens.access_token,
                "refresh_token": tokens.refresh_token or None,
                "id_token": None,
                "token_expires_at": datetime.now(UTC) + timedelta(seconds=tokens.expires_in),
            },
        )

        logger.info(f"OAuth login | provider=yandex provider_user_id={provider_user_id} is_new={is_new} ip={ip}")
        user = self._map_yandex_user(provider_user_id, profile)
        user["qr_code"] = self._qr_code(account["id"])
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "is_new": is_new,
            "user": user,
        }

    @staticmethod
    def _qr_code(oauth_account_id: int) -> str:
        """Код аккаунта для QR — тем же кодеком, что и share-коды товаров.

        Всегда ровно `CODE_LENGTH` букв независимо от величины id (кодируется
        всё пространство 26**7, а не значащие разряды), поэтому QR у всех
        пользователей одного размера и не «разбухает» по мере роста id.

        Пустая строка — если id вне кодируемого диапазона (id >= 26**7 ≈ 8.03
        млрд; `oauth_accounts.id` — BIGSERIAL, так что теоретически возможно).
        Клиент в этом случае просто не рисует QR.

        Формула живёт в `account_qr_code`: тот же код приезжает компании у
        каждого заказа, и сканер на сайте сверяет с ним скан.
        """
        return account_qr_code(oauth_account_id)

    @staticmethod
    def _build_local_user(account) -> dict:
        """Данные local-пользователя для клиента — из полей аккаунта."""
        full_name = (account.get("full_name") or "").strip()
        first_name, _, last_name = full_name.partition(" ")
        return {
            "oauth_account_id": account["id"],
            "provider": "local",
            "provider_user_id": account.get("provider_user_id") or "",
            "login": "",  # логина больше нет; поле сохранено в DTO ради контракта
            "first_name": first_name,
            "last_name": last_name.strip(),
            "avatar": "",
            "email": account.get("email") or "",
            "phone": account.get("phone") or "",
            "qr_code": OAuthService._qr_code(account["id"]),
        }

    @staticmethod
    def _resolve_device(device_id: str | None, platform: str | None) -> tuple[str, str]:
        """device_id/platform для локальных сессий опциональны — подставляем
        значения по умолчанию, чтобы уложиться в NOT NULL customer.sessions."""
        return (
            device_id or f"local-{secrets.token_urlsafe(16)}",
            platform or "local",
        )

    @staticmethod
    def _magic_req_key(session_id: str) -> str:
        return f"{MAGIC_REQ_PREFIX}{session_id}"

    @staticmethod
    def _magic_cooldown_key(email_norm: str) -> str:
        # Ключ по email (хешируем — в Redis не светим адрес открытым текстом),
        # чтобы cooldown нельзя было обойти, генерируя новые session_id.
        return f"{MAGIC_COOLDOWN_PREFIX}{security.hash_token(email_norm)}"

    @staticmethod
    def _magic_attempts_key(session_id: str) -> str:
        # Счётчик попыток живёт отдельным ключом, а не полем в JSON запроса —
        # иначе его не увеличить атомарно (см. [[code_throttle]]).
        return f"{MAGIC_ATTEMPTS_PREFIX}{session_id}"

    async def request_email_login(
        self,
        *,
        email: str,
        device_id: str | None,
        platform: str | None,
        ip: str | None,
        user_agent: str | None,
    ) -> dict:
        """Инициирует passwordless-вход: генерирует 6-значный код, кладёт его
        хеш в Redis и шлёт письмо с кодом. Возвращает session_id, которым
        клиент подтвердит код. Аккаунт НЕ создаётся здесь — он резолвится/
        создаётся только при подтверждении кода, поэтому enumeration по email
        невозможен."""
        email_norm = email.strip().lower()

        # Антиспам: не даём слать код чаще, чем раз в cooldown. Слот занимаем ДО
        # генерации/письма, чтобы повторный запрос в окне не тратил SMTP, и
        # атомарно (SET NX) — иначе пачка параллельных запросов проходила бы
        # целиком: все успевали прочитать пустой TTL до того, как кто-то писал.
        cooldown = settings.MOBILE_EMAIL_CODE_RESEND_COOLDOWN_SECONDS
        cooldown_key = self._magic_cooldown_key(email_norm)
        remaining = await claim_send_slot(self.redis, cooldown_key, cooldown)
        if remaining:
            logger.info(
                "Email login code throttled | email_hash=%s ip=%s retry_after=%s",
                security.hash_token(email_norm)[:12], ip, remaining,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Код уже отправлен. Повторный запрос будет доступен позже",
                headers={"Retry-After": str(remaining)},
            )

        session_id = security.generate_session_token()
        code = f"{secrets.randbelow(1_000_000):06d}"
        ttl = settings.MOBILE_EMAIL_CODE_TTL_SECONDS

        payload = json.dumps({
            "email": email_norm,
            "code_hash": security.hash_token(code),
            "device_id": device_id,
            "platform": platform,
        })
        await self.redis.set(self._magic_req_key(session_id), payload, ex=ttl)

        # В дев-режиме печатаем код в консоль — чтобы тестировать flow без
        # работающего SMTP. В проде код уходит только письмом.
        if settings.is_dev:
            logger.info(f"[DEV] Код входа по email для {email_norm}: {code}")

        # fire-and-forget, чтобы не блокировать ответ ожиданием SMTP
        asyncio.create_task(mail.send_magic_login_code(email_norm, code, ttl // 60))

        logger.info(
            "Email login code requested | email_hash=%s ip=%s",
            security.hash_token(email_norm)[:12], ip,
        )
        return {
            "session_id": session_id,
            "expires_in": ttl,
            "retry_after": cooldown,
        }

    async def verify_email_code(
        self,
        *,
        session_id: str,
        code: str,
        ip: str | None,
        user_agent: str | None,
    ) -> dict:
        """Подтверждает код из письма: резолвит/создаёт local-аккаунт по email
        и выпускает пару токенов напрямую (без опроса статуса)."""
        req_key = self._magic_req_key(session_id)
        raw = await self.redis.get(req_key)
        if not raw:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Запрос авторизации не найден или истёк",
            )

        data = json.loads(raw)

        # Попытку засчитываем ДО сверки кода и атомарно — так пачка
        # параллельных запросов тратит N попыток, а не одну.
        attempts_key = self._magic_attempts_key(session_id)
        attempts = await bump_attempts(
            self.redis, attempts_key, ttl_seconds=settings.MOBILE_EMAIL_CODE_TTL_SECONDS
        )
        if attempts > settings.MOBILE_EMAIL_CODE_MAX_ATTEMPTS:
            # Лимит исчерпан — сжигаем запрос целиком, даже если код верный.
            await self.redis.delete(req_key, attempts_key)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Превышено число попыток. Запросите код заново",
            )

        if security.hash_token(code) != data["code_hash"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Неверный код",
            )

        await self.redis.delete(req_key, attempts_key)  # код одноразовый
        email_norm = data["email"]

        account = await self.oauth_repo.get_local_by_email(email_norm)
        is_new = account is None
        if account is None:
            try:
                account = await self.oauth_repo.create_local_email(email_norm)
            except asyncpg.UniqueViolationError:
                # Гонка: аккаунт успели создать между get и insert.
                account = await self.oauth_repo.get_local_by_email(email_norm)
                is_new = False
        elif account.get("deleted_at") and not account.get("anonymized_at"):
            # Повторный вход в грейс-период воскрешает аккаунт.
            await self.oauth_repo.restore(account["id"])
            logger.info(f"Mobile account restored on magic login | oauth_account_id={account['id']}")

        device_id, platform = self._resolve_device(data.get("device_id"), data.get("platform"))

        # Как и у VK/Yandex: повторный вход с того же device_id отзывает
        # прежнюю сессию этого устройства вместо накопления параллельных.
        old_hashes = await self.oauth_session_repo.revoke_for_device(account["id"], device_id)
        if old_hashes:
            await self._delete_redis_sessions_by_hashes(account["id"], old_hashes)

        access_token, refresh_token = await self._create_mobile_session_pair(
            oauth_account_id=account["id"],
            provider="local",
            provider_user_id=account.get("provider_user_id") or email_norm,
            device_id=device_id,
            platform=platform,
            ip=ip,
            user_agent=user_agent,
        )

        logger.info(f"Magic login | oauth_account_id={account['id']} is_new={is_new} ip={ip}")
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "is_new": is_new,
            "user": self._build_local_user(account),
        }

    async def refresh_mobile_tokens(
        self,
        *,
        refresh_token: str,
        ip: str | None,
        user_agent: str | None,
    ) -> dict:
        refresh_token_hash = security.hash_token(refresh_token)

        # Атомарный UPDATE: берём сессию и сразу помечаем revoked.
        # Если два параллельных запроса придут с одним токеном — только один получит row.
        session = await self.oauth_session_repo.consume_active_by_token_hash(refresh_token_hash)

        if not session:
            # Либо токен неверный, либо уже был использован — проверяем на reuse.
            stale = await self.oauth_session_repo.get_by_token_hash(refresh_token_hash)
            if stale:
                logger.warning(f"OAuth refresh token reuse | oauth_account_id={stale['oauth_account_id']} ip={ip}")
                await self.oauth_session_repo.revoke_all_for_account(stale["oauth_account_id"])
                await self._delete_access_sessions_for_account(stale["oauth_account_id"])
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Обнаружено повторное использование refresh-токена. Выполните вход заново.",
                )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Недействительный или истёкший refresh-токен",
            )

        account = await self.oauth_repo.get_by_id(session["oauth_account_id"])
        if not account:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Недействительный или истёкший refresh-токен",
            )

        provider_tokens = await self._refresh_provider_tokens_if_needed(session=session, account=account)

        # Новая пара уносит токены провайдера с собой — в том числе у сессии,
        # которая до сих пор читала их из аккаунта: так она переезжает на свои.
        access_token, new_refresh_token = await self._create_mobile_session_pair(
            oauth_account_id=account["id"],
            provider=account["provider"],
            provider_user_id=account["provider_user_id"],
            device_id=session["device_id"],
            platform=session["platform"],
            ip=ip,
            user_agent=user_agent,
            provider_tokens=provider_tokens,
            notification_login_generation=session.get("notification_login_generation") or session["id"],
        )

        logger.info(f"OAuth mobile refresh | oauth_account_id={session['oauth_account_id']} ip={ip}")
        return {
            "access_token": access_token,
            "refresh_token": new_refresh_token,
        }

    async def logout(self, *, access_token: str) -> None:
        key = self._mobile_session_key(access_token)
        raw = await self.redis.get(key)
        if not raw:
            await self.redis.delete(key)
            return

        data = json.loads(raw)
        account_id = data["oauth_account_id"]
        device_id = data.get("device_id")
        refresh_token_hash = data.get("refresh_token_hash")
        revoked_at = None
        if notifications.enabled() and supports_device_id(device_id) and refresh_token_hash:
            revoked_at = await self.oauth_session_repo.revoke_with_notification_cleanup(
                refresh_token_hash, account_id, device_id
            )

        await self.redis.delete(key)
        await self.redis.srem(self._account_access_index_key(account_id), access_token)
        if revoked_at is not None:
            await deliver_immediately(account_id, device_id, revoked_at)
        current_session = None
        if refresh_token_hash:
            current_session = await self.oauth_session_repo.get_by_token_hash(refresh_token_hash)
            if current_session and not current_session["is_revoked"]:
                await self.oauth_session_repo.revoke(current_session["id"])

        account = await self.oauth_repo.get_by_id(account_id)
        if not account or not current_session:
            return

        if account["provider"] == "local":
            # Нет токенов провайдера, которые нужно отзывать.
            return

        if not current_session.get("tokens_on_account"):
            # Своя пара этой сессии: другие устройства входили отдельно, и
            # отзыв её никого больше не разлогинивает.
            if account["provider"] == "vk" and current_session.get("access_token"):
                await self._vk_clients[current_session["platform"]].revoke(
                    access_token=current_session["access_token"]
                )
            await self.oauth_session_repo.clear_tokens(current_session["id"])
            return

        # Сессия до миграции 171: пара общая с другими сессиями аккаунта.
        has_other_sessions = await self.oauth_session_repo.has_active_sessions(
            account["id"],
            exclude_session_id=current_session["id"],
        )
        if has_other_sessions:
            return

        if account["provider"] == "vk" and account.get("access_token"):
            await self._vk_clients[current_session["platform"]].revoke(access_token=account["access_token"])
        await self.oauth_repo.clear_tokens(account["id"])

    async def delete_mobile_account(self, oauth_account_id: int) -> datetime:
        """Мягкое удаление customer-аккаунта из мобильного приложения.

        Аккаунт сразу отключается: все refresh-сессии отзываются, access-сессии
        в Redis удаляются, токены провайдера чистятся (VK — с revoke). Перс.
        данные ещё хранятся 30 дней (грейс на восстановление повторным входом);
        по истечении их обезличивает фоновый джоб (см. anonymize_expired).
        Возвращает deleted_at.
        """
        account = await self.oauth_repo.get_by_id(oauth_account_id)
        if not account:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Аккаунт не найден")

        deleted_at = await self.oauth_repo.soft_delete(oauth_account_id)
        if deleted_at is None:
            # Уже удалён — идемпотентно возвращаем существующую метку.
            deleted_at = account["deleted_at"]
        if deleted_at is not None and notifications.enabled():
            await deliver_immediately(oauth_account_id, None, deleted_at)

        # Что отзывать у провайдера, читаем до отзыва сессий — потом живых не останется.
        token_sessions = []
        if account["provider"] == "vk":
            token_sessions = await self.oauth_session_repo.list_active_provider_tokens(oauth_account_id)

        # Немедленно завершаем все сессии пользователя.
        await self.oauth_session_repo.revoke_all_for_account(oauth_account_id)
        await self._delete_access_sessions_for_account(oauth_account_id)

        # Отзываем/чистим токены провайдера (у local их нет). Клиент VK — той
        # платформы, чьё приложение выдало пару, то есть платформы сессии.
        account_pair_revoked = False
        for s in token_sessions:
            if s["tokens_on_account"]:
                if account_pair_revoked:
                    continue
                token = account.get("access_token")
                account_pair_revoked = True
            else:
                token = s["access_token"]
            if not token:
                continue
            try:
                await self._vk_clients[s["platform"]].revoke(access_token=token)
            except VKOAuthError as e:
                logger.warning(f"VK revoke on account delete failed: {e.error}")
        if account["provider"] in {"vk", "yandex"}:
            await self.oauth_repo.clear_tokens(oauth_account_id)
            await self.oauth_session_repo.clear_tokens_for_account(oauth_account_id)

        logger.info(
            f"Mobile account soft-deleted | oauth_account_id={oauth_account_id} provider={account['provider']}"
        )
        return deleted_at

    async def get_current_mobile_user(self, access_token: str) -> dict | None:
        session_data = await self.get_current_mobile_session(access_token)
        if not session_data:
            return None

        account = await self.oauth_repo.get_by_id(session_data["oauth_account_id"])
        if not account:
            return None

        provider = account["provider"]
        if provider == "local":
            return self._build_local_user(account)
        if provider not in {"vk", "yandex"}:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail=f"Профиль для провайдера {provider} пока не реализован.",
            )

        refresh_token_hash = session_data.get("refresh_token_hash")
        session = await self.oauth_session_repo.get_by_token_hash(refresh_token_hash) if refresh_token_hash else None
        tokens = self._session_tokens(session, account)

        if provider == "yandex":
            if not tokens["access_token"]:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Provider token is no longer valid. Sign in again.",
                )
            client = self._yandex_client
            if client is None:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=self._provider_unavailable_detail("yandex"),
                )
            try:
                profile = await client.get_user_info(access_token=tokens["access_token"])
            except YandexOAuthError as e:
                logger.warning(f"Yandex user_info failed: {e.error}")
                if self._is_provider_auth_error(e):
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Yandex session is no longer valid. Sign in again.",
                    )
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=self._provider_unavailable_detail("yandex"),
                )
            user = self._map_yandex_user(account["provider_user_id"], profile)
            user["oauth_account_id"] = account["id"]
            user["qr_code"] = self._qr_code(account["id"])
            return user

        if not tokens["id_token"]:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Токен провайдера больше недействителен. Войдите заново.",
            )

        try:
            profile = await self._vk_clients[session_data["platform"]].get_public_info(id_token=tokens["id_token"])
        except VKOAuthError as e:
            logger.warning(f"VK public_info failed: {e.error}")
            if self._is_provider_auth_error(e):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Сессия VK больше недействительна. Войдите заново.",
                )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="VK временно недоступен",
            )

        return {
            "oauth_account_id": account["id"],
            "provider": provider,
            "provider_user_id": account["provider_user_id"],
            "first_name": profile.get("first_name", ""),
            "last_name": profile.get("last_name", ""),
            "avatar": profile.get("avatar", ""),
            "email": profile.get("email", ""),
            "phone": profile.get("phone", ""),
            "qr_code": self._qr_code(account["id"]),
        }

    async def get_customer_profile(self, oauth_account_id: int) -> dict:
        row = await self.oauth_repo.get_profile(oauth_account_id)
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Профиль не найден")
        # QR отдаём и здесь: /auth/me для vk/yandex ходит к провайдеру и может
        # ответить 401/502, а профиль читает только БД — QR не должен зависеть
        # от доступности VK/Yandex.
        return {**dict(row), "qr_code": self._qr_code(row["id"])}

    async def update_customer_profile(
        self,
        oauth_account_id: int,
        *,
        full_name: str | None,
        phone: str | None,
        delivery_address: str | None = None,
        delivery_latitude: float | None = None,
        delivery_longitude: float | None = None,
    ) -> dict:
        if all(
            v is None
            for v in [full_name, phone, delivery_address, delivery_latitude, delivery_longitude]
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Необходимо передать хотя бы одно поле",
            )
        row = await self.oauth_repo.update_profile(
            oauth_account_id,
            full_name=full_name,
            phone=phone,
            delivery_address=delivery_address,
            delivery_latitude=delivery_latitude,
            delivery_longitude=delivery_longitude,
        )
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Профиль не найден")
        return {**dict(row), "qr_code": self._qr_code(row["id"])}

    async def get_current_mobile_session(self, access_token: str) -> dict | None:
        raw = await self.redis.get(self._mobile_session_key(access_token))
        if not raw:
            return None
        return json.loads(raw)

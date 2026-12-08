import secrets
import string

import asyncpg
from fastapi import HTTPException

from app.config import settings as app_settings
from app.models import UserType
from app.models.activity import ActivityAction, ActivityEntity, ActivitySource
from app.models.invite_codes import InviteTargetType
from app.repositories.invite_codes import InviteCodeRepository
from app.repositories.users import UserRepository
from app.services.activity import record_user_activity
from app.utils import security
from app.utils.logging import get_logger

logger = get_logger("services.invite_codes")

_ALPHABET = string.ascii_lowercase + string.digits


class InviteCodeService:
    def __init__(self, invite_repo: InviteCodeRepository, user_repo: UserRepository):
        self.invite_repo = invite_repo
        self.user_repo = user_repo

    async def register_with_invite(
        self, username: str, password: str, invite_code: str
    ) -> tuple[int, str, str, str | None]:
        password_hash = await security.hash_password_async(password)
        pool = self.invite_repo.pool

        async with pool.acquire() as conn:
            async with conn.transaction():
                code = await conn.fetchrow(
                    """SELECT id, token, target_type, role, company_name, is_used, created_at, used_at
                       FROM mydb.invite_codes WHERE token = $1 FOR UPDATE""",
                    invite_code,
                )
                if code is None:
                    raise HTTPException(status_code=404, detail="Инвайт-код не существует")
                if code["is_used"]:
                    logger.warning(
                        f"Attempt to reuse invite code | code_id={code['id']}, "
                        f"token={invite_code[:8]}..., used_at={code['used_at']}"
                    )
                    raise HTTPException(status_code=400, detail="Инвайт-код уже был использован")

                target_type = code["target_type"]
                user_type = (
                    UserType.SPECIALIST if target_type == InviteTargetType.SPECIALIST
                    else UserType.COMPANY
                )

                try:
                    user_id = await conn.fetchval(
                        """INSERT INTO mydb.users (username, password_hash, user_type, invited_by)
                           VALUES ($1, $2, $3, $4) RETURNING id""",
                        username, password_hash, user_type, code["company_name"],
                    )
                except asyncpg.UniqueViolationError:
                    raise HTTPException(status_code=409, detail="Пользователь с таким именем уже существует")
                except Exception as e:
                    logger.error(f"Database error in register_with_invite: {e}")
                    raise HTTPException(status_code=500, detail="Ошибка базы данных при создании пользователя")

                # Авто-создаём профиль в той же транзакции
                if target_type == InviteTargetType.SPECIALIST:
                    await conn.execute(
                        """INSERT INTO mydb.specialists (user_id, role, full_name, is_published)
                           VALUES ($1, $2, '', false)""",
                        user_id, code["role"],
                    )
                else:
                    await conn.execute(
                        """INSERT INTO mydb.companies (user_id, name, is_published)
                           VALUES ($1, '', false)""",
                        user_id,
                    )

                await conn.execute(
                    "UPDATE mydb.invite_codes SET is_used = true, used_at = NOW(), "
                    "used_by_user_id = $2 WHERE token = $1",
                    invite_code,
                    user_id,
                )

        logger.info(f"User registered via invite | user_id: {user_id}, user_type: {user_type}, role: {code['role']}")
        await record_user_activity(
            pool,
            actor_user_id=user_id,
            action=ActivityAction.REGISTERED,
            entity_type=ActivityEntity.ACCOUNT,
            entity_id=user_id,
            source=ActivitySource.INVITE,
            metadata={"invite_target": target_type, "role": code["role"]},
        )
        return user_id, username, user_type.value, code["role"]

    async def lookup_invite_code(self, invite_code: str) -> dict:
        code = await self.invite_repo.get_by_token(invite_code)
        if code is None:
            raise HTTPException(status_code=404, detail="Инвайт-код не существует")
        if code["is_used"]:
            raise HTTPException(status_code=400, detail="Инвайт-код уже был использован")
        return code

    @staticmethod
    def _add_invite_url(code: dict) -> dict:
        token = code.get("invite_code", "")
        code["invite_url"] = f"{app_settings.SITE_URL}/login?invite_code={token}"
        return code

    async def create_invite_codes(
        self, target_type: str, role: str | None, company_name: str | None, count: int
    ) -> list[dict]:
        tokens = [''.join(secrets.choice(_ALPHABET) for _ in range(9)) for _ in range(count)]
        rows = await self.invite_repo.bulk_create(tokens, target_type, role, company_name)
        # Одно событие на партию: коды выдаются пачкой одним действием, и строка
        # на каждый из ста кодов в ленте ничего не добавила бы к «выдал сто».
        await record_user_activity(
            self.invite_repo.pool,
            action=ActivityAction.CREATED,
            entity_type=ActivityEntity.INVITE_CODE,
            metadata={
                "count": len(rows),
                "target_type": target_type,
                "role": role,
                "company_name": company_name,
            },
        )
        return [self._add_invite_url(row) for row in rows]

    async def delete_invite_code(self, code_id: int) -> str:
        deleted = await self.invite_repo.delete(code_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Инвайт-код не найден")
        await record_user_activity(
            self.invite_repo.pool,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.INVITE_CODE,
            entity_id=code_id,
        )
        return "Инвайт-код удалён"

    async def list_invite_codes_grouped(self) -> dict[str, list[dict]]:
        rows = await self.invite_repo.list_all()
        grouped: dict[str, list[dict]] = {}
        unassigned: list[dict] = []
        for row in rows:
            self._add_invite_url(row)
            company = row.get("company_name")
            if company:
                grouped.setdefault(company, []).append(row)
            else:
                unassigned.append(row)
        return {**grouped, "unassigned": unassigned}

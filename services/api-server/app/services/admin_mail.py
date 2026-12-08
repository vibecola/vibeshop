"""Почта в админке — `/admin/mail`. Только чтение: чья почта не работает."""

from app.models.admin_mail import AdminMailAccount, AdminMailBounce
from app.repositories.admin_mail import AdminMailRepository
from app.utils.dsn import bounce_reason


def _account(row: dict) -> AdminMailAccount | None:
    if row.get("user_id") is None:
        return None
    dismissed_at = row.get("dismissed_at")
    return AdminMailAccount(
        user_id=row["user_id"],
        user_type=row["user_type"],
        company_id=row.get("company_id"),
        specialist_id=row.get("specialist_id"),
        name=row.get("company_name") or row.get("specialist_name") or f"Аккаунт #{row['user_id']}",
        dismissed=dismissed_at is not None and dismissed_at > row["bounced_at"],
    )


class AdminMailService:
    def __init__(self, repo: AdminMailRepository):
        self.repo = repo

    async def bounces(self, days: int, q: str | None) -> list[AdminMailBounce]:
        return [
            AdminMailBounce(
                address=row["recipient"],
                account=_account(row),
                reason=bounce_reason(row.get("status"), row.get("diagnostic")),
                status=row.get("status"),
                diagnostic=row.get("diagnostic"),
                bounced_at=row["bounced_at"],
                bounces_count=row["bounces_count"],
            )
            for row in await self.repo.list_bounces(days, q)
        ]

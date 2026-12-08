"""Отказы доставки: разбор ящика отправителя, плашка в кабинете, список для админки.

Зачем. api-server отдаёт письмо maddy, тот отвечает «принял» — и это всё, что знает
отправка (`email_status = 'sent'`). Доставка идёт позже из очереди maddy, и если ящика
компании нет или он переполнен, узнать об этом можно только из письма-отказа, которое
приходит на наш адрес отправителя. Этот модуль его читает (`poll_once`, фоновый цикл в
`main.py`, только прод), записывает в `mydb.email_bounces`, помечает письмо о заявке
комплектации как `bounced` по Message-ID — и отдаёт кабинету «письма на ваш адрес не
доходят», а админке — список таких кабинетов.

Письмом сказать человеку, что его почта не работает, нельзя, поэтому только плашка.
"""

from app.clients import bounce_mailbox
from app.config import settings
from app.models.users import EmailProblem
from app.repositories.email_bounces import EmailBouncesRepository
from app.repositories.procurement import ProcurementRepository
from app.utils.dsn import Bounce, bounce_reason, parse_bounce
from app.utils.logging import get_logger

logger = get_logger("services.email_bounces")


def bounce_error_text(bounce: Bounce) -> str:
    """`email_error` письма о заявке: причина по-русски и ответ сервера как есть."""
    reason = bounce_reason(bounce.status, bounce.diagnostic)
    return f"{reason}: {bounce.diagnostic}"[:500] if bounce.diagnostic else reason


async def poll_once(pool, mailbox=bounce_mailbox) -> int:
    """Один проход по ящику. Возвращает число новых отказов.

    Письмо помечается прочитанным только после записи в базу: упала база — следующий
    проход возьмёт его снова, а `source_key` не даст записать отказ дважды. Письмо,
    которое не разобралось (не DSN, битое), тоже помечается: иначе оно читалось бы вечно.
    """
    messages = await mailbox.fetch_unseen(settings.BOUNCE_POLL_BATCH)
    if not messages:
        return 0
    bounces: list[Bounce] = []
    for uid, raw in messages:
        try:
            parsed = parse_bounce(raw)
        except Exception:
            logger.exception("Письмо-отказ не разобралось | uid=%s", uid)
            continue
        if parsed is None:
            logger.info("В ящике отправителя не отказ, пропущено | uid=%s", uid)
            continue
        bounces.extend(parsed)

    inserted = set(await EmailBouncesRepository(pool).insert(bounces))
    procurement = ProcurementRepository(pool)
    for bounce in bounces:
        if bounce.source_key in inserted:
            logger.warning(
                "Отказ доставки | to=%s status=%s message_id=%s diagnostic=%s",
                bounce.recipient, bounce.status, bounce.message_id, bounce.diagnostic,
            )
        # Пометка — для каждого отказа, а не только нового: если прошлый проход записал
        # отказ и упал на пометке, письмо осталось непрочитанным, и только здесь она повторится.
        # UPDATE идемпотентен.
        if bounce.permanent and bounce.message_id:
            await procurement.mark_email_bounced(bounce.message_id, bounce_error_text(bounce))
    await mailbox.mark_seen([uid for uid, _ in messages])
    return len(inserted)


async def problem_for_user(pool, user_id: int) -> EmailProblem | None:
    """Плашка «письма не доходят». Сбой чтения — None: /users/me из-за неё не падает."""
    try:
        row = await EmailBouncesRepository(pool).problem_for_user(user_id, settings.BOUNCE_PROBLEM_DAYS)
    except Exception:
        logger.exception("Не удалось прочитать отказы доставки | user_id=%s", user_id)
        return None
    if row is None:
        return None
    return EmailProblem(
        address=row["recipient"],
        reason=bounce_reason(row.get("status"), row.get("diagnostic")),
        bounced_at=row["bounced_at"],
    )


async def dismiss(pool, user_id: int) -> None:
    await EmailBouncesRepository(pool).dismiss(user_id)

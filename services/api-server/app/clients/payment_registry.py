"""Реестр клиентов эквайринга: provider -> HTTP-клиент к services/acquiring."""

from app.clients.payment_gateway import AcquiringGatewayClient, PaymentClient
from app.config import settings


def build_payment_clients() -> dict[str, PaymentClient]:
    """Поднимает клиенты для всех провайдеров из PAYMENT_PROVIDERS.

    Все активные и исторические провайдеры поднимаются одновременно, чтобы
    поллер мог дозакрывать платежи провайдера, с которого уже переключились.
    """
    providers = [
        p.strip()
        for p in settings.PAYMENT_PROVIDERS.split(",")
        if p.strip()
    ]
    return {p: AcquiringGatewayClient(provider=p) for p in providers}

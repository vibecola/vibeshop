"""Точка входа visual-search: один процесс = gRPC-сервер EmbedImage + индексатор.

Модель грузится один раз (общий Embedder), gRPC и индексатор делят её и общий пул
инференса. Разнести на два деплоя (online/indexer) — рычаг на потом, если запрос и
bulk начнут мешать друг другу.
"""
import asyncio

from app.embedder import Embedder
from app.grpc_server import serve
from app.indexer import run as run_indexer
from app.db import init_pool, close_pool
from app.logging import get_logger
from app.sentry import init_sentry

logger = get_logger("main")


async def main() -> None:
    # Первым делом: GRPCIntegration должна успеть перехватить grpc.aio.server().
    init_sentry()
    embedder = Embedder()  # модель грузится один раз, общая для gRPC и индексатора
    await init_pool()
    logger.info("visual-search стартовал: gRPC + indexer")
    try:
        await asyncio.gather(serve(embedder), run_indexer(embedder))
    finally:
        await close_pool()


if __name__ == "__main__":
    asyncio.run(main())

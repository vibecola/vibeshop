"""visual-search gRPC client: bytes картинки -> L2-нормированный вектор(384).

Каналом/стабом управляет lifecycle (init_client/close_client в main.lifespan),
как у mediabucket. embed_image используется и «похожими по фото» (Task 11).
"""
import grpc
from fastapi import HTTPException

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("clients.visual_search")
_channel: grpc.aio.Channel | None = None
_stub = None


async def init_client() -> None:
    """Initialize the shared visual-search gRPC channel for the app lifecycle."""
    global _channel, _stub
    if _stub is not None:
        return
    from generated import visual_search_pb2_grpc

    _channel = grpc.aio.insecure_channel(settings.VISUAL_SEARCH_ADDR)
    _stub = visual_search_pb2_grpc.VisualSearchStub(_channel)


async def close_client() -> None:
    """Close the shared visual-search gRPC channel."""
    global _channel, _stub
    if _channel is not None:
        await _channel.close()
    _channel = None
    _stub = None


async def embed_image(image_bytes: bytes) -> list[float]:
    """Посчитать эмбеддинг фото через visual-search. Возвращает 384 float (||v||=1)."""
    from generated import visual_search_pb2

    if _stub is None:
        await init_client()
    try:
        resp = await _stub.EmbedImage(
            visual_search_pb2.EmbedImageRequest(image=image_bytes)
        )
    except grpc.aio.AioRpcError as e:
        logger.error(f"embed_image | grpc={e.code()} {e.details()}")
        raise HTTPException(
            status_code=503, detail="Сервис визуального поиска недоступен"
        )
    return list(resp.embedding)

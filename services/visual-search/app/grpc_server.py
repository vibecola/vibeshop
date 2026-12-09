"""async gRPC-сервер VisualSearch: EmbedImage(bytes) -> вектор(384) + модель.

Инференс идёт через Embedder.embed_async (общий ThreadPoolExecutor), поэтому
event loop не блокируется, а запрос делит очередь инференса с индексатором.
"""
import grpc

from generated import visual_search_pb2, visual_search_pb2_grpc
from app.embedder import Embedder
from app.config import EMBEDDING_MODEL, GRPC_PORT
from app.logging import get_logger

logger = get_logger("grpc_server")


class VisualSearchServicer(visual_search_pb2_grpc.VisualSearchServicer):
    def __init__(self, embedder: Embedder) -> None:
        self.embedder = embedder

    async def EmbedImage(self, request, context):
        try:
            vec = await self.embedder.embed_async(request.image)
        except Exception as e:  # битый/неподдерживаемый файл и т.п.
            logger.warning(f"EmbedImage failed: {e}")
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, f"cannot embed image: {e}")
        return visual_search_pb2.EmbedImageResponse(
            embedding=vec.tolist(), model=EMBEDDING_MODEL
        )


async def serve(embedder: Embedder) -> None:
    server = grpc.aio.server()
    visual_search_pb2_grpc.add_VisualSearchServicer_to_server(
        VisualSearchServicer(embedder), server
    )
    server.add_insecure_port(f"0.0.0.0:{GRPC_PORT}")
    await server.start()
    logger.info(f"gRPC VisualSearch слушает :{GRPC_PORT} (model={EMBEDDING_MODEL})")
    await server.wait_for_termination()

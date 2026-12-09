"""ONNX-эмбеддер DINOv3 ViT-S. Вход: bytes картинки -> L2-вектор(384). Без torch.

Препроцессинг повторяет search.py (обкатано в спайке): resize 224 bilinear -> /255 ->
ImageNet-нормализация. Инференс — в общем ThreadPoolExecutor(max_workers=1): один
инференс зараз (CPU-bound), поэтому gRPC-запрос и индексатор — «хорошие соседи»,
запрос ждёт максимум одну текущую инференцию, а не всю очередь.
"""
import asyncio
import io
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import onnxruntime as ort
from PIL import Image

from app.config import ONNX_PATH, INTRA_OP_THREADS

# Как ALLOWED_FORMATS в api-server: остальные плагины Pillow нам незачем.
ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "AVIF")

MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(3, 1, 1)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(3, 1, 1)

# Общий на процесс пул инференса: 1 воркер = один инференс зараз (см. docstring).
_INFER_POOL = ThreadPoolExecutor(max_workers=1)


def _preprocess(data: bytes) -> np.ndarray:
    img = Image.open(io.BytesIO(data), formats=ALLOWED_FORMATS).convert("RGB").resize((224, 224), Image.BILINEAR)
    arr = np.asarray(img, dtype=np.float32) / 255.0   # HWC, [0,1]
    arr = np.transpose(arr, (2, 0, 1))                # CHW
    arr = (arr - MEAN) / STD
    return arr[None].astype(np.float32)               # (1,3,224,224)


class Embedder:
    def __init__(self) -> None:
        so = ort.SessionOptions()
        so.enable_cpu_mem_arena = False
        so.intra_op_num_threads = INTRA_OP_THREADS
        so.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(
            ONNX_PATH, so, providers=["CPUExecutionProvider"]
        )

    def embed(self, data: bytes) -> np.ndarray:
        """Синхронный инференс (CPU-bound). Для async-путей — embed_async."""
        vec = self.sess.run(["embedding"], {"pixel_values": _preprocess(data)})[0][0]
        return (vec / (np.linalg.norm(vec) + 1e-12)).astype(np.float32)

    async def embed_async(self, data: bytes) -> np.ndarray:
        """Инференс в общем пуле — не блокирует event loop, делит очередь с индексатором."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(_INFER_POOL, self.embed, data)

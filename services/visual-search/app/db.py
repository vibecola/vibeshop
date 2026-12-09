"""asyncpg-пул на роль visual_search (узкие гранты — см. bootstrap.sql).

Вектор передаём текстовым литералом '[...]' и кастуем в SQL ($N::vector). Так не нужен
Python-пакет pgvector и регистрация типа на каждом соединении — pgvector принимает
текстовый литерал вектора напрямую.
"""
from __future__ import annotations

import numpy as np
import asyncpg

from app.config import DB_DSN

_pool: asyncpg.Pool | None = None


async def init_pool() -> None:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(DB_DSN, min_size=1, max_size=4)


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("DB pool не инициализирован — вызови init_pool()")
    return _pool


def to_pgvector(vec: np.ndarray) -> str:
    """numpy-вектор -> текстовый литерал pgvector '[v0,v1,...]' (кастуется $N::vector)."""
    return "[" + ",".join(repr(float(x)) for x in vec.tolist()) + "]"

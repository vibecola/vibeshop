from __future__ import annotations

from collections.abc import Awaitable, Callable

type SendFn[T] = Callable[[list[T]], Awaitable[dict]]
ProgressFn = Callable[[int, int], Awaitable[None]]
CancelCheckFn = Callable[[], Awaitable[None]]


async def call_in_batches[T](
    *,
    items: list[T],
    batch_size: int,
    send: SendFn[T],
    on_progress: ProgressFn | None = None,
    cancel_check: CancelCheckFn | None = None,
) -> dict:
    if batch_size <= 0:
        raise ValueError("batch_size must be > 0")
    aggregated: dict = {}
    total = len(items)
    if total == 0:
        return aggregated
    processed = 0
    for start in range(0, total, batch_size):
        if cancel_check is not None:
            await cancel_check()
        batch = items[start : start + batch_size]
        result = await send(batch)
        aggregated.update(result)
        processed += len(batch)
        if on_progress is not None:
            await on_progress(processed, total)
    return aggregated

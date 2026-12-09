import pytest

from catalog_importer.workers.errors import BusinessError, RetriableError
from catalog_importer.workers.pipeline.batches import call_in_batches


@pytest.mark.asyncio
async def test_chunks_into_batches_and_aggregates() -> None:
    captured: list[list[int]] = []

    async def send(batch: list[int]) -> dict:
        captured.append(list(batch))
        return {str(i): i for i in batch}

    result = await call_in_batches(items=list(range(7)), batch_size=3, send=send)

    assert captured == [[0, 1, 2], [3, 4, 5], [6]]
    assert result == {str(i): i for i in range(7)}


@pytest.mark.asyncio
async def test_empty_items_returns_empty_dict_and_no_calls() -> None:
    calls = []

    async def send(batch):
        calls.append(batch)
        return {}

    result = await call_in_batches(items=[], batch_size=10, send=send)

    assert result == {}
    assert calls == []


@pytest.mark.asyncio
async def test_progress_callback_called_after_each_batch() -> None:
    progress: list[tuple[int, int]] = []

    async def send(batch):
        return {}

    async def on_progress(processed: int, total: int) -> None:
        progress.append((processed, total))

    await call_in_batches(
        items=list(range(5)), batch_size=2, send=send, on_progress=on_progress
    )

    assert progress == [(2, 5), (4, 5), (5, 5)]


@pytest.mark.asyncio
async def test_retriable_error_propagates() -> None:
    async def send(batch):
        raise RetriableError("service down")

    with pytest.raises(RetriableError, match="service down"):
        await call_in_batches(items=[1, 2, 3], batch_size=2, send=send)


@pytest.mark.asyncio
async def test_business_error_propagates() -> None:
    async def send(batch):
        raise BusinessError("bad request")

    with pytest.raises(BusinessError, match="bad request"):
        await call_in_batches(items=[1, 2, 3], batch_size=2, send=send)

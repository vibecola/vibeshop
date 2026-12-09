from __future__ import annotations

import asyncio
import contextlib
import logging

log = logging.getLogger("catalog_importer.api_gate")


class ApiServerGate:
    """Ворота перед очередью: пока api-server молчит, новых сообщений не берём.

    Выкат перезапускает api-server, и на эти секунды он недоступен. Раньше
    воркер фото продолжал разбирать очередь: закачка шла, а доводка каждой
    задачи падала об `All connection attempts failed`. Сообщения при этом
    копились в pending-списке группы и потом держали очередь в ста тысячах
    задач — см. `stream_consumer.claim_or_read`.

    Подождать снаружи дешевле: непрочитанное сообщение ничего не стоит, а
    прочитанное и не подтверждённое стоит всей очереди.
    """

    def __init__(self, api, *, poll_s: float, max_poll_s: float):
        self._api = api
        self._poll_s = poll_s
        self._max_poll_s = max_poll_s
        self._open = asyncio.Event()
        self._open.set()
        self._prober: asyncio.Task | None = None

    @property
    def is_open(self) -> bool:
        return self._open.is_set()

    def trip(self, reason: str) -> None:
        """Закрыть ворота и начать опрашивать api-server до ответа."""
        if not self._open.is_set():
            return
        self._open.clear()
        log.warning("api-server не отвечает (%s) — очередь на паузе", reason)
        self._prober = asyncio.create_task(self._probe())

    async def wait(self) -> None:
        await self._open.wait()

    async def ensure_ready(self) -> None:
        """Старт воркера: если api-server ещё не поднялся, сразу на паузу.

        Ждать здесь нельзя — из `wait()` не видно сигнала остановки, и
        контейнер, поднятый раньше api-server, не успел бы погаситься. Ждёт
        цикл воркера, он же слушает остановку.
        """
        if not await self._healthy():
            self.trip("проверка на старте")

    async def _healthy(self) -> bool:
        try:
            return await self._api.health()
        except Exception:
            return False

    async def _probe(self) -> None:
        delay = self._poll_s
        while True:
            await asyncio.sleep(delay)
            if await self._healthy():
                self._open.set()
                log.info("api-server снова отвечает — очередь продолжена")
                return
            delay = min(delay * 2, self._max_poll_s)

    async def aclose(self) -> None:
        if self._prober is not None:
            self._prober.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._prober
            self._prober = None
        # Открываем: ждущие в `wait()` должны отпустить на остановке.
        self._open.set()

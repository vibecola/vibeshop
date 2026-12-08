"""Освобождение файлов: строку удалили — файл уходит из бакета, если он ничей.

Бакет открыт на чтение, поэтому убранное человеком фото товара, проекта или
статьи не должно оставаться доступным по сохранённой ссылке. Но ключи
адресуются содержимым, и один объект может стоять за несколькими записями: одно
фото производителя у двух поставщиков, один файл, загруженный в проект дважды,
картинка в снимке чужого заказа. Удаление «вместе со строкой» уже оставляло
живые карточки без картинок (проект 283, 5 октября 2026).

Поэтому файл стирается только после проверки, что на него не ссылается никто —
тем же запросом, которым удаление аккаунта отличает свои файлы от общих
(`AccountContentRepository.referenced_elsewhere`): он знает все таблицы с
адресами файлов и считает ссылкой и мягко удалённые строки.

**Проверка идёт не сразу, а через `RELEASE_DELAY_SECONDS`.** Фото проекта и
услуги грузятся при выборе, а привязываются при сохранении, и удаления при
сохранении идут раньше привязки. Если человек убрал фото и тут же выбрал тот же
файл заново, загрузка видит, что объект уже лежит, и ничего не заливает — без
паузы файл ушёл бы за секунду до того, как на него снова появится ссылка.

Что остаётся и принято как риск: тот же файл несут в эти минуты из другого
места (импорт, чужая форма), и строка появится уже после проверки. На этот
случай сохранение проверяет присланные адреса (`missing_files`) и просит
загрузить фото заново, а версионирование бакета хранит стёртое
`NoncurrentVersionExpiration` дней. Задача живёт в памяти процесса: рестарт её
теряет, файл тогда остаётся — его подберёт scripts/cleanup_orphan_s3.py.
"""

import asyncio
from collections.abc import Iterable

from app.clients import s3
from app.config import settings
from app.repositories.account_content import AccountContentRepository
from app.utils.logging import get_logger

logger = get_logger("services.file_release")

RELEASE_DELAY_SECONDS = 120

# asyncio держит задачи только слабо — без ссылки её соберут до срабатывания.
_tasks: set[asyncio.Task] = set()


def _ours(urls: Iterable[str | None]) -> list[str]:
    """Непустые адреса нашего бакета, без повторов. Разбор строгий — по точному
    префиксу: `s3.key_from_url` умеет угадывать ключ в чужом адресе, и удаление
    по такой догадке стёрло бы объект, к которому адрес отношения не имеет."""
    prefix = settings.S3_PUBLIC_BASE + "/"
    return [u for u in dict.fromkeys(urls) if u and u.startswith(prefix)]


async def release_files(pool, urls: Iterable[str | None]) -> int:
    """Стереть из бакета те из `urls`, на которые в базе не ссылается никто.

    Звать после удаления строки. Оригинал и превью — одна судьба: ссылка на
    любой из них держит оба (`s3.key_stem`). Возвращает число стёртых фото.
    Не бросает: при любой ошибке файл остаётся.
    """
    candidates = _ours(urls)
    if not candidates:
        return 0
    try:
        used = await AccountContentRepository(pool).referenced_elsewhere(candidates, None, None)
        kept = {s3.key_stem(s3.key_from_url(u)) for u in used}
        doomed: dict[str, list[str]] = {}
        for url in candidates:
            stem = s3.key_stem(s3.key_from_url(url))
            if stem not in kept:
                doomed.setdefault(stem, []).append(url)
        for stem_urls in doomed.values():
            for url in stem_urls:
                await s3.delete_file(url)
    except Exception as e:
        logger.warning(f"release_files | файлы оставлены urls={len(candidates)} err={e}")
        return 0
    if doomed:
        logger.info(f"release_files | стёрто фото: {len(doomed)}, оставлено общих: {len(kept)}")
    return len(doomed)


async def _release_later(pool, urls: list[str], delay: float) -> None:
    await asyncio.sleep(delay)
    await release_files(pool, urls)


def _spawn(pool, urls: list[str], delay: float) -> None:
    task = asyncio.create_task(_release_later(pool, urls, delay))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def schedule_release(pool, *urls: str | None) -> None:
    """Освободить файлы в фоне, после выдержки. Запрос пользователя не ждёт.

    Чужие адреса здесь не отсеиваются — это делает `release_files`, в одном
    месте и непосредственно перед запросом и удалением.
    """
    wanted = [u for u in dict.fromkeys(urls) if u]
    if wanted:
        _spawn(pool, wanted, RELEASE_DELAY_SECONDS)


async def missing_files(urls: Iterable[str | None]) -> list[str]:
    """Какие из адресов не находят объекта в бакете.

    Для сохранения, которое привязывает фото, загруженные заранее: между
    загрузкой и сохранением файл мог быть освобождён чужим удалением. Сбой
    хранилища — не «файла нет»: отказывать в сохранении из-за него нельзя.
    """
    missing = []
    for url in _ours(urls):
        try:
            if not await s3._object_exists(s3.key_from_url(url)):
                missing.append(url)
        except Exception as e:
            logger.warning(f"missing_files | не удалось проверить url={url} err={e}")
    return missing

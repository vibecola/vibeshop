"""Объединение категорий без надгробий (миграция 168).

Объединение переносит группы в цель и удаляет источник, сохранив снимок в
записи объединения; откат воссоздаёт источник из снимка. Колонок merged_*
в схеме нет с миграции 169.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg
import pytest

from app.exceptions import CategoryCyclicReference, CategoryExists, CategoryMergeConflict
from app.repositories.categories import CategoryRepository


def _conn_with_txn():
    conn = MagicMock()
    conn.fetchval = AsyncMock()
    conn.fetchrow = AsyncMock()
    conn.fetch = AsyncMock()
    conn.execute = AsyncMock()
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)
    return conn


def _pool_with_conn(conn):
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)
    return pool


def _executed(conn) -> list[str]:
    return [c.args[0] for c in conn.execute.await_args_list]


# ─── Объединение ──────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_merge_moves_groups_snapshots_and_deletes_source():
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [
        {"id": 260, "name": "Люстры и подвесные светильники"},  # цель
        {"id": 48, "name": "Люстры"},                           # источник
    ]
    conn.fetch.side_effect = [
        [],                              # подкатегорий нет
        [{"id": 100}, {"id": 101}],      # группы источника
        [],                              # источник ни в одной комнате
    ]
    conn.fetchval.return_value = 60      # id записи объединения

    result = await CategoryRepository(_pool_with_conn(conn)).merge_category(
        source_id=48, target_id=260, actor="service"
    )

    assert result == {
        "merge_id": 60, "product_group_ids": [100, 101], "room_ids": [], "copied_room_ids": [],
    }

    insert_sql, *params = conn.fetchval.await_args.args
    assert "INSERT INTO mydb.category_merges" in insert_sql
    for column in ("source_name", "target_name", "source_snapshot", "source_rooms", "source_attributes"):
        assert column in insert_sql
    # Снимок — строка целиком: колонок надгробия, которые пришлось бы вычитать, нет.
    assert "to_jsonb(c)," in insert_sql
    assert "merged_" not in insert_sql
    assert params == [48, 260, "service", "Люстры и подвесные светильники"]

    executed = _executed(conn)
    # Строки объединения вставляются одним оператором: в папке поставщика бывают
    # тысячи карточек, и запрос на каждую шёл бы под открытым FOR UPDATE.
    items = [c for c in conn.execute.await_args_list if "category_merge_items" in c.args[0]]
    assert len(items) == 1
    assert "unnest($2::int[])" in items[0].args[0]
    assert items[0].args[1:] == (60, [100, 101], 48)

    moved_at = next(i for i, s in enumerate(executed) if "UPDATE mydb.productgroup SET category_id" in s)
    deleted_at = next(i for i, s in enumerate(executed) if "DELETE FROM mydb.categories" in s)
    # Сначала товары уходят, потом источник удаляется: иначе триггер отбил бы удаление.
    assert moved_at < deleted_at
    assert not any("merged_into_id" in s for s in executed)
    assert any("INSERT INTO mydb.category_audit_log" in s for s in executed)


@pytest.mark.asyncio
async def test_merge_carries_room_bindings_to_target():
    """Комната, державшая источник, после объединения держит цель.

    Привязка источника уйдёт вместе с ним каскадом, и товары, переехавшие в цель,
    пропали бы из комнаты: «Керамическая плитка» из Кухни и Ванной.
    """
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [
        {"id": 81, "name": "Плитка и керамогранит"},
        {"id": 14, "name": "Керамическая плитка"},
    ]
    conn.fetch.side_effect = [
        [],
        [{"id": 100}],
        [{"room_id": 1}, {"room_id": 4}],
        [{"room_id": 1}],                       # в комнату 4 предок цели уже привязан
    ]
    conn.fetchval.return_value = 56

    result = await CategoryRepository(_pool_with_conn(conn)).merge_category(
        source_id=14, target_id=81, actor="service"
    )

    assert result["room_ids"] == [1, 4]
    # Куда привязка правда переехала — отдельно от «где был источник»: только
    # эти комнаты требуют ресинка поддерева цели.
    assert result["copied_room_ids"] == [1]
    inserts = [c for c in conn.fetch.await_args_list if "INSERT INTO mydb.room_categories" in c.args[0]]
    assert len(inserts) == 1
    sql, *params = inserts[0].args
    assert params == [14, 81]
    # Предок цели в комнате — привязку не дублируем.
    assert "WITH RECURSIVE up" in sql
    assert "ON CONFLICT DO NOTHING" in sql
    assert "RETURNING room_id" in sql


@pytest.mark.asyncio
async def test_merge_refuses_source_with_children():
    """parent_id стоит с ON DELETE CASCADE — удаление снесло бы потомков молча."""
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [
        {"id": 49, "name": "Потолочные светильники"},
        {"id": 317, "name": "Интерьерный свет"},
    ]
    conn.fetch.side_effect = [[{"id": 405}]]

    with pytest.raises(CategoryCyclicReference) as caught:
        await CategoryRepository(_pool_with_conn(conn)).merge_category(
            source_id=317, target_id=49, actor="service"
        )

    assert "405" in str(caught.value)
    assert not any("DELETE FROM mydb.categories" in s for s in _executed(conn))
    conn.fetchval.assert_not_awaited()


@pytest.mark.asyncio
async def test_merge_rejects_missing_source():
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [{"id": 7, "name": "Целевая"}, None]
    with pytest.raises(CategoryCyclicReference):
        await CategoryRepository(_pool_with_conn(conn)).merge_category(source_id=3, target_id=7, actor="ai")


@pytest.mark.asyncio
async def test_merge_refuses_verified_source_when_rejecting_a_suggestion():
    """`/categories/{id}/reject` не должен сносить проверенный раздел каталога.

    Проверку держал прежний `reject_with_redirect`; с переходом на обратимое
    объединение она пропала, и «отклонить предложение» стало ручкой на любую
    живую категорию.
    """
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [
        {"id": 260, "name": "Светильники"},
        {"id": 48, "name": "Люстры", "is_verified": True},
    ]

    with pytest.raises(CategoryCyclicReference) as caught:
        await CategoryRepository(_pool_with_conn(conn)).merge_category(
            source_id=48, target_id=260, actor="admin:1", require_unverified_source=True,
        )

    assert "предложение" in str(caught.value)
    assert not any("DELETE FROM mydb.categories" in s for s in _executed(conn))


@pytest.mark.asyncio
async def test_merge_allows_verified_source_by_default():
    """Обычное объединение живых категорий — штатная операция каталога."""
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [
        {"id": 260, "name": "Светильники"},
        {"id": 48, "name": "Люстры", "is_verified": True},
    ]
    conn.fetch.side_effect = [[], [], []]
    conn.fetchval.return_value = 61

    result = await CategoryRepository(_pool_with_conn(conn)).merge_category(
        source_id=48, target_id=260, actor="admin:1"
    )

    assert result["merge_id"] == 61


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [asyncpg.DeadlockDetectedError, asyncpg.ForeignKeyViolationError],
    ids=["deadlock", "цель исчезла"],
)
async def test_merge_maps_races_to_a_conflict(error):
    """Встречная операция — 409 «повторите», а не пятисотка.

    Дедлок даёт пара A→B и B→A. Нарушение ключа — удаление цели из-под нас:
    замок на ключе цели закрывает встречное объединение, но не обычное
    удаление категории.
    """
    pool = MagicMock()
    pool.acquire.side_effect = error("boom")

    with pytest.raises(CategoryMergeConflict) as caught:
        await CategoryRepository(pool).merge_category(source_id=3, target_id=7, actor="admin:1")

    assert "Повторите" in str(caught.value)


@pytest.mark.asyncio
async def test_merge_locks_the_targets_key():
    """Цель читается под FOR KEY SHARE — тем же замком, что берёт проверка ключа.

    Без него соседнее объединение (B→C) успевало удалить цель между проверкой
    и переносом групп, и наружу уходила ForeignKeyViolationError.
    """
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [{"id": 7, "name": "Цель"}, {"id": 3, "name": "Источник"}]
    conn.fetch.side_effect = [[], [], []]
    conn.fetchval.return_value = 1

    await CategoryRepository(_pool_with_conn(conn)).merge_category(
        source_id=3, target_id=7, actor="admin:1"
    )

    target_sql = conn.fetchrow.await_args_list[0].args[0]
    assert "FOR KEY SHARE" in target_sql
    # Источник по-прежнему под FOR UPDATE: его мы удаляем.
    assert "FOR UPDATE" in conn.fetchrow.await_args_list[1].args[0]


@pytest.mark.asyncio
async def test_merge_rejects_self_merge():
    conn = _conn_with_txn()
    with pytest.raises(CategoryCyclicReference):
        await CategoryRepository(_pool_with_conn(conn)).merge_category(source_id=3, target_id=3, actor="admin:1")


# ─── Откат ────────────────────────────────────────────────────────────────────


def _merge_row(**overrides) -> dict:
    row = {
        "id": 55, "source_id": 3, "target_id": 7, "status": "active",
        "has_snapshot": True, "source_name": "Краски", "source_slug": "kraski",
        "source_parent_id": None, "import_mapping_ids": [11, 12],
    }
    row.update(overrides)
    return row


@pytest.mark.asyncio
async def test_revert_recreates_source_from_snapshot_and_returns_groups():
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [_merge_row(), None]   # запись; имя свободно
    # строки источника нет; снимок полон; slug свободен; живая цель — она сама
    conn.fetchval.side_effect = [None, None, None, 7]
    conn.fetch.side_effect = [
        [{"room_id": 2}],                              # вернувшиеся привязки комнат
        [{"id": 100}, {"id": 101}],                    # вернувшиеся группы
    ]

    result = await CategoryRepository(_pool_with_conn(conn)).revert_merge(merge_id=55, actor="admin:1")

    assert result == {
        "restored_to": 3, "source_id": 3, "product_group_ids": [100, 101], "room_ids": [2],
        "moved_from": 7, "import_mapping_ids": [11, 12], "has_import_mapping_ids": True,
    }
    executed = _executed(conn)
    # Исход по папкам ставится пессимистично и в этой же транзакции: вызов в
    # импортёр уйдёт после коммита и умеет не дойти вместе с записью результата.
    finish = next(c for c in conn.execute.await_args_list if "status = 'reverted'" in c.args[0])
    assert "import_mappings_status = CASE" in finish.args[0]
    assert "THEN 'unknown'" in finish.args[0] and "ELSE 'failed'" in finish.args[0]
    # Ветки обязаны совпадать с `_restore_import_mappings`: там, где вызова не
    # будет вовсе, строка не должна обещать повтор.
    assert "mydb.live_category_id(target_id) IS NULL THEN 'unknown'" in finish.args[0]
    assert "cardinality(import_mapping_ids) = 0 THEN 'none'" in finish.args[0]
    assert finish.args[1:] == (55, "admin:1", 3)

    recreate = next(c for c in conn.execute.await_args_list if "INSERT INTO mydb.categories" in c.args[0])
    assert "jsonb_populate_record(" in recreate.args[0]
    assert recreate.args[1:] == (55, "kraski")
    assert any("INSERT INTO mydb.category_attributes" in s for s in executed)
    assert any("status = 'reverted'" in s for s in executed)
    assert not any("merged_into_id" in s for s in executed)

    moved_sql, *moved_params = conn.fetch.await_args_list[1].args
    # Группы берутся там, где они сейчас: цель могла объединиться дальше.
    assert "mydb.live_category_id($3)" in moved_sql
    assert moved_params == [55, 3, 7]


@pytest.mark.asyncio
async def test_revert_with_retarget_moves_groups_to_third_category():
    conn = _conn_with_txn()
    # запись; третья категория верифицирована; имя свободно
    conn.fetchrow.side_effect = [_merge_row(), {"id": 9, "is_verified": True}, None]
    conn.fetchval.side_effect = [None, None, None, 7]  # источника нет; снимок полон; slug свободен; живая цель
    conn.fetch.side_effect = [[], [{"id": 100}]]

    result = await CategoryRepository(_pool_with_conn(conn)).revert_merge(
        merge_id=55, actor="admin:1", retarget_id=9
    )

    assert result["restored_to"] == 9
    assert result["source_id"] == 3
    assert conn.fetch.await_args_list[1].args[1:] == (55, 9, 7)


@pytest.mark.asyncio
async def test_revert_gives_a_new_slug_when_the_old_one_is_taken():
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [_merge_row(), None]
    # источника нет; снимок полон; slug занят; живая цель
    conn.fetchval.side_effect = [None, None, 1, 7]
    conn.fetch.side_effect = [[], []]

    with patch("app.repositories.categories.generate_unique_slug", AsyncMock(return_value="kraski-2")):
        await CategoryRepository(_pool_with_conn(conn)).revert_merge(merge_id=55, actor="admin:1")

    recreate = next(c for c in conn.execute.await_args_list if "INSERT INTO mydb.categories" in c.args[0])
    assert recreate.args[1:] == (55, "kraski-2")


@pytest.mark.asyncio
async def test_revert_refuses_unverified_retarget_target():
    """Третья категория обязана быть проверенной.

    `category_is_verified` входит в `is_public` товара: непроверенная цель
    увела бы весь перенос с витрины, и человек об этом бы не узнал.
    """
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [_merge_row(), {"id": 9, "is_verified": False}]
    conn.fetchval.side_effect = [None]                 # строки источника нет

    with pytest.raises(CategoryCyclicReference) as caught:
        await CategoryRepository(_pool_with_conn(conn)).revert_merge(
            merge_id=55, actor="admin:1", retarget_id=9
        )

    assert "не верифицирована" in str(caught.value)
    assert not any("INSERT INTO mydb.categories" in s for s in _executed(conn))
    # Цель ретаргета читается тем же замком, что и цель объединения.
    assert "FOR KEY SHARE" in conn.fetchrow.await_args_list[1].args[0]


@pytest.mark.asyncio
async def test_revert_refuses_snapshot_missing_required_columns():
    """Снимок старше новой NOT NULL-колонки: отказ словами, а не 500 из asyncpg.

    Строки воссоздаются через jsonb_populate_record от NULL-записи, и умолчания
    колонок при этом не применяются. Миграции forward-only, откат обещан
    бессрочный — значит недостачу надо называть, а не ловить по трейсу.
    """
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [_merge_row(), None]
    conn.fetchval.side_effect = [None, "mydb.categories: display_kind"]

    with pytest.raises(CategoryCyclicReference) as caught:
        await CategoryRepository(_pool_with_conn(conn)).revert_merge(merge_id=55, actor="admin:1")

    assert "display_kind" in str(caught.value)
    executed = _executed(conn)
    assert not any("INSERT INTO mydb.categories" in s for s in executed)
    assert not any("status = 'reverted'" in s for s in executed)


@pytest.mark.asyncio
async def test_revert_refuses_when_the_parent_is_gone():
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [_merge_row(source_parent_id=25)]
    conn.fetchval.side_effect = [None, None]           # источника нет; родителя нет

    with pytest.raises(CategoryCyclicReference) as caught:
        await CategoryRepository(_pool_with_conn(conn)).revert_merge(merge_id=55, actor="admin:1")

    assert "25" in str(caught.value)
    assert not any("INSERT INTO mydb.categories" in s for s in _executed(conn))


@pytest.mark.asyncio
async def test_revert_refuses_already_reverted():
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [_merge_row(status="reverted")]
    with pytest.raises(CategoryCyclicReference):
        await CategoryRepository(_pool_with_conn(conn)).revert_merge(merge_id=55, actor="admin:1")


@pytest.mark.asyncio
async def test_revert_refuses_merge_without_snapshot():
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [_merge_row(has_snapshot=False)]
    with pytest.raises(CategoryCyclicReference):
        await CategoryRepository(_pool_with_conn(conn)).revert_merge(merge_id=55, actor="admin:1")


@pytest.mark.asyncio
async def test_revert_refuses_when_the_name_was_taken_meanwhile():
    """Пока объединение жило, имя источника мог занять кто угодно.

    Без своей проверки это была бы пятисотка уникального индекса из глубины
    asyncpg вместо понятного отказа.
    """
    conn = _conn_with_txn()
    conn.fetchrow.side_effect = [
        _merge_row(source_name="Клей"),
        {"id": 42, "name": "Клей", "is_verified": True,
         "suggested_by_company_id": None, "company_name": None},
    ]
    conn.fetchval.side_effect = [None]

    with pytest.raises(CategoryExists) as caught:
        await CategoryRepository(_pool_with_conn(conn)).revert_merge(merge_id=55, actor="admin:1")

    message = str(caught.value)
    assert "«Клей»" in message and "42" in message
    executed = _executed(conn)
    assert not any("INSERT INTO mydb.categories" in s for s in executed)
    assert not any("status = 'reverted'" in s for s in executed)


# ─── Во что превратился id ────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("row", "expected"),
    [
        ({"present": True, "live_id": 48}, {"merged_into_id": None}),
        ({"present": False, "live_id": 260}, {"merged_into_id": 260}),
        ({"present": False, "live_id": None}, None),
    ],
)
async def test_merge_state_follows_merges_to_the_live_category(row, expected):
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=row)

    assert await CategoryRepository(pool).get_merge_state(48) == expected
    assert "mydb.live_category_id($1)" in pool.fetchrow.await_args.args[0]


@pytest.mark.asyncio
async def test_import_upsert_resolves_category_through_merges():
    """Папка, чью цель объединили и ещё не перенацелили, ведёт к живой цели."""
    from app.repositories.products import ProductRepository

    conn = MagicMock()
    conn.fetchrow = AsyncMock(return_value={"id": 5})

    await ProductRepository(MagicMock()).upsert_import_group(conn, 16, "95066/00", 310, "подвесной")

    assert "mydb.live_category_id($2)" in conn.fetchrow.await_args.args[0]


# ─── Лента и сервис ───────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_list_merges_filters_status():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])
    await CategoryRepository(pool).list_merges(status="active")
    assert "active" in pool.fetch.await_args.args


@pytest.mark.asyncio
async def test_list_merges_keeps_names_of_deleted_categories():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])
    repo = CategoryRepository(pool)
    await repo.list_merges(status=None)
    await repo.list_merges(status="active")
    for call in pool.fetch.await_args_list:
        assert "COALESCE(s.name, m.source_name)" in call.args[0]
        assert "COALESCE(t.name, m.target_name)" in call.args[0]
        # Откаченное объединение, чьи папки не вернулись, видно в ленте: иначе
        # неудачный вызов импортёра пропадал бы вместе с тостом.
        assert "import_mappings_pending" in call.args[0]


@pytest.mark.asyncio
async def test_list_merges_pending_slice_asks_for_stranded_folders():
    """Срез для экрана: откаты, чьи папки остались на цели.

    Условие по записанному исходу, а не по самим папкам: у откатов старше
    миграции 177 список папок пуст так же, как у сегодняшней неудачи, и экран
    показал бы всю прошлую историю.
    """
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])

    await CategoryRepository(pool).list_merges(pending_import_mappings=True)

    sql = pool.fetch.await_args.args[0]
    assert "WHERE" in sql
    assert "import_mappings_status IN ('failed', 'unknown')" in sql
    assert "m.status = 'reverted'" in sql
    # Срез перекрывает status: подставлять его параметром здесь не за чем.
    assert len(pool.fetch.await_args.args) == 1


@pytest.mark.asyncio
async def test_list_merges_active_slice_is_not_filtered_by_outcome():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])

    await CategoryRepository(pool).list_merges(status="active")

    sql, *params = pool.fetch.await_args.args
    assert params == ["active"]
    assert "WHERE m.status = $1" in sql
    # Признак в колонках есть всегда — по нему экран рисует плашку.
    assert "AS import_mappings_pending" in sql
    # И отдельно — повторится ли вызов: подпись кнопки идёт от него, а не от
    # статуса. У строки `failed` цель могла исчезнуть уже после отката.
    assert "AS import_mappings_can_retry" in sql
    assert "mydb.live_category_id(m.target_id) IS NOT NULL) AS import_mappings_can_retry" in sql
    # Та же развилка, что в retry_import_mappings: `unknown` со списком папок
    # (откат обогнал запись ids объединением) сервис тоже возвращает.
    assert "m.import_mappings_status IN ('failed', 'unknown')" in sql


@pytest.mark.asyncio
async def test_import_mappings_state_resolves_the_live_target():
    """Папки стоят там, куда их увело объединение: цель могла объединиться дальше."""
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=None)

    assert await CategoryRepository(pool).get_import_mappings_state(55) is None
    assert "mydb.live_category_id(target_id)" in pool.fetchrow.await_args.args[0]


@pytest.mark.asyncio
async def test_service_merge_drops_cache_of_rooms_that_held_the_source():
    from app.config import settings
    from app.services.categories import CategoryService

    repo = MagicMock()
    repo.merge_category = AsyncMock(
        return_value={"merge_id": 56, "product_group_ids": [100], "room_ids": [1, 4]}
    )
    redis = AsyncMock()
    service = CategoryService(repo, redis)

    with patch("app.services.categories.asyncio.create_task"), \
            patch("app.services.categories.delete_catalog_item", MagicMock()), \
            patch("app.services.categories.resync_category_products", MagicMock()), \
            patch("app.services.categories._retarget_import_mappings", AsyncMock()):
        await service.merge_category(source_id=14, target_id=81, actor="service", pool=MagicMock())

    deleted = [key for call in redis.delete.await_args_list for key in call.args]
    assert settings.ROOMS_CACHE_PREFIX in deleted
    assert f"{settings.ROOM_CACHE_PREFIX}:1" in deleted
    assert f"{settings.ROOM_CACHE_PREFIX}:4" in deleted


@pytest.mark.asyncio
async def test_service_revert_restores_catalog_doc_and_room_cache():
    """Объединение удалило документ источника; откат обязан вернуть его и комнаты."""
    from app.config import settings
    from app.services.categories import CategoryService

    repo = MagicMock()
    repo.revert_merge = AsyncMock(
        return_value={"restored_to": 9, "source_id": 3, "product_group_ids": [], "room_ids": [2]}
    )
    repo.get_by_id = AsyncMock(return_value={"id": 3, "name": "Краски", "parent_id": 25})
    redis = AsyncMock()
    service = CategoryService(repo, redis)
    upsert = MagicMock()

    with patch("app.services.categories.asyncio.create_task"), \
            patch("app.services.categories.upsert_catalog_item", upsert), \
            patch("app.services.categories.resync_category_products", MagicMock()):
        await service.revert_merge(55, "admin:1", MagicMock(), retarget_id=9)

    repo.get_by_id.assert_awaited_once_with(3)
    upsert.assert_called_once()
    deleted = [key for call in redis.delete.await_args_list for key in call.args]
    assert f"{settings.ROOM_CACHE_PREFIX}:2" in deleted

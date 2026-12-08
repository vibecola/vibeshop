import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.exceptions import CategoryCyclicReference, CategoryNotFound, ImporterUnavailable
from app.services.categories import CategoryService, invalidate_all_filter_cache


@pytest.fixture
def mock_repo():
    repo = MagicMock()
    repo.get_by_id = AsyncMock(return_value={"id": 5, "name": "Test"})
    repo.get_filterable_attributes = AsyncMock(return_value=[{"id": 1, "name": "Цвет"}])
    repo.create = AsyncMock(
        return_value={"id": 10, "name": "Test", "slug": "test", "parent_id": None, "attributes": []}
    )
    repo.update = AsyncMock(return_value={"id": 1, "name": "Updated"})
    repo.delete = AsyncMock()
    repo.save_import_mapping_ids = AsyncMock()
    repo.set_import_mappings_status = AsyncMock()
    return repo


async def _noop() -> None:
    """Корутина-пустышка: `_spawn` заворачивает аргумент в задачу, и вернуть
    ей MagicMock нельзя — задача требует awaitable."""
    return None


@pytest.fixture
def mock_redis():
    r = AsyncMock()
    r.get = AsyncMock(return_value=None)  # cache miss по умолчанию
    r.set = AsyncMock()
    r.delete = AsyncMock()
    r.smembers = AsyncMock(return_value=set())
    r.srem = AsyncMock()
    r.sadd = AsyncMock()

    r.pipeline = AsyncMock(return_value=None)

    return r


@pytest.fixture
def service(mock_repo, mock_redis):
    return CategoryService(mock_repo, mock_redis)


# --- Cache behavior ---


@pytest.mark.asyncio
async def test_cache_miss_fetches_from_db(service, mock_repo, mock_redis):
    """При cache miss данные берутся из БД и сохраняются в кэш."""
    result = await service.get_filterable_attributes(category_id=5)

    assert result == [{"id": 1, "name": "Цвет"}]
    mock_repo.get_by_id.assert_called_once_with(5)
    mock_repo.get_filterable_attributes.assert_called_once_with(5)


@pytest.mark.asyncio
async def test_cache_hit_skips_db(service, mock_repo, mock_redis):
    """При cache hit filterable_attributes берётся из Redis; get_by_id вызывается для 404-проверки."""
    cached_data = [{"id": 1, "name": "Цвет"}]
    mock_redis.get = AsyncMock(return_value=json.dumps(cached_data))

    result = await service.get_filterable_attributes(category_id=5)

    assert result == cached_data
    mock_repo.get_by_id.assert_called_once_with(5)
    mock_repo.get_filterable_attributes.assert_not_called()


# --- Typesense sync on CRUD ---


@pytest.mark.asyncio
async def test_create_syncs_to_typesense(service, mock_repo, monkeypatch):
    """create_category должен заапсертить категорию в коллекцию catalog."""
    upsert = AsyncMock()
    monkeypatch.setattr("app.services.categories.upsert_catalog_item", upsert)
    monkeypatch.setattr(
        "app.services.categories.category_to_doc", lambda d: {"id": f"cat_{d['id']}"}
    )

    await service.create_category(MagicMock())
    await asyncio.sleep(0)  # дать отработать fire-and-forget задаче

    mock_repo.create.assert_awaited_once()
    upsert.assert_awaited_once_with({"id": "cat_10"})


@pytest.mark.asyncio
async def test_update_syncs_to_typesense(service, mock_repo, monkeypatch):
    """update_category должен ресинкнуть документ (name/parent_id/sort_order могли поменяться)."""
    upsert = AsyncMock()
    monkeypatch.setattr("app.services.categories.upsert_catalog_item", upsert)
    monkeypatch.setattr(
        "app.services.categories.category_to_doc", lambda d: {"id": f"cat_{d['id']}"}
    )

    await service.update_category(1, MagicMock())
    await asyncio.sleep(0)

    upsert.assert_awaited_once_with({"id": "cat_1"})


@pytest.mark.asyncio
async def test_delete_removes_from_typesense(service, mock_repo, monkeypatch):
    """delete_category должен удалить документ из коллекции catalog."""
    delete = AsyncMock()
    monkeypatch.setattr("app.services.categories.delete_catalog_item", delete)

    await service.delete_category(7)
    await asyncio.sleep(0)

    mock_repo.delete.assert_awaited_once()
    delete.assert_awaited_once_with("cat_7")


@pytest.mark.asyncio
async def test_reorder_syncs_each_category(service, mock_repo, monkeypatch):
    """reorder_categories должен ресинкнуть каждую затронутую категорию."""
    upsert = AsyncMock()
    monkeypatch.setattr("app.services.categories.upsert_catalog_item", upsert)
    monkeypatch.setattr(
        "app.services.categories.category_to_doc", lambda d: {"id": f"cat_{d['id']}"}
    )
    mock_repo.reorder = AsyncMock()
    mock_repo.get_by_id = AsyncMock(side_effect=lambda cid: {"id": cid, "name": "X"})

    items = [MagicMock(id=1, sort_order=0), MagicMock(id=2, sort_order=1)]
    await service.reorder_categories(items)
    await asyncio.sleep(0)

    mock_repo.reorder.assert_awaited_once()
    assert upsert.await_count == 2


# --- Invalidation ---


@pytest.mark.asyncio
async def test_update_invalidates_all_cache(service, mock_repo, mock_redis, monkeypatch):
    """update_category сбрасывает весь кэш фильтров."""
    monkeypatch.setattr("app.services.categories.upsert_catalog_item", AsyncMock())
    monkeypatch.setattr(
        "app.services.categories.category_to_doc", lambda d: {"id": f"cat_{d['id']}"}
    )

    await service.update_category(1, MagicMock())
    await asyncio.sleep(0)  # дать отработать fire-and-forget задаче

    mock_repo.update.assert_called_once()
    mock_redis.smembers.assert_called()


@pytest.mark.asyncio
async def test_delete_invalidates_all_cache(service, mock_repo, mock_redis, monkeypatch):
    """delete_category сбрасывает весь кэш фильтров."""
    monkeypatch.setattr("app.services.categories.delete_catalog_item", AsyncMock())

    await service.delete_category(1)
    await asyncio.sleep(0)  # дать отработать fire-and-forget задаче

    mock_repo.delete.assert_called_once()
    mock_redis.smembers.assert_called()


@pytest.mark.asyncio
async def test_invalidate_single_key(service, mock_redis):
    """Инвалидация одного ключа по category_id."""
    await service.invalidate_filters_cache(category_id=5)

    mock_redis.delete.assert_called_once_with("cat_filters:5")
    mock_redis.srem.assert_called_once_with("cat_filters:__keys__", "cat_filters:5")


@pytest.mark.asyncio
async def test_invalidate_all_filter_cache_standalone(mock_redis):
    """Standalone функция для инвалидации из attributes роутера."""
    mock_redis.smembers = AsyncMock(return_value={"cat_filters:1", "cat_filters:2"})

    await invalidate_all_filter_cache(mock_redis)

    mock_redis.smembers.assert_called_once()
    mock_redis.delete.assert_called_once()
    # Check that both keys + the set itself are deleted
    call_args = mock_redis.delete.call_args[0]
    assert "cat_filters:__keys__" in call_args


# --- Merge / revert ---


@pytest.mark.asyncio
async def test_merge_category_invalidates_cache_and_resyncs(
    service, mock_repo, mock_redis, monkeypatch
):
    mock_repo.merge_category = AsyncMock(return_value={"merge_id": 55, "product_group_ids": [1, 2]})
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())
    monkeypatch.setattr("app.services.categories.delete_catalog_item", AsyncMock())
    monkeypatch.setattr("app.services.categories._retarget_import_mappings", AsyncMock())

    pool = MagicMock()
    result = await service.merge_category(source_id=3, target_id=7, actor="ai", pool=pool)

    assert result["merge_id"] == 55
    mock_repo.merge_category.assert_awaited_once_with(
        source_id=3, target_id=7, actor="ai", require_unverified_source=False
    )
    mock_redis.delete.assert_called()


@pytest.mark.asyncio
async def test_revert_merge_delegates_to_repo(service, mock_repo, monkeypatch):
    mock_repo.revert_merge = AsyncMock(
        return_value={"restored_to": 3, "source_id": 3, "product_group_ids": [1], "room_ids": []}
    )
    mock_repo.get_by_id = AsyncMock(return_value={"id": 3, "name": "Краски"})
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())
    monkeypatch.setattr("app.services.categories.upsert_catalog_item", AsyncMock())
    monkeypatch.setattr(
        "app.services.categories.category_to_doc", lambda d: {"id": f"cat_{d['id']}"}
    )

    result = await service.revert_merge(merge_id=55, actor="admin:1", pool=MagicMock())

    assert result["restored_to"] == 3
    mock_repo.revert_merge.assert_awaited_once()


@pytest.mark.asyncio
async def test_reject_category_now_uses_merge(service, mock_repo, monkeypatch):
    """reject_category должен делегировать в обратимый merge_category, а не reject_with_redirect."""
    mock_repo.merge_category = AsyncMock(return_value={"merge_id": 1, "product_group_ids": [9]})
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())
    monkeypatch.setattr("app.services.categories.delete_catalog_item", AsyncMock())
    monkeypatch.setattr("app.services.categories._retarget_import_mappings", AsyncMock())

    product_ids = await service.reject_category(
        category_id=3, redirect_to_category_id=7, pool=MagicMock()
    )

    # Объединение через эту ручку обязано отказать по живой категории: раньше
    # проверку держал reject_with_redirect, и с переходом на мерж она пропала.
    assert mock_repo.merge_category.await_args.kwargs["require_unverified_source"] is True
    assert product_ids == [9]


# --- Best-effort importer retarget on merge ---


class _FakeResp:
    def __init__(self, json_data=None, raise_exc=None):
        self._json = json_data or {}
        self._raise_exc = raise_exc

    def raise_for_status(self):
        if self._raise_exc is not None:
            raise self._raise_exc

    def json(self):
        return self._json


class _FakeAsyncClient:
    """Мок httpx.AsyncClient как async-контекст-менеджер, записывающий POST."""

    def __init__(self, recorder, *, resp=None, post_exc=None):
        self._recorder = recorder
        self._resp = resp
        self._post_exc = post_exc

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    async def post(self, url, *, headers=None, json=None, **kwargs):
        self._recorder["called"] = True
        self._recorder["url"] = url
        self._recorder["headers"] = headers
        self._recorder["json"] = json
        if self._post_exc is not None:
            raise self._post_exc
        return self._resp


def _patch_httpx(monkeypatch, recorder, *, resp=None, post_exc=None):
    def _factory(*args, **kwargs):
        return _FakeAsyncClient(recorder, resp=resp, post_exc=post_exc)

    monkeypatch.setattr("app.services.categories.httpx.AsyncClient", _factory)


@pytest.mark.asyncio
async def test_merge_triggers_importer_retarget(service, mock_repo, monkeypatch):
    """Успешный мерж вызывает POST retarget с from=source, to=target и X-Admin-Token."""
    mock_repo.merge_category = AsyncMock(return_value={"merge_id": 55, "product_group_ids": [1]})
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())
    monkeypatch.setattr("app.services.categories.delete_catalog_item", AsyncMock())
    monkeypatch.setattr("app.services.categories.settings.SYNCDB_URL", "http://syncdb:8005")
    monkeypatch.setattr("app.services.categories.settings.ADMIN_TOKEN", "secret-token")

    recorder = {}
    _patch_httpx(
        monkeypatch, recorder,
        resp=_FakeResp(json_data={"retargeted": 2, "mapping_ids": [11, 12]}),
    )

    result = await service.merge_category(source_id=3, target_id=7, actor="ai", pool=MagicMock())

    assert result["merge_id"] == 55
    assert recorder["called"] is True
    assert recorder["url"] == "http://syncdb:8005/import/category-mappings/retarget"
    assert recorder["json"] == {"from_category_id": 3, "to_category_id": 7}
    assert recorder["headers"] == {"X-Admin-Token": "secret-token"}
    # id перенацеленных папок ложатся в запись объединения: без них откат не
    # сможет вернуть их назад и отменится ближайшим импортом.
    mock_repo.save_import_mapping_ids.assert_awaited_once_with(55, [11, 12])


@pytest.mark.asyncio
async def test_merge_without_mapping_ids_from_importer_stores_nothing(
    service, mock_repo, monkeypatch
):
    """Импортёр старой сборки называет только число: записывать нечего.

    NULL в колонке и пустой массив значат разное. Первое — «вернуть папки
    нечем», и откат обязан сказать об этом вслух.
    """
    mock_repo.merge_category = AsyncMock(return_value={"merge_id": 55, "product_group_ids": [1]})
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())
    monkeypatch.setattr("app.services.categories.delete_catalog_item", AsyncMock())

    _patch_httpx(monkeypatch, {}, resp=_FakeResp(json_data={"retargeted": 4}))

    await service.merge_category(source_id=3, target_id=7, actor="ai", pool=MagicMock())

    mock_repo.save_import_mapping_ids.assert_not_awaited()


@pytest.mark.asyncio
async def test_revert_returns_importer_folders_to_the_source(service, mock_repo, monkeypatch):
    """Откат двигает ровно те папки, что перенацелило объединение.

    Без этого откат отменялся сам собой: `retarget` сбрасывает хэши фидов, и
    первый же изменившийся фид укладывал группы `category_source='import'`
    обратно в цель.
    """
    mock_repo.revert_merge = AsyncMock(return_value={
        "restored_to": 3, "source_id": 3, "product_group_ids": [1], "room_ids": [],
        "moved_from": 7, "import_mapping_ids": [11, 12], "has_import_mapping_ids": True,
    })
    mock_repo.get_by_id = AsyncMock(return_value=None)
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())
    monkeypatch.setattr("app.services.categories.settings.SYNCDB_URL", "http://syncdb:8005")

    recorder = {}
    _patch_httpx(
        monkeypatch, recorder, resp=_FakeResp(json_data={"retargeted": 2, "mapping_ids": [11, 12]})
    )

    await service.revert_merge(55, "admin:1", MagicMock())

    # from — живая цель на момент отката (цель могла объединиться дальше),
    # to — туда же, куда ушли группы.
    assert recorder["json"] == {
        "from_category_id": 7, "to_category_id": 3, "mapping_ids": [11, 12],
    }
    # Отдельный адрес, а не лишнее поле в обычном retarget: импортёр прошлой
    # сборки выбросил бы поле молча и увёл бы все папки цели, включая чужие.
    assert recorder["url"].endswith("/import/category-mappings/retarget-back")
    # Тревогу снимает только успех: пессимистичный исход уже поставила
    # транзакция отката, и потерянная запись оставит строку чинимой.
    mock_repo.set_import_mappings_status.assert_awaited_once_with(55, "restored")


@pytest.mark.asyncio
async def test_revert_says_so_when_the_importer_did_not_answer(service, mock_repo, monkeypatch):
    """Откат применён, папки не вернулись — это обязано доехать до экрана.

    Вызов идёт по HTTP уже после коммита, так что он умеет не удаться сам по
    себе. Молчание здесь — то же тихое возвращение товаров в цель ближайшим
    импортом, только в узком окне, и отметку возврата ставить нельзя.
    """
    mock_repo.revert_merge = AsyncMock(return_value={
        "restored_to": 3, "source_id": 3, "product_group_ids": [1], "room_ids": [],
        "moved_from": 7, "import_mapping_ids": [11], "has_import_mapping_ids": True,
    })
    mock_repo.get_by_id = AsyncMock(return_value=None)
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())

    _patch_httpx(monkeypatch, {}, post_exc=RuntimeError("importer down"))

    result = await service.revert_merge(55, "admin:1", MagicMock())

    assert result["import_mappings"] == "failed"
    # Ничего дописывать не нужно: `failed` уже стоит с транзакции отката.
    mock_repo.set_import_mappings_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_revert_reports_unknown_mappings_to_the_screen(service, mock_repo, monkeypatch):
    mock_repo.revert_merge = AsyncMock(return_value={
        "restored_to": 3, "source_id": 3, "product_group_ids": [], "room_ids": [],
        "moved_from": 7, "import_mapping_ids": [], "has_import_mapping_ids": False,
    })
    mock_repo.get_by_id = AsyncMock(return_value=None)
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())

    result = await service.revert_merge(55, "admin:1", MagicMock())

    assert result["import_mappings"] == "unknown"


@pytest.mark.asyncio
async def test_revert_without_known_mappings_calls_nothing(service, mock_repo, monkeypatch):
    """Объединение старше миграции 177: возвращать нечего, гадать нельзя."""
    mock_repo.revert_merge = AsyncMock(return_value={
        "restored_to": 3, "source_id": 3, "product_group_ids": [], "room_ids": [],
        "moved_from": 7, "import_mapping_ids": [], "has_import_mapping_ids": False,
    })
    mock_repo.get_by_id = AsyncMock(return_value=None)
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())

    recorder = {}
    _patch_httpx(monkeypatch, recorder, resp=_FakeResp(json_data={}))

    result = await service.revert_merge(55, "admin:1", MagicMock())

    assert recorder == {}
    assert result["import_mappings"] == "unknown"


# --- Повтор неудавшегося возврата папок ---


def _pending_state(**overrides) -> dict:
    state = {
        "id": 55, "status": "reverted", "import_mappings_status": "failed",
        "import_mappings_target_id": 3, "import_mapping_ids": [11, 12], "moved_from": 7,
    }
    state.update(overrides)
    return state


@pytest.mark.asyncio
async def test_retry_moves_the_folders_and_closes_the_warning(service, mock_repo, monkeypatch):
    mock_repo.get_import_mappings_state = AsyncMock(return_value=_pending_state())
    recorder = {}
    _patch_httpx(monkeypatch, recorder, resp=_FakeResp(json_data={"retargeted": 2, "mapping_ids": [11, 12]}))

    assert await service.retry_import_mappings(55) == "restored"

    assert recorder["json"] == {"from_category_id": 7, "to_category_id": 3, "mapping_ids": [11, 12]}
    mock_repo.set_import_mappings_status.assert_awaited_once_with(55, "restored")


@pytest.mark.asyncio
async def test_retry_is_idempotent_for_folders_already_fixed_by_hand(
    service, mock_repo, monkeypatch
):
    """Папки перенацелили руками — вызов не двигает ничего и всё равно закрывает вопрос.

    Он сужен условием «пока смотрят на прежнюю цель», поэтому пустой ответ
    здесь значит «двигать уже нечего», а не «не получилось».
    """
    mock_repo.get_import_mappings_state = AsyncMock(return_value=_pending_state())
    _patch_httpx(monkeypatch, {}, resp=_FakeResp(json_data={"retargeted": 0, "mapping_ids": []}))

    assert await service.retry_import_mappings(55) == "restored"


@pytest.mark.asyncio
async def test_retry_reports_the_importer_still_being_down(service, mock_repo, monkeypatch):
    """Кнопку нажал человек: молча проглотить провал здесь нельзя."""
    mock_repo.get_import_mappings_state = AsyncMock(return_value=_pending_state())
    _patch_httpx(monkeypatch, {}, post_exc=RuntimeError("importer down"))

    with pytest.raises(ImporterUnavailable):
        await service.retry_import_mappings(55)

    mock_repo.set_import_mappings_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_retry_without_known_folders_just_marks_it_resolved(service, mock_repo, monkeypatch):
    """Списка папок нет — двигать нечем, остаётся снять предупреждение."""
    mock_repo.get_import_mappings_state = AsyncMock(
        return_value=_pending_state(import_mappings_status="unknown", import_mapping_ids=None)
    )
    recorder = {}
    _patch_httpx(monkeypatch, recorder, resp=_FakeResp(json_data={}))

    assert await service.retry_import_mappings(55) == "resolved"

    assert recorder == {}
    mock_repo.set_import_mappings_status.assert_awaited_once_with(55, "resolved")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "state",
    [
        _pending_state(status="active"),
        _pending_state(import_mappings_status="restored"),
        _pending_state(import_mappings_status=None),
    ],
    ids=["объединение живо", "папки уже вернулись", "исход не записан"],
)
async def test_retry_refuses_when_there_is_nothing_to_close(service, mock_repo, state):
    mock_repo.get_import_mappings_state = AsyncMock(return_value=state)

    with pytest.raises(CategoryCyclicReference):
        await service.retry_import_mappings(55)


@pytest.mark.asyncio
async def test_retry_refuses_an_unknown_merge(service, mock_repo):
    mock_repo.get_import_mappings_state = AsyncMock(return_value=None)

    with pytest.raises(CategoryNotFound):
        await service.retry_import_mappings(55)


@pytest.mark.asyncio
async def test_merge_resyncs_target_subtree_when_a_room_moved_over(
    service, mock_repo, monkeypatch
):
    """Привязка комнаты действует на поддерево, а ресинк цели — только на неё саму.

    Цель бывает разделом с подкатегориями: без этого её потомки остались бы со
    старыми room_ids и в комнату не попали до полной переиндексации.
    """
    mock_repo.merge_category = AsyncMock(return_value={
        "merge_id": 55, "product_group_ids": [1], "room_ids": [1, 4], "copied_room_ids": [1],
    })
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())
    monkeypatch.setattr("app.services.categories.delete_catalog_item", AsyncMock())
    monkeypatch.setattr("app.services.categories._retarget_import_mappings", AsyncMock(return_value=None))
    subtree = MagicMock(side_effect=lambda *a, **kw: _noop())
    monkeypatch.setattr("app.services.categories.resync_room_category_products", subtree)

    pool = MagicMock()
    await service.merge_category(source_id=3, target_id=7, actor="ai", pool=pool)

    subtree.assert_called_once_with(pool, [7])


@pytest.mark.asyncio
async def test_merge_without_copied_rooms_skips_subtree_resync(service, mock_repo, monkeypatch):
    """Привязка не переехала — поддерево цели трогать незачем."""
    mock_repo.merge_category = AsyncMock(return_value={
        "merge_id": 55, "product_group_ids": [1], "room_ids": [4], "copied_room_ids": [],
    })
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())
    monkeypatch.setattr("app.services.categories.delete_catalog_item", AsyncMock())
    monkeypatch.setattr("app.services.categories._retarget_import_mappings", AsyncMock(return_value=None))
    subtree = MagicMock(side_effect=lambda *a, **kw: _noop())
    monkeypatch.setattr("app.services.categories.resync_room_category_products", subtree)

    await service.merge_category(source_id=3, target_id=7, actor="ai", pool=MagicMock())

    subtree.assert_not_called()


@pytest.mark.asyncio
async def test_reject_and_create_runs_as_one_repo_call(service, mock_repo, monkeypatch):
    """Отклонение с созданием — одна транзакция репозитория, а не три вызова подряд.

    Пока сервис звал create, approve и reject_with_redirect по очереди, вставка
    шла раньше удаления, и назвать новую категорию именем отклонённой было
    нельзя. Порядок принадлежит репозиторию, сервис зовёт его одним методом и
    передаёт актора: в аудите до этого оседал `service` вместо админа.
    """
    mock_repo.reject_and_create = AsyncMock(
        return_value={
            "new_category": {"id": 900, "name": "Постеры", "parent_id": None, "is_verified": True},
            "product_group_ids": [1, 2],
            # Счёт для человека идёт по товарам, а не по карточкам: у карточки
            # может быть несколько вариантов, и «перенесли 2 товара» было бы
            # занижено. Поэтому репозиторий отдаёт оба списка.
            "product_ids": [10, 11],
        }
    )
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())
    monkeypatch.setattr("app.services.categories.upsert_catalog_item", AsyncMock())
    monkeypatch.setattr("app.services.categories.delete_catalog_item", AsyncMock())
    monkeypatch.setattr(
        "app.services.categories.category_to_doc", lambda d: {"id": f"cat_{d['id']}"}
    )

    result = await service.reject_and_create_category(
        category_id=42,
        name="Постеры",
        parent_id=None,
        sort_order=0,
        admin_user_id=6,
        pool=MagicMock(),
    )

    mock_repo.reject_and_create.assert_awaited_once()
    assert mock_repo.reject_and_create.await_args.kwargs["actor"] == "admin:6"
    mock_repo.create.assert_not_called()
    mock_repo.approve.assert_not_called()
    assert result["new_category"]["id"] == 900
    assert result["products_moved"] == 2


@pytest.mark.asyncio
async def test_merge_succeeds_when_importer_network_error(service, mock_repo, monkeypatch):
    """Сетевая ошибка importer'а не роняет мерж — результат возвращается, ошибка логируется."""
    import httpx

    mock_repo.merge_category = AsyncMock(return_value={"merge_id": 55, "product_group_ids": [1]})
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())
    monkeypatch.setattr("app.services.categories.delete_catalog_item", AsyncMock())
    warn = MagicMock()
    monkeypatch.setattr("app.services.categories.logger.warning", warn)

    recorder = {}
    _patch_httpx(monkeypatch, recorder, post_exc=httpx.ConnectError("connection refused"))

    result = await service.merge_category(source_id=3, target_id=7, actor="ai", pool=MagicMock())

    assert result["merge_id"] == 55
    assert recorder["called"] is True
    warn.assert_called_once()
    assert "Не удалось перенаправить" in warn.call_args.args[0]


@pytest.mark.asyncio
async def test_merge_succeeds_when_importer_non_2xx(service, mock_repo, monkeypatch):
    """Не-2xx ответ importer'а не роняет мерж и логируется."""
    import httpx

    mock_repo.merge_category = AsyncMock(return_value={"merge_id": 55, "product_group_ids": [1]})
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())
    monkeypatch.setattr("app.services.categories.delete_catalog_item", AsyncMock())
    warn = MagicMock()
    monkeypatch.setattr("app.services.categories.logger.warning", warn)

    http_error = httpx.HTTPStatusError("500", request=MagicMock(), response=MagicMock())
    recorder = {}
    _patch_httpx(monkeypatch, recorder, resp=_FakeResp(raise_exc=http_error))

    result = await service.merge_category(source_id=3, target_id=7, actor="ai", pool=MagicMock())

    assert result["merge_id"] == 55
    assert recorder["called"] is True
    warn.assert_called_once()
    assert "Не удалось перенаправить" in warn.call_args.args[0]


@pytest.mark.asyncio
async def test_merge_succeeds_when_importer_timeout(service, mock_repo, monkeypatch):
    """Таймаут importer'а не роняет мерж и логируется."""
    import httpx

    mock_repo.merge_category = AsyncMock(return_value={"merge_id": 55, "product_group_ids": [1]})
    monkeypatch.setattr("app.services.categories.resync_category_products", AsyncMock())
    monkeypatch.setattr("app.services.categories.delete_catalog_item", AsyncMock())
    warn = MagicMock()
    monkeypatch.setattr("app.services.categories.logger.warning", warn)

    recorder = {}
    _patch_httpx(monkeypatch, recorder, post_exc=httpx.TimeoutException("timed out"))

    result = await service.merge_category(source_id=3, target_id=7, actor="ai", pool=MagicMock())

    assert result["merge_id"] == 55
    assert recorder["called"] is True
    warn.assert_called_once()
    assert "Не удалось перенаправить" in warn.call_args.args[0]

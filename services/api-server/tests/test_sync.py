"""Тесты для точечных функций синхронизации в app/typesense/sync.py."""

import pytest

import app.typesense.sync as ts_sync


class _Documents:
    def __init__(
        self,
        *,
        raise_error: bool = False,
        num_updated: int = 3,
        exported_ids: tuple[str, ...] = (),
    ):
        self.raise_error = raise_error
        self.num_updated = num_updated
        self.exported_ids = exported_ids
        self.update_calls: list[tuple[dict, dict]] = []
        self.import_calls: list[tuple[list[dict], dict]] = []
        self.export_calls: list[dict] = []
        self.delete_calls: list[dict] = []

    def update(self, document, params):
        if self.raise_error:
            raise RuntimeError("Typesense недоступен")
        self.update_calls.append((document, params))
        return {"num_updated": self.num_updated}

    def import_(self, docs, params):
        if self.raise_error:
            raise RuntimeError("Typesense недоступен")
        self.import_calls.append((docs, params))
        return [{"success": True} for _ in docs]

    def export(self, params):
        """JSONL с id уже проиндексированных документов — как отдаёт Typesense."""
        self.export_calls.append(params)
        return "\n".join(f'{{"id":"{doc_id}"}}' for doc_id in self.exported_ids)

    def delete(self, params):
        self.delete_calls.append(params)
        return {"num_deleted": 0}


class _Pool:
    """Минимальный пул: возвращает заданные строки товаров компании."""

    def __init__(self, rows: list[dict] | None = None):
        self._rows = rows or []

    async def fetch(self, query, *args):
        return self._rows

    def acquire(self):
        # Выборки индекса идут через соединение: SET LOCAL jit = off.
        return _Conn(self)


class _Conn:
    def __init__(self, pool: "_Pool"):
        self._pool = pool
        self.executed: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def transaction(self):
        return self

    async def execute(self, query, *args):
        self.executed.append(query)

    async def fetch(self, query, *args):
        return await self._pool.fetch(query, *args)


class _Collection:
    def __init__(self, documents: _Documents):
        self.documents = documents


class _Collections:
    def __init__(self, documents: _Documents):
        self._collection = _Collection(documents)

    def __getitem__(self, name):
        assert name == "products"
        return self._collection


class _Client:
    def __init__(self, documents: _Documents):
        self.collections = _Collections(documents)


def test_feed_rank_forms_share_the_same_penalty():
    """Оконная и коррелированная формы обязаны считать штраф одинаково.

    Иначе порядок ленты зависел бы от того, каким путём товар попал в индекс:
    полный реиндекс и точечный синк разложили бы его по-разному.
    """
    assert ts_sync._FEED_RANK_PENALTY_SQL in ts_sync._FEED_RANK_WINDOW_SQL
    assert ts_sync._FEED_RANK_PENALTY_SQL in ts_sync._FEED_RANK_SQL


def test_correlated_feed_rank_handles_null_company():
    """Товары без компании: «=» дал бы NULL и ранг 1 каждому, PARTITION BY —
    одну общую группу. Сравнение обязано быть NULL-safe."""
    assert "IS NOT DISTINCT FROM" in ts_sync._FEED_RANK_SQL
    assert "pg2.company_id = pg.company_id" not in ts_sync._FEED_RANK_SQL


def test_company_scoped_queries_use_window_form():
    """Выборки по компании целиком должны считать позицию окном, а не
    коррелированным подзапросом — иначе O(N²) на каждый импорт каталога."""
    for query in (ts_sync._COMPANY_PRODUCTS_QUERY, ts_sync._COMPANY_FEED_RANK_QUERY):
        assert "ROW_NUMBER() OVER" in query
        assert "SELECT COUNT(*) + 1" not in query


def test_partial_feed_rank_query_stays_small():
    """Для долива сортировочных полей не нужны ни картинки, ни атрибуты."""
    query = ts_sync._COMPANY_FEED_RANK_QUERY
    assert "product_images" not in query
    assert "product_attributes" not in query


def test_partial_feed_rank_query_refreshes_room_ranks():
    """room_rank_* — производная feed_rank: пересчитывать его в одиночку нельзя,
    иначе смена приоритета компании не доедет до выдачи комнат."""
    assert "room_priorities" in ts_sync._COMPANY_FEED_RANK_QUERY


@pytest.mark.asyncio
async def test_update_company_priority_rank_sets_value(monkeypatch):
    documents = _Documents(num_updated=7401)
    monkeypatch.setattr(ts_sync, "get_typesense_client", lambda: _Client(documents))

    pool = _Pool([{"id": 10, "feed_rank": 1.1}, {"id": 11, "feed_rank": 2.2}])

    await ts_sync.update_company_priority_rank(pool, 62, 3)

    assert documents.update_calls == [
        ({"company_priority_rank": 3}, {"filter_by": "company_id:=62"})
    ]
    # feed_rank зависит от приоритета как множитель, поэтому доливается
    # отдельным частичным импортом — одним PATCH его не выставить.
    assert documents.import_calls == [
        (
            [{"id": "10", "feed_rank": 1.1}, {"id": "11", "feed_rank": 2.2}],
            {"action": "update"},
        )
    ]


@pytest.mark.asyncio
async def test_update_company_priority_rank_patches_room_ranks(monkeypatch):
    """Вместе с feed_rank доливается порядок товара в каждой его комнате."""
    documents = _Documents(num_updated=1)
    monkeypatch.setattr(ts_sync, "get_typesense_client", lambda: _Client(documents))

    pool = _Pool([{"id": 10, "feed_rank": 2.0, "room_priorities": {"1": 1, "4": 0}}])

    await ts_sync.update_company_priority_rank(pool, 62, 3)

    (patches, options), = documents.import_calls
    assert options == {"action": "update"}
    assert patches == [
        {"id": "10", "feed_rank": 2.0, "room_ids": [1, 4],
         "room_rank_1": 4.0, "room_rank_4": 2.0}
    ]


@pytest.mark.asyncio
async def test_update_company_priority_rank_clears_value(monkeypatch):
    """Компания выпала из кураторского списка — ранг снимается (None), не 0/сентинел."""
    documents = _Documents()
    monkeypatch.setattr(ts_sync, "get_typesense_client", lambda: _Client(documents))

    await ts_sync.update_company_priority_rank(_Pool(), 62, None)

    assert documents.update_calls == [
        ({"company_priority_rank": None}, {"filter_by": "company_id:=62"})
    ]


@pytest.mark.asyncio
async def test_update_company_priority_rank_swallows_typesense_error(monkeypatch):
    documents = _Documents(raise_error=True)
    monkeypatch.setattr(ts_sync, "get_typesense_client", lambda: _Client(documents))

    # Не должно бросить исключение наружу — как и соседние функции модуля.
    await ts_sync.update_company_priority_rank(_Pool(), 62, 3)


# ─── Подпись автора в video_posts ────────────────────────────────────────────


class _VideoCollections:
    def __init__(self, documents: _Documents):
        self._collection = _Collection(documents)

    def __getitem__(self, name):
        assert name == "video_posts"
        return self._collection


class _VideoClient:
    def __init__(self, documents: _Documents):
        self.collections = _VideoCollections(documents)


class _RowPool:
    """Пул, отдающий одну строку автора (fetchrow)."""

    def __init__(self, row: dict | None):
        self._row = row

    async def fetchrow(self, query, *args):
        return self._row


def test_video_post_query_resolves_author_by_type():
    """Два LEFT JOIN обязаны сверять author_type: id компании и id специалиста
    из разных последовательностей, без проверки типа ролик подписался бы
    именем чужого автора."""
    assert "v.author_type = 'company'" in ts_sync._VIDEO_POST_FROM_SQL
    assert "v.author_type = 'specialist'" in ts_sync._VIDEO_POST_FROM_SQL
    # Удалённый специалист не должен подписывать ролик своим именем.
    assert "s.deleted_at IS NULL" in ts_sync._VIDEO_POST_FROM_SQL


@pytest.mark.asyncio
async def test_resync_author_patches_by_filter(monkeypatch):
    """Один PATCH по фильтру, а не перебор роликов: подпись у всех одна."""
    documents = _Documents(num_updated=12)
    monkeypatch.setattr(ts_sync, "get_typesense_client", lambda: _VideoClient(documents))

    pool = _RowPool({
        "author_type": "company",
        "company_name": "Ромашка",
        "company_logo_thumbnail": "https://s3/logo_thumb512.webp",
        "company_logo": "https://s3/logo.png",
    })

    await ts_sync.resync_author_video_posts(pool, "company", 62)

    assert documents.update_calls == [
        (
            {"author_name": "Ромашка",
             "author_avatar_url": "https://s3/logo_thumb512.webp"},
            {"filter_by": "author_type:=company && author_id:=62"},
        )
    ]
    # Именно частичный PATCH: полный upsert затёр бы progress_percent,
    # который прямо сейчас пишет heartbeat идущего транскода.
    assert documents.import_calls == []


@pytest.mark.asyncio
async def test_resync_author_ignores_admin(monkeypatch):
    """Подпись админского ролика — константа конфига, ресинкать нечего."""
    documents = _Documents()
    monkeypatch.setattr(ts_sync, "get_typesense_client", lambda: _VideoClient(documents))

    await ts_sync.resync_author_video_posts(_RowPool(None), "admin", 1)

    assert documents.update_calls == []


@pytest.mark.asyncio
async def test_resync_author_swallows_typesense_error(monkeypatch):
    documents = _Documents(raise_error=True)
    monkeypatch.setattr(ts_sync, "get_typesense_client", lambda: _VideoClient(documents))

    pool = _RowPool({"author_type": "specialist", "specialist_name": "Иван"})
    # Fire-and-forget: недоступный Typesense не должен ронять правку профиля.
    await ts_sync.resync_author_video_posts(pool, "specialist", 9)


@pytest.mark.asyncio
async def test_resync_company_products_indexes_rows(monkeypatch):
    """Ресинк компании обязан реально дойти до Typesense.

    Регрессия: bulk-клиент и json вызывались в _resync_products без импорта,
    NameError гасился широким except — каталог компании не попадал в индекс,
    а наружу шла одна строка WARNING (карточка фида при этом «ok»).
    """
    documents = _Documents(exported_ids=("34285",))
    monkeypatch.setattr(ts_sync, "get_typesense_bulk_client", lambda: _Client(documents))

    pool = _Pool([{
        "id": 34285,
        "name": "M811",
        "price": 60080,
        "old_price": None,
        "is_published": True,
        "is_custom": False,
        "created_at": None,
        "category_id": 38,
        "category_name": "Входные двери",
        "company_id": 70,
        "is_verified": True,
        "comp_is_published": True,
        "category_is_verified": True,
    }])

    await ts_sync.resync_company_products(pool, 70)

    (docs, options), = documents.import_calls
    assert options == {"action": "upsert"}
    assert docs[0]["id"] == "34285"
    assert docs[0]["is_public"] is True
    # Диффом: то, что залито, лишним не считается и не удаляется.
    assert documents.export_calls == [
        {"filter_by": "company_id:=70", "include_fields": "id"}
    ]
    assert documents.delete_calls == []


# ─── Ресинк категории и поддерева ────────────────────────────────────────────


def _product_row(product_id: int, category_id: int) -> dict:
    return {
        "id": product_id,
        "name": "Потолочная люстра 70154/8 хром",
        "price": 18900,
        "old_price": None,
        "is_published": True,
        "is_custom": False,
        "created_at": None,
        "category_id": category_id,
        "category_name": "Люстры и подвесные светильники",
        "company_id": 16,
        "is_verified": True,
        "comp_is_published": True,
        "category_is_verified": True,
    }


def _request_client_forbidden():
    """Массовые ресинки не должны идти через request-path клиент (таймаут 5 с)."""
    raise AssertionError("массовый ресинк взял request-path клиент")


@pytest.mark.asyncio
async def test_resync_category_products_upserts_before_deleting_the_diff(monkeypatch):
    """Цель объединения: сначала заливка, удаляется только то, чего нет в выборке.

    Регрессия 2026-09-13: delete по фильтру шёл первым и под 5-секундным
    таймаутом обрывал функцию до заливки — у целей объединений в выдаче
    оставалось 0 товаров.
    """
    documents = _Documents(exported_ids=("101", "999"))
    monkeypatch.setattr(ts_sync, "get_typesense_bulk_client", lambda: _Client(documents))
    monkeypatch.setattr(ts_sync, "get_typesense_client", _request_client_forbidden)

    await ts_sync.resync_category_products(_Pool([_product_row(101, 260)]), 260)

    (docs, options), = documents.import_calls
    assert options == {"action": "upsert"}
    assert [d["id"] for d in docs] == ["101"]
    assert documents.export_calls == [
        {"filter_by": "category_id:=260", "include_fields": "id"}
    ]
    # Товар 999 ушёл из категории — его документ лишний; залитый 101 не трогается.
    assert documents.delete_calls == [{"filter_by": "id:[999]"}]


@pytest.mark.asyncio
async def test_resync_category_products_keeps_index_when_import_fails(monkeypatch):
    """Не залилось — ничего не удаляем: пусть лучше повисит старый документ."""
    documents = _Documents(raise_error=True, exported_ids=("101",))
    monkeypatch.setattr(ts_sync, "get_typesense_bulk_client", lambda: _Client(documents))

    await ts_sync.resync_category_products(_Pool([_product_row(101, 260)]), 260)

    assert documents.export_calls == []
    assert documents.delete_calls == []


@pytest.mark.asyncio
async def test_resync_room_category_products_uses_bulk_client(monkeypatch):
    """Поддерево бывает целой веткой каталога — только bulk-клиент, без удалений."""
    documents = _Documents()
    monkeypatch.setattr(ts_sync, "get_typesense_bulk_client", lambda: _Client(documents))
    monkeypatch.setattr(ts_sync, "get_typesense_client", _request_client_forbidden)

    await ts_sync.resync_room_category_products(_Pool([_product_row(101, 260)]), [7])

    (docs, options), = documents.import_calls
    assert options == {"action": "upsert"}
    assert [d["id"] for d in docs] == ["101"]
    assert documents.delete_calls == []



# ─── Переиндексация после импорта ────────────────────────────────────────────


class _CountPool(_Pool):
    def __init__(self, rows=None, catalog=0, fail=False):
        super().__init__(rows)
        self.catalog = catalog
        self.fail = fail
        self.fetch_args: list[tuple] = []

    async def fetchval(self, query, *args):
        return self.catalog

    async def fetch(self, query, *args):
        if self.fail:
            raise RuntimeError("БД недоступна")
        self.fetch_args.append(args)
        return self._rows


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changed", "catalog", "full", "expected"),
    [
        (0, 1000, False, "none"),
        (1, 1000, False, "targeted"),
        (800, 1000, False, "targeted"),
        (801, 1000, False, "full"),
        (0, 1000, True, "full"),
        # Товары есть, а живых в каталоге ноль — удалено всё, быстрее целиком.
        (3, 0, False, "full"),
    ],
)
async def test_plan_company_products_reindex(changed, catalog, full, expected):
    pool = _CountPool(catalog=catalog)
    mode = await ts_sync.plan_company_products_reindex(pool, 7, changed, full=full)
    assert mode == expected


@pytest.mark.asyncio
async def test_reindex_ids_upserts_live_and_removes_the_rest(monkeypatch):
    documents = _Documents()
    monkeypatch.setattr(ts_sync, "get_typesense_bulk_client", lambda: _Client(documents))
    monkeypatch.setattr(ts_sync, "product_to_doc", lambda r: {"id": str(r["id"])})
    pool = _CountPool([{"id": 10}, {"id": 12}])

    await ts_sync.reindex_company_product_ids(pool, 7, [12, 10, 11, 10])

    # Вторая выборка — интерьеры с этими товарами: их число товаров пересчитывается.
    assert pool.fetch_args == [(7, [10, 11, 12]), ([10, 11, 12],)]
    (docs, options), = documents.import_calls
    assert [d["id"] for d in docs] == ["10", "12"]
    assert options == {"action": "upsert"}
    # 11 в БД нет — удалён; снимается только в своей компании.
    assert documents.delete_calls == [{"filter_by": "id:[11] && company_id:=7"}]


@pytest.mark.asyncio
async def test_reindex_ids_deletes_nothing_when_the_read_failed(monkeypatch):
    """Непрочитанный товар неотличим от удалённого — снимать нельзя ничего."""
    documents = _Documents()
    monkeypatch.setattr(ts_sync, "get_typesense_bulk_client", lambda: _Client(documents))

    await ts_sync.reindex_company_product_ids(_CountPool(fail=True), 7, [10, 11])

    assert documents.import_calls == []
    assert documents.delete_calls == []


@pytest.mark.asyncio
async def test_reindex_ids_reads_in_chunks(monkeypatch):
    documents = _Documents()
    monkeypatch.setattr(ts_sync, "get_typesense_bulk_client", lambda: _Client(documents))
    monkeypatch.setattr(ts_sync, "_REINDEX_IDS_CHUNK", 2)
    pool = _CountPool([])

    await ts_sync.reindex_company_product_ids(pool, 7, [1, 2, 3])

    assert pool.fetch_args == [(7, [1, 2]), (7, [3]), ([1, 2, 3],)]


@pytest.mark.asyncio
async def test_product_rows_are_read_without_jit():
    pool = _Pool([{"id": 1}])
    conns: list[_Conn] = []
    original = pool.acquire

    def acquire():
        conn = original()
        conns.append(conn)
        return conn

    pool.acquire = acquire
    rows = await ts_sync._fetch_product_rows(pool, "SELECT 1")

    assert rows == [{"id": 1}]
    assert conns[0].executed == ["SET LOCAL jit = off"]



@pytest.mark.asyncio
@pytest.mark.parametrize("rerank", [False, True])
async def test_reindex_ids_reranks_the_company_only_when_asked(monkeypatch, rerank):
    documents = _Documents()
    monkeypatch.setattr(ts_sync, "get_typesense_bulk_client", lambda: _Client(documents))
    monkeypatch.setattr(ts_sync, "product_to_doc", lambda r: {"id": str(r["id"])})
    refreshed: list[int] = []

    async def refresh(pool, company_id):
        refreshed.append(company_id)

    monkeypatch.setattr(ts_sync, "_refresh_company_feed_rank", refresh)

    await ts_sync.reindex_company_product_ids(_CountPool([{"id": 1}]), 7, [1], rerank=rerank)

    assert refreshed == ([7] if rerank else [])


@pytest.mark.asyncio
async def test_rerank_runs_even_when_the_documents_failed(monkeypatch):
    """Сбой заливки документов не оставляет ранги компании сдвинутыми."""
    monkeypatch.setattr(ts_sync, "get_typesense_bulk_client", lambda: _Client(_Documents()))
    refreshed: list[int] = []

    async def refresh(pool, company_id):
        refreshed.append(company_id)
        raise RuntimeError("Typesense недоступен")

    monkeypatch.setattr(ts_sync, "_refresh_company_feed_rank", refresh)

    await ts_sync.reindex_company_product_ids(_CountPool(fail=True), 7, [1], rerank=True)

    assert refreshed == [7]

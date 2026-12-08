"""Раскладка товаров папки по полкам (repositories/services category_placement)."""
import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.repositories.category_placement import CategoryPlacementRepository
from app.services import category_suggestions as cs
from app.services.category_placement import CategoryPlacementService
from app.utils.category_paths import category_paths

pytestmark = pytest.mark.asyncio

ROWS = [
    {"id": 7, "name": "Освещение", "parent_id": None},
    {"id": 8, "name": "Декор", "parent_id": None},
    {"id": 51, "name": "Настольные лампы", "parent_id": 7},
    {"id": 67, "name": "Вазы и кашпо", "parent_id": 8},
    {"id": 481, "name": "Шкатулки", "parent_id": 8},
]

GROUPS = [
    {"group_id": 1, "category_id": 8, "category_source": "import", "name": "Ваза «Флора»",
     "thumbnail_url": "t1", "products": 1},
    {"group_id": 2, "category_id": 8, "category_source": "import", "name": "Шкатулка «Лофт»",
     "thumbnail_url": None, "products": 1},
    {"group_id": 3, "category_id": 8, "category_source": "import", "name": "Ночник «Зайчик»",
     "thumbnail_url": None, "products": 1},
    {"group_id": 4, "category_id": 67, "category_source": "manual", "name": "Ваза «Альба»",
     "thumbnail_url": None, "products": 2},
]


def _service(groups=GROUPS, cached=None):
    repo = MagicMock()
    repo.folder_groups = AsyncMock(return_value=groups)
    repo.leaf_product_names = AsyncMock(
        return_value=[{"category_id": 67, "name": "Ваза MODERN"}, {"category_id": 67, "name": "Ваза TUBINI"}]
    )
    category_repo = MagicMock()
    category_repo.get_all = AsyncMock(return_value=ROWS)
    redis = MagicMock()
    redis.get = AsyncMock(return_value=cached)
    redis.set = AsyncMock()
    pool = MagicMock()
    return CategoryPlacementService(repo, category_repo, redis, pool), repo, category_repo, redis, pool


def _pool_with_conn(conn):
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)
    return pool


# ─── Пути категорий ───────────────────────────────────────────────────────────


async def test_category_paths_builds_full_paths_and_survives_cycles():
    assert category_paths(ROWS)[67] == "Декор / Вазы и кашпо"
    broken = [{"id": 1, "name": "A", "parent_id": 2}, {"id": 2, "name": "B", "parent_id": 1}]
    assert set(category_paths(broken)) == {1, 2}


# ─── Обзор папки ──────────────────────────────────────────────────────────────


async def test_overview_groups_waiting_products_by_suggested_shelf():
    service, repo, _, redis, _ = _service()

    result = await service.overview(41, "декор", "Декор", 8, None)

    repo.folder_groups.assert_awaited_once_with(41, "декор")
    assert result["folder"] == {
        "source_path_raw": "Декор", "source_path_norm": "декор",
        "target": {"id": 8, "path": "Декор", "is_leaf": False},
    }
    assert result["section"] == {"id": 8, "path": "Декор", "is_leaf": False}
    assert [s["category"]["id"] for s in result["suggestions"]] == [67, 481]
    assert result["suggestions"][0]["groups"] == [
        {"group_id": 1, "name": "Ваза «Флора»", "thumbnail": "t1", "products": 1, "matched": ["ваза"]}
    ]
    assert [g["group_id"] for g in result["unsuggested"]] == [3]
    assert result["placed"] == [{"category": {"id": 67, "path": "Декор / Вазы и кашпо"}, "groups": 1}]
    assert result["totals"] == {
        "groups": 4, "products": 5, "in_section": 3, "waiting": 3, "manual": 1, "following": 3,
    }
    # Знание о ветке — только из листьев раздела, не из самого узла.
    repo.leaf_product_names.assert_awaited_once()
    assert sorted(repo.leaf_product_names.await_args.args[0]) == [67, 481]
    key, value = redis.set.await_args.args
    assert key == "placement:branch:8"
    assert redis.set.await_args.kwargs == {"ex": 600}
    assert json.loads(value)["size"]


async def test_overview_uses_cached_branch_knowledge():
    knowledge = cs.build_knowledge({67: "Вазы и кашпо", 481: "Шкатулки"}, [(67, "Ваза")])
    service, repo, _, _, _ = _service(cached=json.dumps(knowledge.to_json()))

    result = await service.overview(41, "декор", "Декор", 8, None)

    repo.leaf_product_names.assert_not_awaited()
    assert result["suggestions"]


async def test_overview_for_a_leaf_folder_has_nothing_to_place():
    groups = [dict(GROUPS[3], category_source="import")]
    service, repo, _, _, _ = _service(groups=groups)

    result = await service.overview(41, "ваза", "Ваза", 67, None)

    assert result["section"]["is_leaf"] is True
    assert result["suggestions"] == []
    assert result["unsuggested"] == []
    assert result["totals"]["waiting"] == 0
    repo.leaf_product_names.assert_not_awaited()


async def test_overview_counts_suggestions_for_a_section_not_saved_yet():
    """Папка ещё в очереди: товары без категории, раздел выбран в шторке."""
    groups = [dict(g, category_id=None) for g in GROUPS[:3]]
    service, _, _, _, _ = _service(groups=groups)

    result = await service.overview(41, "декор", "Декор", None, 8)

    assert result["folder"]["target"] is None
    assert result["totals"]["in_section"] == 0
    assert result["totals"]["waiting"] == 3
    assert sum(len(s["groups"]) for s in result["suggestions"]) == 2


# ─── Раскладка ────────────────────────────────────────────────────────────────


async def test_place_moves_owned_groups_and_resyncs():
    service, repo, category_repo, _, pool = _service()
    category_repo.get_by_id = AsyncMock(return_value={"id": 67, "is_verified": True})
    repo.place = AsyncMock(return_value=[1, 2])

    with patch("app.services.category_placement.resync_product_groups", new=AsyncMock()) as resync:
        result = await service.place(41, [1, 2, 2], 67)
        await asyncio.sleep(0)

    repo.place.assert_awaited_once_with(41, [1, 2], 67)
    assert result == {"moved": 2, "category": {"id": 67, "path": "Декор / Вазы и кашпо"}}
    resync.assert_awaited_once_with(pool, [1, 2])


async def test_place_refuses_foreign_groups():
    service, repo, category_repo, _, _ = _service()
    category_repo.get_by_id = AsyncMock(return_value={"id": 67, "is_verified": True})
    repo.place = AsyncMock(return_value=None)

    with patch("app.services.category_placement.resync_product_groups", new=AsyncMock()) as resync:
        with pytest.raises(HTTPException) as caught:
            await service.place(41, [1, 999], 67)

    assert caught.value.status_code == 404
    resync.assert_not_awaited()


@pytest.mark.parametrize(
    ("category", "merge_state", "status", "fragment"),
    [
        (None, None, 404, "не найдена"),
        (None, {"merged_into_id": 260}, 400, "260"),
        ({"id": 67, "is_verified": False}, None, 400, "не проверена"),
    ],
)
async def test_place_refuses_bad_shelves(category, merge_state, status, fragment):
    service, repo, category_repo, _, _ = _service()
    category_repo.get_by_id = AsyncMock(return_value=category)
    category_repo.get_merge_state = AsyncMock(return_value=merge_state)
    repo.place = AsyncMock()

    with pytest.raises(HTTPException) as caught:
        await service.place(41, [1], 67)

    assert caught.value.status_code == status
    assert fragment in caught.value.detail
    repo.place.assert_not_awaited()


async def test_follow_folder_puts_groups_back_under_their_folder_target():
    service, repo, _, _, _ = _service()
    repo.group_folders = AsyncMock(
        return_value=[{"id": 1, "source_category_norm": "декор"}, {"id": 2, "source_category_norm": "старая"}]
    )
    repo.follow = AsyncMock(return_value=[1, 2])

    with patch("app.services.category_placement.resync_product_groups", new=AsyncMock()):
        result = await service.follow_folder(41, [1, 2], {"декор": 8})

    repo.follow.assert_awaited_once_with(41, [(1, 8), (2, None)])
    assert result == {"moved": 2, "category": None}


async def test_follow_folder_refuses_group_without_folder():
    """Без папки «брать из выгрузки» снимало категорию — теперь отказ."""
    service, repo, _, _, _ = _service()
    repo.group_folders = AsyncMock(
        return_value=[{"id": 1, "source_category_norm": "декор"}, {"id": 2, "source_category_norm": None}]
    )
    repo.follow = AsyncMock()

    with pytest.raises(HTTPException) as caught:
        await service.follow_folder(41, [1, 2], {"декор": 8})

    assert caught.value.status_code == 400
    assert "нет папки" in caught.value.detail
    repo.follow.assert_not_awaited()


async def test_follow_folder_refuses_foreign_groups():
    service, repo, _, _, _ = _service()
    repo.group_folders = AsyncMock(return_value=[{"id": 1, "source_category_norm": "декор"}])
    repo.follow = AsyncMock()

    with pytest.raises(HTTPException) as caught:
        await service.follow_folder(41, [1, 2], {"декор": 8})

    assert caught.value.status_code == 404
    repo.follow.assert_not_awaited()


async def test_summary_lists_folders_with_products_left_in_sections():
    service, repo, _, _, _ = _service()
    repo.section_summary = AsyncMock(
        return_value=[{"source_category_norm": "декор", "category_id": 8, "groups": 11, "products": 12}]
    )

    result = await service.summary(41)

    repo.section_summary.assert_awaited_once_with(41, [7, 8])
    assert result == [
        {"source_path_norm": "декор", "category": {"id": 8, "path": "Декор"}, "groups": 11, "products": 12}
    ]


# ─── SQL ──────────────────────────────────────────────────────────────────────


async def test_repo_place_checks_ownership_before_writing_manual_flag():
    conn = MagicMock()
    conn.fetchval = AsyncMock(return_value=2)
    conn.fetch = AsyncMock(return_value=[{"id": 1}, {"id": 2}])

    ids = await CategoryPlacementRepository(_pool_with_conn(conn)).place(41, [1, 2], 67)

    assert ids == [1, 2]
    owned_sql, *owned_args = conn.fetchval.await_args.args
    assert "company_id = $1" in owned_sql and "deleted_at IS NULL" in owned_sql
    assert owned_args == [41, [1, 2]]
    update_sql, *update_args = conn.fetch.await_args.args
    assert "category_source = 'manual'" in update_sql
    assert update_args == [41, [1, 2], 67]


async def test_repo_place_writes_nothing_when_a_group_is_foreign():
    conn = MagicMock()
    conn.fetchval = AsyncMock(return_value=1)
    conn.fetch = AsyncMock()

    assert await CategoryPlacementRepository(_pool_with_conn(conn)).place(41, [1, 999], 67) is None
    conn.fetch.assert_not_awaited()


async def test_repo_follow_sets_import_flag_and_live_target():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[{"id": 1}, {"id": 2}])

    ids = await CategoryPlacementRepository(pool).follow(41, [(1, 8), (2, None)])

    assert ids == [1, 2]
    sql, *args = pool.fetch.await_args.args
    assert "category_source = 'import'" in sql
    assert "mydb.live_category_id(a.target)" in sql
    assert args == [41, [1, 2], [8, None]]


async def test_repo_follow_with_nothing_to_do_skips_the_query():
    pool = MagicMock()
    pool.fetch = AsyncMock()
    assert await CategoryPlacementRepository(pool).follow(41, []) == []
    pool.fetch.assert_not_awaited()


async def test_repo_folder_groups_is_scoped_to_company_folder_and_live_products():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[{"group_id": 1}])

    assert await CategoryPlacementRepository(pool).folder_groups(41, "декор") == [{"group_id": 1}]
    sql, *args = pool.fetch.await_args.args
    assert "pg.company_id = $1" in sql
    assert "pg.source_category_norm = $2" in sql
    assert "p.deleted_at IS NULL" in sql
    assert args == [41, "декор"]


async def test_repo_section_summary_counts_only_given_sections():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])
    await CategoryPlacementRepository(pool).section_summary(41, [7, 8])
    sql, *args = pool.fetch.await_args.args
    assert "pg.category_id = ANY($2::int[])" in sql
    assert args == [41, [7, 8]]

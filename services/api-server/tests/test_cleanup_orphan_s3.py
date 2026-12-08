import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from scripts import cleanup_orphan_s3 as m

ENDPOINT = "https://storage.yandexcloud.net"
BUCKET = "blagoustroymediadev"
URL = f"{ENDPOINT}/{BUCKET}/"
NOW = datetime(2026, 9, 11, 12, tzinfo=UTC)
IDENTITY = {"system_identifier": "7400000000000000001", "database": "buildshop_db", "role": "x"}


def obj(key: str, age: timedelta = timedelta(days=3)) -> m.S3Object:
    return m.S3Object(key, 10, NOW - age)


def refs_of(*texts: str) -> m.References:
    refs = m.References()
    patterns = m.url_patterns(ENDPOINT)
    for text in texts:
        refs.add(text, BUCKET, patterns, "mydb.t.c")
    return refs


# --- ссылки ------------------------------------------------------------------

def test_original_and_thumbnails_share_stem():
    assert m.stem_of("products/abc.jpg") == "products/abc"
    assert m.stem_of("products/abc_thumb512.webp") == "products/abc"
    assert m.stem_of("products/abc_thumb.webp") == "products/abc"
    assert m.stem_of("video-posts/5/hls/master") == "video-posts/5/hls/master"


def test_extracts_path_and_virtual_hosted_urls():
    refs = refs_of(
        '{"image_url": "' + URL + 'products/a.jpg"}',
        f"https://{BUCKET}.storage.yandexcloud.net/articles/b.png",
    )
    assert refs.keys == {"products/a.jpg", "articles/b.png"}


def test_trailing_punctuation_and_query_are_not_part_of_key():
    refs = refs_of(f"Смотрите {URL}articles/c.jpg. И ещё {URL}articles/d.jpg?v=2")
    assert refs.keys == {"articles/c.jpg", "articles/d.jpg"}


def test_other_bucket_is_counted_but_not_referenced():
    refs = refs_of(f"{ENDPOINT}/blagoustroymedia/products/a.jpg")
    assert refs.keys == set()
    assert refs.per_bucket == {"blagoustroymedia": 1}


# --- классификация -----------------------------------------------------------

def test_classify():
    refs = refs_of(URL + "products/live.jpg")
    objects = [
        obj("products/live.jpg"),
        obj("products/live_thumb512.webp"),       # превью живого оригинала
        obj("products/dead.jpg"),
        obj("products/fresh.jpg", timedelta(hours=2)),
        obj("_meta/db-binding.json"),
        obj("basebackups_005/wal.br"),            # чужой префикс — не наш
        obj("video-posts/7/hls/seg_001.ts"),      # живое видео
        obj("video-posts/8/poster_720.webp"),     # удалённое видео
        obj("video-posts/9/upload/original.mp4"),
    ]
    cls = m.classify(objects, refs.stems, {7}, NOW)
    assert {o.key for o in cls.alive} == {
        "products/live.jpg", "products/live_thumb512.webp", "video-posts/7/hls/seg_001.ts"}
    assert {o.key for o in cls.orphans} == {"products/dead.jpg", "video-posts/8/poster_720.webp"}
    assert {o.key for o in cls.young} == {"products/fresh.jpg"}
    assert {o.key for o in cls.unknown} == {"_meta/db-binding.json", "basebackups_005/wal.br"}
    assert {o.key for o in cls.staging} == {"video-posts/9/upload/original.mp4"}


# --- сверка базы и бакета ----------------------------------------------------

def _healthy(n_live: int = 50, n_dead: int = 1):
    live = [f"products/l{i}.jpg" for i in range(n_live)]
    refs = refs_of(*(URL + k for k in live))
    objects = [obj(k) for k in live] + [obj(f"products/d{i}.jpg") for i in range(n_dead)]
    cls = m.classify(objects, refs.stems, set(), NOW)
    return refs, objects, cls


def test_healthy_pair_passes():
    refs, objects, cls = _healthy()
    assert m.content_problems(refs, BUCKET, {o.key for o in objects}, cls) == []


def test_no_references_refuses():
    _, objects, _ = _healthy()
    refs = m.References()
    cls = m.classify(objects, refs.stems, set(), NOW)
    problems = m.content_problems(refs, BUCKET, {o.key for o in objects}, cls)
    assert "нет ни одной ссылки" in problems[0]


def test_prod_dump_against_dev_bucket_refuses():
    refs, objects, cls = _healthy()
    for i in range(100):
        refs.add(f"{ENDPOINT}/blagoustroymedia/products/p{i}.jpg", BUCKET,
                 m.url_patterns(ENDPOINT), "mydb.t.c")
    problems = m.content_problems(refs, BUCKET, {o.key for o in objects}, cls)
    assert any("blagoustroymedia" in p for p in problems)


def test_dangling_references_refuse():
    refs, objects, _ = _healthy()
    refs = refs_of(*(URL + f"products/l{i}.jpg" for i in range(50)),
                   *(URL + f"products/missing{i}.jpg" for i in range(5)))
    cls = m.classify(objects, refs.stems, set(), NOW)
    problems = m.content_problems(refs, BUCKET, {o.key for o in objects}, cls)
    assert any("не находят объекта" in p for p in problems)


def test_stale_database_refuses():
    refs, objects, _ = _healthy(n_dead=0)
    # в бакете полно файлов новее всего, на что ссылается база: база — старый дамп
    newer = [obj(f"products/new{i}.jpg", timedelta(days=2)) for i in range(3)]
    objects = [obj(o.key, timedelta(days=20)) for o in objects] + newer
    cls = m.classify(objects, refs.stems, set(), NOW)
    problems = m.content_problems(refs, BUCKET, {o.key for o in objects}, cls)
    assert any("устаревшую копию" in p for p in problems)


def test_orphan_ratio_refuses_unless_raised_explicitly():
    refs, objects, cls = _healthy(n_live=50, n_dead=20)
    listed = {o.key for o in objects}
    assert any("сирот" in p for p in m.content_problems(refs, BUCKET, listed, cls))
    assert m.content_problems(refs, BUCKET, listed, cls, max_orphan_ratio=0.5) == []


def test_binding_marker():
    good = {"bucket": BUCKET, "fingerprint": m.fingerprint(IDENTITY)}
    assert m.binding_problems(good, IDENTITY, BUCKET) == []
    assert "нет маркера" in m.binding_problems(None, IDENTITY, BUCKET)[0]
    dump = {**IDENTITY, "system_identifier": "7400000000000000999"}
    assert any("другой кластер" in p for p in m.binding_problems(good, dump, BUCKET))
    assert m.binding_problems(good, IDENTITY, "blagoustroymedia")


def test_marker_does_not_expose_identity():
    assert IDENTITY["system_identifier"] not in m.fingerprint(IDENTITY)


# --- скан БД -----------------------------------------------------------------

def _col(schema, tbl, col, readable=True):
    return {"schema": schema, "tbl": tbl, "col": col, "readable": readable}


@pytest.mark.asyncio
async def test_unreadable_table_refuses():
    conn = AsyncMock()
    conn.fetch.return_value = [_col("mydb", "products", "name"),
                               _col("support", "secret", "body", readable=False)]
    with pytest.raises(SystemExit, match="support.secret"):
        await m.collect_references(conn, BUCKET, ENDPOINT)


@pytest.mark.asyncio
async def test_catalog_import_is_excluded_on_purpose():
    conn = AsyncMock()
    conn.fetch.side_effect = [
        [_col("catalog_import", "jobs", "payload", readable=False),
         _col("mydb", "product_images", "url")],
        [{"v": URL + "products/a.jpg"}],
    ]
    refs = await m.collect_references(conn, BUCKET, ENDPOINT)
    assert refs.keys == {"products/a.jpg"}
    assert conn.fetch.await_count == 2  # по нечитаемой таблице запроса нет


# --- удаление ----------------------------------------------------------------

def _scan(orphans):
    cls = m.Classification(orphans=orphans)
    return m.Scan(IDENTITY, m.References(), orphans, cls, None, "Enabled")


@pytest.mark.asyncio
async def test_apply_rechecks_references_and_writes_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "confirm", lambda *a: None)
    conn = AsyncMock()
    conn.fetch.side_effect = [
        [_col("mydb", "product_images", "url")],
        [{"v": URL + "products/b.jpg"}],   # b ожил между сканом и удалением
        [],                                 # живых видео нет
    ]
    s3c = AsyncMock()
    s3c.delete_objects.return_value = {
        "Deleted": [{"Key": "products/a.jpg", "DeleteMarkerVersionId": "v1"}]}

    await m.apply(conn, s3c, _scan([obj("products/a.jpg"), obj("products/b.jpg")]),
                  BUCKET, expect=2, out_dir=tmp_path)

    sent = s3c.delete_objects.await_args.kwargs["Delete"]["Objects"]
    assert sent == [{"Key": "products/a.jpg"}]
    manifest = next(tmp_path.glob("deleted-*.jsonl")).read_text(encoding="utf-8").splitlines()
    assert json.loads(manifest[0])["bucket"] == BUCKET
    assert json.loads(manifest[1]) == {
        "key": "products/a.jpg", "delete_marker_version_id": "v1", "size": 10,
        "last_modified": (NOW - timedelta(days=3)).isoformat()}


@pytest.mark.asyncio
async def test_apply_refuses_when_more_orphans_than_expected(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "confirm", lambda *a: None)
    s3c = AsyncMock()
    with pytest.raises(SystemExit, match="--expect 1"):
        await m.apply(AsyncMock(), s3c, _scan([obj("products/a.jpg"), obj("products/b.jpg")]),
                      BUCKET, expect=1, out_dir=tmp_path)
    s3c.delete_objects.assert_not_awaited()


@pytest.mark.asyncio
async def test_restore_refuses_manifest_of_other_bucket(tmp_path):
    manifest = tmp_path / "deleted.jsonl"
    manifest.write_text(json.dumps({"bucket": "blagoustroymedia"}) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="blagoustroymedia"):
        await m.restore(AsyncMock(), BUCKET, manifest)


# --- CLI ---------------------------------------------------------------------

@pytest.mark.parametrize("flag", ["--dsn", "--bucket"])
def test_no_way_to_pick_database_or_bucket_by_hand(flag):
    with pytest.raises(SystemExit):
        m.build_parser().parse_args([flag, "x"])


def test_apply_and_bind_are_exclusive():
    with pytest.raises(SystemExit):
        m.build_parser().parse_args(["--apply", "--bind"])

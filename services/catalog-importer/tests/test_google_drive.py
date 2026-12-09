import hashlib
import json
import re
from types import SimpleNamespace

import httpx
import pytest

from catalog_importer.services.google_drive import (
    GoogleDriveClient,
    GoogleDriveError,
    GoogleDriveLimits,
    GoogleDriveRejected,
    GoogleDriveRetriable,
    GoogleDriveSnapshotChanged,
    parse_google_drive_folder_url,
)

pytestmark = pytest.mark.asyncio

_ROOT_ID = "root-folder"
_ROOT_URL = f"https://drive.google.com/drive/folders/{_ROOT_ID}?usp=drive_link"
_FOLDER_MIME = "application/vnd.google-apps.folder"


def _file(file_id: str, name: str, body: bytes, mime_type: str) -> dict:
    return {
        "id": file_id,
        "name": name,
        "mimeType": mime_type,
        "size": str(len(body)),
        "md5Checksum": hashlib.md5(body, usedforsecurity=False).hexdigest(),
        "modifiedTime": "2026-08-19T10:00:00Z",
    }


def _folder(file_id: str, name: str) -> dict:
    return {"id": file_id, "name": name, "mimeType": _FOLDER_MIME}


def _transport(tree: dict[str, list[dict]], downloads: dict[str, bytes]):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "test-key"
        assert "test-key" not in str(request.url)
        path = request.url.path
        alt = request.url.params.get("alt")

        if path == f"/drive/v3/files/{_ROOT_ID}" and alt != "media":
            return httpx.Response(
                200,
                json={"id": _ROOT_ID, "name": "bitrix", "mimeType": _FOLDER_MIME},
            )
        if path == "/drive/v3/files":
            match = re.match(r"'([^']+)' in parents", request.url.params["q"])
            assert match is not None
            return httpx.Response(200, json={"files": tree.get(match.group(1), [])})
        if path.startswith("/drive/v3/files/") and alt == "media":
            file_id = path.rsplit("/", 1)[-1]
            return httpx.Response(200, content=downloads[file_id])
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def _sample_tree():
    xml = b"<x/>"
    image = b"image"
    video = b"video"
    tree = {
        _ROOT_ID: [_folder("webdata", "webdata")],
        "webdata": [_folder("apb2c", "APB2C")],
        "apb2c": [
            _file("xml", "goods.xml", xml, "application/xml"),
            _file("image", "photo.jpg", image, "image/jpeg"),
            _file("video", "promo.mov", video, "video/quicktime"),
        ],
    }
    return tree, {"xml": xml, "image": image, "video": video}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (_ROOT_URL, (_ROOT_ID, None)),
        (
            f"https://drive.google.com/drive/folders/{_ROOT_ID}?resourcekey=abc",
            (_ROOT_ID, "abc"),
        ),
        (_ROOT_ID, (_ROOT_ID, None)),
    ],
)
async def test_parse_google_drive_folder_url(value, expected) -> None:
    assert parse_google_drive_folder_url(value) == expected


async def test_parse_google_drive_folder_url_rejects_other_hosts() -> None:
    with pytest.raises(GoogleDriveRejected, match="drive.google.com"):
        parse_google_drive_folder_url(
            f"https://example.com/drive/folders/{_ROOT_ID}"
        )


async def test_build_manifest_recurses_and_skips_unsupported_files() -> None:
    tree, downloads = _sample_tree()
    async with httpx.AsyncClient(transport=_transport(tree, downloads)) as http:
        manifest = await GoogleDriveClient("test-key", client=http).build_manifest(
            _ROOT_URL
        )

    assert manifest.folder_id == _ROOT_ID
    assert manifest.folder_name == "bitrix"
    assert manifest.entry_count == 5
    assert manifest.total_bytes == 14
    assert manifest.download_bytes == 9
    assert [item.relative_path for item in manifest.files] == [
        "webdata/APB2C/goods.xml",
        "webdata/APB2C/photo.jpg",
    ]
    assert manifest.skipped_files[0].relative_path == "webdata/APB2C/promo.mov"
    assert "неподдерживаемое расширение" in manifest.skipped_files[0].reason


async def test_build_manifest_rejects_total_size_limit() -> None:
    tree, downloads = _sample_tree()
    async with httpx.AsyncClient(transport=_transport(tree, downloads)) as http:
        client = GoogleDriveClient("test-key", client=http)
        with pytest.raises(GoogleDriveRejected, match="суммарный размер"):
            await client.build_manifest(
                _ROOT_URL,
                limits=GoogleDriveLimits(max_total_bytes=10),
            )


async def test_build_manifest_rejects_unsafe_names() -> None:
    body = b"x"
    tree = {_ROOT_ID: [_file("bad", "../goods.xml", body, "application/xml")]}
    async with httpx.AsyncClient(transport=_transport(tree, {"bad": body})) as http:
        with pytest.raises(GoogleDriveRejected, match="небезопасное имя"):
            await GoogleDriveClient("test-key", client=http).build_manifest(_ROOT_URL)


async def test_build_manifest_rejects_case_insensitive_collisions() -> None:
    first = b"one"
    second = b"two"
    tree = {
        _ROOT_ID: [
            _file("one", "Goods.xml", first, "application/xml"),
            _file("two", "goods.xml", second, "application/xml"),
        ]
    }
    downloads = {"one": first, "two": second}
    async with httpx.AsyncClient(transport=_transport(tree, downloads)) as http:
        with pytest.raises(GoogleDriveRejected, match="дублирующийся путь"):
            await GoogleDriveClient("test-key", client=http).build_manifest(_ROOT_URL)


async def test_download_snapshot_is_atomic_and_writes_manifest(tmp_path) -> None:
    tree, downloads = _sample_tree()
    destination = tmp_path / "snapshot"
    async with httpx.AsyncClient(transport=_transport(tree, downloads)) as http:
        manifest = await GoogleDriveClient("test-key", client=http).download_snapshot(
            _ROOT_URL,
            dest_dir=destination,
        )

    assert (destination / "webdata/APB2C/goods.xml").read_bytes() == downloads["xml"]
    assert (destination / "webdata/APB2C/photo.jpg").read_bytes() == downloads["image"]
    assert not (destination / "webdata/APB2C/promo.mov").exists()
    saved = json.loads((destination / "drive-manifest.json").read_text(encoding="utf-8"))
    assert saved["fingerprint"] == manifest.fingerprint


async def test_download_snapshot_can_download_only_xml(tmp_path) -> None:
    tree, downloads = _sample_tree()
    destination = tmp_path / "snapshot"
    async with httpx.AsyncClient(transport=_transport(tree, downloads)) as http:
        client = GoogleDriveClient("test-key", client=http)
        manifest = await client.build_manifest(_ROOT_URL)
        await client.download_snapshot(
            _ROOT_URL,
            dest_dir=destination,
            expected_manifest=manifest,
            include_suffixes=frozenset({".xml"}),
        )

    assert (destination / "webdata/APB2C/goods.xml").is_file()
    assert not (destination / "webdata/APB2C/photo.jpg").exists()
    saved = json.loads((destination / "drive-manifest.json").read_text(encoding="utf-8"))
    assert any(item["relative_path"].endswith("photo.jpg") for item in saved["files"])


async def test_download_bytes_checks_manifest_size_and_md5() -> None:
    tree, downloads = _sample_tree()
    async with httpx.AsyncClient(transport=_transport(tree, downloads)) as http:
        body = downloads["image"]
        result = await GoogleDriveClient("test-key", client=http).download_bytes(
            "image",
            expected_size=len(body),
            expected_md5=hashlib.md5(body, usedforsecurity=False).hexdigest(),
            max_bytes=100,
        )

    assert result == body


async def test_download_snapshot_removes_partial_data_when_folder_changes(tmp_path) -> None:
    body = b"<x/>"
    item = _file("xml", "goods.xml", body, "application/xml")
    listing_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal listing_calls
        path = request.url.path
        if path == f"/drive/v3/files/{_ROOT_ID}" and request.url.params.get("alt") != "media":
            return httpx.Response(
                200,
                json={"id": _ROOT_ID, "name": "bitrix", "mimeType": _FOLDER_MIME},
            )
        if path == "/drive/v3/files":
            listing_calls += 1
            changed = dict(item)
            if listing_calls > 1:
                changed["modifiedTime"] = "2026-08-19T11:00:00Z"
            return httpx.Response(200, json={"files": [changed]})
        if request.url.params.get("alt") == "media":
            return httpx.Response(200, content=body)
        return httpx.Response(404)

    destination = tmp_path / "snapshot"
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(GoogleDriveSnapshotChanged, match="изменилась"):
            await GoogleDriveClient("test-key", client=http).download_snapshot(
                _ROOT_URL,
                dest_dir=destination,
            )

    assert not destination.exists()


async def test_build_manifest_turns_rate_limit_into_retriable_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(GoogleDriveRetriable, match="429"):
            await GoogleDriveClient("test-key", client=http).build_manifest(_ROOT_URL)


async def test_download_bytes_retries_anti_abuse_403() -> None:
    """HTML-страница «Sorry...» — троттлинг Drive, а не потеря доступа."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, html="<html><body>We're sorry...</body></html>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(GoogleDriveRetriable, match="403"):
            await GoogleDriveClient("test-key", client=http).download_bytes(
                "file-1",
                expected_size=3,
                expected_md5=hashlib.md5(b"abc").hexdigest(),
                max_bytes=1024,
            )


async def test_download_bytes_retries_rate_limit_403() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"error": {"errors": [{"reason": "userRateLimitExceeded"}]}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(GoogleDriveRetriable, match="userratelimitexceeded"):
            await GoogleDriveClient("test-key", client=http).download_bytes(
                "file-1",
                expected_size=3,
                expected_md5=hashlib.md5(b"abc").hexdigest(),
                max_bytes=1024,
            )


async def test_download_bytes_keeps_permission_403_permanent() -> None:
    """Закрытый доступ ретраить бессмысленно — задача должна упасть сразу."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"error": {"errors": [{"reason": "insufficientFilePermissions"}]}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(GoogleDriveError, match="HTTP 403") as excinfo:
            await GoogleDriveClient("test-key", client=http).download_bytes(
                "file-1",
                expected_size=3,
                expected_md5=hashlib.md5(b"abc").hexdigest(),
                max_bytes=1024,
            )
    assert not isinstance(excinfo.value, GoogleDriveRetriable)


async def test_throttled_client_stops_calling_drive_until_cooldown_ends() -> None:
    """Под антиабузом каждый новый запрос только продлевает блокировку."""
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(403, html="<html>We're sorry...</html>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = GoogleDriveClient("test-key", client=http, throttle_cooldown_s=60)
        for _ in range(3):
            with pytest.raises(GoogleDriveRetriable):
                await client.download_bytes(
                    "file-1",
                    expected_size=3,
                    expected_md5=hashlib.md5(b"abc").hexdigest(),
                    max_bytes=1024,
                )

    assert calls == 1


async def test_service_account_sends_bearer_token_instead_of_api_key() -> None:
    """С service account квоты считаются на аккаунт, а не на IP."""
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.headers))
        return httpx.Response(200, json={"id": _ROOT_ID, "mimeType": _FOLDER_MIME})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = GoogleDriveClient("api-key", client=http)
        client._credentials = SimpleNamespace(valid=True, token="tok-123", expiry=None)
        await client._get_metadata(_ROOT_ID, None)

    assert seen[0]["authorization"] == "Bearer tok-123"
    assert "x-goog-api-key" not in seen[0]


async def test_client_requires_api_key_or_service_account() -> None:
    with pytest.raises(GoogleDriveRejected, match="service account"):
        GoogleDriveClient("")

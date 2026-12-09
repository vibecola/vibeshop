from pathlib import Path

from catalog_importer.importers.mtmltd.image_matching import match_images


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")


def test_matches_main_photo_and_collection_photos(tmp_path: Path) -> None:
    _touch(tmp_path / "9001" / "1001.jpg")
    _touch(tmp_path / "9001" / "i2.jpg")
    _touch(tmp_path / "9001" / "i1.jpg")

    result = match_images(tmp_path, {"1001": "9001"})

    assert result.matched["1001"] == (
        str(tmp_path / "9001" / "1001.jpg"),
        str(tmp_path / "9001" / "i1.jpg"),
        str(tmp_path / "9001" / "i2.jpg"),
    )
    assert result.missing_collection_folder == ()
    assert result.missing_main_photo == ()
    assert result.no_images_found == ()


def test_missing_collection_folder(tmp_path: Path) -> None:
    result = match_images(tmp_path, {"1001": "9001"})

    assert result.matched == {}
    assert result.missing_collection_folder == ("1001",)


def test_missing_main_photo_still_returns_collection_photos(tmp_path: Path) -> None:
    _touch(tmp_path / "9001" / "i1.jpg")

    result = match_images(tmp_path, {"1001": "9001"})

    assert result.matched["1001"] == (str(tmp_path / "9001" / "i1.jpg"),)
    assert result.missing_main_photo == ("1001",)


def test_no_images_found_when_folder_is_empty(tmp_path: Path) -> None:
    (tmp_path / "9001").mkdir()

    result = match_images(tmp_path, {"1001": "9001"})

    assert result.matched == {}
    assert result.no_images_found == ("1001",)


def test_unrelated_filenames_are_ignored(tmp_path: Path) -> None:
    _touch(tmp_path / "9001" / "1001.jpg")
    _touch(tmp_path / "9001" / "RoyalWood 1 - 20x80 Wenge.jpg")

    result = match_images(tmp_path, {"1001": "9001"})

    assert result.matched["1001"] == (str(tmp_path / "9001" / "1001.jpg"),)

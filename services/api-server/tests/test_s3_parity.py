"""Сторож расхождения S3-обвязки между api-server и catalog-importer.

Оба сервиса льют фото в один бакет своим кодом: api-server из запроса, image-worker
импортёра — сам. Общие у них две вещи: модуль обработки изображений (побайтовая
копия) и соглашения о ключах/константах в clients/s3.py. Разъехавшись, они
портят данные молча — не падением, а тем, что одинаковый файл получает разные
ключи (дубли в S3, дедупликация не работает) или пережимается по-разному.
Так уже случилось однажды: quality=95 добавили только в api-server, и фото
товаров из импорта уезжали в бакет пережатыми до дефолтных 75/80.

Тест намеренно НЕ импортирует catalog_importer — его зависимости в окружении
api-server не стоят. Всё читается из исходников как текст.

Файл целиком (test_s3_parity.py) гоняется отдельным CI-джобом, без остального
suite: .github/workflows/parity.yml
"""
import hashlib
import re
from pathlib import Path

import pytest

_API_ROOT = Path(__file__).resolve().parents[1]
_IMPORTER_ROOT = _API_ROOT.parent / "catalog-importer"

_API_IMAGE_PROCESSING = _API_ROOT / "app" / "utils" / "image_processing.py"
_IMPORTER_IMAGE_PROCESSING = (
    _IMPORTER_ROOT / "catalog_importer" / "utils" / "image_processing.py"
)
_API_S3 = _API_ROOT / "app" / "clients" / "s3.py"
_IMPORTER_S3 = _IMPORTER_ROOT / "catalog_importer" / "clients" / "s3.py"

# Константы, обязанные совпадать: границы ресайза и сторона превью.
_SHARED_CONSTANTS = ("_MAX_W", "_MAX_H", "_THUMB_SIZE")


def _read(path: Path) -> str:
    if not path.exists():
        # Осознанно fail, а не skip: пропуск сделал бы сторожа зелёным ровно
        # там, где он должен кричать (обрезанный чекаут, переехавший сервис).
        pytest.fail(
            f"не найден {path} — parity-тест требует оба сервиса в одном чекауте"
        )
    return path.read_text(encoding="utf-8")


def _constant(source: str, name: str) -> str:
    match = re.search(rf"^{name}\s*=\s*(.+)$", source, re.MULTILINE)
    assert match, f"константа {name} не найдена"
    return match.group(1).strip()


def test_image_processing_is_byte_identical():
    """Модуль обработки — побайтовая копия, расхождение = разное качество фото."""
    api = _API_IMAGE_PROCESSING.read_bytes()
    importer = _IMPORTER_IMAGE_PROCESSING.read_bytes()
    assert hashlib.sha256(api).hexdigest() == hashlib.sha256(importer).hexdigest(), (
        "image_processing.py разошлись между сервисами. Приведите к одному "
        "содержимому: diff services/api-server/app/utils/image_processing.py "
        "services/catalog-importer/catalog_importer/utils/image_processing.py"
    )


@pytest.mark.parametrize("name", _SHARED_CONSTANTS)
def test_processing_constants_match(name):
    """clients/s3.py идентичными быть не могут, но эти числа обязаны совпасть."""
    api = _constant(_read(_API_S3), name)
    importer = _constant(_read(_IMPORTER_S3), name)
    assert api == importer, (
        f"{name} разошлась: api-server={api}, catalog-importer={importer}"
    )


def test_thumb_suffix_formula_matches():
    """Имя превью — часть ключа. Разойдётся — один файл ляжет двумя объектами."""
    pattern = re.compile(r"def _thumb_suffix\(size: int\) -> str:\s*\n\s*return (.+)")
    api = pattern.search(_read(_API_S3))
    importer = pattern.search(_read(_IMPORTER_S3))
    assert api and importer, "_thumb_suffix не найдена в одном из сервисов"
    assert api.group(1).strip() == importer.group(1).strip()


def test_main_key_formula_matches():
    """Ключ оригинала: папка + sha256 исходных байт + расширение."""
    formula = 'key = f"{bucket}/{file_id}{ext}"'
    assert formula in _read(_API_S3)
    assert formula in _read(_IMPORTER_S3)


def test_fast_path_present_in_both():
    """Быстрый путь «есть в бакете → не обрабатываем» — в обоих сервисах.

    Пропав в одном, он не ломает результат, а тихо возвращает трату CPU на
    переимпорте: заметить это по тестам сервиса нельзя.
    """
    for source in (_read(_API_S3), _read(_IMPORTER_S3)):
        assert "ext = peek_extension(file_bytes)" in source
        assert "_cached_upload(" in source


def test_hash_is_taken_over_source_bytes():
    """sha256 считается от исходных байт, а не от результата PIL.

    Иначе апгрейд Pillow сменил бы все ключи, а дедупликация перестала бы
    срабатывать — молча, без единой ошибки.
    """
    line = "file_id = hashlib.sha256(file_bytes).hexdigest()"
    assert line in _read(_API_S3)
    assert line in _read(_IMPORTER_S3)


def test_missing_object_codes_match():
    """Список кодов «объекта нет»: разойдётся — одна сторона примет 404 за сбой."""
    pattern = re.compile(r'Code"\)\s*in\s*\(([^)]*)\)')
    api = pattern.search(_read(_API_S3))
    importer = pattern.search(_read(_IMPORTER_S3))
    assert api and importer, "проверка кода ошибки не найдена в одном из сервисов"
    assert api.group(1).split() == importer.group(1).split()

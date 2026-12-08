"""Сторож контракта «api-server → импортёр» по перенацеливанию папок.

Объединение категорий двигает маппинги импортёра, а откат возвращает их
назад. Между сервисами это два HTTP-вызова, и разъехаться они могут молча:
адрес и поля живут в api-server, а принимающие их модели — в
catalog-importer. Цена расхождения не 500 на экране, а тихо неоткаченный
откат — товары уезжают обратно ближайшим импортом, через сутки.

Как и `test_s3_parity.py`, тест НЕ импортирует catalog_importer: его
зависимостей в окружении api-server нет. Всё читается из исходников текстом.
"""
import re
from pathlib import Path

import pytest

_API_ROOT = Path(__file__).resolve().parents[1]
_IMPORTER_ROOT = _API_ROOT.parent / "catalog-importer"

_API_SERVICE = _API_ROOT / "app" / "services" / "categories.py"
_IMPORTER_SCHEMAS = _IMPORTER_ROOT / "catalog_importer" / "api" / "schemas.py"
_IMPORTER_ROUTES = _IMPORTER_ROOT / "catalog_importer" / "api" / "routes" / "imports.py"


def _read(path: Path) -> str:
    if not path.exists():
        # Осознанно fail, а не skip: пропуск сделал бы сторожа зелёным ровно
        # там, где он должен кричать.
        pytest.fail(f"не найден {path} — parity-тест требует оба сервиса в одном чекауте")
    return path.read_text(encoding="utf-8")


def _model_fields(source: str, name: str) -> set[str]:
    body = re.search(rf"class {name}\(BaseModel\):(.*?)(?=\nclass |\Z)", source, re.S)
    assert body, f"в схемах импортёра нет модели {name}"
    return set(re.findall(r"^    (\w+):", body.group(1), re.M))


def test_both_retarget_paths_exist_in_the_importer():
    """Оба адреса, которые зовёт объединение, должны быть у импортёра."""
    routes = _read(_IMPORTER_ROUTES)
    for path in ("/category-mappings/retarget", "/category-mappings/retarget-back"):
        assert f'@router.post("/import{path}"' in routes or f'"{path}"' in routes, path


def test_api_server_sends_exactly_what_the_importer_declares():
    """Поля запросов совпадают с моделями импортёра.

    Лишнее поле pydantic выбрасывает молча, недостающее — это 422 на боевом
    откате, который человек уже считает выполненным.
    """
    service = _read(_API_SERVICE)
    schemas = _read(_IMPORTER_SCHEMAS)

    sent = set(re.findall(r'payload\[?"(\w+)"\]? [:=]', service))
    sent |= set(re.findall(r'payload: dict = \{"(\w+)": ', service))
    sent |= set(re.findall(r'"(\w+)": \w+_id\}', service))
    assert {"from_category_id", "to_category_id", "mapping_ids"} <= sent, sent

    assert _model_fields(schemas, "CategoryRetargetRequest") == {
        "from_category_id", "to_category_id",
    }
    assert _model_fields(schemas, "CategoryRetargetBackRequest") == {
        "from_category_id", "to_category_id", "mapping_ids",
    }


def test_reverse_call_is_a_separate_path_not_a_flag():
    """Обратный вызов обязан идти своим адресом.

    Импортёр прошлой сборки выбросил бы `mapping_ids` из обычного `retarget` и
    перевёл бы на источник ВСЕ папки цели, включая чужие. Незнакомый адрес он
    отдаёт 404, и api-server не делает ничего. Это то, что снимает вопрос
    порядка выката, поэтому проверяется, а не остаётся в комментарии.
    """
    service = _read(_API_SERVICE)
    assert 'path = "retarget-back"' in service
    assert 'payload["mapping_ids"] = mapping_ids' in service
    # Список и адрес ставятся вместе: список без своего адреса — та самая ловушка.
    block = service[service.index("path = \"retarget\""):service.index("path = \"retarget-back\"")]
    assert 'payload["mapping_ids"]' in block


def test_importer_answers_with_the_ids_the_merge_record_stores():
    """Откат бессрочен, поэтому числа мало: нужны id перенацеленных строк."""
    schemas = _read(_IMPORTER_SCHEMAS)
    assert _model_fields(schemas, "CategoryRetargetResponse") == {"retargeted", "mapping_ids"}
    assert 'body.get("mapping_ids")' in _read(_API_SERVICE)

"""
Сервис юридических документов (политика конфиденциальности, пользовательское
соглашение).

Документы хранятся файлами в репозитории (`app/content/legal/`) и редактируются
разработчиком — без БД и админ-эндпоинтов. Каждый документ существует в двух
форматах: Markdown (`.md`) и простой текст (`.txt`).

Файлы загружаются в память один раз при импорте модуля. Отсутствие файла приводит
к ошибке на старте приложения, а не в момент запроса.
"""

from pathlib import Path

from app.models.legal import LegalDocument, LegalFormat

_CONTENT_DIR = Path(__file__).resolve().parent.parent / "content" / "legal"


class _DocMeta:
    """Метаданные документа: имена файлов и дата редакции."""

    def __init__(self, stem: str, effective_date: str):
        self.stem = stem
        self.effective_date = effective_date


# Реестр документов: slug -> метаданные.
# effective_date указывается вручную при обновлении текста.
_REGISTRY: dict[LegalDocument, _DocMeta] = {
    LegalDocument.PRIVACY_POLICY: _DocMeta("privacy-policy", "2026-06-25"),
    LegalDocument.USER_AGREEMENT: _DocMeta("user-agreement", "2026-06-27"),
}

_EXTENSION: dict[LegalFormat, str] = {
    LegalFormat.MARKDOWN: ".md",
    LegalFormat.TEXT: ".txt",
}


def _load_all() -> dict[tuple[LegalDocument, LegalFormat], str]:
    """Загружает все документы во всех форматах в память. Падает, если файл отсутствует."""
    cache: dict[tuple[LegalDocument, LegalFormat], str] = {}
    for document, meta in _REGISTRY.items():
        for fmt, ext in _EXTENSION.items():
            path = _CONTENT_DIR / f"{meta.stem}{ext}"
            cache[(document, fmt)] = path.read_text(encoding="utf-8")
    return cache


_CONTENT_CACHE = _load_all()


class LegalService:
    def get_document(
        self, document: LegalDocument, fmt: LegalFormat
    ) -> dict:
        """Возвращает текст документа в указанном формате."""
        return {
            "document": document,
            "format": fmt,
            "content": _CONTENT_CACHE[(document, fmt)],
            "effective_date": _REGISTRY[document].effective_date,
        }
